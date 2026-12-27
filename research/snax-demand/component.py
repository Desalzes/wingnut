"""Read two direct component benches and their install controls. No model launch."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from designs import HERE, identity, install, measure, release, require

CASES = ("none", "payload", "spatial", "count", "address", "stride", "mode", "early", "missing", "ack")
OPERANDS = "2668724c16f353bac8cf3da191370b1b77be22b0b3e478d27aa2207cca30efaa"
EXPECTED = "19a4c5ebe201eb3478cb58deb1124632ca104819ceed28a5115d87d3eedca0e4"


def witnesses(base):
    # Several configuration faults share the same fatal message. Bind the
    # actual programming attempts and require ten distinct physical witnesses.
    changes = {"count": (963, "0000083f"), "address": (965, "20008300"),
               "stride": (969, "00000010"), "spatial": (962, "00000004")}
    sizes = {"spatial": 7, "mode": 14, "count": 15, "address": 15, "stride": 15}
    initial = ["Q 4 974 0 00000000", "R 5 00000000", "Q 6 971 0 00000000", "R 6 00000000"]
    program = ["10004100", "00000000", "00000008", "00000840", "00000008",
               "10008300", "00000000", "00000008", "00000100", "00000008"]
    seen = set()
    for case in CASES:
        logs = base / case / "logs"
        csr = logs / "wn_csr.trace"
        seen.add((identity.digest(csr), identity.digest(logs / "wn.trace")))
        words = program.copy()
        if case in changes:
            addr, value = changes[case]
            words[addr - 960] = value
        commands = initial + [f"Q {7+i} {960+i} 1 {v}" for i, v in enumerate(words)]
        commands += ["Q 17 973 1 00000001", "Q 18 970 1 00000001"]
        actual = csr.read_text().splitlines()
        if case == "none":
            require(len(actual) == 21 and actual[-1].startswith("END "), "nominal CSR drain")
            actual = actual[:16]
        require(actual == commands[:sizes.get(case, 16)], "component CSR witness")
    require(len(seen) == len(CASES), "duplicate component case")


def result(folder, case):
    log = (folder / "run.log").read_text()
    rc = (folder / "exit").read_bytes()
    good = "PASS direct component"
    bad = "input reply" if case == "payload" else "invalid mode, status or reconfiguration"
    if case == "none":
        require(rc == b"0\n" and log.splitlines()[0] == good and "%Fatal" not in log, "nominal bench")
    else:
        require(rc == b"1\n" and good not in log and "%Fatal:" in log and
                log.splitlines()[0].endswith(": " + bad), "fault control")
    require(identity.digest(folder / "expected.hex") == EXPECTED and
            identity.digest(folder / "operands.hex") == OPERANDS, "component vectors")


def verify(root, paths):
    binary, installer, sources = (root / k for k in paths)
    require(all(f.resolve() == f and f.is_relative_to(root) and ".." not in f.parts
                for f in (binary, installer, sources)), "linked or external components")
    names = ("check.py", "install.py", "test_install.py", "tb_direct.sv", "wn_direct.sv", "bridge.svh", "README.md")
    require(sources.read_bytes() == identity.manifest(identity.inventory(HERE / "direct", names)),
            "bench source manifest")
    expected = ["rejected expected D or C", "rejected expected the packed EXP-074 top"]
    files = [installer, sources]
    for a in ("D", "C"):
        base = binary / a
        witnesses(base)
        expected += ["rejected use an unbuilt copy", "rejected different direct top or arm",
                     "rejected expected the packed EXP-074 top", "rejected changed " + install.MANAGER,
                     "rejected changed " + install.TB, "rejected changed packer.json",
                     "rejected different direct top or arm"]
        receipt = dict(arm=a, original=install.ORIGINAL, installed=install.INSTALLED[a],
                       manager=install.RETAIN[install.MANAGER], bench=install.RETAIN[install.TB],
                       packer=install.RETAIN["packer.json"], source=install.SOURCE)
        expected.append(f"{a} {receipt}")
        require(identity.digest(base / "wrapper.sv") == install.INSTALLED[a] and
                identity.digest(base / "manager.sv") == install.RETAIN[install.MANAGER], "component design")
        files += [base / k for k in ("build.log", "wrapper.sv", "manager.sv", "obj_dir/Vtb_direct")]
        for case in CASES:
            folder = base / case
            result(folder, case)
            files += [folder / k for k in ("run.log", "exit", "expected.hex", "operands.hex",
                                           "logs/wn.trace", "logs/wn_csr.trace")]
    require(installer.read_text().splitlines() == expected, "installer controls")
    require(all(f.stat().st_nlink == 1 for f in files), "shared bench artifact")
    return dict(paths=paths, files=identity.inventory(root, [f.relative_to(root) for f in files]),
                accepted=2, faults=18, installer_rejections=16)


def read(root):
    import json
    path = root / "component.json"
    record = verify(root, json.loads(path.read_bytes())["paths"])
    measure.receipt(path, record, False)
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("components")
    parser.add_argument("install_log")
    parser.add_argument("sources")
    args = parser.parse_args()
    root = release.plans.location(args.root)
    record = verify(root, [args.components, args.install_log, args.sources])
    measure.receipt(root / "component.json", record, True)
    require(read(root) == record, "bench drift")
    print(identity.digest(root / "component.json"))
