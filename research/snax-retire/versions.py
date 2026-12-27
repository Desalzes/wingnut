"""Record the build tool versions before any EXP-071 timing trial."""

import json
from pathlib import Path
import platform
import subprocess
import sys


def first(program, flag="--version", env=None):
    text = subprocess.check_output([program, flag], text=True, env=env, stderr=subprocess.STDOUT)
    return text.splitlines()[0]


def inspect(stock, suite):
    vf = stock / "snax_cluster/.pixi/envs/default"
    env = dict(PATH=f"{vf}/bin:/usr/bin:/bin", LD_LIBRARY_PATH=str(vf/"lib"),
               VERILATOR_ROOT=str(vf/"share/verilator"))
    tools = {k: first(vf/"bin"/k, env=env) for k in (
        "python3", "clang", "verilator", "java", "bender", "x86_64-conda-linux-gnu-c++")}
    tools.update(pixi=first(stock/"tools/pixi"), git=first("git"),
                 control_python=platform.python_version(), oss_cad_suite=(suite/"VERSION").read_text().strip(),
                 iverilog=first(suite/"bin/iverilog", "-V"), yosys=first(suite/"bin/yosys", "-V"))
    prefixes = {"python3": "Python 3.12.11", "clang": "clang version 21.1.6 ",
                "verilator": "Verilator 5.034 ", "java": "openjdk 23.0.2-internal ",
                "bender": "bender 0.28.1", "pixi": "pixi 0.87.0", "oss_cad_suite": "20261216",
                "x86_64-conda-linux-gnu-c++": "x86_64-conda-linux-gnu-c++ (conda-forge gcc 14.2.0-2)"}
    if any(not tools[k].startswith(v) for k, v in prefixes.items()):
        raise ValueError("unexpected tool versions")
    return tools


if __name__ == "__main__":
    print(json.dumps(inspect(*map(Path, sys.argv[1:])), indent=2, sort_keys=True))
