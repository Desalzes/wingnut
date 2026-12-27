"""Integration contract and interruption tests, all without a model."""

from pathlib import Path
import inspect
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import replicate as r
import trial


class Replication(unittest.TestCase):
    def test_only_bus_reader_changes(self):
        old = inspect.getsource(trial.check)
        self.assertEqual(old.count("packio.external("),1)
        self.assertEqual(inspect.getsource(r.observation.check),
                         old.replace("packio.external(","image_bus.external("))
        for name in ("elf","shutdown","ports","controls","drain_job","tile","memory","retirement",
                     "handoff","partition","readout","execution","observe","require","packio"):
            self.assertIs(getattr(r.observation,name),getattr(trial,name))

    def test_first_error_consumes_attempt(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/"design-01").mkdir()
            plan = dict(sources=r.binding.sources())
            with patch.object(r,"record",side_effect=ValueError("observation failed")) as log:
                with self.assertRaisesRegex(ValueError,"observation failed"):
                    r.matrix(root,"01",plan,{},True,None)
                log.assert_called_once_with(root,"01",plan,r.JOBS[0],True)
                with self.assertRaises(FileExistsError):
                    r.matrix(root,"01",plan,{},True,None)
                self.assertEqual(log.call_count,1)
            self.assertTrue((root/"design-01/pack-started.json").is_file())
            self.assertFalse((root/"batch-02").exists())

    def test_second_requires_read_only_first(self):
        # Only the synthetic lab binding and matrix boundary are substituted.
        plans = {"01":{},"02":{}}
        with TemporaryDirectory() as tmp, patch.object(r.binding,"bind",return_value=(plans,{})), \
                patch.object(r,"matrix",side_effect=ValueError("prior failure")) as log:
            root = Path(tmp).resolve()
            with self.assertRaisesRegex(ValueError,"prior failure"):
                r.campaign("second",root)
            log.assert_called_once_with(root,"01",{}, {},False,None)

    def test_only_verify_can_decide(self):
        plans = {"01":{},"02":{}}
        labs = {i:{job[0]:{} for job in r.JOBS} for i in plans}
        for action, calls in (("first",[("01",True)]),("second",[("01",False),("02",True)])):
            with TemporaryDirectory() as tmp, patch.object(r.binding,"bind",return_value=(plans,{})), \
                    patch.object(r,"matrix",side_effect=[labs[i] for i,_ in calls]) as log:
                result = r.campaign(action,Path(tmp))
                self.assertEqual([(t.args[1],t.args[4]) for t in log.call_args_list],calls)
                self.assertEqual(result,dict(verified=calls[-1][0],jobs=24))
