"""Synthetic handshakes only. No model invocation or workload data."""
import tempfile
from pathlib import Path
import unittest

if __package__:
    from . import dma
else:
    import dma


def example(logs, *, completed=False, tag=380):
    events = []

    def emit(k, t, *args):
        events.append((t, "SQRFNAWBT".index(k), k, *args))

    def poll(t, sel, value):
        emit("Q", t, 0x080002ab | sel << 20, 5, 0, 0)
        emit("R", t+1, 5, value, 0)

    for t, nxt, done, busy in [(4, 2, 1, 0), (10, 3, 1, 1), (18, 4, 1, 1),
                               (269, 4, 2, 1), (273, 4, 3, 0), (325, 5, 3, 1),
                               (359, 5, 3, 0), (374, 5, 4, 0)]:
        emit("S", t, nxt, done, busy)
    for i, (src, dst, size) in enumerate(dma.TRANSFERS):
        t = (8, 16, 323)[i]
        emit("Q", t-2, 0x00d6002b, 0, src, 0)
        emit("Q", t-1, 0x02b5002b, 0, dst, 0)
        emit("Q", t, 0x0407052b, 10, size, 0)
        emit("F", t, src, dst, size)
        emit("N", t+1, src, dst, size)
        emit("R", t+2, 10, i+2, 0)
        for j in range(0, size, 4096):
            beats = min(4096, size-j) // 64
            emit("A", t+2+j//4096, dst+j, 0, beats-1, 6, 1)
            for n in range(beats):
                emit("W", (12, 268, 327)[i]+j//64+n, int(n == beats-1), dma.MASK)
            b = (76+j//64, 272, 373)[i]
            emit("B", b, 0, 0)
        emit("T", b, 1, 0)
    if completed:
        poll(23, 0, 1)
        poll(275, 0, 3)
        poll(359, 0, 3)
        poll(375, 0, 4)
    else:
        poll(23, 2, 1)
        poll(275, 2, 0)
        poll(359, 2, 0)
    lines = ["DMA1", *dma.RESET]
    for t, _, k, *words in sorted(events):
        lines.append(f"{k} {t} " + " ".join(f"{v:x}" for v in words))
    (logs/"wn_dma.trace").write_text("\n".join([*lines, "END 400", ""]))
    wide = ["CONFIG 512 1", *dma.RESET]
    wide += [f"REQ {11+i} 0 1 1 {0x81001000+i*64:x} 0 0 0" for i in range(260)]
    wide += [f"REQ {340+i} 1 1 1 {0x81006000+i*64:x} ffffffffffffffff 0 0" for i in range(32)]
    (logs/"wn_wide.trace").write_text("\n".join(wide)+"\n")
    narrow = ["CONFIG 64 0", *dma.RESET, "REQ 5 0 1 1 81000000 f0 0 a5a5a5a500000001",
              f"REQ {tag} 1 1 1 81000040 0f 51a70001 0"]
    (logs/"wn_narrow.trace").write_text("\n".join(narrow)+"\n")
    (logs/"wn_csr.trace").write_text(
        "Q 280 974 0 0\nR 281 0\nQ 282 971 0 0\nR 282 0\n"
        "Q 283 960 1 10004100\nQ 284 961 1 0\nQ 285 962 1 8\nQ 286 963 1 840\n"
        "Q 287 964 1 8\nQ 288 965 1 10008300\nQ 289 966 1 0\nQ 290 967 1 8\n"
        "Q 291 968 1 100\nQ 292 969 1 8\n"
        "Q 296 973 1 1\nQ 297 970 1 1\nQ 300 974 0 0\nR 301 9\n"
        "Q 312 974 0 0\nR 313 b\nQ 314 971 0 0\nR 314 0\nEND 400\n")


class Diagnostic(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        self.logs = self.run_dir/"logs"
        self.logs.mkdir()

    def test_activity_not_retirement(self):
        example(self.logs)
        data = dma.check(self.run_dir)
        self.assertEqual(data["problems"], [])
        self.assertEqual(data["busy_falls"], [359])
        self.assertEqual(data["last_b"], 373)
        self.assertTrue(dma.check(self.run_dir, require_completed=True)["problems"])

    def test_bad_boundary_retained(self):
        for tag, count in ((365, 6), (371, 0)):
            example(self.logs, tag=tag)
            data = dma.check(self.run_dir)
            self.assertEqual(data["post_tag_writes"], count)
            self.assertTrue(data["early_tag"] and data["problems"])

    def test_completion_wait(self):
        example(self.logs, completed=True)
        data = dma.check(self.run_dir, require_completed=True)
        self.assertEqual(data["problems"], [])
        self.assertEqual(data["outbound"]["last_poll_return"], 376)

    def test_wait_must_observe_first_equality(self):
        example(self.logs, completed=True)
        path = self.logs/"wn_dma.trace"
        text = path.read_text()
        # An unused response sent to x0 cannot determine a branch.
        path.write_text(text.replace("Q 375 80002ab 5", "Q 375 800002b 0")
                        .replace("R 376 5 4", "R 376 0 4"))
        with self.assertRaises(ValueError):
            dma.check(self.run_dir, require_completed=True)
        # Polling beyond the first equality contradicts the specified loop.
        path.write_text(text.replace("END 400", "Q 377 80002ab 5 0 0\nR 378 5 4 0\nEND 400"))
        self.assertTrue(dma.check(self.run_dir, require_completed=True)["problems"])

    def test_invalid_captures(self):
        for trace, old, new in [
                ("dma", "RESET 2", "RESET 1"),
                ("dma", "END 400", "END 399"),
                ("dma", "S 374 5 4", "S 374 5 3"),
                ("dma", "T 373", "T 374"),
                ("dma", "B 373 0 0", "B 373 0 2"),
                ("dma", "B 373 0 0", "B 373 1 0"),
                ("dma", "W 358 1", "W 358 0"),
                ("dma", "F 323", "F 324"),
                ("dma", "N 324", "N 326"),
                ("dma", "R 360 5 0", "R 360 5 1"),
                ("dma", "A 325 81006000", "A 325 81006040"),
                ("wide", "REQ 371", "REQ 374"),
                ("wide", "REQ 370 1 1 1", "REQ 370 1 1 0"),
                ("narrow", "51a70001", "51a70000"),
                ("narrow", "a5a5a5a500000001", "0000000000000001"),
                ("narrow", "a5a5a5a500000001", "a5a5a5a500000002"),
                ("csr", "R 313 b", "R 313 9"),
                ("csr", "Q 291 968 1 100", "Q 291 968 1 101")]:
            with self.subTest(old=old):
                example(self.logs)
                p = self.logs/f"wn_{trace}.trace"
                text = p.read_text()
                self.assertIn(old, text)
                p.write_text(text.replace(old, new))
                with self.assertRaises(ValueError):
                    dma.check(self.run_dir)


if __name__ == "__main__":
    unittest.main()
