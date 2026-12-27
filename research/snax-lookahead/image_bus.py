"""EXP-074 register-bus observations. An image read does not identify an issued PC."""

from hashlib import sha256
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "snax-pack"))
import trial
from trial import packio, shutdown
from packio import BASE, SIZE, ENTRY, EXIT, issued, require, trace


ELF_SHA256 = "09161d540c3aa3dcc8527ab672d43f58e68b84ea2ca34585ec48f824b3a03aae"
FIRST, SECOND, EXTRA = (ENTRY+offset for offset in (0x2d00, 0x2d20, 0x2d40))


def loaded(elf):
    """Use only the verified, contiguous RX and R mappings for image comparisons."""
    app = trial.elf.verify(elf)
    raw = elf.read_bytes()
    require(app["elf_sha256"] == sha256(raw).hexdigest() == ELF_SHA256, "wrong application ELF")
    # The last executable line ends with eight read-only bytes. The optional
    # next line and the other half of its wide beat are entirely read-only.
    rx, ro = app["loads"][:2]
    require(rx == [0x1000, ENTRY, 0x2d38, 5] and ro == [0x3d38, ENTRY+0x2d38, 0x2ac, 4],
            "unexpected image mappings")
    return raw[rx[0]:ro[0]+ro[2]]


class ImageReads:
    """Observe every image offer in trace.bus order, including held requests."""
    def __init__(self, image):
        self.image = image
        self.commits = 0
        self.tail = []
        self.lookahead = 0
        self.next_required = FIRST

    def observe(self, e):
        require(not e.write, "image write")
        require(ENTRY <= e.addr <= EXTRA and not e.addr % 32, "image address")
        if e.addr == EXTRA:
            require(self.next_required == EXTRA, "missing ordered image predecessors")
            require(not self.lookahead, "repeated image lookahead")
        if not e.commit:
            return
        off = (e.addr-ENTRY) & ~63
        require(e.rdata.to_bytes(64, "little") == self.image[off:off+64], "image bytes")
        self.commits += 1
        if e.addr >= FIRST:
            self.tail.append([e.edge, e.addr])
            if e.addr == EXTRA:
                self.lookahead += 1
            elif e.addr == self.next_required:
                self.next_required += 32

    def report(self):
        return dict(commits=self.commits, tail=self.tail, lookahead=self.lookahead)


def external(run, elf, gap, mode, fault, owners, poll, end):
    """Retain EXP-073 packio.external's narrow, boot, payload and accounting checks."""
    reads = ImageReads(loaded(elf))
    before = packio.image(mode, fault)
    logs = run/"logs"
    require((run/"host.bin").read_bytes() == before, "host mismatch")
    start = owners["markers"][0]
    error = 3 if fault else 0
    tag = 0xe0000003 if fault else trace.TAG
    if fault:
        require(gap == 0, "fault gap")
        after = before[:64]+struct.pack("<I",tag)+before[68:]
    else:
        after = trace.expected_image(before)
    require((run/"final.bin").read_bytes() == after, "host output or guard bytes")
    control, runtime, exits, boots, payload, code = [], [], [], [], [], set()
    names = ("boot", "code", "runtime", "descriptor", "tag", "exit", "payload")
    whole = {k:trace.counts() for k in names}
    charged = {k:trace.counts() for k in names}

    def account(kind, e):
        trace.account(whole[kind], e)
        if e.edge > start and (len(control) < 2 or e.edge <= control[1]):
            trace.account(charged[kind], e)

    def narrow(e):
        require(e.commit, "narrow stall")
        if e.addr == BASE and not e.write:
            require(not control and e.rdata == int.from_bytes(before[:8],"little"), "descriptor")
            control.append(e.edge)
            account("descriptor", e)
        elif e.addr == BASE+64:
            require(len(control) == 1 and e.write and e.mask == 15 and e.wdata & 0xffffffff == tag,
                    "bad or repeated completion")
            control.append(e.edge)
            account("tag", e)
        elif e.addr & ~7 == EXIT:
            require(e.addr == EXIT and e.write and e.mask == 15 and e.wdata & 0xffffffff == 2*error+1,
                    "wrong HTIF write")
            exits.append(e.edge)
            account("exit", e)
        elif e.addr == 0x1020:
            require(not e.write and e.rdata & 0xffffffff == ENTRY and e.edge < start, "startup")
            boots.append(e.edge)
            account("runtime", e)
        else:
            require(EXIT+0x40 <= e.addr < EXIT+0x98, "unknown runtime address")
            runtime.append(e)
            account("runtime", e)

    narrow_stats = trace.bus(logs/"wn_narrow.trace", 64, 0, narrow)
    require(len(boots) == len(control) == 2 and len(exits) == 1 and
            start < control[0] < control[1] < exits[0] == narrow_stats["last_event"], "exit order")
    shutdown.host_exit(exits[0], poll, end)
    descriptor, finish = control
    flags = packio.job_flags(runtime, mode, owners["stripe_errors"], owners, start, finish)
    require(descriptor < flags["shared"], "mode before descriptor")

    def wide(e):
        if BASE <= e.addr < BASE + SIZE:
            k = len(payload)
            offset = 0x1000+64*k if k < 260 else 0x6000+64*(k-260)
            require(descriptor < e.edge < finish and e.addr == BASE+offset and
                    e.write == (k >= 260) and (not e.write or e.mask == (1 << 64)-1), "payload order")
            if e.commit:
                data = e.wdata if e.write else e.rdata
                require(data.to_bytes(64,"little") == after[offset:offset+64], "payload bytes")
                payload.append(e.edge)
            account("payload", e)
            return
        if e.addr == 0x1000:
            require(not e.write, "unexpected wide write")
            if e.commit:
                data = e.rdata.to_bytes(64,"little")
                require(e.edge < start and data[:24] == struct.pack("<6I", *issued.BOOT)
                        and data[32:36] == struct.pack("<I", ENTRY), "boot image")
                code.add("boot")
            account("boot", e)
            return
        reads.observe(e)
        if e.commit and e.addr == ENTRY and e.edge < start:
            code.add("entry")
        account("code", e)

    wide_stats = trace.bus(logs/"wn_wide.trace", 512, gap, wide)
    require(code == {"boot","entry"} and wide_stats["reset_edges"] == narrow_stats["reset_edges"]
            == [1,2,3] and wide_stats["last_event"] <= end-16, "boot, reset or late traffic")
    require(len(payload) == (260 if fault else 292) and charged["payload"] == whole["payload"],
            "payload count")
    require(reads.commits == whole["code"]["reads"], "image inventory")
    for k in trace.counts():
        require(sum(v[k] for v in whole.values()) == wide_stats[k]+narrow_stats[k], "inventory")
    timing = dict(mode=mode, gap=gap, start=start, descriptor=descriptor, end=finish,
                  first_input=payload[0], last_input=payload[259], narrow=narrow_stats,
                  wide=wide_stats, payload=whole["payload"])
    if not fault:
        timing.update(first_output=payload[260], last_output=payload[-1], elapsed=finish-start)
        checked = trace.check(run, gap, before, start)
        require(all(checked[k] == v for k,v in timing.items()), "external reader disagreement")
        for k in trace.counts():
            require(sum(v[k] for v in charged.values()) ==
                    sum(v[k] for v in checked["window"].values()), "charged inventory")
    detail = dict(tohost=exits[0], flags=flags, whole=whole, charged=charged,
                  final_sha256=sha256(after).hexdigest(), image=reads.report())
    return timing, detail, payload
