# Wingnut

## Get more computing power out of the hardware you already own.

When an AI model outgrows your graphics card, can smarter software save you an upgrade? When a circuit outgrows a chip, can a better design make it fit?

**Wingnut is an open-source R&D lab working to make computing more affordable.** We turn questions like these into public engineering challenges. Anyone can try a solution, check it against the same test and build on the best published work.

[**Try a challenge**](#try-a-challenge) · [**See the records**](LEADERBOARD.md) · [**Bring us a problem**](#bring-us-a-problem)

## Where to start

| Area | What you can do |
| --- | --- |
| [Research](research/README.md#research) | Reproduce an experiment or challenge a result. |
| [Contributions](research/README.md#contributions) | Help another open-source project resolve a specific engineering question. |
| [Products](research/README.md#products) | Follow the development of practical tools for deciding when to upgrade a PC. |

## How Wingnut works

**Research** starts with a cost someone wants to cut. **Challenges** give the community a way to compare ideas. **Lab testing** is the next step for promising designs, where we check whether a better score translates into savings on real hardware.

We publish the methods and results so other teams can repeat the work. [Our proposed partnership model](docs/business-model.md) gives companies a way to support a specific study while keeping the findings open.

## What if your GPU spent less time waiting?

Large AI models can spend precious time waiting for data to move from storage into GPU memory. One Wingnut challenge asks which parts of a model to load before they're needed, and which to keep close.

> **34.7% lower simulated cost per token.** Three scheduling improvements brought the [benchmark score](results/leaderboard.json) from 14.3838 to 9.3934 weighted, penalized milliseconds per token. The latest design limits speculative SSD reads to leave room for unexpected requests. How much time would that save on a consumer GPU?

[Explore the scheduler](capsules/CAP-002) · [Read the proposed hardware study](docs/business-model.md)

## Try a challenge

Each challenge, or **capsule**, comes with working code, a test and a public record. Change one Python file and see how your idea compares. You can start without a GPU or an FPGA.

| Pick a problem | What you control | How we check it |
| --- | --- | --- |
| [**Local AI** · CAP-002](capsules/CAP-002) | Choose what to move between SSD, system memory and GPU memory. | Simulate three usage patterns under fixed memory limits and test on unseen cases. |
| [**Circuit design** · CAP-003](capsules/CAP-003) | Build the same logic with fewer components and fewer layers. | Check all 65,536 input combinations and test the approach on other circuits. |
| [**Arithmetic hardware** · CAP-001](capsules/CAP-001) | Multiply large numbers using the small multipliers on an affordable FPGA. | Check the algebra for every input and verify that each operation fits the hardware. |

### Run your first benchmark

Python 3.11 or newer. The capsules use the standard library only, so there is nothing to install.

```bash
git clone https://github.com/Desalzes/wingnut && cd wingnut
python3 -m wingnut_bench evaluate --all      # score every capsule
python3 -m wingnut_bench evaluate CAP-003    # or just one
```

> **Platform: scoring is enforced only on Linux (x86_64 and aarch64).** `wingnut_bench` runs every submission in a separate process under a kernel syscall filter, and that filter exists only on Linux. On macOS, Windows or any other platform `evaluate` refuses to run and tells you why. To score a file **you wrote yourself** there, set `WINGNUT_UNSAFE_NO_SANDBOX=1`: the submission then runs inside the scorer's own process with only the static check in front of it, every result carries `"containment": {"enforced": false}` and a status starting `UNSANDBOXED_`, and it is **not a verified result**. Never set it for code you did not write. Pull requests are scored by CI on Linux regardless.

### Work with an AI agent

Open your coding agent in the repo root and tell it: *"Read `AGENTS.md` and optimize `CAP-002`."* [`AGENTS.md`](AGENTS.md) has a copy-paste prompt for each capsule and the rules a submission must follow.

### Beat a record

Open a pull request when your submission beats the record by at least 2%. Where a challenge has hidden tests, the improvement must hold there too. [`docs/worked-example-capsule-pr.md`](docs/worked-example-capsule-pr.md) walks through one from start to finish, and [`CONTRIBUTING.md`](CONTRIBUTING.md) lists what CI checks. Every merged record is logged in `results/leaderboard.json` and credited on [`LEADERBOARD.md`](LEADERBOARD.md) with your GitHub handle. Research findings and referee fixes are credited there separately.

Participation is free. Contributors earn public credit. There are currently no cash prizes or funding commitments.

## Bring us a problem

**Building software or hardware?** Tell us what costs too much, what you use today and what result would change your decision. A good starting point is a workload others can share and a limit they can measure, such as memory, latency or chip area.

**Interested in supporting a study?** We're exploring sponsored challenges and equipment loans. A partner could help fund a comparison on real hardware. The test, code and findings would stay public, even when the original idea falls short.

[Propose a challenge](https://github.com/Desalzes/wingnut/issues/new?template=capsule-proposal.yml) · [Explore the proposed partnership model](docs/business-model.md) · [Report a scoring problem](https://github.com/Desalzes/wingnut/issues/new?template=bug-verifier.yml)

## The research notebook

Behind the capsules is the research that produced them, including the ideas that failed:

- `EXP-001`: Falsified `8:1` crossbar LUT4 CGRA overlays (`0.76x` SWAR efficiency) while confirming compile-time bitstream specialization (`6.08x` SWAR on streaming batches).
- `EXP-002`: Falsified single-queue MTP prefetching against a `>= 30%` stall-reduction bar (`19.51%` achieved due to cold-NVMe floor and mispredicted PCIe pollution), motivating `CAP-002`.
- `EXP-003`: Proved projective Jacobian walks fail pseudorandom Z-invariance and showed a `B=256` FPGA BRAM ring + Bernstein-Yang `divsteps` cuts `secp256k1` field multiplies per step by `5.18x` vs. GPU `B=8`.

Where to read more:

- **What was found and why it matters**: [`EXECUTIVE_SUMMARY.md`](EXECUTIVE_SUMMARY.md) and [`docs/first-experiments.md`](docs/first-experiments.md).
- **The hypotheses, including the falsified ones**: [`docs/architecture-tracks.md`](docs/architecture-tracks.md), [`docs/foundational-research.md`](docs/foundational-research.md) and [`docs/shared-architecture.md`](docs/shared-architecture.md).
- **How claims are checked and reproduced**: [`REPRODUCIBILITY.md`](REPRODUCIBILITY.md), [`docs/ai-research-methodology.md`](docs/ai-research-methodology.md), [`docs/experimental-platform.md`](docs/experimental-platform.md) and [`docs/cost-model-validation.md`](docs/cost-model-validation.md).
- **If you are a model asked to reason about the research** (not to improve a capsule): [`docs/for-research-agents.md`](docs/for-research-agents.md).
- **Roadmap and funding**: [`docs/90-day-roadmap.md`](docs/90-day-roadmap.md) and [`docs/funding-strategy.md`](docs/funding-strategy.md).

[Verify the checked-in receipts in a disposable local clone](REPRODUCIBILITY.md#check-the-committed-receipts) before rerunning baselines. **Regeneration deletes the local registry and replaces result JSON files.** Keep it out of any checkout that holds your work.

## Related projects

Linked to `https://github.com/Desalzes/Calc_Theory/issues/8`, `https://github.com/Desalzes/config-control-center/issues/13`, and `https://github.com/Desalzes/semaev-s3-zero-count`.

## Licensing

`Apache-2.0` (software/simulators), `Solderpad Hardware License v2.1` (RTL/gateware), `CC-BY-4.0` (documentation). `LICENSING.md` maps licences to paths; full texts are in `LICENSES/`.
