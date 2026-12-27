"""Create a fresh local registry for the preregistered SNAX input prefetch study."""

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from wingnut_registry import ExperimentRegistry


if __name__ == "__main__":
    protocol = json.loads((HERE / "protocol.json").read_text())
    database = Path(sys.argv[1])
    database.touch(exist_ok=False)
    fields = ("hypothesis_id", "track", "title", "baseline", "falsification_criterion")
    ExperimentRegistry(database).register_hypothesis(**{k: protocol[k] for k in fields})
