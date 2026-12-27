"""CAP-006 referee: map three EPFL AIGs to LUT4 networks.

Trusted maintainer code, not a submission. The shared implementation and the
AIGER inputs live in `wingnut_bench.cap006`; this file adapts them to the
referee interface in docs/referee-interface.md.
"""

from __future__ import annotations

from typing import Any, Dict

from wingnut_bench import cap006

INTERACTIVE = False
REQUIRES_ISOLATION = True
PUBLIC_SEED = 20261216


def prepare(meta: Dict[str, Any], seed_base: int) -> Dict[str, Any]:
    return {"graphs": cap006.prepare(seed_base - PUBLIC_SEED)}


def run(module: Any, instance: Dict[str, Any]) -> Dict[str, Any]:
    return cap006.run(module, instance["graphs"])


def score(instance: Dict[str, Any], output: Dict[str, Any]) -> Dict[str, Any]:
    return cap006.score(instance["graphs"], output)
