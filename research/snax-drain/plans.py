"""Bind both EXP-072 laboratories before dispatch. No simulation is launched."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"snax-retire"), str(HERE.parent/"snax-stream")]
import batch
import compare
import driver
import identity
import measure
import prefix
from external.trace import require

SPEC = "9c7585e9ba73dbe7b56cf685f14a5d8b04eaa2807ed892b1743374b186836a9a"
PARENT = "b327f6b005ec62db683200e7ab3632bfd347bc17567e8cee58fa0d4249e27d16"
ORDER = "ecd2b359447db8dd836d0608c69e4a47b9f7ae80475ca73104391001dd6851db"
INDEX = ("01", "02")


def sources():
    require(identity.digest(HERE/"protocol.json") == SPEC, "protocol drift")
    require(prefix.digest(batch.JOBS) == ORDER and set(prefix.historical()) ==
            {x[0] for x in batch.JOBS[:14]}, "job order or historical rows")
    paths = sorted(p.name for p in HERE.iterdir()
                   if p.is_file() and p.suffix not in (".md", ".pyc"))
    return identity.inventory(HERE, paths)


def preflight(root, index):
    """Run only the added offline controls. Parent checks live with each build."""
    source = sources()
    out = root/("preflight-"+index)
    out.mkdir()
    with (out/"tests.log").open("xb") as log:
        subprocess.run([sys.executable, "-IB", "-m", "unittest", "discover", "-s", ".", "-v"],
                       cwd=HERE, stdin=subprocess.DEVNULL, stdout=log,
                       stderr=subprocess.STDOUT, timeout=120, check=True)
    total = batch.passed(HERE, out/"tests.log")
    require(source == sources(), "sources changed during preflight")
    result = dict(source=source, total=total, tests_sha256=identity.digest(out/"tests.log"))
    measure.receipt(out/"tested.json", result, True)
    return total


def freeze(root, i):
    work, checks = root/("design-"+i), root/("controls-"+i)
    extra = root/("preflight-"+i)
    kit = sources()
    require({p.name for p in extra.iterdir()} == {"tests.log", "tested.json"}, "offline inventory")
    tests = batch.passed(HERE, extra/"tests.log")
    tested = dict(source=kit, total=tests, tests_sha256=identity.digest(extra/"tests.log"))
    measure.receipt(extra/"tested.json", tested, False)
    base = batch.freeze(work, checks)
    require(sha256(identity.manifest(base["sources"])).hexdigest() == PARENT, "parent kit drift")
    link = driver.verify(work, root/("driver-"+i))
    require(link == driver.verify(work, root/("relink-"+i)) and
            link["objects"] == base["hardware"]["objects"], "different relink or inputs")
    return dict(base=base, driver=link, tested=tested, registration=SPEC)


def portable(plan):
    keys = ("compiler_sha256", "original_sha256", "source_sha256")
    return dict(parent=compare.portable_plan(plan["base"]),
                driver={key: plan["driver"][key] for key in keys}, kit=plan["tested"]["source"],
                total=plan["tested"]["total"], registration=plan["registration"])


def location(root):
    require(not root.is_symlink(), "linked output root")
    root = root.resolve(strict=True)
    require(root.is_dir() and not root.is_relative_to(HERE.parents[1]), "external root required")
    return root


def bind(root, create=False):
    frozen = {i: freeze(root, i) for i in INDEX}
    require(measure.encode(portable(frozen["01"])) == measure.encode(portable(frozen["02"])),
            "different hardware, software, versions or controls")
    for name in (identity.MODEL, identity.ELF):
        paths = [root/("design-"+i)/"snax_cluster"/name for i in INDEX]
        require(not paths[0].samefile(paths[1]), "shared model or ELF")
    dest = [root/("batch-"+i) for i in INDEX]
    for i, out in zip(INDEX, dest):
        for k in ("design", "controls", "driver", "relink", "preflight", "batch"):
            path = root/(k+"-"+i)
            require(path.resolve() == path and (k == "batch" or path.is_dir()), "lab alias")
        if create:
            out.mkdir()
        measure.receipt(out/"frozen.json", frozen[i], create)
    pair = dict(root=str(root), hashes={i: identity.digest(d/"frozen.json") for i,d in zip(INDEX, dest)})
    for i in INDEX:
        for key in ("design", "controls", "driver"):
            folder = root/(key+"-"+i)
            if key == "driver":
                # The link's four-file inventory stays closed.
                require(identity.digest(folder/driver.MODEL) == frozen[i]["driver"]["model_sha256"],
                        "different simulator")
            else:
                measure.receipt(folder/"drain-pair.json", pair, create)
    measure.receipt(root/"pair.json", pair, create)
    return frozen, pair
