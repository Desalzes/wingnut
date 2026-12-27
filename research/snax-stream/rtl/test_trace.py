"""Offline checks only. No simulator or upstream source is needed."""

from importlib.util import module_from_spec, spec_from_file_location
import itertools
from pathlib import Path
from random import Random
import tempfile
import unittest


spec = spec_from_file_location("wn_trace", Path(__file__).with_name("trace.py"))
reader = module_from_spec(spec)
spec.loader.exec_module(reader)


def fixture():
    rng = Random(20261227)
    x = [rng.randrange(-128, 128) for _ in range(256)]
    codes = list(itertools.product((-1, 0, 1), repeat=4))
    groups = [rng.choice(codes) for _ in range(256 * 64)]
    for index, code in enumerate(codes):
        groups[index * 64] = code
    packed = []
    dots = [0] * 256
    for g in range(64):
        values = x[4*g:4*g+4]
        packed.append(int.from_bytes(bytes(v & 255 for v in values), "little"))
        masks = bytearray()
        for row, quad in enumerate(groups[g::64]):
            dots[row] += sum(a*b for a, b in zip(quad, values))
            masks.append(sum(1 << (i + (4 if v < 0 else 0)) for i, v in enumerate(quad) if v))
        packed.extend(int.from_bytes(masks[j:j+8], "little") for j in range(0, 256, 8))
    return packed, [v % (1 << 64) for v in dots]


# WN1 fields, in emitter order. Construct events from a schedule of group
# start times, independently of the reader's per-edge policy checks.
WIDTH = dict(ctl=2, status=8, rq=2, ra=5, rs=2, wq=1, wa=5, ws=2, wd=16,
             br=1, bra=5, brs=2, brd=16, response=16, bw=1, bwa=5, bws=2,
             bwd=16, tile=1, din=16, dout=16)


def sample(edge, **fields):
    return f"E {edge} " + " ".join(f"{fields.get(k, 0):0{n}x}" for k, n in WIDTH.items()) + "\n"


def capture(mode, data, results):
    m = 8 * mode
    rows = {1: sample(1), 3: sample(3, ctl=16), 6: sample(6, ctl=24+4*mode),
            7: sample(7, ctl=16, status=m), 10: sample(10, ctl=18, status=m)}
    takes, pause = [], set()
    for group in range(64):
        header = 16 + group * (50-mode)
        takes.append(header)
        pause.update(range(header+1, header+17))
        takes.extend(range(header+18-mode, header+50-mode))
    grants = []
    for i, edge in enumerate(takes):
        if not mode or i == 0:
            grants.append(edge - 1)
        else:
            grants.append(max(grants[-1]+1, takes[i-8] if i >= 8 else 0))
    # Fill the eight-entry writer. Retire its first result on edge base+11.
    # The non-pipelined FIFO resumes taking data on the *following* edge.
    base = takes[-1] + 3
    outputs = [base+i+(4 if i >= 8 else 0) for i in range(256)]
    stores = [base+11+i for i in range(256)]
    stores[-1] += 2
    done = stores[-1] + 3

    nr = nt = no = nw = 0
    for edge in range(11, done):
        rgrant = nr < 2112 and edge == grants[nr]
        q = edge in (13, 14) or rgrant
        raw = q if mode else 13 <= edge <= grants[-1]
        ra = 0x4100 + 8*nr if raw else 0
        rp = nr and edge == grants[nr-1] + 1
        wv = nw < no
        wgrant = wv and edge == stores[nw]
        wp = nw and edge == stores[nw-1] + 1
        wa, wd = (0x8300+8*nw, results[nw]) if wv else (0, 0)
        iv = nt < nr
        ir = edge not in pause and (edge <= takes[-1] or edge > outputs[-1])
        ov = outputs[0] <= edge <= outputs[-1]
        ready = not base+8 <= edge <= base+11
        rows[edge] = sample(
            edge, ctl=16 + (edge <= stores[-1]), status=m+1,
            rq=16*raw + 8*rgrant + 4*q + 2*(edge >= 15) + rp, ra=ra, rs=255*raw,
            br=8*q + 4*(edge >= 15) + rp, bra=ra if q else 0, brs=255*q,
            response=data[nr-1] if rp else 0,
            wq=4*wv + 2*wgrant + wp, wa=wa, ws=255*wv, wd=wd,
            bw=10*wv + 4*wgrant + wp, bwa=wa, bws=255*wv, bwd=wd,
            tile=8*iv + 4*ir + 2*ov + ready, din=data[nt] if iv else 0,
            dout=results[no] if ov else 0)
        nr += rgrant
        nt += int(nt < 2112 and edge == takes[nt])
        no += int(no < 256 and edge == outputs[no])
        nw += wgrant
    rows[done] = sample(done, ctl=16, status=m+3)
    return rows


class TraceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.TemporaryDirectory()
        cls.addClassCleanup(d.cleanup)
        cls.path, cls.packed, cls.expected = (Path(d.name) / name for name in
                                               ("wn.trace", "packed.bin", "expected.bin"))
        cls.data, cls.results = fixture()
        for path, words in ((cls.packed, cls.data), (cls.expected, cls.results)):
            path.write_bytes(b"".join(v.to_bytes(8, "little") for v in words))
        cls.rows = [capture(i, cls.data, cls.results) for i in (0, 1)]

    def run_trace(self, mode=0, edge=None, *, footer=None, extra="", **edits):
        rows = self.rows[mode].copy()
        if edge is not None:
            if edits:
                fields = rows[edge].split()
                for name, value in edits.items():
                    fields[2 + list(WIDTH).index(name)] = f"{value:0{WIDTH[name]}x}"
                rows[edge] = " ".join(fields) + "\n"
            else:
                del rows[edge]
        if footer is None:
            footer = f"END 5000 {len(rows)} {8*mode+3:08x}\n"
        self.path.write_text("WN1\n" + "".join(rows.values()) + extra + footer, encoding="ascii")
        return reader.verify(self.path, self.packed, self.expected, mode)

    def test_both_policies(self):
        for mode in (0, 1):
            out = self.run_trace(mode)
            self.assertEqual([out[k] for k in ("mode_we", "start", "tile_first", "last_edge")],
                             [6, 10, 16, 5000])
            self.assertEqual(out["done"], max(self.rows[mode]))
            self.assertEqual(out["setup_edges"], 1024)
            self.assertEqual(out["max_writer"], 8)
            self.assertEqual(out["max_owed"], 8 if mode else 1)
            self.assertEqual(out["max_reserved"], out["max_owed"])
            for grants, base, data in ((out["reads"], 0x4100, self.data),
                                       (out["writes"], 0x8300, self.results)):
                self.assertEqual([g[1:] for g in grants],
                                 [(base + 8*i, 255, v) for i, v in enumerate(data)])
            self.assertEqual(out["reads"][0][0], 15)
            self.assertEqual(out["writes"][-1][0], out["done"]-3)

    def test_faults(self):
        done = max(self.rows[0])
        held = next(e for e, line in self.rows[0].items() if line.split()[-3] == "2")
        for edge, changes in (
            (held+1, dict(dout=self.results[8] ^ 1)), (held+1, dict(tile=3)),
            (1, dict(ctl=16)), (3, dict(ctl=17)), (6, dict(ctl=28)),
            (7, {}), (10, dict(ctl=26)), (11, dict(status=5)), (12, dict(ctl=0)),
            (14, dict(rq=0, ra=0, rs=0, br=0, bra=0, brs=0)),  # exposed stall
            (14, dict(ra=0x4108, bra=0x4108)), (15, dict(brs=127)),
            (16, dict(rq=31, br=13, bra=0x4108, brs=255)),  # header replacement
            (17, dict(rq=2, ra=0, rs=0)),  # suppressed raw offer lost
            (17, dict(rq=30, br=12, bra=0x4108, brs=255)),  # setup prefetch
            (18, dict(tile=5)), (19, {}), (33, dict(br=4)), (33, dict(rq=0x3e)),
            (34, dict(response=self.data[1] ^ 1)), (34, dict(din=self.data[1] ^ 1)),
            (done-5, dict(wd=self.results[-1] ^ 1, bwd=self.results[-1] ^ 1)),
            (done-4, dict(wq=0, bw=0, wa=0, ws=0, wd=0, bwa=0, bws=0, bwd=0)),
            (done-3, dict(bwa=0x8300)), (done-2, dict(wq=0, bw=0)),
            (done-2, dict(status=3)), (done-1, dict(wq=1, bw=1)), (done, {}),
        ):
            with self.subTest(edge=edge, changes=changes), self.assertRaises(ValueError):
                self.run_trace(edge=edge, **changes)
        for edge, changes in ((16, dict(rq=19, br=5, bra=0, brs=0)),  # missed refill
                              (25, dict(rq=30, ra=0x4148, rs=255, br=12, bra=0x4148, brs=255)),
                              (26, dict(din=self.data[1] ^ 1))):  # held input
            with self.subTest(edge=edge, changes=changes), self.assertRaises(ValueError):
                self.run_trace(1, edge, **changes)

    def test_footer_and_sticky(self):
        for footer in ("", "END 1 1 00000003\n", f"END 5000 {len(self.rows[0])} 00000003\n\n",
                       f"END 5000 {len(self.rows[0])} 00000007\n"):
            with self.subTest(footer=footer), self.assertRaises(ValueError):
                self.run_trace(footer=footer)
        for late in (sample(4900, ctl=16, status=7), sample(4900, ctl=16, status=3, wq=1, bw=1),
                     sample(4900, ctl=18, status=3), sample(4900, ctl=24, status=3)):
            with self.subTest(late=late), self.assertRaises(ValueError):
                self.run_trace(extra=late)

    def test_fixture_binding(self):
        for path in (self.packed, self.expected):
            data = path.read_bytes()
            try:
                path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
                with self.assertRaisesRegex(ValueError, "digest"):
                    self.run_trace()
            finally:
                path.write_bytes(data)


if __name__ == "__main__":
    unittest.main()
