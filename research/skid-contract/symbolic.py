"""Run only the adjacent 8-bit FIFO research controls. No user RTL input.

python3 -IB symbolic.py NEW_DIRECTORY [--suite /path/to/oss-cad-suite]
Exit 0 requires BMC and induction on this model plus a forced ready failure
on the omission control. Exit 1 means a control disagreed, 2 a tool or I/O
error. The environment is arbitrary after initial reset, except for the
directed negative witness. This checks safety only, without fairness.
"""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys


DEPTH = 12
ASSERTIONS = {"conservation", "credit_count", "head_byte", "held_byte", "occupancy",
              "prior_accept", "ready_exact", "reset_quiet", "tail_byte", "valid_exact"}
# Restrict only the canary. Offer a third word while downstream remains blocked.
BLOCKED = """state 1
assume (= [i_data] #xa5)
assume [i_valid]
assume (not [o_ready])
state 2
assume (= [i_data] #x36)
assume [i_valid]
assume (not [o_ready])
state 3
assume [i_valid]
assume (not [o_ready])
"""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verdict(log, rc, name):
    """A failed subprocess is insufficient evidence of an assertion failure."""
    statuses = re.findall(r"  Status: (\S+)", log)
    if ((rc, statuses) not in ((0, ["PASSED"]), (1, ["FAILED"]))
            or not log.rstrip().endswith("  Status: " + statuses[0])):
        raise RuntimeError(f"{name}: incomplete or inconsistent tool result ({rc}, {statuses})")
    # A replay with --check-witness succeeds *by* forcing a BMC failure.
    expected_failure = name in ("canary", "named_replay", "replay")
    require(log.count("  BMC failed!") == int(expected_failure), f"{name}: inconsistent BMC result")
    require(log.count("  Checking witness constraints...") == int(name == "replay"),
            f"{name}: inconsistent witness check")
    failures = re.findall(r"  Assert failed in (.*)", log)
    if name in ("canary", "named_replay"):
        require(rc == 1 and failures == ["symbolic: ready_exact"],
                "expected exactly the ready_exact counterexample")
    else:
        require(rc == 0 and not failures, f"{name}: unexpected proof failure")
        if name == "induction":
            require("Temporal induction successful." in log, "missing induction result")
            return
    count = DEPTH if name == "base" else 4
    for check in ("assumptions", "assertions"):
        steps = re.findall(rf"  Checking {check} in step (\d+)\.\.", log)
        require(list(map(int, steps)) == list(range(count)), f"{name}: incomplete {check}")


def witness(vcd):
    """Extract top-level sampled wires from Yosys-SMTBMC's full VCD snapshots."""
    scope = 0
    names, rows = {}, []
    for line in vcd.splitlines():
        if line.startswith("$scope "):
            scope += 1
        elif line.startswith("$upscope"):
            scope -= 1
        elif line.startswith("$var wire ") and scope == 1:
            _, _, _, code, name, _ = line.split()
            names[code] = name
        elif line.startswith("b"):
            bits, code = line.split()
            if code == "t":  # smt_step, including a final clock-only sample
                require(int(bits[1:], 2) == len(rows), "unexpected VCD step")
                rows.append({})
            elif code in names and names[code] != "clk":
                rows[-1][names[code]] = int(bits[1:], 2)
    require(len(rows) == 5 and not rows[-1], "wrong witness length")
    rows = rows[:4]
    require(rows[0]["reset"] and not rows[0]["i_ready"] and not rows[0]["o_valid"], "initial reset")
    for n, row in enumerate(rows[1:]):
        require((row["reset"], row["i_valid"], row["o_ready"], row["i_ready"]) == (0, 1, 0, 1),
                "expected three blocked offers")
        require((row["n"], row["previous"], row["fifo_count"], row["credits"]) ==
                (n, int(n > 0), max(n-1, 0), 2-n), "wrong credit state")
        require(row["o_valid"] == int(n > 0) and (not n or row["o_data"] == 0xa5), "wrong head")
    require((rows[1]["i_data"], rows[2]["i_data"], rows[3]["second"]) == (0xa5, 0x36, 0x36),
            "wrong accepted payloads")
    return rows


def run(out, suite):
    out.mkdir()
    source = Path(__file__).with_suffix(".sv").read_bytes()
    (out / "symbolic.sv").write_bytes(source)
    (out / "blocked.smtc").write_text(BLOCKED)
    bin_dir = suite.resolve() / "bin"
    env = dict(os.environ, PATH=str(bin_dir)+os.pathsep+os.environ["PATH"])

    def tool(name, binary, *args):
        argv = [str(bin_dir / binary), *args]
        with (out / f"{name}.log").open("w") as log:
            proc = subprocess.run(argv, cwd=out, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=45)
        (out / f"{name}.json").write_text(json.dumps(dict(command=argv, rc=proc.returncode))+"\n")
        text = (out / f"{name}.log").read_text()
        if binary == "yosys-smtbmc":
            verdict(text, proc.returncode, name)
        elif proc.returncode:
            raise RuntimeError(f"{name}: tool exited {proc.returncode}")
        return text.strip()

    versions = [tool("yosys-version", "yosys", "-V"), tool("boolector-version", "boolector", "--version")]
    for mode, omit in (("correct", 0), ("omission", 1)):
        tool(mode, "yosys", "-p", "read_verilog -formal -sv symbolic.sv; "
             f"chparam -set OMIT_PREVIOUS {omit} symbolic; prep -top symbolic; "
             f"chformal -lower; write_smt2 -wires {mode}.smt2")
        smt = (out / f"{mode}.smt2").read_text()
        labels = re.findall(r"; yosys-smt2-assert \d+ (\S+)", smt)
        require(len(labels) == len(ASSERTIONS) and set(labels) == ASSERTIONS
                and smt.count("; yosys-smt2-assume ") == 1, "unexpected property inventory")
    common = ("yosys-smtbmc", "-s", "boolector", "-m", "symbolic", "--presat", "--noprogress")
    tool("base", *common, "-t", str(DEPTH), "correct.smt2")
    tool("induction", *common, "-i", "-t", str(DEPTH), "correct.smt2")
    tool("canary", *common, "-t", "4", "--smtc", "blocked.smtc", "--dump-vcd", "failure.vcd",
         "--dump-yw", "failure.yw", "omission.smt2")
    rows = witness((out / "failure.vcd").read_text())
    tool("named_replay", *common, "-t", "4", "--yw", "failure.yw", "omission.smt2")
    tool("replay", *common, "-t", "4", "--yw", "failure.yw", "--check-witness", "omission.smt2")
    tool("control", *common, "-t", "4", "--yw", "failure.yw", "correct.smt2")
    result = dict(source_sha256=sha256(source).hexdigest(), versions=versions, base_steps=DEPTH,
                  induction=True, failed="ready_exact", failure_step=3, replayed=True, trace=rows)
    (out / "controls.json").write_text(json.dumps(result, indent=2)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--suite", type=Path, default=Path.home()/".cache/wingnut-eda/oss-cad-suite")
    args = parser.parse_args()
    try:
        run(args.out, args.suite)
    except (ValueError, KeyError, IndexError) as exc:
        sys.exit(f"Control mismatch: {exc}")
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, f"Tool error: {exc}\n")
    print("FIFO control passed. Replayed ready_exact failure at step 3.")
