# Licensing map

`LICENSE` at the repository root is the unmodified Apache License 2.0 text, so
GitHub and SPDX tooling detect it. This file says which license covers which
part of the tree. A file's own SPDX header, where present, takes precedence.

| Path | License | Text |
| :--- | :--- | :--- |
| `wingnut_bench/`, `wingnut_registry/`, `capsules/`, `experiments/`, `scripts/`, `tests/`, `schemas/`, `results/` | `Apache-2.0` | [`../LICENSE`](../LICENSE) |
| `wingnut_formal/` (Lean library, trust gate, runner) and `formal_capsules/` | `Apache-2.0` | [`../LICENSE`](../LICENSE) |
| `rtl/` and `wingnut_formal/rtl_lib/` (synthesizable hardware descriptions) | `SHL-2.1` (Solderpad Hardware License v2.1, an Apache-2.0 wraparound for hardware) | [`SHL-2.1.txt`](SHL-2.1.txt) |
| `docs/` and the top-level prose documents (`README.md`, `CHARTER.md`, `EXECUTIVE_SUMMARY.md`, ...) | `CC-BY-4.0` | [`CC-BY-4.0.txt`](CC-BY-4.0.txt) |

Directories listed here before they exist (`wingnut_formal/`, `formal_capsules/`,
`rtl/`) take the listed license when they land.

Third-party benchmark data keeps its own license next to the data.

Copyright 2026 Wingnut Contributors.
