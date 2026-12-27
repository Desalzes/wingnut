"""Register the exact EXP-068 parameters in a fresh experiment registry."""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wingnut_registry import ExperimentRegistry


def register(path):
    spec = json.loads(Path(__file__).with_name("protocol.json").read_text())
    path.touch(exist_ok=False)
    keys = ("hypothesis_id", "track", "title", "baseline", "falsification_criterion")
    ExperimentRegistry(path).register_hypothesis(**{k: spec[k] for k in keys})


if __name__ == "__main__":
    register(Path(sys.argv[1]))
