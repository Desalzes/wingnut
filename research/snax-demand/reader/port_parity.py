"""Match physical tile offers and replies in OWN1 and WN1, including stalls.

Run alongside the full owner and arm readers. They validate converter work,
bank commits, the fixture and the selected design's scheduling policy. This
join uses neither the S queue state nor any raw, unexposed tile request.
"""

from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


def _load(filename, digest):
    path = Path(__file__).resolve().parents[2] / filename
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f"changed parser {filename}")
    spec = spec_from_file_location("wn_parity_" + path.stem, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_own = _load("snax-pack/owners/evidence.py",
             "2c8765cbbcbf8c941a7d75580b9f75cbfaac7858670b07277531dc10b596887d")
_wn = _load("snax-stream/rtl/trace.py",
            "8a163bf16318bcf17aede27c428a6c80e810ea403b02cf4b7ab8d3050115b05c")
_require = _wn.check


def _ports(path, fault):
    # transactions enforces fixed Q fields on every denial through grant,
    # and a unique P on exactly the next edge. Thus first..edge is lossless.
    transfers, states, end, _ = _own.transactions(path)
    _require(len(states) >= 4 and states.get(4) == (0, 0, 0), "missing owner reset")
    _, launch, *active, release = states
    terminal = 7 if fault else 3
    _require(states[launch] == (0, 1, 0) and states[release] == (terminal, 0, 0)
             and len(active) == release-launch-1 and all(states[t] == (1, 0, 1) for t in active),
             "wrong packer interval")
    tile = ([], [])
    pack = [0, 0]
    for q in transfers:
        if q.port not in (2, 3):
            continue
        _require(q.port == 2+q.write, "wrong port direction", q.edge)
        if q.first >= release:
            tile[q.write].append(q)
        else:
            _require(launch < q.first and q.edge+1 < release, "owner boundary", q.edge)
            pack[q.write] += 1
    _require(pack == [2080, 2112], "incomplete packer")
    _require(tuple(map(len, tile)) == ((0, 0) if fault else (2112, 256)), "tile grant count")
    return tile, end


def check(logs: Path, arm: str, fault) -> dict:
    _require(arm in ("D", "C", "S") and fault in (None, "first", "last"), "job identity")
    tile, end = _ports(logs/"wn_owners.trace", fault)
    grants, replies, held, stalls = [0, 0], [0, 0], [0, 0], [0, 0]
    for edge, row in _wn.samples(logs/"wn.trace", end):
        if isinstance(row, int):
            _require(edge == end and row == (0 if fault else 11), "clock or status")
            _require(not any(held) and grants == replies == list(map(len, tile)), "missing Q or P")
            result = dict(arm=arm)
            for i, name in enumerate(("read", "write")):
                result[name+"_offers"] = grants[i]+stalls[i]
                result[name+"_stalls"] = stalls[i]
                result[name+"_grants"] = grants[i]
                result[name+"_replies"] = replies[i]
            return result
        for i, offset in enumerate((9, 14)):
            flags, addr, be, data = row[offset:offset+4]
            if flags & 8:
                _require(grants[i] < len(tile[i]), "extra Q", edge)
                q = tile[i][grants[i]]
                accepted = bool(flags & 4)
                _require(edge == q.first+held[i] and accepted == (edge == q.edge)
                         and (addr, bool(flags & 2), be, data) == (q.addr, q.write, q.be, q.data),
                         "physical Q mismatch", edge)
                if accepted:
                    grants[i] += 1
                    held[i] = 0
                else:
                    stalls[i] += 1
                    held[i] += 1
            if flags & 1:
                _require(replies[i] < len(tile[i]), "extra P", edge)
                q = tile[i][replies[i]]
                # WN1 observes write acknowledgment but has no write reply data.
                _require(edge == q.edge+1 and (i or row[13] == q.reply), "physical P mismatch", edge)
                replies[i] += 1
    raise ValueError("missing WN1 footer")
