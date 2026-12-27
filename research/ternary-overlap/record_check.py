"""Verify the published EXP-069 record before recomputing the decision."""

import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import measure

ROOT = HERE.parents[1]
RECEIPT = ROOT / "results/exp069_ternary_overlap_receipt.json"
RECEIPT_SHA256 = "689dfdb0b35b13f4d506460a899f18e4b062531264ad25b74f72221c088af06a"


def validate(data):
    # Check an immutable record before opening any path. Restrict artifact reads to
    # the two study directories even when examining an unfamiliar checkout.
    measure.same(hashlib.sha256(data).hexdigest(), RECEIPT_SHA256, "receipt")
    record = json.loads(data, object_pairs_hook=measure.impl.unique)
    seen = set()
    for entry in record["artifacts"]:
        rel = entry["path"]
        path = (ROOT / rel).resolve(strict=True)
        measure.require(path not in seen and path == ROOT / rel and not Path(rel).is_absolute() and
                        any(path.is_relative_to(scope) for scope in (HERE, measure.PRIOR)),
                        "unexpected artifact")
        seen.add(path)
        measure.same(entry, dict(path=rel, bytes=path.stat().st_size,
                                 sha256=measure.flow.sha(path)), "artifact " + rel)
    measure.same(len(seen), 28, "artifact count")
    for key in ("hypothesis_id", "experiment_id", "track"):
        measure.same(record[key], measure.SPEC[key], key)
    measure.same(record["evidence_tier"], "SYNTHESIS_PNR_ESTIMATE", "evidence tier")
    measure.same(record["environment"]["deterministic_seed"], measure.SPEC["fixture_seed"], "fixture seed")
    result = measure.verify()
    for role, name in [("baseline", "tree"), ("candidate", "pairs")]:
        measure.same(record["metrics"][role], result["designs"][name], name)
    params = record["matched_baseline"]["parameters"]
    for key in ("target", "seeds", "stall_seeds", "ebram_cost"):
        measure.same(params[key], measure.SPEC[key], key)
    verdict = record["falsification_evaluation"]
    measure.same(verdict["criterion"], measure.SPEC["falsification_criterion"], "criterion")
    measure.same(verdict["outcome"], result["outcome"], "outcome")
    return result


if __name__ == "__main__":
    print(json.dumps(validate(RECEIPT.read_bytes()), sort_keys=True, indent=2))
