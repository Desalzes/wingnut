"""Check the EXP-073 stop, never a job result.

The portable excerpt binds adjacent bus samples and ELF slice hashes. It cannot
authenticate the raw files, identify a requester or show instruction execution.
With --lab, compare the retained files and repeat only the original offline check.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
STUDY = HERE.parent / "snax-pack"
REPORT_SHA256 = "8248179e12c43cf742038ec17b2d14d8b01a227e238831907df278f2e7fa08a4"
READERS = {"packio.py": "baa29e155bac71b11e21bed89c996b773d0a5ac242a7ba07a4c3803f432eb57d",
           "trial.py": "72c6543341b95b6628b2c69bde830ac343de7e1ea1a2c266d6b33a84a906c16a"}
JOB = "illegal-first-0"
APP = "design-01/snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream/build/wingnut-stream.elf"
FILES = {"host.bin", "final.bin", "status", "sim.txt", "logs/wn.trace",
         *(f"logs/wn_{n}.trace" for n in ("dma", "csr", "owners", "wide", "narrow", "banks"))}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def sample(line):
    """Hash the LF-terminated trace and the committed 512-bit value in byte order."""
    m = re.fullmatch(r"REQ (\d+) 0 1 1 ([0-9a-f]{12}) 0{16} 0{128} ([0-9a-f]{128})", line)
    require(m, "expected committed wide read")
    return dict(edge=int(m[1]), address=hex(int(m[2], 16)),
                line_sha256=digest((line+"\n").encode()), read_sha256=digest(bytes.fromhex(m[3])[::-1]))


def check(data):
    require(data["outcome"] == "INCONCLUSIVE" and data["verified"] == [] and
            data["second_launched"] is False and data["stopped_at"] == JOB and
            data["reason"] == "code address", "wrong stop")
    require(set(data["files"]) == FILES and all(re.fullmatch("[0-9a-f]{64}", v)
            for v in data["files"].values()), "portable inventory")
    w, elf = data["witness"], data["elf"]
    require(w["status"] == 3 and data["files"]["status"] == digest(b"3\n") and
            w["tag_line"] == "REQ 52618 1 1 1 000081000040 0f 00000000e0000003 0000000000000000" and
            w["tohost_line"] == "REQ 52821 1 1 1 000080003000 0f 0000000000000007 0000000000000000",
            "fault tag or exit")
    # PT_LOAD columns are file offset, address, file size and flags.
    (off, start, size, rx), (ro_off, ro, count, r), _ = elf["loads"]
    require(rx == 5 and r == 4 and ro == start+size == 0x80002d38 and
            ro_off == off+size == 0x3d38, "noncontiguous text and read-only segments")
    limit = start+0x2d40  # packio.external, exclusive, including the fault control
    prev, last = sample(w["previous_line"]), sample(w["line"])
    require((prev["edge"], last["edge"]) == (52793, 52822) and
            (prev["address"], last["address"]) == (hex(limit-32), hex(limit)) and
            w["previous_line_edge"] == prev["edge"] and w["address"] == last["address"] and
            w["edge"] == last["edge"], "wrong boundary samples")
    # A request address can select either 32-byte half of a 64-byte read.
    for prefix, row in (("previous_", prev), ("", last)):
        base = int(row["address"], 16) & ~63
        require(start <= base and base+64 <= ro+count and
                (base < ro < base+64 if prefix else ro <= base), "PT_LOAD coverage")
        require(elf[prefix+"offset"] == off+base-start and
                elf[prefix+"slice_sha256"] == w[prefix+"read_sha256"] == row["read_sha256"] and
                w[prefix+"line_sha256"] == row["line_sha256"], "ELF slice or trace mismatch")


def retained(lab):
    """Only the original lab has the absolute ELF pointer recorded by the model."""
    root = lab.resolve(strict=True)
    run = root/"batch-01"/JOB
    require(list(run.parent.iterdir()) == [run] and not (root/"batch-02").exists(), "extra job")
    files = {p.relative_to(run).as_posix() for p in run.rglob("*") if p.is_file()}
    app = root/APP
    require(files == FILES | {"logs/.rtlbinary"} and
            (run/"logs/.rtlbinary").read_bytes() == f"{app}\n".encode(), "wrong program or inventory")
    require(app.resolve() == app and all((run/f).resolve() == run/f for f in files),
            "redirected observation")
    require(all(digest((STUDY/f).read_bytes()) == h for f, h in READERS.items()), "changed readers")
    sys.path.insert(0, str(STUDY))
    import trial
    try:
        trial.check(run, app, 0, 0, False, "first")
    except ValueError as exc:
        if str(exc) != "code address":
            raise
    else:
        raise ValueError("original rejection missing")

    raw = app.read_bytes()
    info = trial.elf.inspect(raw)
    elf = {k: info[k] for k in ("loads", "elf_sha256", "load_sha256")}
    narrow = (run/"logs/wn_narrow.trace").read_text().splitlines()
    prev, last = (run/"logs/wn_wide.trace").read_text().splitlines()[-2:]
    w = dict(status=int((run/"status").read_text()), previous_line=prev, line=last,
             tag_line=next(x for x in narrow if " 000081000040 " in x), tohost_line=narrow[-1])
    for prefix, line in (("previous_", prev), ("", last)):
        row = sample(line)
        if prefix:
            w["previous_line_edge"] = row["edge"]
        else:
            w.update(edge=row["edge"], address=row["address"])
        off, start, _, _ = elf["loads"][0]
        offset = off + (int(row["address"], 16) & ~63) - start
        elf[prefix+"offset"] = offset
        elf[prefix+"slice_sha256"] = digest(raw[offset:offset+64])
        for field in ("read_sha256", "line_sha256"):
            w[prefix+field] = row[field]
    return dict(outcome="INCONCLUSIVE", reason="code address", stopped_at=JOB, verified=[],
                second_launched=False, registration=(root/"registered.rev").read_text().strip(),
                apparatus=(root/"apparatus.rev").read_text().strip(), witness=w, elf=elf,
                files={f: digest((run/f).read_bytes()) for f in FILES})


def verify(raw, lab=None):
    data = json.loads(raw)
    check(data)
    require(digest(raw) == REPORT_SHA256, "changed excerpt")
    if lab is not None:
        require(retained(lab) == data, "retained evidence differs")
    return dict(outcome=data["outcome"], stopped_at=JOB, reason=data["reason"], verified=[],
                second_launched=False, checked_lab=lab is not None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path)
    print(json.dumps(verify((HERE/"stopped.json").read_bytes(), parser.parse_args().lab), sort_keys=True))
