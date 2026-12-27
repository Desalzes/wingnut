# Contributing to Wingnut

Thanks for looking. Most contributions are one of two kinds:

- **A capsule improvement**: a better `capsules/CAP-xxx/submission.py` that beats the recorded champion score. This is the usual first PR. See the worked example: [docs/worked-example-capsule-pr.md](docs/worked-example-capsule-pr.md).
- **Everything else**: a bug report, a verifier bug, docs, a new experiment or RTL. Open an issue first so we can agree on the shape before you write code.

New here? Look for issues labelled [`good first issue`](https://github.com/Desalzes/wingnut/labels/good%20first%20issue).

## Setup

Python 3.11 or newer. The capsules need nothing outside the standard library.

```bash
git clone https://github.com/Desalzes/wingnut && cd wingnut
python3 -m unittest discover -s tests
python3 -m wingnut_bench evaluate --all
```

RTL and synthesis work also needs Yosys, nextpnr and Verilator at pinned versions; you only need them if you touch that area. See `REPRODUCIBILITY.md`.

## A capsule PR in five steps

1. Branch from main: `git switch -c feat/cap-003-<your-handle> origin/main`.
2. Edit **only** `capsules/CAP-xxx/submission.py` (the capsule's `referee.py` is its grader, maintainer-owned, see [docs/referee-interface.md](docs/referee-interface.md)). Stdlib imports only, at most 250 non-blank, non-comment lines, deterministic, under 5 seconds.
3. Score it: `python3 -m wingnut_bench evaluate CAP-xxx`. You need `"status": "VERIFIED_IMPROVEMENT"`, which means at least 2% better than `champion_score` in `capsule.json`.
4. For CAP-002 and CAP-003, compare the final candidate to the same base on both published offsets. Each must improve by at least 2%. CAP-001 uses algebraic verification and has no offset rows.
   `python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77`
5. Follow the [scorecard guide](docs/capsule-scorecard.md) to fill in the PR template. Include the method, base commit, measured scores and any AI assistance.

## What CI checks on every PR

The `deterministic-gate` check must pass before anything merges. It:

- refuses a capsule PR that changes any file other than that capsule's `submission.py`;
- runs the unit tests and negative controls;
- re-scores every capsule under the static sandbox;
- compares CAP-002 and CAP-003 with the PR base on the same two published offsets. Do not tune to these instances.

If it fails, the log names the step, and you can run each step locally with the commands above. A maintainer has to approve the first CI run from a new contributor; that is a GitHub safety setting, not a judgement on your PR.

## What to expect from us

A maintainer replies to every new PR and issue within two days, even if the reply is just "thanks, one small ask". If a week passes with no answer, comment on the PR to ping us.

## Rules for research and RTL changes

These apply when a change makes a claim about hardware or performance, not to a capsule submission.

1. **Prior art first.** Search IEEE/ACM, arXiv and open-source silicon (`OpenTitan`, `Chipyard/Gemmini`, `FINN`, `OpenCGRA`, `Hardcaml ZPrize`) and cite what you find. Never present a known mechanism as new.
2. **State the evidence tier.** Every performance claim names one: `LITERATURE_CLAIM`, `ANALYTICAL_MODEL`, `SOFTWARE_TRACE_SIM`, `CYCLE_ACCURATE_RTL_SIM`, `SYNTHESIS_PNR_ESTIMATE`, `FPGA_MEASURED` or `SILICON_MEASURED`. Never turn software timing into a hardware speedup claim.
3. **Register before tuning.** Add or update the hypothesis (`H1.x`, `H2.x`, `H3.x`) in `docs/architecture-tracks.md` and `wingnut_registry`, with a numeric threshold that would falsify it, before tuning parameters.
4. **Add a negative control.** Inject a fault the harness should catch (a carry leak, a 1-bit arithmetic error, a capacity bypass, an adversarial input) and show that it does.
5. **Negative results stay.** A falsified hypothesis keeps its receipts in `docs/architecture-tracks.md` and `results/`.
6. **Synthetic test vectors only.** Never commit real keys, private datasets or proprietary vendor netlists.
7. **Run the full suite:** `python3 -m unittest discover -s tests -v`, `python3 experiments/run_all_baselines.py`, `python3 -m wingnut_registry verify --root .`

The PR then states the hypothesis, the matched baseline, the evidence tier, the result with its uncertainty, and whether the hypothesis held.

## AI-assisted work

AI-generated code is welcome when it comes with deterministic tests and passing negative controls. Say in the PR which parts were AI-assisted and how you checked them. Funding applications are written and reviewed by human maintainers.

## Licensing

By opening a PR you license your contribution under the repository's licenses: `Apache-2.0` for software, simulators and scripts, `SHL-2.1` for RTL and gateware, `CC-BY-4.0` for documentation. `LICENSING.md` says which licence covers which path, and the full text of each one is in `LICENSES/`. Do not copy code from academic-only repositories (such as `CGRA-ME`) or proprietary vendor IP.

Wingnut is an open benchmark. There are currently no points or bounties.
