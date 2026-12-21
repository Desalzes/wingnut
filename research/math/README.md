# Mathematical Theory & Discovery

Wingnut studies how mathematical structure shapes the cost of computation, from abstract algorithms to physical implementation. This is a distinct research contribution lane, not a fourth scored hardware track. Computation-oriented questions are preferred, but rigorous independent pure mathematics is welcome.

## Research directions

| Area | Examples | Engineering bridge (optional) |
|---|---|---|
| Computational complexity | Circuit size/depth, time-space and communication trade-offs, lower bounds in explicit models | Architecture limits and fair baseline cost models |
| Algebra & number theory | Bilinear algorithms, polynomial identities, alternative representations, finite-field arithmetic | CAP-001 / Track 3 |
| Discrete mathematics | Boolean functions, graph decompositions, combinatorial optimization | CAP-003 / Track 1 |
| Information & probability | Compression, entropy, online algorithms and imperfect prediction | CAP-002 / Track 2 |
| Numerical mathematics & AI | Approximation error, quantization, non-matrix arithmetic, stability of iterative learning and self-improvement schemes | Low-bit or matrix-free inference research |
| Pure mathematics & foundations | Open conjectures, counterexamples, proof methods, formalization | No immediate engineering application required |

Applications are examples, not obligations. Use synthetic instances for all cryptographic workloads, follow the isolation rules in [PROJECT_CONFIG.md](../../PROJECT_CONFIG.md), and use publicly shareable work only.

## Start here

1. Pick an open item from [BACKLOG.md](BACKLOG.md), or propose your own.
2. Assign an unused `MATH-NNN` identifier in coordination with the maintainer and copy [PROBLEM_TEMPLATE.md](PROBLEM_TEMPLATE.md) to `problems/MATH-NNN-short-name/README.md`.
3. Define the question precisely, record prior work, state what would refute it, and attempt a tractable special case or counterexample before generalizing.
4. Record the result, dependencies and reproducible checks. Open a theory-only pull request for review even when an idea fails.
5. When an applicable result suggests a new architecture experiment, register a separate hypothesis under [docs/architecture-tracks.md](../../docs/architecture-tracks.md), with a matched baseline and quantitative falsification bar. Keep existing evidence receipts and capsule verification rules unchanged.

## Directory convention

```
research/math/
  README.md                  # Research charter and workflow
  BACKLOG.md                 # Open questions and status
  PROBLEM_TEMPLATE.md        # Standard research entry
  problems/
    MATH-NNN-short-name/
      README.md              # Definitions, claim, findings, status, sources
      proofs/                # Proofs or proof attempts, when applicable
      checks/                # Reproducible finite/computational checks
      counterexamples/       # Witnesses or failed approaches
```

Only create subdirectories that contain meaningful artifacts. Keep each problem self-contained; link across topics rather than duplicating proofs. Pin external sources and versioned proof environments where possible. Do not redistribute material without appropriate license or permission.

## Mathematical evidence contract

Use explicit **claim status** and **verification scope**. Suggested statuses: OPEN, CONJECTURED, PROOF_ATTEMPT, COUNTEREXAMPLE_FOUND, PROOF_REVIEWED, FORMALLY_CHECKED, REFUTED. These are descriptive labels, not a linear quality ranking.

- A proof attempt or empirical pattern does not establish a theorem.
- An exhaustive check is conclusive only for its precisely covered finite domain and assumptions. Document the executable check, inputs and exact coverage. A failed conjecture may still yield a useful corrected theorem.
- Independent review must record what was reviewed and unresolved gaps. A machine-checked proof must include the formal statement, tool/version, pinned dependencies, commands, assumptions/axioms and any admitted obligations; never label a proof complete if obligations remain.
- Performance claims require the existing experiment receipt and evidence-tier policy, separate from mathematical truth. Do not infer GPU/FPGA speedup from a reduced abstract operation count alone.
- Preserve negative results, credit authors and sources, and disclose AI assistance. Do not claim novelty without a prior-art audit.

Theory contributions do not earn leaderboard scores automatically. Capsule optimization continues through its existing isolated path. No new benchmark, reward, or mandatory proof-tool dependency is introduced by this lane.
