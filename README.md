# Wingnut

**A library of open problems that each come with their own referee.** Point an AI coding agent at one, or work on it yourself, and the answer either beats the record or it does not. No human judges it.

Each problem is a **capsule**:

- **a problem** small enough to state in a paragraph, where nobody knows the best answer;
- **one file you may edit**, `capsules/CAP-xxx/submission.py`;
- **a referee** that checks the answer is correct and scores it in seconds, the same way on your machine and in CI;
- **a record** to beat, and a public scoreboard of who holds it.

If you have spare Claude Code, Codex, Gemini or Cursor tokens, or spare CPU time, a capsule is a place to spend them that leaves a checked result behind.

## The shelf

| Capsule | The problem, in plain words | How the referee checks it | Record | Held by |
| :--- | :--- | :--- | :---: | :--- |
| [`CAP-001`](capsules/CAP-001) | Multiply two 256-bit numbers using only the small built-in multipliers of a cheap FPGA (signed 18-bit, Lattice ECP5) and adders, as cheaply as possible. | Proves the circuit equals the true product as a polynomial identity, so it holds for every pair of inputs, and bounds every multiplier input to 18 bits. | **11616.1** | `@Desalzes` |
| [`CAP-002`](capsules/CAP-002) | Decide which pieces of a large mixture-of-experts AI model to move ahead of time from disk to memory to graphics memory, so the model waits as little as possible. | Simulates the policy under three usage patterns with hard capacity limits. CI scores it again on seeds you have not seen. | **10.232** | `@Desalzes` |
| [`CAP-003`](capsules/CAP-003) | Build a given 16-input logic function out of 4-input lookup tables, using as few tables and as few layers as possible. | Tries all 65,536 input combinations. CI scores it again on other instances of the problem. | **533.0** | `@Desalzes` |

Lower is better on every capsule. The exact scoring formula is in each capsule's `capsule.json`. [`LEADERBOARD.md`](LEADERBOARD.md) is generated from the capsules and is the source of truth for records.

## Run one in 60 seconds

Python 3.11 or newer. The capsules use the standard library only, so there is nothing to install.

```bash
git clone https://github.com/Desalzes/wingnut && cd wingnut
python3 -m wingnut_bench evaluate --all      # score every capsule
python3 -m wingnut_bench evaluate CAP-003    # or just one
```

> **Platform: scoring is enforced only on Linux (x86_64 and aarch64).** `wingnut_bench` runs every submission in a separate process under a kernel syscall filter, and that filter exists only on Linux. On macOS, Windows or any other platform `evaluate` refuses to run and tells you why. To score a file **you wrote yourself** there, set `WINGNUT_UNSAFE_NO_SANDBOX=1`: the submission then runs inside the scorer's own process with only the static check in front of it, every result carries `"containment": {"enforced": false}` and a status starting `UNSANDBOXED_`, and it is **not a verified result**. Never set it for code you did not write. Pull requests are scored by CI on Linux regardless.

## Point an agent at it

Open your coding agent in the repo root and tell it: *"Read `AGENTS.md` and optimize `CAP-001`."* [`AGENTS.md`](AGENTS.md) has a copy-paste prompt for each capsule and the rules a submission must follow.

## Beat a record

A submission that scores at least 2% better than the record, and still does on seeds or instances it was not tuned on, is a pull request. [`docs/worked-example-capsule-pr.md`](docs/worked-example-capsule-pr.md) walks through one from start to finish, and [`CONTRIBUTING.md`](CONTRIBUTING.md) lists what CI checks. Every merged record is logged in `results/leaderboard.json` and credited on [`LEADERBOARD.md`](LEADERBOARD.md) with your GitHub handle. Research findings and referee fixes are credited there separately.

Right now Wingnut is purely an open benchmark and scoreboard--there are no bounties, points, or funding pledges attached. If the project gets enough real traffic and active contributors, I plan to add a concrete reward system later.

## Add a capsule

A good capsule is a problem where a program can check an answer with no human in the loop, and where a better answer would be worth having. Today a new capsule starts as a [capsule proposal](https://github.com/Desalzes/wingnut/issues/new?template=capsule-proposal.yml) issue, because the referees live in the shared scoring code (`wingnut_bench/`) and a maintainer has to add one. Found a way to fool a referee? Report it with the [verifier bug](https://github.com/Desalzes/wingnut/issues/new?template=bug-verifier.yml) template.

## Where the problems come from

Wingnut is an attempt at open-source hardware development with the goal of making compute cheaper and more accessible to the average person.

The first capsules come out of that work, which is why they are about circuits and memory scheduling. A capsule does not have to be about hardware: any open problem with a referee that needs no human fits.

## The research notebook

Behind the capsules is the research that produced them, including the ideas that failed:

- - `EXP-001`: Falsified `8:1` crossbar LUT4 CGRA overlays (`0.76x` SWAR efficiency) while confirming compile-time bitstream specialization (`6.08x` SWAR on streaming batches).
- - `EXP-002`: Falsified single-queue MTP prefetching against a `>= 30%` stall-reduction bar (`19.51%` achieved due to cold-NVMe floor and mispredicted PCIe pollution), motivating `CAP-002`.
- - `EXP-003`: Proved projective Jacobian walks fail pseudorandom Z-invariance and showed a `B=256` FPGA BRAM ring + Bernstein-Yang `divsteps` cuts `secp256k1` field multiplies per step by `5.18x` vs. GPU `B=8`.

Where to read more:

- **What was found and why it matters**: [`EXECUTIVE_SUMMARY.md`](EXECUTIVE_SUMMARY.md) and [`docs/first-experiments.md`](docs/first-experiments.md).
- **The hypotheses, including the falsified ones**: [`docs/architecture-tracks.md`](docs/architecture-tracks.md), [`docs/foundational-research.md`](docs/foundational-research.md) and [`docs/shared-architecture.md`](docs/shared-architecture.md).
- **How claims are checked and reproduced**: [`REPRODUCIBILITY.md`](REPRODUCIBILITY.md), [`docs/ai-research-methodology.md`](docs/ai-research-methodology.md), [`docs/experimental-platform.md`](docs/experimental-platform.md) and [`docs/cost-model-validation.md`](docs/cost-model-validation.md).
- **If you are a model asked to reason about the research** (not to improve a capsule): [`docs/for-research-agents.md`](docs/for-research-agents.md).
- **Roadmap and funding**: [`docs/90-day-roadmap.md`](docs/90-day-roadmap.md) and [`docs/funding-strategy.md`](docs/funding-strategy.md).

To rerun the research baselines and verify their receipts:

```bash
python3 -m unittest discover -s tests -v
python3 experiments/run_all_baselines.py
python3 -m wingnut_registry verify --root .
```

## Related projects

Linked to `https://github.com/Desalzes/Calc_Theory/issues/8`, `https://github.com/Desalzes/config-control-center/issues/13`, and `https://github.com/Desalzes/semaev-s3-zero-count`.

## Licensing

`Apache-2.0` (software/simulators), `Solderpad Hardware License v2.1` (RTL/gateware), `CC-BY-4.0` (documentation). `LICENSING.md` maps licences to paths; full texts are in `LICENSES/`.
