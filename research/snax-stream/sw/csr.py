"""Check accepted accelerator CSR events against the EXP-070 app and RTL tap.

Edges are one-based, sampled before the rising-edge updates. The sparse log
doesn't show unaccepted offers or instruction stalls. An omitted whole poll
can look like a fetch stall. Compare the digest with the archived run and
cross-check against hart issue events when available.
"""

from hashlib import sha256
from pathlib import Path
import re


Q = re.compile(rb"Q ([1-9][0-9]{0,6}) ([1-9][0-9]{2}) ([01]) ([0-9a-fA-F]{8})\n")
R = re.compile(rb"R ([1-9][0-9]{0,6}) ([0-9a-fA-F]{8})\n")
CONFIG = (0x10004100, 0, 8, 2112, 8, 0x10008300, 0, 8, 256, 8)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check(path: Path, mode: int, acc: dict, markers: list[int]) -> dict:
    """Use rtl.trace.verify's result and the three registered core 0 marker edges."""
    require(isinstance(acc, dict) and type(mode) is int and mode in (0, 1)
            and type(acc.get("mode")) is int and acc["mode"] == mode, "CSR mode mismatch")
    require(isinstance(markers, (tuple, list)) and len(markers) == 3, "expected three markers")
    begin, packed, finished = markers
    configured, start, done, end = (acc.get(k) for k in ("mode_we", "start", "done", "last_edge"))
    require(all(type(e) is int for e in (*markers, configured, start, done, end))
            and 0 < begin < packed < configured < start < done < finished < end <= 5_000_000,
            "inconsistent marker or accelerator edges")

    digest = sha256()
    previous = packed
    with Path(path).open("rb") as trace:
        def row():
            line = trace.readline(64)
            digest.update(line)
            return line

        def request(csr, gap, value=None):
            # The reviewed single-issue main uses a registered offload request
            # path. Minimum PC distances below allow arbitrary fetch stalls.
            nonlocal previous
            q = Q.fullmatch(row())
            require(q and int(q[2]) == csr and int(q[3]) == (value is not None)
                    and int(q[4], 16) == (value or 0), f"wrong or missing CSR {csr} request")
            edge = int(q[1])
            require(previous + gap <= edge < finished, f"mistimed CSR {csr} at {edge}")
            previous = edge
            if value is not None:
                return edge, None

            # The application branches on every read before sending another,
            # so the registered offload response buffer is available. The
            # wrapper latches STATUS. ReqRspManager bypasses BUSY directly.
            r = R.fullmatch(row())
            require(r and int(r[1]) == edge + (csr == 974), f"wrong reply edge for CSR {csr} at {edge}")
            return edge, int(r[2], 16)

        # For either read, the response reaches the core at R+1 and
        # scoreboard dependents can issue from R+2. An offload request or
        # registered observable appears one edge after its instruction.
        initial, status = request(974, 1)
        _, busy = request(971, 5)
        require(status == busy == 0, "stale STATUS or BUSY")
        # 0x524 (initial BUSY) through 0x578 (START) in the pinned main.
        gaps = (6, 3, 1, 1, 3, 1, 2, 1, 1, 2)
        for csr, (value, gap) in enumerate(zip(CONFIG, gaps, strict=True), 960):
            request(csr, gap, value)
        require(request(973, 1, mode)[0] == configured, "MODE edge disagrees with accelerator")
        require(request(970, 1, 1)[0] == start, "START edge disagrees with accelerator")

        max_gap = 0
        for polls in range(1, 100_001):
            # START to first poll is six instructions. Repetition needs eight
            # instructions plus three edges for the dependent AND at 0x594.
            # STATUS samples Q even if DONE rises on R.
            prior = previous
            edge, status = request(974, 6 if polls == 1 else 11)
            if polls == 1:
                first = edge
            else:
                max_gap = max(max_gap, edge - prior)
            expected = (mode << 3) | (3 if edge >= done else 1)
            require(status == expected, f"wrong STATUS for poll at {edge}")
            if edge >= done:
                break
        else:
            raise ValueError("application polling limit exhausted")
        idle, busy = request(971, 8)
        require(busy == 0 and idle + 6 <= finished, "BUSY or premature final marker")
        require(row() == f"END {end}\n".encode() and not trace.read(1), "wrong CSR footer or extra events")

    return {"sha256": digest.hexdigest(), "requests": polls + 15, "writes": 12,
            "responses": polls + 3, "polls": polls, "initial_status": initial,
            "first_poll": first, "done_poll": edge, "max_poll_gap": max_gap, "final_busy": idle}
