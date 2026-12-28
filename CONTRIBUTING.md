# Contributing to Wingnut

Thanks for looking. Most contributions are one of two kinds:

- **A capsule improvement**: a better `capsules/CAP-xxx/submission.py` that beats the recorded champion score. This is the usual first PR. See the worked example: [docs/worked-example-capsule-pr.md](docs/worked-example-capsule-pr.md).
- **Everything else**: a bug report, a verifier bug, docs, a new experiment or RTL. Open an issue first so we can agree on the shape before you write code.

New here? Look for issues labelled [`good first issue`](https://github.com/Desalzes/wingnut/labels/good%20first%20issue).

## Setup

Use Python 3.11 or newer on Linux x86_64 or aarch64 with kernel isolation for verified scores. The capsules use only the standard library.

```bash
git clone https://github.com/Desalzes/wingnut && cd wingnut
python3 -m unittest discover -s tests
python3 -m wingnut_bench evaluate --all --strict
```

RTL and synthesis work also needs Yosys, nextpnr and Verilator at pinned versions; you only need them if you touch that area. See `REPRODUCIBILITY.md`.

## A capsule PR in five steps

CAP-001, CAP-002 and CAP-003 accept submissions. [CAP-006 (#65)](https://github.com/Desalzes/wingnut/issues/65) is closed to submissions until maintainers explicitly open it. A registered baseline or leaderboard entry alone does not open a challenge.

Fetch the project's main branch with `git fetch origin refs/heads/main`. If `origin` points to your fork, use the project remote instead. Stop on a fetch error. Before any other fetch, record the commit with `base=$(git rev-parse --verify 'FETCH_HEAD^{commit}')`.

Step 1 assumes `origin/main` resolves to that commit. If it differs or is unavailable, use `"$base"` in its place as in the [worked example](docs/worked-example-capsule-pr.md). Replace `<your-handle>` including the angle brackets.

1. Branch from main: `git switch -c feat/cap-003-<your-handle> origin/main`.
2. Edit **only** `capsules/CAP-xxx/submission.py` (the capsule's `referee.py` is its grader, maintainer-owned, see [docs/referee-interface.md](docs/referee-interface.md)). Stdlib imports only, at most 250 non-blank, non-comment lines, deterministic, under 5 seconds.
3. Score it: `python3 -m wingnut_bench evaluate CAP-xxx`. You need `"status": "VERIFIED_IMPROVEMENT"`, which means at least 2% better than `champion_score` in `capsule.json`.
4. For CAP-002 and CAP-003, compare the final candidate with the PR base at offsets 1 and 77. The [paired check](docs/capsule-scorecard.md) must succeed and each offset must improve by at least 2%. CAP-001 uses algebraic verification and has no offset rows.
5. Follow the [scorecard guide](docs/capsule-scorecard.md) to fill in the PR template. Include the method, base commit, measured scores and any AI assistance.

## What CI checks on PRs targeting main

The required `deterministic-gate` job runs the following checks.

- Rejects changes that mix submission paths with other files. Keep your PR to one target.
- Runs the unit tests and negative controls, then verifies the experiment registry.
- Re-scores registered capsules under containment with `evaluate --all --strict`.
- Compares the capsules in the [paired gate](docs/capsule-scorecard.md#check-the-paired-rows) against the PR base at offsets 1 and 77. Do not tune to these instances.
- Requires each changed CAP-001, CAP-002 or CAP-003 submission to beat both its recorded champion and the PR base by at least 2% on the public instance. Comment-only and clean-up edits fail this check, so ask a maintainer first.

If a step fails, check its log and the [workflow commands](.github/workflows/verify-capsules.yml). A first CI run from a new contributor may need maintainer approval.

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
7. **Run the full suite.** Follow the [disposable clone instructions](REPRODUCIBILITY.md#check-the-committed-receipts) for the commit you plan to submit. Verify the checked-in receipts, run the tests, regenerate baselines and verify the new receipts. Running regeneration in your working checkout would delete your registry, including local registrations from step 3, and overwrite result JSON files.

The PR then states the hypothesis, the matched baseline, the evidence tier, the result with its uncertainty, and whether the hypothesis held.

## AI-assisted work

AI-generated code is welcome when it comes with deterministic tests and passing negative controls. Say in the PR which parts were AI-assisted and how you checked them. Funding applications are written and reviewed by human maintainers.

## Licensing

By opening a PR you license your contribution under the repository's licenses: `Apache-2.0` for software, simulators and scripts, `SHL-2.1` for RTL and gateware, `CC-BY-4.0` for documentation. `LICENSING.md` says which licence covers which path, and the full text of each one is in `LICENSES/`. Do not copy code from academic-only repositories (such as `CGRA-ME`) or proprietary vendor IP.

Wingnut is an open benchmark. There are currently no points or bounties.
