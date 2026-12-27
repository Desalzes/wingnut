"""Check direct variants with the same application and model rules as S."""
import json
from hashlib import sha256
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"snax-lookahead"), str(HERE/"structure")]
import binding
from release import identity, install, measure, require, trial
import direct_check


def hardware(work, arm):
    sx = work/"snax_cluster"
    verify = identity.stage.verify
    require(verify.git(sx, "rev-parse", "HEAD") == verify.SNAX, "SNAX revision")
    for path, rev in verify.LINKS.items():
        verify.revision(sx/path, rev)
    verify.checkout(sx)
    proof = direct_check.check(sx, arm)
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
