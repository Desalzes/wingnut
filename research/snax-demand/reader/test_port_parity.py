"""Synthetic OWN1/WN1 pairs only. No cluster output or installed hardware."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest


def local(name, folder=Path(__file__).resolve().parent):
    spec = spec_from_file_location(name, folder/(name+".py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


join = local("port_parity")
bench = local("test_demand_trace")
stream = local("test_trace", Path(__file__).resolve().parents[2]/"snax-stream/rtl")


def logs(arm, fault=None):
    # Only the shape and ownership interval matter to this join. The full
    # packer address/data oracle runs independently on actual jobs.
    owner = ["OWN1", "RESET 1", "RESET 2", "RESET 3", "S 4 00000000 0 0 0", "S 5 00000000 1 0 0"]
    t = 6
    for n in range(2080+2112):
        w = int(n >= 2080)
        owner.extend([f"S {t} 00000001 0 1 0", f"Q {t} {2+w} 1 00000 {w} ff 0000000000000000 0 0",
                      f"S {t+1} 00000001 0 1 0", f"P {t+1} {2+w} 0000000000000000"])
        t += 2
    owner.append(f"S {t} {7 if fault else 3:08x} 0 0 0")
    rows = {1: bench.line(1), 4: bench.line(4, ctl=16)}
    if not fault and arm == "S":
        rows = stream.capture(1, *stream.fixture())
        rows[4] = rows.pop(3)  # Three integrated reset edges.
    elif not fault:
        image = bench.host.fixture()
        rows, _, _ = bench.schedule(arm, struct.unpack("<2112Q", image["packed"]),
                                    struct.unpack("<256Q", image["y"]), True)
    wire = ["WN1"]
    for k, row in sorted(rows.items()):
        edge = k if k <= 4 else k+9000
        parts = row.split()
        parts[1] = str(edge)
        wire.append(" ".join(parts))
        fields = [int(v, 16) for v in parts[2:]]
        for port, offset in ((2, 9), (3, 14)):
            ctl, addr, be, data = fields[offset:offset+4]
            if ctl & 8:
                owner.append(f"Q {edge} {port} {ctl>>2&1} {addr:05x} {ctl>>1&1} {be:02x} {data:016x} 0 0")
            if ctl & 1:
                response = fields[13] if port == 2 else 0xdeadbeef
                owner.append(f"P {edge} {port} {response:016x}")
    end = max(rows)+9100
    owner.append(f"END {end}")
    wire.append(f"END {end} {len(rows)} {0 if fault else 11:08x}")
    return owner, wire


class Parity(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)

    def read(self, owner, wire, arm="C", fault=None):
        for path, lines in (("wn.trace", wire), ("wn_owners.trace", owner)):
            (self.logs/path).write_text("\n".join(lines)+"\n")
        return join.check(self.logs, arm, fault)

    def test_holds_replacements_and_nonzero_write_ack_data(self):
        for arm in ("D", "C"):
            self.assertEqual(self.read(*logs(arm), arm), dict(
                arm=arm, read_offers=2124, read_stalls=12, read_grants=2112, read_replies=2112,
                write_offers=264, write_stalls=8, write_grants=256, write_replies=256))

    def test_stream_buffered_writer(self):
        owner, wire = logs("S")
        got = self.read(owner, wire, "S")
        self.assertEqual((got["read_stalls"], got["write_stalls"]), (2, 12))
        # The buffered fixture is accepted by the original S policy reader.
        data = bench.host.fixture()
        packed, y = self.logs/"packed.bin", self.logs/"expected.bin"
        packed.write_bytes(data["packed"])
        y.write_bytes(data["y"])
        acc = stream.reader.verify(self.logs/"wn.trace", packed, y, 1)
        self.assertEqual((acc["max_writer"], acc["max_owed"]), (8, 8))

    def test_illegal(self):
        for fault in ("first", "last"):
            owner, wire = logs("D", fault)
            result = self.read(owner, wire, "D", fault)
            self.assertEqual(result.pop("arm"), "D")
            self.assertFalse(any(result.values()))
            with self.assertRaises(ValueError):
                self.read(owner, wire, "D")
            with self.assertRaises(ValueError):
                self.read(owner, wire, "X", fault)

    def test_missing_initial_denial_on_either_port(self):
        owner, wire = logs("C")
        for port in (2, 3):
            idx = next(i for i, row in enumerate(owner)
                       if row.startswith("Q ") and int(row.split()[1]) > 9000 and
                       row.split()[2:4] == [str(port), "0"])
            shortened = owner[:idx]+owner[idx+1:]
            with self.subTest(port=port), self.assertRaisesRegex(ValueError, "physical Q"):
                self.read(shortened, wire)
            # Conversely remove the first WN1 offer and correct its row count.
            t = owner[idx].split()[1]
            altered = [r for r in wire if not r.startswith(f"E {t} ")]
            altered[-1] = f"END {wire[-1].split()[1]} {len(altered)-2} 0000000b"
            with self.subTest(port=port), self.assertRaisesRegex(ValueError, "physical Q"):
                self.read(owner, altered)

    def test_payload_grant_reply_and_footer(self):
        owner, wire = logs("C")
        for field, bit, error in ((9,4,"physical Q"), (10,8,"physical Q"), (11,1,"physical Q"),
                                  (12,1,"physical Q"), (13,1,"physical P"), (17,1,"physical Q"),
                                  (14,1,"physical P")):
            altered = wire.copy()
            index = next(i for i, row in enumerate(wire[1:-1], 1)
                         if int(row.split()[2+(9 if field < 14 else 14)],16) &
                         (1 if field in (13,14) else 8))
            parts = wire[index].split()
            old = parts[field+2]
            parts[field+2] = f"{int(old,16)^bit:0{len(old)}x}"
            altered[index] = " ".join(parts)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, error):
                self.read(owner, altered)
        with self.assertRaisesRegex(ValueError, "clock"):
            self.read(owner[:-1]+["END 100000"], wire)
        with self.assertRaises(ValueError):
            self.read(owner[:-2]+owner[-1:], wire)


if __name__ == "__main__":
    unittest.main()
