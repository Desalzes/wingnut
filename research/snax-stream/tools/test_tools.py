"""Offline fixtures. No downloads, tool installation or simulator invocation."""

import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import smoke
import verify


class Pins(unittest.TestCase):
    def test_saved_inventories(self):
        pins = verify.bender_pins()
        self.assertEqual(pins["axi"], "fccffb5953ec8564218ba05e20adbedec845e014")
        manifest = verify.KIT / "jvm.sha256"
        verify.check_hash(manifest, verify.JVM)
        paths = [Path(row.split()[1]) for row in manifest.read_text().splitlines()]
        self.assertEqual(len(set(paths)), 526)
        self.assertTrue(all(not p.is_absolute() and ".." not in p.parts for p in paths))

    def test_packages(self):
        rows = [dict(name="example", version=str(i), build="abc", sha256=str(i) * 64,
                     url=f"https://example.invalid/example-{i}-abc.conda") for i in (1, 2)]
        lock = "".join(f"- conda: {r['url']}\n  sha256: {r['sha256']}\n" for r in rows)
        verify.installed(lock, rows[::-1])
        for wrong in [rows[:1], rows * 2, [rows[1], rows[1]],
                      [rows[0], dict(rows[1], version="1")],
                      [rows[0], dict(rows[1], url="https://example.invalid/x")],
                      [rows[0], dict(rows[1], sha256="a" * 64)]]:
            with self.assertRaises(ValueError):
                verify.installed(lock, wrong)

    def test_git_revision_and_local_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            verify.git(root, "init", "-q")
            (root / "fixture").write_text("stock")
            verify.git(root, "add", "fixture")
            verify.git(root, "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                       "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                       "commit", "-qm", "fixture")
            head = verify.git(root, "rev-parse", "HEAD")
            verify.revision(root, head)
            with self.assertRaises(ValueError):
                verify.revision(root, "0" * 40)
            (root / "fixture").write_text("changed")
            with self.assertRaises(subprocess.CalledProcessError):
                verify.revision(root, head)

    def test_jvm_missing_changed_extra(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "cache/coursier/a.jar"
            path.parent.mkdir(parents=True)
            expected = {"cache/coursier/a.jar": hashlib.sha256(b"ok").hexdigest()}
            with self.assertRaises(FileNotFoundError):
                verify.jvm_files(root, expected)
            path.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                verify.jvm_files(root, expected)
            path.write_bytes(b"ok")
            verify.jvm_files(root, expected)
            path.with_suffix(".pom").touch()
            with self.assertRaises(ValueError):
                verify.jvm_files(root, expected)

    def test_refuses_existing_lab(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmd = ["bash", verify.KIT / "stock.sh", "prepare", tmp]
            result = subprocess.run(cmd, capture_output=True, env={"PATH": "/usr/bin:/bin"})
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(list(Path(tmp).iterdir()))


class Smoke(unittest.TestCase):
    def test_build_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp)
            root = lab / "snax_cluster"
            names = ["target/snitch_cluster/" + suffix for suffix in (
                "bin/snitch_cluster.vlt", "work-vlt/files", "sw/apps/snax-alu/data/data.h",
                "sw/apps/snax-alu/build/snax-alu.elf")]
            for name in names:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(name)
            cmd = [sys.executable, "-IB", verify.KIT / "smoke.py", "--build-id", lab]
            computed = subprocess.check_output(cmd)
            self.assertEqual(computed, subprocess.check_output(["sha256sum", *names], cwd=root))
            lines = computed.splitlines(keepends=True)
            for altered in (lines[:-1], lines[::-1], lines + lines[:1], lines[:-1] + [lines[-1][:12]]):
                manifest = lab / "built.sha256"
                manifest.write_bytes(b"".join(altered))
                result = subprocess.run(["cmp", "-s", "-", manifest], input=computed)
                self.assertEqual(result.returncode, 1)
            (root / names[-1]).write_text("different ELF")
            self.assertNotEqual(computed, subprocess.check_output(cmd))

    def test_addition(self):
        header = "uint64_t MODE = 0; uint64_t DATA_LEN = 100; uint64_t LOOP_ITER = 25;"
        for name, num in (("A", 1), ("B", 3), ("OUT", 4)):
            header += f"uint64_t {name}[100] = {{" + f"{num}," * 100 + "};"
        smoke.vectors(header)
        for wrong in [header.replace("4,4,", "4,5,", 1), header.replace("MODE = 0", "MODE = 1")]:
            with self.assertRaises(ValueError):
                smoke.vectors(wrong)

    def test_wrapper_false_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "logs").mkdir()
            (run / "logs/.rtlbinary").write_text("elf\n")
            valid = {
                "status": "0\n",
                "wrapper.txt": ("Run test elf\n$ model elf\nelf test passed\n"
                                "==== Test summary  ====\nAll tests passed!\n"),
                "sim.txt": "Accelerator Done! \nAccelerator Cycles: 25 \nNumber of errors: 0 \n",
            }
            for name, text in valid.items():
                (run / name).write_text(text)
            smoke.report(run, "model", "elf")
            log = valid["sim.txt"]
            for name, text in [("status", "137\n"), ("wrapper.txt", "All tests passed!\n"),
                               ("sim.txt", log * 2), ("sim.txt", log.replace(": 0", ": 1")),
                               ("sim.txt", log + "%Error: example\n"), ("sim.txt", log[:-1]),
                               ("sim.txt", log + "Simulation interrupted\n"),
                               ("sim.txt", log + "Timed out\n"), ("sim.txt", log + "SIGTERM\n"),
                               ("sim.txt", log + "SIGSEGV\n"), ("sim.txt", log + "SIGBUS\n"),
                               ("sim.txt", log + "Received signal 15\n")]:
                (run / name).write_text(text)
                with self.assertRaises(ValueError):
                    smoke.report(run, "model", "elf")
                (run / name).write_text(valid[name])


if __name__ == "__main__":
    unittest.main()
