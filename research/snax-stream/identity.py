"""Identify the EXP-070 design, re-linked model and required controls."""

import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import host
import stage
from external.trace import require, SPEC_SHA
from rtl import elaboration
from sw import verify_elf

TC = Path("target/snitch_cluster")
APP = TC / "sw/apps/wingnut-stream"
ELF = APP / "build/wingnut-stream.elf"
MODEL = TC / "bin/snitch_cluster.vlt"
OVERLAY_SHA = "aced674675d8ec7fa2db183a0717d081ae4a8a76767dc06a7db6a862f981d7dc"
PREPARED = {
    stage.READER: "4a5ed3473dd1e25891459fa4e5755c60cf2b2e2417864ef62fd79f5bbb14a7bb",
    stage.QUEUE: "220b11f3ce49c696e3cd5fca652c406011378dddd0c04465aaa6958fa5302c9d",
    stage.CFG: "13853716097034003c08af7a657cabf8e869fc22cbbb3e3ad4724aa9f3f85de4",
}
LINK = ("tb/bootrom.o", "tb/ipc.o", "tb/common_lib.o", "tb/verilator_lib.o", "tb/tb_bin.o",
        "vlt/verilated.o", "vlt/verilated_dpi.o", "vlt/verilated_timing.o", "vlt/verilated_threads.o",
        "generated/bootdata.o", "Vtestharness__ALL.a", "lib/libfesvr.a")
CHECKS = ("stock.log", "host.log", "sw.log", "rtl.log", "external.log", "structure.json",
          "icarus.log", "compile.log", "attachment.log", "memory.log")


def digest(path):
    require(path.is_file() and path.resolve() == path.absolute(), f"expected regular file {path}")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inventory(directory, names):
    return {str(p): digest(directory / p) for p in names}


def prerequisites(folder, model):
    hashes = inventory(folder, CHECKS)
    lines = "".join(f"{sha}  {name}\n" for name, sha in hashes.items())
    require((folder / "checks.sha256").read_bytes() == lines.encode(), "damaged control receipts")
    require(digest(folder / "relinked") == model, "relinked executable differs")
    require((folder / "stock.log").read_text() == "Verified rtl inputs\n", "stock check")
    require(json.loads((folder / "structure.json").read_bytes()) == {"rejected": 31, "relocated": True},
            "elaboration negative controls")
    require((folder / "icarus.log").read_text().splitlines() == [
        f"{p}/{exe}: OK" for p in ("bin", "libexec") for exe in ("iverilog", "vvp")], "Icarus pins")
    frames = [f"frame PASS stream={mode} stalls={stall} dropped_last_p={drop}"
              for mode, stall, drop in ((0,0,0), (1,0,0), (0,1,0), (1,1,0), (1,1,1))]
    require((folder / "attachment.log").read_text().splitlines()[:6] == frames + ["PASS wn_attachment"],
            "missing attachment control")
    require((folder / "memory.log").read_text().splitlines() == [
        "PASS: source guards, gaps 0/1/4/16, parity, DPI writes, traces, reset, five rejected runs"],
        "missing register-bus control")
    tests = {}
    for name, count in (("host", 14), ("sw", 16), ("rtl", 4), ("external", 8)):
        text = (folder / f"{name}.log").read_text()
        passed = re.search(r"\nRan (\d+) tests in [0-9.]+s\n\nOK\n\Z", text)
        cases = re.findall(r"^(test_\w+ \(test_\w+\.[^\n]+\)) \.\.\. ok$", text, re.M)
        require(passed and int(passed[1]) == count == len(cases) == len(set(cases)),
                f"missing or skipped {name} checks")
        tests[name] = int(passed[1])
    return dict(tests=tests, files=hashes)


def hardware(work):
    sx = work / "snax_cluster"
    verify = stage.verify
    require(verify.git(sx, "rev-parse", "HEAD") == verify.SNAX, "SNAX revision")
    for path, rev in verify.LINKS.items():
        verify.revision(sx / path, rev)
    verify.checkout(sx)
    require(digest(work / "overlay.json") == OVERLAY_SHA, "changed integration manifest")
    overlay = json.loads((work / "overlay.json").read_bytes())
    for name, sha in (PREPARED | overlay).items():
        require(digest(sx / name) == sha, "changed source " + name)
    tracked = set(PREPARED) | {p for p in overlay if "/generated/" not in p and
                               not p.endswith("/testharness.sv")}
    require(set(verify.git(sx, "diff", "--name-only", "HEAD", "--").splitlines()) == tracked,
            "unexpected tracked changes")
    files = ("Makefile", "control.h", "pack.h", "wingnut-stream.c")
    extras = verify.git(sx, "ls-files", "--others", "--exclude-standard").splitlines()
    require(sorted(extras) == sorted(str(APP / p) for p in files), "unexpected application files")
    app = inventory(sx / APP, files)
    require(app == inventory(HERE / "sw", files), "RV32 sources disagree")
    elf = verify_elf.verify(sx / ELF)
    return dict(snax=verify.SNAX, overlay_sha256=OVERLAY_SHA, structure=elaboration.check(sx),
                sources=app, elf_sha256=elf["elf_sha256"], load_sha256=elf["load_sha256"],
                model_sha256=digest(sx / MODEL), objects=inventory(sx / TC / "work-vlt", LINK))


def sources():
    paths = sorted(path.relative_to(HERE) for name in (".", "rtl", "sw", "external", "tools")
                   for path in (HERE / name).iterdir()
                   if path.is_file() and path.suffix not in (".md", ".pyc"))
    return inventory(HERE, paths)


def manifest(files):
    return "".join(f"{sha}  {name}\n" for name, sha in files.items()).encode()


def freeze(work, checks):
    require(digest(HERE / "protocol.json") == SPEC_SHA, "registration changed")
    h = hardware(work)
    images = [host.image(mode) for mode in (0, 1)]
    require(images[0][1:] == images[1][1:] and images[0][0] == 0 and images[1][0] == 1,
            "expected only the mode bit to differ")
    kit = sources()
    require((checks / "kit.sha256").read_bytes() == manifest(kit), "stale control sources")
    return dict(hardware=h, checks=prerequisites(checks, h["model_sha256"]),
                inputs=[hashlib.sha256(i).hexdigest() for i in images],
                sources=kit)


if __name__ == "__main__":
    sys.stdout.buffer.write(manifest(sources()))
