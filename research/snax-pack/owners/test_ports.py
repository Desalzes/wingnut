"""Synthetic SRAM and port observations only. No simulation or launch."""

from itertools import product
from pathlib import Path
from random import Random
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from owners import ports
from owners.evidence import banks, transactions


def inputs():
    rng = Random(20261227)
    x = bytes(rng.randrange(-128, 128) % 256 for _ in range(256))
    letters = [sum(c << (j*2) for j, c in enumerate(t)) for t in product((2, 0, 1), repeat=4)]
    w = bytearray(rng.choice(letters) for _ in range(16384))
    w[::64] = bytes(letters) + w[::64][len(letters):]
    return w, x


def encode(b):
    return sum((b >> (2*i) & 1) << i | (b >> (2*i+1) & 1) << (4+i) for i in range(4))


def capture(run, mode, fault):
    w, x = inputs()
    if fault == "first":
        w[0] |= 3
    if fault == "last":
        w[-1] |= 192
    host = bytearray([165])*0x6800
    host[:4] = mode.to_bytes(4, "little")
    host[0x1000:0x5100] = w+x
    (run / "host.bin").write_bytes(host)
    packed = b"".join(x[g*4:g*4+4]+bytes(4)+bytes(map(encode, w[g::64])) for g in range(64))
    y = b""
    if not fault:
        coeff = struct.unpack("256b", x)
        for r in range(256):
            dot = sum(coeff[i]*(0, 1, -1)[w[64*r+i//4] >> (2*(i%4)) & 3] for i in range(256))
            y += struct.pack("<q", dot)
        (run / "expected.bin").write_bytes(y)
        (run / "packed.bin").write_bytes(packed)

    ram = w+x+packed+y
    log = run / "logs"
    log.mkdir()
    reset = ["RESET 1", "RESET 2", "RESET 3"]
    events = ["OWN1", *reset, "S 4 00000000 0 0 0"]
    cells = [*reset, "M 5 51"]
    t = 6

    def transfer(port, addr, wr, size, active=False, stall=False):
        nonlocal t
        width = 64 if port == 5 else 8
        base = addr // width * width
        be = ((1 << size)-1) << (addr % width)
        word = int.from_bytes(ram[base:base+width], "little")
        data, reply = (word, 0x55) if wr else (0, word)
        user = 2+4*port if port < 2 else 0
        for grant in ((0, 1) if stall else (1,)):
            if active:
                events.append(f"S {t} 00000001 0 1 0")
            events.append(f"Q {t} {port} {grant} {addr:05x} {wr} {be:0{width//4}x} "
                          f"{data:0{2*width}x} 0 {user}")
            if not grant:
                t += 1
        if active:
            events.append(f"S {t+1} 00000001 0 1 0")
        events.append(f"P {t+1} {port} {reply:0{2*width}x}")
        for off in range(0, width, 8):
            a = base+off
            cells.append(f"B {t} {a//8%32} {a//256} {wr} {be>>off&255:02x} "
                         f"{data>>(8*off)&(2**64-1):016x}")
        if not wr:
            for off in range(0, width, 8):
                cells.append(f"D {t+1} {(base+off)//8%32} {word>>(8*off)&(2**64-1):016x}")
        t += 2

    for a in range(0, 0x4100, 64):
        transfer(5, a, 1, 64)
    if mode:
        events.append(f"S {t} 00000000 1 0 0")
        t += 1
        for block in range(256):
            r, g = (block//8)*8, (block%8)*8
            for i in range(8):
                transfer(2, (r+i)*64+g, 0, 8, True, block == i == 0)
            for j in range(8):
                transfer(3, 0x4108+(g+j)*264+r, 1, 8, True)
        for group in range(64):
            if group % 2 == 0:
                transfer(2, 0x4000+4*group, 0, 8, True)
            transfer(3, 0x4100+264*group, 1, 8, True, group == 63)
        events.append(f"S {t} {7 if fault else 3:08x} 0 0 0")
        t += 1
    else:
        for g in range(64):
            owner = g//16 % 2
            transfer(owner, 0x4000+4*g, 0, 4)
            for k in (0, 4):
                transfer(owner, 0x4100+264*g+k, 1, 4)
        for a in range(0, 16384, 4):
            r, g = divmod(a, 64)
            owner = g//16 % 2
            transfer(owner, a, 0, 4)
            for j in range(4):
                transfer(owner, 0x4108+264*(g+j)+r, 1, 1)
    if not fault:
        cells.append(f"M {t} 52")
        t += 1
        for a in range(0x4100, 0x8b00, 8):
            wr = int(a >= 0x8300)
            transfer(2+wr, a, wr, 8)
        cells.append(f"M {t} 53")
        t += 1
        for a in range(0x8300, 0x8b00, 64):
            transfer(5, a, 0, 64)
    for name, lines in (("owners", events), ("banks", cells)):
        (log / f"wn_{name}.trace").write_text("\n".join(lines+[f"END {t+20}", ""]))
    return packed


class Ownership(unittest.TestCase):
    def test_both_arms_and_faults(self):
        for mode, fault in product((0, 1), (None, "first", "last")):
            with self.subTest(mode=mode, fault=fault), tempfile.TemporaryDirectory() as root:
                run = Path(root)
                payload = capture(run, mode, fault)
                result = ports.check(run, mode, fault)
                self.assertEqual(result["counts"]["returns"], 4192 if mode else 20672)
                self.assertEqual(result["counts"]["stalls"], 2 if mode else 0)
                self.assertEqual(result["stripe_errors"], ([0, 0] if not fault else
                                 [0, 3] if not mode and fault == "last" else [3, 0]))
                self.assertEqual(result["packed_sha256"], ports.sha256(payload).hexdigest())

    def test_all_byte_encodings(self):
        self.assertEqual(list(map(ports.mask, range(256))), list(map(encode, range(256))))

    def test_owner_failures(self):
        with tempfile.TemporaryDirectory() as root:
            run = Path(root)
            capture(run, 1, "last")
            path = run / "logs/wn_owners.trace"
            jobs, status, _, _ = transactions(path)
            pack = jobs[260:]
            start, last = pack[0].first-1, pack[-1].edge+1
            for bad in (status | {start: (0, 0, 0)}, status | {last: (7, 0, 0)},
                        status | {last+1: (3, 0, 0)}, status | {last+2: (0, 0, 0)}):
                with self.assertRaises(ValueError):
                    ports.owner_sequence(bad, pack, 1, "last")
            with self.assertRaisesRegex(ValueError, "software mode"):
                ports.owner_sequence(status, pack, 0, "last")
            image, target, _ = ports.images(run, 1, "last")
            bad_lane = next(q for q in pack if q.addr == 0x82f8)
            bad_lane.data ^= 1 << 63  # High trit of the final byte, even on rejection.
            with self.assertRaisesRegex(ValueError, "wrong conversion"):
                ports.conversion(pack, 1, image, target)
            pack[-1].first -= 1
            with self.assertRaisesRegex(ValueError, "overlap"):
                ports.owner_sequence(status, pack, 1, "last")
            pack[-1], pack[-2] = pack[-2], pack[-1]
            with self.assertRaisesRegex(ValueError, "packer order"):
                ports.owner_sequence(status, pack, 1, "last")

    def test_wrong_cpu_owner_or_data(self):
        with tempfile.TemporaryDirectory() as root:
            run = Path(root)
            capture(run, 0, "first")
            jobs, _, end, _ = transactions(run / "logs/wn_owners.trace")
            source, packed, _ = ports.images(run, 0, "first")
            first = jobs[260]
            for field, value, why in (("port", 1, "stripe"), ("port", 2, "converter"),
                                      ("be", 240, "lanes"), ("reply", first.reply ^ 1, "source")):
                old = getattr(first, field)
                setattr(first, field, value)
                with self.assertRaisesRegex(ValueError, why):
                    ports.conversion(jobs[260:], 0, source, packed)
                setattr(first, field, old)
            first.reply ^= 1
            with self.assertRaisesRegex(ValueError, "bank data"):
                banks(run / "logs/wn_banks.trace", jobs, end)
            jobs[0].data ^= 1
            with self.assertRaisesRegex(ValueError, "bank access"):
                banks(run / "logs/wn_banks.trace", jobs, end)

    def test_held_requests_and_acknowledgments(self):
        trace = ("OWN1\nRESET 1\nRESET 2\nRESET 3\nS 4 00000000 0 0 0\n"
                 "Q 5 0 0 00000 0 0f 0000000000000000 0 2\n"
                 "Q 6 0 1 00000 0 0f 0000000000000001 0 2\n"
                 "Q 7 0 1 00004 0 f0 0000000000000000 0 2\n"
                 "P 7 0 0000000000000000\nP 8 0 0000000000000000\nEND 24\n")
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "trace"
            path.write_text(trace)
            self.assertEqual(len(transactions(path)[0]), 2)
            for old, new in (("RESET 2", "RESET 3"), ("Q 6", "Q 7"), ("Q 5 0", "Q 5 4"),
                             ("Q 5 0 0 00000 0 0f 0000000000000000 0 2",
                              "Q 5 4 0 00000 0 0f 0000000000000000 0 0"),
                             ("0 2\nQ 6", "1 2\nQ 6"),
                             ("0 2\nQ 6", "0 6\nQ 6"), ("P 8", "P 9"), ("P 8 0", "P 8 1"),
                             ("Q 6", "X 6 0 pack\nQ 6"), ("0 0f", "0 f0"),
                             ("P 8 0 0000000000000000\n", ""), ("P 7", "P 7 0 0000000000000000\nP 7"),
                             ("END 24", "END 23"), ("END 24", ""), ("END 24", "END 24\nextra")):
                path.write_text(trace.replace(old, new, 1))
                with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                    transactions(path)
