"""Bind the first 14 EXP-072 captures to the raw EXP-071 observations.

Compare original bytes through the original host poll. Full-interval trace
semantics, final quiet, executable paths and receipts are checked separately.
"""

from hashlib import sha256
import json
from pathlib import Path
import re


STOP = "gap-4-0-1"
RETAINED = "b27891e23727e37442736aa12688a24f1c110a37501c27b2975ac07c4315364b"
HISTORY = Path(__file__).resolve().parents[1] / "snax-retire/evidence/stopped.json"
LOGS = {"wn.trace", "wn_banks.trace", "wn_csr.trace", "wn_dma.trace",
        "wn_narrow.trace", "wn_wide.trace"}
HARTS = {f"trace_chip_00_hart_{i:05d}.dasm" for i in range(2)}
FOOTERS = {"wn.trace", "wn_banks.trace", "wn_csr.trace", "wn_dma.trace"}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def historical():
    observations = json.loads(HISTORY.read_bytes())["observations"]
    require(len(observations) == 14 and digest(observations) == RETAINED, "changed historical controls")
    return observations


def _inventory(run, label):
    files = {"status", "sim.txt", "host.bin", "final.bin"}
    if label != "illegal":
        files.update(("packed.bin", "expected.bin"))
    logs = LOGS | (HARTS if label.startswith("trace-") else set())
    top = {p.name for p in run.iterdir()}
    require(top - {"receipt.json"} == files | {"logs"}, "unexpected run inventory")
    require({p.name for p in (run / "logs").iterdir()} == logs | {".rtlbinary"},
            "unexpected log inventory")
    files.update("logs/" + p for p in logs)
    for name in files | {"logs/.rtlbinary"} | (top & {"receipt.json"}):
        path = run / name
        require(path.is_file() and path.resolve() == path.absolute() and path.stat().st_nlink == 1,
                f"missing or shared file {name}")
    return sorted(files)


def _stdout(raw, poll, end, rc):
    ticks = 2*poll + 2
    exit_line = f"WN_EXIT {rc} TIME {ticks}\n".encode()
    drain = f"WN_DRAIN 200 TIME {2*end + 2}\n".encode()
    require(raw.endswith(exit_line + drain), "changed host or drain timestamp")
    return raw[:-len(drain)]


def _return(rows, poll):
    """Rebuild the full pending word byte by byte, then check the actual D."""
    require(poll == 117299, "different stopped poll")
    word = bytearray(8)
    known = 0
    replies = []
    last = None
    for line in rows:
        fields = line.split()
        require(len(fields) >= 2, "malformed bank event")
        edge = int(fields[1])
        if edge <= poll:
            last = line
            if fields[0] == b"B" and fields[2:5] == [b"25", b"507", b"1"]:
                require(len(fields) == 7, "truncated prior store")
                mask, data = int(fields[5], 16), bytes.fromhex(fields[6].decode())[::-1]
                require(len(data) == 8 and 0 <= mask <= 255, "invalid prior store")
                for lane in range(8):
                    if mask & (1 << lane):
                        word[lane] = data[lane]
                known |= mask
        elif edge == poll + 1 and fields[0] == b"D" and fields[2:3] == [b"25"]:
            replies.append(line)
    require(last == b"B 117299 25 507 0 0f 0000000000000000\n" and known == 255,
            "missing terminal read or prior stores")
    data = word[::-1].hex()
    require(replies == [f"D 117300 25 {data}\n".encode()], "missing or wrong bank 25 return")
    return dict(edge=poll+1, bank=25, row=507, data=data)


def _trace(path, poll, end, stopped):
    """Only reconstruct footer fields that depend on elapsed observation."""
    name = path.name
    hashed = sha256()
    footer = False
    previous = total = count = 0
    status = prior = b""
    terminal = stopped and name == "wn_banks.trace"
    witness = []
    with path.open("rb") as stream:
        for line in stream:
            require(line.endswith(b"\n") and not footer, f"truncated or trailing data in {name}")
            if name in HARTS:
                # DASM preserves simulation time (ps) and hart cycle count.
                fields = line.split(None, 2)
                require(len(fields) == 3, "malformed DASM")
                edge = int(fields[1]) + 3
                require(int(fields[0]) == edge*1000 and edge > previous, "DASM timestamps")
            elif line in (b"WN1\n", b"DMA1\n") or line.startswith(b"CONFIG "):
                require(not previous, "late header")
                hashed.update(line)
                continue
            else:
                fields = line.split()
                require(len(fields) >= 2 and re.fullmatch(rb"[1-9][0-9]*", fields[1]),
                        f"invalid edge in {name}")
                kind, edge = fields[0], int(fields[1])
                if kind == b"END":
                    require(name in FOOTERS and edge == end, f"wrong end in {name}")
                    footer = True
                    suffix = b""
                    old_suffix = b""
                    if name == "wn.trace":
                        suffix = b" %d %s" % (total, status)
                        old_suffix = b" %d %s" % (count, prior)
                    require(line == b"END %d%s\n" % (end, suffix), "wrong trace footer")
                    hashed.update(b"END %d%s\n" % (poll, old_suffix))
                    continue
                if name == "wn.trace":
                    require(kind == b"E" and len(fields) >= 4, "invalid accelerator event")
                    total += 1
                    status = fields[3]
                    if edge <= poll:
                        count, prior = total, status
                if terminal and (edge in (poll, poll+1) or fields[2:5] == [b"25", b"507", b"1"]):
                    witness.append(line)
            require(0 < edge <= end and previous <= edge, f"out of order in {name}")
            previous = edge
            if edge <= poll:
                hashed.update(line)
    require(footer == (name in FOOTERS), f"missing end in {name}")
    return hashed.hexdigest(), _return(witness, poll) if terminal else None


def check(run: Path, label: str, poll: int, end: int) -> dict:
    """Verify one raw prefix. The D observation belongs only to the new run."""
    wanted = historical()
    require(label in wanted, "no registered prefix")
    require(type(poll) is int and type(end) is int and 0 < poll < end <= 5_000_000
            and poll % 100 == 99 and end == poll+100, "wrong poll or drain duration")
    inventory = {}
    bank_return = None
    for name in _inventory(run, label):
        path = run / name
        if name.startswith("logs/"):
            inventory[name], reply = _trace(path, poll, end, label == STOP)
            if reply:
                bank_return = reply
        else:
            data = path.read_bytes()
            if name == "sim.txt":
                data = _stdout(data, poll, end, 3 if label == "illegal" else 0)
            inventory[name] = sha256(data).hexdigest()
    require((bank_return is not None) == (label == STOP), "missing terminal bank witness")
    result = digest(inventory)
    require(result == wanted[label], f"changed historical prefix {label}")
    return dict(sha256=result, bank_return=bank_return)
