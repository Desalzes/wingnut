"""Standalone EXP-075 store checks. Mutate only disposable external copies."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import resource
import subprocess


HERE = Path(__file__).resolve().parent
TOOLS = {
    "bin/verilator": "40857ad61d850ea2306b8060f2cb4ea69b4b7db681f111ed0a6ec3f8ee56215d",
    "bin/verilator_bin": "19a51f6d07a51570f3b1138e523c50990e9505fb23377150ee567bbdff1ce4a6",
    "libexec/verilator_bin": "1f99525a4e7bd1770871787de38772b0b27b28f2ced860ddd664538a778dda79",
}
FAULTS = {
    "lost_reply": ("responses[1].p_valid = return_w;", "responses[1].p_valid = return_w && allow_write;",
                   "bad reply"),
    "stray_write": ("if (write_en) mem", "if (write_en || (writing && wa[0])) mem",
                    "corrupt word 4192"),
}


def logged(folder, stem, command):
    with (folder / f"{stem}.log").open("xb") as log:
        result = subprocess.run(command, cwd=folder, stdout=log, stderr=subprocess.STDOUT,
                                timeout=180)
    (folder / f"{stem}.status").write_text(f"{result.returncode}\n")
    return result.returncode


def run(suite, out):
    suite, out = suite.resolve(strict=True), out.resolve()
    if out.is_relative_to(HERE.parents[2]) or out.is_relative_to(suite):
        raise ValueError("use a new directory outside Wingnut and the suite")
    if (suite / "VERSION").read_text().strip() != "20261216":
        raise ValueError("expected OSS CAD Suite 20261216")
    for path, pin in TOOLS.items():
        if sha256((suite / path).read_bytes()).hexdigest() != pin:
            raise ValueError(f"unexpected tool {path}")
    out.mkdir()
    tool = suite / "bin/verilator"
    base = (HERE.parent / "scratch.sv").read_bytes()
    inputs = [HERE.parent / "types.sv", HERE / "tb_scratch.sv"]
    sources = {p.name: sha256(p.read_bytes()).hexdigest() for p in [*inputs, Path(__file__)]}
    record = {"sha256": sources, "tools": TOOLS, "cases": {}}
    for name in ("clean", *FAULTS):
        folder = out / name
        folder.mkdir()
        data = base
        expected = "PASS scratch guards"
        if name in FAULTS:
            old, new, expected = FAULTS[name]
            if base.count(old.encode()) != 1:
                raise ValueError("ambiguous mutation")
            data = base.replace(old.encode(), new.encode())
        local = folder / "scratch.sv"
        local.write_bytes(data)
        if logged(folder, "build", [tool, "--binary", "--timing", "-j", "2",
                                    "--top-module", "tb_scratch", inputs[0], local, inputs[1]]):
            raise RuntimeError(f"build failed: {folder}")
        status = logged(folder, "run", [folder / "obj_dir/Vtb_scratch"])
        text = (folder / "run.log").read_text()
        if name == "clean":
            ok = status == 0 and text.splitlines().count(expected) == 1 and "%Fatal" not in text
        else:
            errors = re.findall(r"%Fatal: tb_scratch.sv:\d+: Assertion failed in tb_scratch[^:]*: (.*)", text)
            ok = status == 1 and errors == [expected] and "PASS scratch guards" not in text
        if not ok:
            raise RuntimeError(f"unexpected outcome: {folder}")
        record["cases"][name] = dict(scratch_sha256=sha256(data).hexdigest(),
                                     status=status, observed=expected)
    (out / "control.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    print(json.dumps(run(args.suite, args.out), sort_keys=True))
