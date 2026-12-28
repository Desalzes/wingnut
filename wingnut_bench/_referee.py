"""Load a capsule's referee module and check it has the standard interface.

A referee (`capsules/CAP-xxx/referee.py`) is trusted maintainer code. The parent
loads it to prepare and score; the worker loads it, before the kernel filter is
installed, to call `run` on the submission. See `runner.py` for the contract.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any


def load_referee_module(ref_path: Path, module_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(module_name, str(ref_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load referee spec from {ref_path}")
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve annotations through sys.modules while the class is created.
    # Drop the entry afterwards so a submission cannot look the grader up there.
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(module_name, None)
    interactive = getattr(module, "INTERACTIVE", None)
    if not isinstance(interactive, bool):
        raise RuntimeError(f"{ref_path}: referee must define INTERACTIVE as True or False")
    needed = ["prepare", "run"] + ([] if interactive else ["score"])
    for name in needed:
        if not callable(getattr(module, name, None)):
            raise RuntimeError(f"{ref_path}: referee must define {name}()")
    return module
