"""Create one preregistration in a new local SQLite registry."""

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from wingnut_registry import ExperimentRegistry


if __name__ == "__main__":
    spec = json.loads((HERE / "protocol.json").read_bytes())
    db = Path(sys.argv[1])
    db.touch(exist_ok=False)
    fields = ("hypothesis_id", "track", "title", "baseline", "falsification_criterion")
    ExperimentRegistry(db).register_hypothesis(**{key: spec[key] for key in fields})
