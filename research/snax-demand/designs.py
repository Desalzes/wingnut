"""Three complete designs, two fresh builds and the unchanged EXP-074 program."""

from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent / "snax-lookahead"
sys.path[:0] = [str(HERE), str(PARENT)]
import binding
import observation
import direct_job
from direct import install
from binding import INDEX, identity, measure, release, require, run_pair

SPEC = "fd2cb274e6842a0331e0c4a446a46cc37062b75bddafab3cc1abd737b042bc51"
PROTOCOL = "44049cb17001f49d6d7515abf20bd8d4c734342ca9c755c4a8226d774bc4cf66"
PRIOR = "686f02519d1d3365ca40f9608a9a00df850e8e33591f975ffa1b0a87557cacd2"
REPORT = PARENT / "evidence/verified.json"
ARMS = ("D", "C", "S")
GAPS = (0, 1, 4, 16)
RESETS = tuple((a, r) for r, order in enumerate((ARMS, ARMS[::-1])) for a in order)
JOBS = [(f"illegal-{f}-{a}", a, 0, False, f) for f in ("first", "last") for a in ARMS]
JOBS += [(f"trace-{g}-{a}", a, g, True, None) for g in (0, 16) for a in ARMS]
JOBS += [(f"gap-{g}-{a}-{r}", a, g, False, None) for g in GAPS for a, r in RESETS]


def registration():
    require(identity.digest(HERE / "protocol.json") == SPEC and
            identity.digest(HERE / "PROTOCOL.md") == PROTOCOL, "registration changed")
    spec = json.loads((HERE / "protocol.json").read_bytes())
    require(spec["parent_protocol_sha256"] == binding.SPEC and
            spec["parent_result_sha256"] == identity.digest(REPORT), "prior study changed")
    require(ARMS == tuple(spec["arms"]) and spec["descriptor"] == 1 and
            spec["primary_gap"] == 4 and spec["diagnostic_gaps"] == [0, 1, 16] and
            spec["trials"] == spec["required_builds"] == 2 and
            len(JOBS) == spec["attempts_per_build"] == 36 and
            spec["chain_stream_percent"] == 102 and spec["chain_blocking_percent"] == 90,
            "study contract")
    return spec


def sources():
    spec = registration()
    parent = binding.sources()
    require(sha256(identity.manifest(parent)).hexdigest() == PRIOR, "prior kit drift")
    files = sorted(p.relative_to(HERE) for p in HERE.rglob("*")
                   if p.is_file() and "evidence" not in p.relative_to(HERE).parts and
                   (p.name == "PROTOCOL.md" or p == HERE / "direct/README.md" or
                    p.suffix not in (".md", ".pyc")))
    return parent | {"snax-lookahead/evidence/verified.json": spec["parent_result_sha256"]} | {
        "snax-demand/" + k: v for k, v in identity.inventory(HERE, files).items()}


def work(root, arm, i):
    return root / arm / ("design-" + i)


def separate(root):
    release.separate(root / "S")
    for i in INDEX:
        for arm in ARMS:
            lab = root / arm
            for key in ("design", "driver", "relink"):
                folder = lab / (key + "-" + i)
                require(folder.is_dir() and folder.resolve() == folder, "linked build folder")
            flag = lab / ("build-start-" + i)
            require(flag.resolve() == flag and flag.stat().st_nlink == 1 and
                    flag.read_bytes() == (arm + "\n").encode(), "build label")
            sx = work(root, arm, i) / "snax_cluster"
            paths = [sx / identity.ELF, sx / identity.MODEL, sx / identity.TC / "work-vlt/Vtestharness__ALL.a"]
            paths += [lab / (key + "-" + i) / release.driver.MODEL for key in ("driver", "relink")]
            require(all(p.is_file() and p.resolve() == p and p.stat().st_nlink == 1 for p in paths),
                    "shared or linked product")


def design(root, arm, i):
    if arm == "S":
        return binding.freeze(root / arm, i)["parent"]
    from direct_hardware import hardware
    w = work(root, arm, i)
    h = hardware(w, arm)
    link, again = (release.driver.verify(w, root / arm / (d + "-" + i)) for d in ("driver", "relink"))
    require(link == again and link["objects"] == h["objects"], "inconsistent direct link")
    return dict(hardware=h, driver=link, installation=install.verify(w, arm))


def compare(root, i, builds):
    spec = registration()
    s = builds["S"]
    h = s["hardware"]
    require(h["snax"] == spec["snax_revision"] and
            h["linked"]["elf_sha256"] == spec["elf_sha256"] and
            h["linked"]["load_sha256"] == spec["load_sha256"], "wrong system or ELF")
    top = (work(root, "S", i) / install.TOP).read_bytes()
    expected = {}
    for a in ("D", "C"):
        item = builds[a]
        require(all(item["hardware"][k] == h[k] for k in ("snax", "app", "linked")),
                "program drift")
        require(all(item["driver"][k] == s["driver"][k] for k in
                    ("compiler_sha256", "original_sha256", "source_sha256")), "driver drift")
        expected[a] = install.convert(top, a)
        require((work(root, a, i) / install.TOP).read_bytes() == expected[a] and
                item["installation"]["arm"] == a, "wrong installed arm")
        for file in install.RETAIN:
            require((work(root, a, i) / file).read_bytes() == (work(root, "S", i) / file).read_bytes(),
                    "changed shared file")
    key = b".CHAIN(1'b0)"
    require(expected["D"].count(key) == 1 and expected["D"].replace(key, b".CHAIN(1'b1)") ==
            expected["C"], "more than one selector")
    require(len({v["driver"]["model_sha256"] for v in builds.values()}) == 3, "duplicate model")


def portable(design_set):
    stable = {"S": release.portable(design_set["S"])}
    for a in ("C", "D"):
        d = design_set[a]
        h = {k: v for k, v in d["hardware"].items() if k not in ("model_sha256", "objects")}
        link = {k: d["driver"][k] for k in ("compiler_sha256", "original_sha256", "source_sha256")}
        stable[a] = dict(d, hardware=h, driver=link)
    return stable
