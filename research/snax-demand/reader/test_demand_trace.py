"""Offline WN1 controls. No cluster, model, build products or prior runs."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest


def load(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


reader = load("direct", Path(__file__).with_name("demand_trace.py"))
host = load("fixture", Path(__file__).resolve().parents[2] / "snax-stream/host.py")
WIDTHS = dict(ctl=2, status=8, rq=2, ra=5, rs=2, wq=1, wa=5, ws=2, wd=16,
              br=1, bra=5, brs=2, brd=16, response=16, bw=1, bwa=5, bws=2,
              bwd=16, tile=1, din=16, dout=16)


def line(edge, **values):
    fields = (f"{values.get(k, 0):0{n}x}" for k, n in WIDTHS.items())
    return f"E {edge} " + " ".join(fields) + "\n"


def schedule(arm, packed, results, stalls):
    """Schedule complete transfers before emitting any rows, using group intervals."""
    read, take, store = {}, {}, {}
    reads, writes, setup = [], [], set()
    edge = 11
    for group in range(64):
        for slot in range(33):
            i = 33*group + slot
            grant = edge + (2 if stalls and i in (0, 1, 32, 33, 1056, 2111) else 0)
            for t in range(edge, grant+1):
                read[t] = (0x4100 + 8*i, t == grant)
            reads.append((grant, 0x4100 + 8*i, 255, packed[i]))
            take[grant+1] = packed[i]
            if slot == 0:
                setup.update(range(grant+2, grant+18))
                edge = grant + 18
            else:
                edge = grant + (2 if arm == "D" else 1)
    final_input = max(take)
    edge = final_input + 3
    for i, result in enumerate(results):
        grant = edge + (2 if stalls and i in (0, 1, 128, 255) else 0)
        for t in range(edge, grant+1):
            store[t] = (0x8300 + 8*i, result, t == grant)
        writes.append((grant, 0x8300 + 8*i, 255, result))
        edge = grant + 1
    ack = {t+1 for t, *_ in writes}
    rows = {1: line(1), 4: line(4, ctl=16), 6: line(6, ctl=28),
            7: line(7, ctl=16, status=8), 10: line(10, ctl=18, status=8)}
    for t in range(11, max(ack)+1):
        ra, rr = read.get(t, (0, t % 2))
        wa, word, wr = store.get(t, (0, 0, t % 3 == 0))
        response = take.get(t, 0)
        rs, ws = (255 if ra else 0), (255 if wa else 0)
        rq = (28 if rr else 20) if ra else 0
        br = 8 if ra else 0
        tile = (8 if t in take else 0) | (2 if wa else 0) | int(wr)
        if (t <= final_input and t not in setup) or t == edge:
            tile |= 4
        rows[t] = line(t, ctl=17, status=9, rq=rq | rr*2 | (t in take), ra=ra, rs=rs,
                       wq=(4 if wa else 0) | wr*2 | (t in ack), wa=wa, ws=ws, wd=word,
                       br=br | rr*4 | (t in take), bra=ra, brs=rs, response=response,
                       bw=(10 if wa else 0) | wr*4 | (t in ack), bwa=wa, bws=ws, bwd=word,
                       tile=tile, din=response, dout=word)
    done = max(ack) + 1
    rows[done] = line(done, ctl=16, status=11)
    return rows, reads, writes


class Direct(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        d = Path(tmp.name)
        cls.trace, cls.packed, cls.expected = d/"trace", d/"packed.bin", d/"expected.bin"
        image = host.fixture()
        cls.packed.write_bytes(image["packed"])
        cls.expected.write_bytes(image["y"])
        cls.cases = {(a, s): schedule(a, struct.unpack("<2112Q", image["packed"]),
                                      struct.unpack("<256Q", image["y"]), s)
                     for a in ("D", "C") for s in (False, True)}

    def save(self, rows, status=11):
        end = max(rows) + 100
        self.trace.write_text("WN1\n" + "".join(rows[k] for k in sorted(rows)) +
                              f"END {end} {len(rows)} {status:08x}\n")
        return end

    def read(self, arm):
        return reader.verify(self.trace, self.packed, self.expected, arm)

    def test_schedules(self):
        for (arm, stalled), (rows, reads, writes) in self.cases.items():
            with self.subTest(arm=arm, stalled=stalled):
                end = self.save(rows)
                acc = self.read(arm)
                self.assertEqual((acc["reads"], acc["writes"]), (reads, writes))
                self.assertEqual((acc["mode"], acc["mode_we"], acc["start"]), (1, 6, 10))
                self.assertEqual((acc["tile_first"], acc["tile_last"]),
                                 (reads[0][0]+1, reads[-1][0]+1))
                self.assertEqual((acc["done"], acc["last_edge"]), (writes[-1][0]+2, end))
                self.assertEqual((acc["max_owed"], acc["max_reserved"], acc["max_writer"],
                                  acc["setup_edges"]), (1, 1, 0, 1024))
                self.assertEqual((acc["read_stalls"], acc["write_stalls"]),
                                 (12, 8) if stalled else (0, 0))
                self.assertEqual(acc["replacement_offers"], 2047 if arm == "C" else 0)
                self.assertEqual(acc["replacement_grants"], sum(
                    a[0]+1 == b[0] for a, b in zip(reads, reads[1:])))
                stats = reader.timing(self.trace, acc)
                self.assertEqual(stats["grant_to_take"], [[1, 2112]])
                self.assertEqual(stats["full_bursts"], (62 if stalled else 64) if arm == "C" else 0)
                with self.assertRaisesRegex(ValueError, "read offer"):
                    self.read("C" if arm == "D" else "D")

    def test_illegal_job(self):
        rows = {1: line(1), 4: line(4, ctl=16)}
        end = self.save(rows, 0)
        reader.inactive(self.trace, end)
        for change in (line(4, ctl=16, tile=1), line(4, ctl=28), line(4, ctl=16, br=8)):
            self.save({1: rows[1], 4: change}, 0)
            with self.assertRaises(ValueError):
                reader.inactive(self.trace, end)

    def test_binding_and_tail(self):
        rows, _, _ = self.cases["D", False]
        self.save(rows)
        with self.assertRaisesRegex(ValueError, "fixture"):
            reader.verify(self.trace, self.expected, self.packed, "D")
        with self.assertRaisesRegex(ValueError, "fixture"):
            reader.verify(self.trace, self.packed, self.packed, "D")
        terminal = max(rows)
        self.save(rows | {terminal+3: line(terminal+3, ctl=16, status=11)})
        with self.assertRaisesRegex(ValueError, "idle row"):
            self.read("D")
        self.save(rows | {terminal+2: line(terminal+2, ctl=16, status=11, wq=1, bw=1)})
        with self.assertRaises(ValueError):
            self.read("D")
        self.save(rows)
        with self.trace.open("a") as stream:
            stream.write("END 999999 1 0000000b\n")
        with self.assertRaisesRegex(ValueError, "footer"):
            self.read("D")

    def test_corruption(self):
        rows, reads, writes = self.cases["C", True]
        h = reads[0][0]+1
        last = writes[-1][0]
        first = writes[0][0]
        for t, change in (
            (1, dict(ctl=16)), (4, {}), (4, dict(ctl=0)), (6, dict(ctl=24)), (7, {}), (10, dict(status=9)),
            (11, dict(ctl=16)), (11, dict(rq=0, ra=0, rs=0, br=0, bra=0, brs=0)),
            (12, dict(rq=28)), (12, dict(ra=0x4108, bra=0x4108)),
            (h, dict(rq=31, ra=0x4108, rs=255, br=13, bra=0x4108, brs=255)),
            (h+16, dict(tile=4)), (h+17, dict(tile=0)),
            (reads[1][0]+1, dict(rq=3, ra=0, rs=0, br=5, bra=0, brs=0)),
            (reads[1056][0]+1, dict(din=reads[1056][3]^1, response=reads[1056][3]^1)),
            (reads[-1][0]+1, dict(rq=0)), (reads[-1][0]+2, dict(tile=4)),
            (first-2, dict(tile=3)), (first-1, dict(wa=0x8308, bwa=0x8308)),
            (first, dict(ws=127, bws=127)), (first+1, dict(wq=4, bw=10)),
            (last-1, dict(wd=1, bwd=1, dout=1)), (last, dict(bw=12)),
            (last+1, dict(status=11)), (last+1, dict(wq=0, bw=0)),
            (last+2, dict(status=9)), (last+2, dict(ctl=17))):
            mutated = rows.copy()
            if change:
                fields = dict(zip(WIDTHS, (int(x, 16) for x in rows[t].split()[2:]), strict=True))
                mutated[t] = line(t, **(fields | change))
                self.assertNotEqual(mutated[t], rows[t])
            else:
                del mutated[t]
            with self.subTest(t=t, change=change), self.assertRaises(ValueError):
                self.save(mutated)
                self.read("C")
        with self.assertRaises(ValueError):
            self.save(rows, 9)
            self.read("C")
        with self.assertRaises(ValueError):
            self.read("S")


if __name__ == "__main__":
    unittest.main()
