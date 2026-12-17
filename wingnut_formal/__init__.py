# SPDX-License-Identifier: Apache-2.0
"""Wingnut Verified Hardware Kernel (`wingnut_formal`): Lean 4.37+ & Amaranth/Yosys/Z3 gates.

The Layer 2 runner imports Amaranth at module scope, which is an optional dependency: the
static `trust_gate` checks and the stdlib capsules must stay importable without it. Runner
symbols are therefore resolved lazily, so `from wingnut_formal.trust_gate import ...` works
on a bare Python 3.11+ stdlib install and the tests skip instead of erroring.
"""

from typing import Any

__all__ = [
    "evaluate_all_formal_capsules",
    "evaluate_formal_capsule",
    "verify_seed_suite",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from . import runner

        return getattr(runner, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(list(globals()) + __all__)
