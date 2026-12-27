"""Register EXP-067 in a fresh sidecar database before measuring any workload."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from wingnut_registry import ExperimentRegistry


def register(path):
    protocol = json.loads(Path(__file__).with_name("protocol.json").read_text())
    # Do not upsert an earlier run or write into Wingnut's historical registry.
    path.touch(exist_ok=False)
    registry = ExperimentRegistry(path)
    fields = ("hypothesis_id", "track", "title", "baseline", "falsification_criterion")
    registry.register_hypothesis(**{key: protocol[key] for key in fields})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="New SQLite file in an existing directory")
    register(parser.parse_args().database)
