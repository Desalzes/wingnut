# Contributing to Wingnut

Wingnut is an open-source, hypothesis-driven computational research repository spanning mathematics, algorithms, systems and computer architecture. We welcome contributions from RTL engineers, FPGA developers, compiler writers, mathematicians, and systems researchers, as well as AI-assisted engineering workflows that satisfy our verification gates.

## 1. Scientific Integrity Rules

1. **No Unsupported Novelty Claims**: Before proposing an architecture or mechanism, search IEEE/ACM, arXiv, and open-source silicon repositories (`OpenTitan`, `Chipyard/Gemmini`, `FINN`, `OpenCGRA`, `Hardcaml ZPrize`). Document prior art explicitly. Never label an existing literature mechanism as an AI discovery.
2. **Evidence Tier Separation**: Never extrapolate software benchmark timing to hardware speedup claims. Every performance statement must cite its exact `evidence_tier`:
   - `LITERATURE_CLAIM`: Cited from peer-reviewed or vendor documentation.
   - `ANALYTICAL_MODEL`: Closed-form arithmetic, bandwidth, or resource model.
   - `SOFTWARE_TRACE_SIM`: Bit-exact or event-driven software simulator (`EXP-001`..`EXP-003`).
   - `CYCLE_ACCURATE_RTL_SIM`: Verilator / CXXRTL cycle count on synthesizable RTL.
   - `SYNTHESIS_PNR_ESTIMATE`: Post-synthesis and post-place-and-route `Yosys` + `nextpnr` / `Vivado` / `OpenROAD` LUT, DSP, BRAM, and static timing (`Fmax`) report.
   - `FPGA_MEASURED`: Measured on physical FPGA hardware with wall-power or rail shunt telemetry.
   - `SILICON_MEASURED`: Measured on fabricated silicon (e.g., Tiny Tapeout or MPW die).
3. **First-Class Negative Results**: Falsified hypotheses stay in `docs/architecture-tracks.md` and `results/` with their full receipts so contributors do not repeat dead ends.
4. **Synthetic Test Vectors Only**: All cryptographic and elliptic-curve benchmarks (`Track 3`) must use deterministic, synthetic known-answer test vectors. Never commit external keys, private datasets, or proprietary vendor netlists.

## 2. Branch, Pull Request, and Verification Workflow

Substantial changes must be developed on feature branches and merged via pull requests rather than pushed directly to `main`. For architectural experiments, use the workflow below:

1. Create a topic branch (`git checkout -b exp/<track>-<short-name>` or colocated `jj new main`).
2. Register or update the target hypothesis (`H1.x`, `H2.x`, `H3.x`) in `docs/architecture-tracks.md` and `wingnut_registry` *before* tuning parameters, including an explicit quantitative falsification threshold.
3. Implement at least one **negative control** (an injected carry leak, 1-bit arithmetic fault, cache capacity bypass, or adversarial input distribution) and verify that your test harness catches it.
4. Run the automated verification suite locally:
   ```bash
   python3 -m unittest discover -s tests -v
   python3 experiments/run_all_baselines.py
   python3 -m wingnut_registry verify --root .
   ```
5. Open a pull request summarizing: (a) hypothesis tested, (b) matched baseline, (c) evidence tier, (d) quantitative result including confidence/uncertainty bounds, and (e) whether the hypothesis was supported or falsified.

### Mathematical theory contributions

Use the [math research program](research/math/README.md), [backlog](research/math/BACKLOG.md) and [problem template](research/math/PROBLEM_TEMPLATE.md). The theory lane is open to computation-focused and pure mathematics.

- State precise definitions, hypotheses, quantifiers, domain, sources and the claim under investigation.
- Distinguish conjectures, proof attempts, counterexamples, finite checks, independently reviewed arguments and machine-checked proofs. State checker versions, dependencies and replay commands where applicable.
- Preserve failed arguments; an exhaustive check over a bounded domain is not a proof of an unbounded claim. AI-generated reasoning is provisional until independently checked.
- A pure proof need not have a hardware benchmark or experimental receipt. Any empirical or performance claim still follows the existing evidence-tier, negative-control and receipt policies.
- Keep mathematical research PRs separate from scored capsule submissions and follow the same licensing, synthetic-only and AI disclosure rules.

## 3. Generative AI Disclosure Policy

In compliance with open-source grant standards (including NLnet's Generative AI Policy and Project Cairn's `refs/notes/ai` provenance tracking):
- AI-generated RTL, simulators, or scripts are permitted **only** when paired with deterministic automated tests and passing negative controls.
- Pull requests must state in their description which modules were AI-assisted and how functional equivalence and resource estimates were independently verified.
- Funding applications must be authored and reviewed directly by human maintainers.

## 4. Licensing Inbound Contributions

By submitting a pull request, you agree that your contributions are licensed under the repository's permissive open licenses (`Apache-2.0` for software/simulators/scripts, `SHL-2.1` for RTL/gateware, and `CC-BY-4.0` for documentation). Never copy code from non-commercial academic-only repositories (such as `CGRA-ME`) or proprietary vendor IP libraries.
