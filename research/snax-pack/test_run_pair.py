"""Synthetic dispatch, evidence and threshold controls. Never launch a model."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import run_pair as r


def synthetic():
    rows = {}
    for job in r.JOBS:
        name, m, g, traced, fault = job
        result = dict(mode=m,gap=g,fault=fault,external=dict(gap=g,wide=dict(trace_sha256="wire")))
        files = {"logs/.rtlbinary":"first","sim.txt":"ok","logs/wn_wide.trace":str(g),"raw":str(m)}
        if not fault:
            result["elapsed"] = 80 if m else 100
        if traced:
            result["issue"] = {"mode": m}
            files["sim.txt"] = "traced"
            files.update({"logs/"+p:"trace" for p in r.trial.readout.HARTS})
        rows[name] = dict(job=job,files=files,result=result)
    labs = {"01":rows, "02":deepcopy(rows)}
    for value in labs["02"].values():
        value["files"]["logs/.rtlbinary"] = "second"
    return labs


class Evidence(unittest.TestCase):
    def test_order(self):
        labels = [job[0] for job in r.JOBS]
        self.assertEqual(labels[:8], ["illegal-first-0","illegal-first-1","illegal-last-0",
                                     "illegal-last-1","trace-0-0","trace-0-1","trace-16-0","trace-16-1"])
        self.assertEqual(labels[8:], [f"gap-{g}-{s}" for g in (0,1,4,16)
                                    for s in ("0-0","1-0","1-1","0-1")])

    def test_threshold(self):
        labs = synthetic()
        out = r.report(labs,{})
        self.assertEqual(out["outcome"],"SUPPORTED_IN_TIER")
        self.assertEqual(len(out["cycles"]),16)
        self.assertEqual(len(out["jobs"]),24)
        for lab in labs.values():
            for j in (0,1):
                lab[f"gap-4-1-{j}"]["result"]["elapsed"] = 81
        self.assertEqual(r.report(labs,{})["outcome"],"FALSIFIED")

    def test_missing_and_changed(self):
        for name, *_ in r.JOBS:
            for edit in ("omit","raw"):
                labs = synthetic()
                if edit == "omit":
                    del labs["02"][name]
                else:
                    labs["02"][name]["files"]["raw"] = "changed"
                with self.subTest(name=name,edit=edit), self.assertRaises(ValueError):
                    r.report(labs,{})

    def test_intra_lab(self):
        for name in ("gap-16-0-0","gap-1-1-0","gap-4-1-1","trace-0-0"):
            labs = synthetic()
            for rows in labs.values():
                rows[name]["files"]["raw"] = "changed"
            with self.subTest(name=name), self.assertRaises(ValueError):
                r.report(labs,{})

    def test_integer_only(self):
        times = {(i,g,m,j):100 for i in r.INDEX for g in r.GAPS for m,j in r.release.RESETS}
        for t in (0,True,100.,101,5000000):
            with self.subTest(t=t), self.assertRaises(ValueError):
                r.decision(times | {("01",4,1,1):t})
        times.pop(("01",1,0,0))
        with self.assertRaises(ValueError):
            r.decision(times)

    def test_single_attempt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/"design-01").mkdir()
            r.claim(root,"01",{},True)
            r.claim(root,"01",{},False)
            with self.assertRaises(FileExistsError):
                r.claim(root,"01",{},True)
            with self.assertRaises(ValueError):
                r.claim(root,"01",{"changed":True},False)
            with self.assertRaisesRegex(ValueError,"launch order"):
                r.matrix(root,"02",{}, {}, True, None)

    def test_independent_link_products(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for i in r.INDEX:
                (root/("preflight-"+i)).mkdir()
                sx = root/("design-"+i)/"snax_cluster"
                files = [sx/r.identity.ELF, sx/r.identity.MODEL, sx/r.identity.TC/"work-vlt/Vtestharness__ALL.a"]
                files += [root/(d+"-"+i)/r.driver.MODEL for d in ("driver","relink")]
                for path in files:
                    path.parent.mkdir(parents=True)
                    path.write_bytes(b"same bytes")
            r.release.separate(root)
            (root/"duplicate").hardlink_to(sx/r.identity.ELF)
            with self.assertRaisesRegex(ValueError,"linked build product"):
                r.release.separate(root)

    def test_binaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            model = root/"driver-01"/r.driver.MODEL
            elf = root/"design-01/snax_cluster"/r.identity.ELF
            for path in model,elf:
                path.parent.mkdir(parents=True)
                path.write_bytes(b"original")
            digest = r.identity.digest(model)
            plan = dict(driver=dict(model_sha256=digest),hardware=dict(linked=dict(elf_sha256=digest)))
            self.assertEqual(r.binaries(root,"01",plan),(model,elf))
            for path in model,elf:
                path.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError,"binary drift"):
                    r.binaries(root,"01",plan)
                path.write_bytes(b"original")
