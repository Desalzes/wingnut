"""Fresh EXP-074 laboratories. Read the EXP-073 kit but never its run folders."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent/"snax-pack"
OLD = HERE.parent/"snax-pack-report/stopped.json"
sys.path[:0] = [str(HERE),str(PARENT)]
import release
import run_pair
from release import INDEX, JOBS, identity, measure, require


SPEC = "d59db85227a8a67f367ced4e1222addfa4992df4989a7ea35f328d132cf78a5c"
PROTOCOL = "c58bfdf7f7a67e5bfc8b104249ac9c05aa21c3a5efa23ee7006c0812102f394e"


def registration():
    require(identity.digest(HERE/"protocol.json") == SPEC and
            identity.digest(HERE/"PROTOCOL.md") == PROTOCOL, "registration changed")
    spec = json.loads((HERE/"protocol.json").read_bytes())
    require(identity.digest(PARENT/"protocol.json") == spec["prior_protocol_sha256"] and
            identity.digest(OLD) == spec["prior_report_sha256"], "parent record changed")
    old = json.loads(OLD.read_bytes())
    require(old["apparatus"] == spec["prior_kit_commit"] and old["outcome"] == "INCONCLUSIVE"
            and old["verified"] == [] and old["second_launched"] is False and
            old["stopped_at"] == spec["historical_control"] == JOBS[0][0] and
            len(old["files"]) == spec["historical_files"] == 11, "parent stop")
    require(old["elf"]["elf_sha256"] == spec["elf_sha256"] and
            old["elf"]["load_sha256"] == spec["load_sha256"], "registered binary")
    return spec, old


def sources():
    spec, _ = registration()
    parent = release.sources()
    require(sha256(identity.manifest(parent)).hexdigest() == spec["prior_kit_manifest_sha256"],
            "parent kit mismatch")
    local = sorted(p.name for p in HERE.iterdir() if p.is_file()
                   and (p.name == "PROTOCOL.md" or p.suffix not in (".md",".pyc")))
    return parent | {"snax-pack-report/stopped.json":identity.digest(OLD)} | {
        "snax-lookahead/"+k:v for k,v in identity.inventory(HERE,local).items()}


def first_control(name, hashes, result):
    """The caller has checked the local ELF pointer, ELF, and all signatures."""
    if name != JOBS[0][0]:
        return
    _, old = registration()
    files = dict(hashes)
    require(files.pop("logs/.rtlbinary",None) and files == old["files"], "historical file drift")
    require(result["fault"] == "first" and result["mode"] == result["gap"] == 0 and
            result["error"] == 3 and "elapsed" not in result, "wrong historical control")
    image = result["traffic"]["image"]
    require(image["lookahead"] == 1 and image["tail"][-2:] ==
            [[old["witness"]["previous_line_edge"],0x80002d20],[old["witness"]["edge"],0x80002d40]],
            "different historical boundary")


def blank(root):
    """Refuse to reuse an old start marker, plan or run, including a parent plan."""
    files = [root/"plans",root/"lookahead-plans"]
    for i in INDEX:
        files.extend([root/("batch-"+i),root/("design-"+i)/"pack-started.json"])
    require(not any(f.exists() or f.is_symlink() for f in files), "existing plan or attempt")


def test(root, i):
    blank(root)
    before = sources()
    app = root/("design-"+i)/"snax_cluster"/identity.ELF
    require(identity.digest(app) == registration()[0]["elf_sha256"], "different original ELF")
    out = root/("reader-"+i)
    out.mkdir()
    with (out/"tests.log").open("xb") as stream:
        subprocess.run([sys.executable,"-IB","-m","unittest","discover","-s",".","-v"],
                       cwd=HERE,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
                       timeout=180,check=True,env=dict(os.environ,WN_PACK_ELF=str(app)))
    require(before == sources(), "source drift during tests")
    record = tested(root,i,before)
    measure.receipt(out/"tested.json",record,True)
    return record["tests"]


def tested(root,i,kit):
    out = root/("reader-"+i)
    require(out.resolve() == out, "linked preflight")
    count = release.batch.passed(HERE,out/"tests.log")
    return dict(kit=sha256(identity.manifest(kit)).hexdigest(),tests=count,
                log=identity.digest(out/"tests.log"))


def freeze(root,i):
    spec, _ = registration()
    kit = sources()
    parent = release.freeze(root,i)
    linked = parent["hardware"]["linked"]
    require(linked["elf_sha256"] == spec["elf_sha256"] and linked["load_sha256"] == spec["load_sha256"]
            and parent["jobs"] == JOBS and len(JOBS) == spec["attempts_per_build"] == 24,
            "parent program or order mismatch")
    require(all(kit[k] == v for k,v in parent["sources"].items()), "inconsistent parent kit")
    checked = tested(root,i,kit)
    measure.receipt(root/("reader-"+i)/"tested.json",checked,False)
    return dict(registration=SPEC,parent=parent,sources=kit,checked=checked)


def bind(root,create=False):
    if create:
        blank(root)
    release.separate(root)
    plans = {i:freeze(root,i) for i in INDEX}
    def common(plan):
        return measure.encode(dict(plan,parent=release.portable(plan["parent"]),
                                   checked=plan["checked"]["tests"]))
    left,right = (common(plans[i]) for i in INDEX)
    require(left == right,"nonmatching lab plans")
    pair = dict(shared=sha256(left).hexdigest(),jobs=len(JOBS),
                hashes={i:sha256(measure.encode(p)).hexdigest() for i,p in plans.items()})
    dest = root/"lookahead-plans"
    require(dest.resolve() == dest, "linked plans")
    if create:
        dest.mkdir()
    for name,data in {**plans,"pair":pair}.items():
        measure.receipt(dest/(name+".json"),data,create)
    require({p.name for p in dest.iterdir()} == {"01.json","02.json","pair.json"}, "plan inventory")
    return plans,pair
