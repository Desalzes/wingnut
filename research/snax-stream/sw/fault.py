"""Separate EXP-070 illegal-trit control. Never run a model or edit evidence."""

from hashlib import sha256
from pathlib import Path
import re


# Exact host.image(0), including sentinel and untouched output/padding bytes.
PRISTINE = "fdb44eb70a775550a7e2d698f54d13082e6014df287c26136a4e6fdce1fdc915"
BAD_TRIT = 3
FAILURE = 0xe0000000 | BAD_TRIT
BASE = 0x81000000
TOHOST = 0x80002e00


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inputs(pristine: bytes) -> bytes:
    require(type(pristine) is bytes and sha256(pristine).hexdigest() == PRISTINE,
            "expected the pristine EXP-070 demand image")
    # First byte aa becomes ab. Only the low trit changes from 10 to 11.
    job = bytearray(pristine)
    job[0x1000] |= 3
    return bytes(job)


def termination(run):
    # snrt_exit_default writes (error << 1) | 1. FESVR prints and returns
    # the decoded value. The driver polls HTIF every 200 half-periods.
    require((run / "status").read_bytes() == b"3\n", "expected BAD_TRIT process status")
    transcript = re.fullmatch(
        rb"\[fesvr\] Wrote 36 bytes of bootrom to 0x1000\n"
        rb"\[fesvr\] Wrote entry point 0x80000000 to bootloader slot 0x1020\n"
        rb"\[fesvr\] Wrote 72 bytes of bootdata to 0x1024\n"
        rb"\*\*\* FAILED \*\*\* \(tohost = 3\)\nWN_EXIT 3 TIME ([1-9][0-9]{0,7})\n",
        (run / "sim.txt").read_bytes())
    require(transcript, "unexpected simulator termination")
    ticks = int(transcript[1])
    require(ticks % 200 == 0 and ticks <= 10_000_000, "wrong HTIF tick or timeout")
    return ticks//2-1


def idle(logs, end):
    from rtl.trace import samples

    require(not list(logs.glob("*.dasm")), "expected tracing-disabled control")
    require((logs / "wn_csr.trace").read_bytes() == f"END {end}\n".encode(), "unexpected CSR activity")
    # Only initial reset and release. The idle writer is ready throughout.
    rows = samples(logs / "wn.trace", end)
    empty = (0,)*17 + (1, 0, 0)
    require(next(rows, None) == (1, (0, *empty)) and next(rows, None) == (4, (16, *empty))
            and next(rows, None) == (end, 0), "accelerator active or incomplete trace")


def transfers(logs, image, end):
    from external.trace import bus

    host, errors, exits, beats = [], [], [], []

    def narrow(e):
        if BASE <= e.addr < BASE+len(image):
            host.append(e)
        if e.addr == 0x80002e70 and e.write:  # pinned ELF's job_error
            errors.append(e)
        if TOHOST <= e.addr < TOHOST+8:
            exits.append(e)

    def wide(e):
        require(not e.write, "unexpected wide write")
        if BASE <= e.addr < BASE+len(image):
            off = 0x1000 + len(beats)*64
            require(e.addr == BASE+off and e.rdata.to_bytes(64, "little") == image[off:off+64],
                    "wrong input beat")
            beats.append(e.edge)

    for name, bits, observe in (("narrow", 64, narrow), ("wide", 512, wide)):
        report = bus(logs / f"wn_{name}.trace", bits, 0, observe)
        require(report["reset_edges"] == [1, 2, 3] and report["last_event"] <= end,
                "inconsistent reset or trace end")

    def store(e, address, value):
        return e.write and e.addr == address and e.mask == 15 and e.wdata & 0xffffffff == value

    require(len(host) == 2 and not host[0].write and host[0].addr == BASE and
            host[0].rdata == int.from_bytes(image[:8], "little") and store(host[1], BASE+64, FAILURE),
            "bad descriptor or failure tag")
    require(len(exits) == 1 and store(exits[0], TOHOST, 2*BAD_TRIT+1)
            and end-100 < exits[0].edge <= end, "wrong or stale tohost exit")
    require(len(errors) == 3 and [e.wdata & 0xffffffff for e in errors] == [0, 0, BAD_TRIT]
            and all(e.mask == 15 for e in errors), "BAD_TRIT not propagated")
    require(len(beats) == 260 and errors[0].edge < host[0].edge < errors[1].edge < beats[0]
            and beats[-1] < errors[2].edge < host[1].edge < exits[0].edge <= end,
            "incomplete or out-of-order DMA or failure")
    return host[0].edge, beats, errors[2].edge, host[1].edge, exits[0].edge


def delivery(logs, image, end, descriptor, beats, error):
    from external import banks
    from host import fixture

    markers, resets = [], []
    incoming = image[0x1000:0x5100]
    # The pinned packer writes all masks before rejecting the accumulated
    # invalid-code flag. 0xab places bit zero in both sign masks.
    packed = bytearray(fixture()["packed"])
    packed[8] = 0xf1
    loaded = set()
    masks = bytearray(banks.Y//8)
    path = logs / "wn_banks.trace"
    for t, addr, write, be, data in banks.events(path, incoming, markers, resets, end):
        if addr >= banks.LIMIT:
            continue
        require(descriptor < t < error and addr < banks.Y, "unexpected scratch activity")
        if addr < banks.PACKED and write:
            require(be == 255 and addr not in loaded and t > beats[addr//64]
                    and data == banks.word(incoming, addr), "wrong DMA delivery")
            loaded.add(addr)
            continue
        # banks.events checks the returned SRAM data for every input read.
        require(len(loaded) == 2080 and write == (addr >= banks.PACKED), "wrong pack direction")
        header = (addr-banks.PACKED) % 264 == 0
        shape = be in (15, 240) if not write or header else be.bit_count() == 1
        require(shape and not masks[addr//8] & be, "unexpected or repeated pack bytes")
        if write:
            for lane in range(8):
                if be & 1 << lane:
                    require((data >> (8*lane)) & 255 == packed[addr-banks.PACKED+lane],
                            "wrong mask or activation")
        masks[addr//8] |= be
    require(all(mask == 255 for mask in masks), "incomplete packing")
    require(resets == [1, 2, 3] and len(markers) == 1 and markers[0][1] == 0x51 and
            3 < markers[0][0] < descriptor, "unexpected application markers")


def check(run: Path, pristine: bytes) -> dict:
    """Verify a retained negative control. Model and ELF pins belong to the caller."""
    image = inputs(pristine)
    require((run / "host.bin").read_bytes() == image, "wrong fault input")
    final = bytearray(image)
    final[64:68] = FAILURE.to_bytes(4, "little")
    require((run / "final.bin").read_bytes() == final, "wrong failure image or output changed")
    end = termination(run)
    logs = run / "logs"
    idle(logs, end)
    descriptor, beats, error, tag, exit_edge = transfers(logs, image, end)
    delivery(logs, image, end, descriptor, beats, error)
    return {"host_sha256": sha256(image).hexdigest(), "final_sha256": sha256(final).hexdigest(),
            "status": BAD_TRIT, "tag": FAILURE, "tohost": 2*BAD_TRIT+1,
            "input_beats": len(beats), "output_beats": 0, "csr_requests": 0,
            "error_edge": error, "tag_edge": tag, "tohost_edge": exit_edge, "last_edge": end}
