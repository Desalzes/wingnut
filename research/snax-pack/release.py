"""Bind sources, every installed component, the executable pair and the controls."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import trial
import structure
import install
import design
import batch
import driver
import plans
import identity
import measure
from external.trace import require


SPEC = "0af5102da12805cdab514c9cc647b48a0f541070cd2b7f30b6b0c0f64bf745fd"
DRAIN = "8d01cd5a91fb98445210282a1775403bab541c46ea706b913e0e4fb2fd74912a"
INDEX = ("01","02")
GAPS = (0,1,4,16)
RESETS = ((0,0),(1,0),(1,1),(0,1))
JOBS = [(f"illegal-{f}-{m}",m,0,False,f) for f in ("first","last") for m in (0,1)]
JOBS += [(f"trace-{g}-{m}",m,g,True,None) for g in (0,16) for m in (0,1)]
JOBS += [(f"gap-{g}-{m}-{r}",m,g,False,None) for g in GAPS for m,r in RESETS]
GROUPS = dict(host=design.KIT, sw=design.KIT/"sw", rtl=design.KIT/"rtl", external=design.KIT/"external",
              diagnostics=design.KIT/"diagnostics", pack=HERE, firmware=HERE/"firmware", owners=HERE/"owners")
CHECKS = [f"{g}.log" for g in GROUPS] + [
    "versions.json", "kit.sha256", "design.json", "stock.log", "structure.json", "icarus.log",
    "compile.log", "attachment.log", "memory.log", "packer.log", "native.log",
    "packer/none/sample.log", "packer/none/logs/wn_csr.trace", "packer/plan.hex", "packer/codes.hex"]
PACK = """none PASS 256 first bytes and illegal final byte
missing packer protocol error
duplicate packer protocol error
wrong_port packer protocol error
preflight unexpected CSR
restart unexpected CSR
early unexpected CSR
late_start unexpected CSR
after_bad unexpected CSR
CSR terminal snapshots 81 legal 176 illegal
wrong source rejected
flipped mask rejected
stale status rejected
truncated rejected
"""


def sources():
    require(identity.digest(HERE/"protocol.json") == SPEC, "registration")
    old, drain = design.sources(), plans.sources()
    require(sha256(identity.manifest(old)).hexdigest() == plans.PARENT and
            sha256(identity.manifest(drain)).hexdigest() == DRAIN, "prior readers")
    files = sorted(p.relative_to(HERE) for p in HERE.rglob("*") if p.is_file()
                   and p.suffix not in (".md",".pyc"))
    return old | {"snax-drain/"+p:h for p,h in drain.items()} | {
        "snax-pack/"+p:h for p,h in identity.inventory(HERE, files).items()}


def hardware(work):
    sx = work/"snax_cluster"
    verify = identity.stage.verify
    require(verify.git(sx, "rev-parse", "HEAD") == verify.SNAX, "SNAX revision")
    for path, rev in verify.LINKS.items():
        verify.revision(sx/path, rev)
    verify.checkout(sx)
    proof = structure.check(sx)
    overlay = json.loads((work/"overlay.json").read_bytes())
    tracked = set(identity.PREPARED) | {p for p in overlay if "/generated/" not in p and
                                       not p.endswith("/testharness.sv")}
    require(set(verify.git(sx, "diff", "--name-only", "HEAD", "--").splitlines()) == tracked,
            "unexpected tracked changes")
    extras = verify.git(sx, "ls-files", "--others", "--exclude-standard").splitlines()
    require(sorted(extras) == sorted(str(identity.APP/p) for p in install.ORIGINAL), "application files")
    app = identity.inventory(sx/identity.APP, install.ORIGINAL)
    require(app == install.ORIGINAL | {"wingnut-stream.c":sha256(install.source()).hexdigest()},
            "installed source mismatch")
    linked = trial.elf.verify(sx/identity.ELF)
    require(measure.encode(linked) == (work/"linked.json").read_bytes(), "linked receipt mismatch")
    return dict(snax=verify.SNAX, structure=proof, app=app, linked=linked,
                model_sha256=identity.digest(sx/identity.MODEL),
                objects=identity.inventory(sx/identity.TC/"work-vlt", identity.LINK))


def controls(folder, h, kit):
    files = identity.inventory(folder, CHECKS)
    require(identity.manifest(files) == (folder/"checks.sha256").read_bytes(), "control digests")
    require((folder/"kit.sha256").read_bytes() == identity.manifest(kit) and
            (folder/"design.json").read_bytes() == measure.encode(h), "stale control inputs")
    require(identity.digest(folder/"relinked") == h["model_sha256"], "base model relink")
    tests = {k:batch.passed(p,folder/f"{k}.log") for k,p in GROUPS.items()}
    require((folder/"stock.log").read_bytes() == b"Verified rtl inputs\n", "stock checks")
    require(json.loads((folder/"structure.json").read_bytes()) ==
            dict(historical=31, added=18, rejected=49, relocated=True), "structural controls")
    require((folder/"icarus.log").read_text().splitlines() ==
            [f"{p}/{exe}: OK" for p in ("bin","libexec") for exe in ("iverilog","vvp")], "Icarus pins")
    frames = [f"frame PASS stream={mode} stalls={stall} dropped_last_p={drop}"
              for mode, stall, drop in ((0,0,0),(1,0,0),(0,1,0),(1,1,0),(1,1,1))]
    require((folder/"attachment.log").read_text().splitlines()[:6] == frames+["PASS wn_attachment"],
            "attachment controls")
    require((folder/"memory.log").read_text().splitlines() ==
            ["PASS: source guards, gaps 0/1/4/16, parity, DPI writes, traces, reset, five rejected runs"],
            "memory checks")
    require((folder/"packer.log").read_text() == PACK and
            (folder/"native.log").read_text() == "259 native cases passed in both orders\n",
            "component controls")
    tools = json.loads((folder/"versions.json").read_bytes())
    require(len(tools) == 15 and all(type(v) is str and v for v in tools.values()), "tool inventory")
    return dict(files=files, tests=tests, tools=tools)


def inputs():
    result = {}
    for fault in (None, "first", "last"):
        pair = [trial.packio.image(m,fault) for m in (0,1)]
        require(pair[0][0] == 0 and pair[1][0] == 1 and pair[0][1:] == pair[1][1:], "different arms")
        result[fault or "legal"] = [sha256(b).hexdigest() for b in pair]
    return result


def freeze(root, index):
    work = root/("design-"+index)
    h, kit = hardware(work), sources()
    checked = controls(root/("preflight-"+index), h, kit)
    link = driver.verify(work, root/("driver-"+index))
    require(link == driver.verify(work, root/("relink-"+index)) and
            link["objects"] == h["objects"], "modified driver or build objects")
    return dict(hardware=h, driver=link, sources=kit, controls=checked, jobs=JOBS,
                inputs=inputs(), registration=SPEC, python=platform.python_version())


def portable(plan):
    h = dict(plan["hardware"])
    for field in ("model_sha256","objects"):
        h.pop(field)
    driver_keys = ("compiler_sha256","original_sha256","source_sha256")
    link = {k:plan["driver"][k] for k in driver_keys}
    # Debug paths can change object files. The entire installed application,
    # including its ELF bytes, must agree between these two labs.
    controls = dict(plan["controls"])
    files = controls.pop("files")
    controls["stable"] = {k:v for k,v in files.items() if k not in
                          {f"{g}.log" for g in GROUPS} | {"design.json","compile.log","attachment.log"}}
    return dict(plan, hardware=h, driver=link, controls=controls)


def separate(root):
    for name in ("design","driver","relink","preflight"):
        a,b = (root/(name+"-"+i) for i in INDEX)
        require(a == a.resolve() and b == b.resolve() and not a.samefile(b), "shared or linked lab")
    for i in INDEX:
        sx = root/("design-"+i)/"snax_cluster"
        files = [sx/identity.ELF, sx/identity.MODEL, sx/identity.TC/"work-vlt/Vtestharness__ALL.a"]
        files += [root/(d+"-"+i)/driver.MODEL for d in ("driver","relink")]
        require(all(f.is_file() and f.resolve() == f and f.stat().st_nlink == 1 for f in files),
                "shared or linked build product")


def bind(root, create=False):
    separate(root)
    frozen = {i:freeze(root,i) for i in INDEX}
    left, right = (measure.encode(portable(frozen[i])) for i in INDEX)
    require(left == right, "mismatched labs")
    pair = dict(shared=sha256(left).hexdigest(), jobs=len(JOBS),
                hashes={i:sha256(measure.encode(p)).hexdigest() for i,p in frozen.items()})
    folder = root/"plans"
    require(folder == folder.resolve(), "linked plan directory")
    if create:
        require(not any((root/("batch-"+i)).exists() for i in INDEX), "existing matrix")
        folder.mkdir()
    for name, body in {**frozen, "pair":pair}.items():
        measure.receipt(folder/(name+".json"), body, create)
    require({p.name for p in folder.iterdir()} == {"01.json","02.json","pair.json"}, "extra plans")
    return frozen,pair


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("kit","hardware","versions","checks","check"))
    parser.add_argument("paths",nargs="*",type=lambda p:Path(p).resolve(strict=True))
    args = parser.parse_args()
    if args.action == "versions":
        import versions
        stock, suite = args.paths
        meta = versions.inspect(stock, suite)
        meta.update(component_verilator=versions.first(suite/"bin/verilator"),
                    cc=versions.first("cc"), cxx=versions.first("g++"))
        data = measure.encode(meta)
    elif args.action == "kit":
        data = identity.manifest(sources())
    elif args.action == "hardware":
        data = measure.encode(hardware(*args.paths))
    elif args.action == "checks":
        data = identity.manifest(identity.inventory(args.paths[0], CHECKS))
    else:
        checked = controls(args.paths[1], hardware(args.paths[0]), sources())
        data = measure.encode(checked["tests"])
    sys.stdout.buffer.write(data)
