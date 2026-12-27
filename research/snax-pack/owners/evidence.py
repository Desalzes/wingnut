"""Join pre-edge grants, one-edge replies and actual SRAM events in EXP-073."""

from dataclasses import dataclass
import re

LIMIT = 0x8b00
EDGE = r"([1-9][0-9]{0,6})"
BANK = r"([0-9]|[12][0-9]|3[01])"
WORD = r"([0-9a-f]{16})"
RULES = {
    "S": rf"S {EDGE} ([0-9a-f]{{8}}) ([01]) ([01]) 0",
    "Q": rf"Q {EDGE} ([0-5]) ([01]) ([01][0-9a-f]{{4}}) ([01]) ([0-9a-f]+) ([0-9a-f]+) ([0-9]|1[01]) ([0-7])",
    "P": rf"P {EDGE} ([0-5]) ([0-9a-f]+)",
    "M": rf"M {EDGE} ([0-9a-f]{{2}})",
    "B": rf"B {EDGE} {BANK} (0|[1-9][0-9]{{0,2}}) ([01]) ([0-9a-f]{{2}}) {WORD}",
    "D": rf"D {EDGE} {BANK} {WORD}",
}
PATTERNS = {k: re.compile(v + "\n") for k, v in RULES.items()}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def events(path, owners):
    with path.open("r", encoding="ascii", newline="") as stream:
        if owners:
            require(stream.readline() == "OWN1\n", "owner log header")
        for i in range(1, 4):
            require(stream.readline() == f"RESET {i}\n", "expected three reset edges")
        prev = (3, 0)
        for number, line in enumerate(stream, 1):
            if line.startswith("END "):
                match = re.fullmatch(rf"END {EDGE}\n", line)
                require(match and int(match[1]) <= 5_000_000 and
                        prev[0] <= int(match[1])-16 and not stream.read(1),
                        "footer, quiet interval or trailing data")
                yield "END", int(match[1]), ()
                return
            tag = line[0]
            match = PATTERNS[tag].fullmatch(line) if tag in ("SQP" if owners else "MDB") else None
            require(match, f"{path.name} malformed event or routing fault #{number}")
            t = int(match[1])
            rank = -1 if tag in "SM" else 2*int(match[2]) + (tag in "PB")
            require(t > 3 and (t, rank) > prev, f"unordered {tag} at {t}")
            prev = t, rank
            yield tag, t, match.groups()[1:]
    raise ValueError("missing trace footer")


@dataclass
class Transfer:
    first: int
    edge: int
    port: int
    addr: int
    write: int
    be: int
    data: int
    reply: int | None = None


def transactions(path):
    """Include stalled offers and every response, even outside the job."""
    status, held, pending, jobs, last = {}, {}, {}, [], 3
    for tag, t, fields in events(path, True):
        if tag == "END":
            require(not held and not pending, "unfinished offer or return")
            return jobs, status, t, last
        last = t
        if tag == "S":
            code, start, active = fields
            status[t] = (int(code, 16), int(start), int(active))
            continue
        port = int(fields[0])
        width = 64 if port == 5 else 8
        if tag == "P":
            tr = pending.pop((t, port), None)
            require(tr and len(fields[1]) == 2*width, f"orphan or wrong return at {t}")
            tr.reply = int(fields[1], 16)
            continue
        _, grant, addr, write, be, data, amo, user = fields
        require(len(be) == width//4 and len(data) == width*2, "port width")
        require(int(user) == (2+4*port if port < 2 else 0), f"wrong user at {t}")
        a = int(addr, 16)
        require(port < 2 or a < LIMIT, "unexpected master outside job")
        require(a >= LIMIT or (amo == "0" and port != 4), f"unexpected job master or AMO at {t}")
        # Core and DMA read requests carry no write payload. The packer,
        # in contrast, must keep the entire offered request stable.
        request = fields[2:] if int(write) or port in (2, 3) else fields[2:5]+fields[6:]
        first, due, prior = held.pop(port, (t, t, request))
        require((t, request) == (due, prior), f"unstable held request at {t}")
        if grant == "0":
            held[port] = (first, t+1, request)
            continue
        tr = Transfer(first, t, port, a, int(write), int(be, 16), int(data, 16))
        pending[t+1, port] = tr
        if a < LIMIT:
            jobs.append(tr)


def banks(path, jobs, last):
    """Every protected bank access must have exactly one physical source."""
    grants, reads, markers = {}, {}, []
    for tr in jobs:
        width = 64 if tr.port == 5 else 8
        for offset in range(0, width, 8):
            address = tr.addr // width * width + offset
            key = (tr.edge, address)
            require(key not in grants, "two grants to the same word")
            grants[key] = (tr.write, (tr.be >> offset) & 255,
                           (tr.data >> (8*offset)) & (2**64-1) if tr.write else 0)
            if not tr.write:
                reads[key] = (tr.reply >> (8*offset)) & (2**64-1)
    pending = {}
    for kind, t, fields in events(path, False):
        if kind == "END":
            require(t == last and not (pending or reads or grants), "missing bank event or wrong end")
            return markers
        if kind == "M":
            markers.append((t, int(fields[0], 16)))
            continue
        bank = int(fields[0])
        if kind == "D":
            item = pending.pop(bank, None)
            require(item and item[0]+1 == t, f"unexpected bank return at {t}")
            if item[1] < LIMIT:
                require(reads.pop(item, None) == int(fields[1], 16), f"bank data mismatch at {t}")
            continue
        _, row, write, be, data = fields
        addr = 256*int(row) + 8*bank
        require(addr < 131072 and bank not in pending, "bank address or pending read")
        if write == "0":
            require(int(data, 16) == 0, "read placeholder")
            pending[bank] = (t, addr)
        if addr < LIMIT:
            require(grants.pop((t, addr), None) == (int(write), int(be, 16), int(data, 16)),
                    f"unmatched bank access at {t} address {addr:x}")
