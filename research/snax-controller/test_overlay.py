"""Check EXP-076 staging and compare the bound RTL transcripts without synthesis."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import binding
import stage


class Overlay(unittest.TestCase):
    def test_single_hardware_change(self):
        files = stage.expected()
        for name, data in files.items():
            if Path(name).suffix not in (".sv", ".svh", ".v", ".lpf", ".csv"):
                continue
            old = (HERE.parent/name).read_bytes()
            if name == "snax-ecp5/shell.sv":
                attr = b'(* fsm_encoding = "none" *) '
                self.assertEqual(data.count(attr), 1)
                self.assertEqual(data.replace(attr, b""), old)
            else:
                self.assertEqual(data, old)

    def test_changed_declaration(self):
        raw = (stage.OLD/"shell.sv").read_bytes()
        edit = json.loads((HERE/"protocol.json").read_bytes())["synthesis_change"]
        for s in ("    bus_state_t state;", '    (* fsm_encoding = "auto" *) bus_state_t state;',
                  '    (* fsm_encoding = "none" *) job_state_t phase;'):
            with self.assertRaisesRegex(ValueError, "annotated shell"):
                stage.annotated(raw, dict(edit, declaration=s))
        with self.assertRaisesRegex(ValueError, "old shell"):
            stage.annotated(raw+b"\n", edit)

    def test_extraction(self):
        old = (stage.OLD/"evidence/synthesis.txt").read_text()
        with self.assertRaisesRegex(ValueError, "bus extraction"):
            binding.extraction(old)
        key = "Extracting FSM " + chr(96) + "\\phase' from module " + chr(96) + "\\wn_shell'."
        log = "\n".join(["Executing FSM_DETECT pass", "Found FSM state register wn_shell.phase.",
                         "Executing FSM_EXTRACT pass", key])
        binding.extraction(log)
        for bad in (log + log, log.replace(key, ""), log.replace("wn_shell.phase", "wn_shell.ready"),
                    log + "\nFound FSM state register wn_shell.state.", log+key.replace("phase","state")):
            with self.assertRaises(ValueError):
                binding.extraction(bad)

    def test_kit_and_commands(self):
        with TemporaryDirectory() as t:
            out = Path(t)/"source/research"
            out.parent.mkdir()
            manifest = stage.stage(out, True)
            self.assertEqual(len(manifest), 48)
            self.assertEqual(stage.stage(out, False), manifest)
            with self.assertRaises(FileExistsError):
                stage.stage(out, True)
            for name in ("shell.sv", "mapping.py", "binding.py", "preflight.py", "controller.json"):
                target = out/"snax-ecp5"/name
                original = target.read_bytes()
                target.write_bytes(original+b"\n")
                with self.assertRaisesRegex(ValueError, "overlay inventory"):
                    stage.stage(out, False)
                target.write_bytes(original)
            probe = """
import json, sys
from pathlib import Path
sys.path.insert(0,'.')
import mapping, placement, source
assert source.SPEC['experiment_id'] == sys.argv[1]
suite = Path('/fixed')
items = json.loads(Path(sys.argv[2]).read_bytes())['preflight']['builds']
for v, item in items.items():
    print(json.dumps(mapping.commands(suite, item['inputs'])))
    if sys.argv[1] == 'EXP-076':
        import binding
        binding.match(v, item['observations'])
        mutations = binding.earlier()['mutations']
        binding.match_controls(mutations)
        try:
            binding.match_controls(mutations[::-1])
        except ValueError as e:
            assert 'changed mutation' in str(e)
        else:
            raise AssertionError('mutation order')
        for key in ('host','internal'):
            copy = json.loads(json.dumps(item['observations']))
            copy[key]['log']='wrong'
            try:
                binding.match(v,copy)
            except ValueError as e:
                assert 'changed RTL' in str(e)
            else:
                raise AssertionError('mismatched '+key)
for seed in range(1,6):
    print(json.dumps(placement.argv(suite,seed)))
"""
            def call(root, ident):
                return subprocess.check_output([sys.executable, "-IB", "-c", probe, ident,
                                                stage.OLD/"evidence/record.json"], cwd=root)
            old = call(stage.OLD, "EXP-075")
            new = call(out/"snax-ecp5", "EXP-076")
            self.assertEqual(old, new)
            shell = out/"snax-ecp5/shell.sv"
            shell.write_bytes((stage.OLD/"shell.sv").read_bytes())
            failed = subprocess.run([sys.executable, "-IB", "campaign.py", "--help"],
                                    cwd=shell.parent, capture_output=True, text=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("wrong source:", failed.stderr)
            self.assertIn("shell.sv", failed.stderr)


if __name__ == "__main__":
    unittest.main()
