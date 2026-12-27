"""Offline identity checks for the stock SNAX build. No installs or simulation."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


KIT = Path(__file__).resolve().parent
SNAX = "b999090b9bb819d22ccf757f63f0383040392205"
SPIKE = "98d2c29e431f3b14feefbda48c5f70c2f451acf2"
LINKS = {
    "hw/chisel_acc/subprojects/chisel-float": "8b0b24b29c9ddb2594b331eb551af923fa6f05fd",
    "sw/deps/printf": "d3b984684bb8a8bdc48cc7a1abecb93ce59bbe3e",
    "sw/deps/riscv-opcodes": "94caf0e0fefff1009ba144bccb6d8f7d425ea2f5",
}
INPUTS = {
    "pixi.lock": "241e85289c06d9642e70b4025e2b9994d70fa14742014751d480097a93facbd1",
    "pixi.toml": "707b1ec4706e76b94f1f48a27981b6107fc6516a7dfc50484c94e9499a45c425",
    "Bender.yml": "33e6e7b5c8e6245b2b45a8a82e317bd91021f9826c953c903cbb5f2d827e36f8",
    "Bender.local": "50c89e6612c7861957e4e4d1b4f4c859e1189324a9f54190b414f0e149e425b4",
    "target/snitch_cluster/cfg/snax_alu_cluster.hjson":
        "49e8354099639d977057e5a676e59e389d7407f2d49f37917b05fa8d65eb96ae",
}
BENDER = "7fd988453ef93b83ef933260b54ab0500ccebc852bb00ca51a19afb99e955c06"
JVM = "2bab38f111f29b914a58b41da98633e86d617e09cc0062d26638d7bbcdab525e"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_hash(path, expected):
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    require(actual == expected, f"SHA256 mismatch in {path}, got {actual}")


def git(repo, *args):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "--no-replace-objects", "-C", repo, *args],
        text=True,
    ).strip()


def revision(repo, commit):
    require(Path(git(repo, "rev-parse", "--show-toplevel")) == repo, f"wrong root {repo}")
    require(git(repo, "rev-parse", "HEAD") == commit, f"wrong revision in {repo}")
    git(repo, "diff", "--quiet", "--no-ext-diff", "--no-textconv", "HEAD", "--")


def source(repo):
    bender_pins()
    check_hash(KIT / "jvm.sha256", JVM)
    revision(repo, SNAX)
    for path, commit in LINKS.items():
        revision(repo / path, commit)
    for path, digest in INPUTS.items():
        check_hash(repo / path, digest)


def installed(lock, records):
    # Only the byte-pinned upstream lock has this serialization.
    urls = re.findall(r"^- conda: (\S+)$", lock, re.M)
    hashes = re.findall(r"^  sha256: ([a-f0-9]{64})$", lock, re.M)
    expected = dict(zip(urls, hashes, strict=True))
    require(len(expected) == len(urls) == len(records), "package count mismatch")
    for record in records:
        url = record["url"]
        name = "{name}-{version}-{build}".format_map(record)
        require(url.endswith((f"/{name}.conda", f"/{name}.tar.bz2")), f"wrong version for {url}")
        require(expected.pop(url, None) == record["sha256"] and record["sha256"],
                f"unexpected, duplicate or mismatched package {url}")


def packages(lab, repo):
    check_hash(lab / "tools/pixi", "51d801ebdaec6e04d8f3c50bc1d011b3781124314d9847ad46ce84034d9f4723")
    files = (repo / ".pixi/envs/default/conda-meta").glob("*.json")
    records = [json.loads(path.read_bytes()) for path in files]
    require(len(records) == 169, "expected 169 installed packages")
    installed((repo / "pixi.lock").read_text(), records)


def bender_pins():
    path = KIT / "Bender.lock"
    check_hash(path, BENDER)
    pairs = re.findall(r"^  ([\w-]+):\n    revision: ([0-9a-f]{40})$", path.read_text(), re.M)
    require(len(pairs) == len(dict(pairs)) == 22, "unexpected Bender inventory")
    return dict(pairs)


def checkout(repo):
    check_hash(repo / "Bender.lock", BENDER)
    root = repo / ".bender/git/checkouts"
    dirs = list(root.iterdir())
    pins = bender_pins()
    require(len(dirs) == len(pins), "unexpected Bender checkouts")
    for path in dirs:
        name, _, suffix = path.name.rpartition("-")
        require(name in pins and re.fullmatch("[a-f0-9]{16}", suffix), f"unexpected {path}")
        revision(path, pins.pop(name))


def jvm_files(lab, expected):
    for name, digest in expected.items():
        check_hash(lab / name, digest)
    for folder in ("cache/coursier", "home/.sbt/boot"):
        for path in (lab / folder).rglob("*"):
            if path.suffix in {".jar", ".pom"} and path.is_file():
                require(str(path.relative_to(lab)) in expected, f"unexpected JVM artifact {path}")


def rtl(lab, repo):
    archive = repo / "target/snitch_cluster/work-vlt/riscv-isa-sim" / SPIKE
    check_hash(archive, "9bc9d386ae92300c42a628127d727ed19609b6477cb8490fa9e6d00b3ed74e99")
    manifest = KIT / "jvm.sha256"
    files = {path: digest for digest, path in map(str.split, manifest.read_text().splitlines())}
    require(len(files) == 526, "unexpected JVM inventory")
    jvm_files(lab, files)


STAGES = ["source", "packages", "checkout", "rtl"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("lab", type=Path)
    args = parser.parse_args()
    lab = args.lab.resolve(strict=True)
    repo = lab / "snax_cluster"
    source(repo)
    if args.stage != "source":
        packages(lab, repo)
    if args.stage in {"checkout", "rtl"}:
        checkout(repo)
    if args.stage == "rtl":
        rtl(lab, repo)
    print(f"Verified {args.stage} inputs")


if __name__ == "__main__":
    main()
