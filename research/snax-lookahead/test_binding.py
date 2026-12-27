"""Offline controls on the history and single-attempt contract."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import binding as b


class Binding(unittest.TestCase):
    def setUp(self):
        self.job = b.JOBS[0][0]
        self.files = b.registration()[1]["files"] | {"logs/.rtlbinary":"local"}
        self.traffic = dict(image=dict(tail=[[52793,0x80002d20],[52822,0x80002d40]],lookahead=1))
        self.result = dict(mode=0,gap=0,fault="first",error=3,traffic=self.traffic)

    def test_history(self):
        b.first_control(self.job,self.files,self.result)
        b.first_control(self.job,self.files | {"logs/.rtlbinary":"other lab"},self.result)
        for key in self.files:
            files = dict(self.files)
            files.pop(key)
            with self.subTest(key=key), self.assertRaisesRegex(ValueError,"file drift"):
                b.first_control(self.job,files,self.result)
            if key != "logs/.rtlbinary":
                with self.assertRaisesRegex(ValueError,"file drift"):
                    b.first_control(self.job,self.files | {key:"0"*64},self.result)
        with self.assertRaisesRegex(ValueError,"file drift"):
            b.first_control(self.job,self.files | {"extra":"0"*64},self.result)

    def test_wrong_observations(self):
        for field, value in (("mode",1),("gap",1),("fault","last"),("elapsed",0),("error",0)):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,"wrong historical"):
                b.first_control(self.job,self.files,self.result | {field:value})
        for edge in self.traffic["image"]["tail"]:
            for field in range(2):
                edge[field] ^= 1
                with self.assertRaisesRegex(ValueError,"historical boundary"):
                    b.first_control(self.job,self.files,self.result)
                edge[field] ^= 1

    def test_no_resumption(self):
        for path in ("plans","lookahead-plans","batch-01","batch-02",
                     "design-01/pack-started.json","design-02/pack-started.json"):
            with self.subTest(path=path), TemporaryDirectory() as name:
                root = Path(name)
                b.blank(root)
                target = root/path
                target.parent.mkdir(exist_ok=True)
                target.symlink_to(root/"missing")
                with self.assertRaisesRegex(ValueError,"existing plan or attempt"):
                    b.blank(root)

    def test_equal_policy(self):
        old = b.PARENT/"protocol.json"
        original = b.json.loads(old.read_bytes())
        spec,_ = b.registration()
        for key in ("track","baseline","tier","fixture_seed","snax_revision","spike_revision",
                    "workload_id","primary_gap","diagnostic_gaps","trials","attempts_per_build",
                    "required_builds","drain_edges","quiet_edges","converter_primary_fraction"):
            self.assertEqual(original[key],spec[key])
        self.assertEqual(original["falsification_criterion"].replace("H2.10","H2.11"),
                         spec["falsification_criterion"])
        self.assertEqual(spec["lookahead"],dict(starts=["0x80002d00","0x80002d20","0x80002d40"],
                                               last_commit_limit=1,alignment=32,width=64))
        self.assertTrue(set(b.release.sources().items()) <= set(b.sources().items()))
