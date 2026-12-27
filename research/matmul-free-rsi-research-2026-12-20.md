# Wingnut Research Proposal: MatMul-Free Language Models and Recursive Self-Improvement

**Date:** 2026-12-20  
**Status:** Research hypothesis and experimental proposal — not a demonstrated implementation  
**Target platform:** NVIDIA GeForce RTX 5060 Ti (16 GB)  
**Research areas:** Efficient language modeling, ternary arithmetic, neuromorphic computing, self-play, continual learning, evolutionary harness engineering, and recursive reasoning

## 1. Executive summary

The central hypothesis is that a compact, arithmetic-efficient language model could become a more effective research agent through a large number of inexpensive, verified experimentation and learning cycles, even if it initially has lower individual reasoning capability than a much larger model.

Instead of optimizing for the most capable one-shot response, Wingnut could investigate the relationship between **inference efficiency, exploration depth, learning efficiency, and verified recursive improvement**.

The proposed system combines:

- A MatMul-free recurrent language-model backbone with ternary weights.
- Automated generation and solving of verifiable problems.
- Evolutionary optimization of prompts, tools, memory, and agent harnesses.
- Periodic self-generated, verifier-filtered training data.
- Carefully controlled weight adaptation and self-distillation.
- Experimental recursive computation in latent space, rather than relying exclusively on textual reasoning.
- Hardware-aware optimization of the complete learning and inference pipeline.

The system should be evaluated on its ability to produce **better solutions and become more effective at improving itself under the same compute, energy, and time constraints**. Continuous improvement is a hypothesis, not an expected or guaranteed property.

## 2. Background: the MatMul-free model

The December 2026 research motivating this proposal is *Scalable MatMul-free language modeling on neuromorphic hardware*, published in Nature Computational Science. It builds on a 2024 preprint and combines arithmetic-aware model design with hardware optimized for its operations.

Sources:
- [Published paper](https://www.nature.com/articles/s43588-026-01089-4)
- [Original 2024 preprint](https://arxiv.org/abs/2406.02528)
- [Author's technical overview](https://ridgerzhu.com/research/matmul-free/)
- [University of California, Santa Cruz research announcement](https://news.ucsc.edu/?p=95118)
- [Tom's Hardware coverage](https://www.tomshardware.com/tech-industry/artificial-intelligence/researchers-develop-energy-efficient-llm-that-cuts-energy-use-96-percent-and-uses-only-2-5-watts-to-produce-100-words-per-second-approach-ditches-matrix-multiplication-for-simpler-arithmetic-without-ai-gpus)
- [Original Reddit discussion](https://www.reddit.com/r/technology/s/iBLkbZBJHV)

### 2.1 Ternary arithmetic

Traditional dense linear layers perform operations of the form:

```math
y_i = \sum_{j=1}^{n} w_{ij}x_j
```

With ternary weights:

```math
w_{ij} \in \{-1,0,+1\}
```

the inner accumulation can instead be expressed as:

```math
y_i = \sum_{j:w_{ij}=+1}x_j - \sum_{j:w_{ij}=-1}x_j
```

Conceptually, a positive weight adds an activation, a negative weight subtracts it, and a zero weight contributes nothing. Actual implementations may also require activation quantization, scaling, normalization, unpacking, and other operations. The arithmetic substitution does not guarantee lower wall-clock time on hardware designed to accelerate matrix multiplication.

### 2.2 Recurrent token mixing

The model uses a gated recurrent architecture in place of conventional softmax attention. A simplified conceptual recurrence is:

```math
h_t=f_t\odot h_{t-1}+(1-f_t)\odot\tilde{h}_t
```

where the forget gate controls retained state and the candidate state injects new information. This is an explanatory abstraction, not a complete specification of the original implementation.

The recurrence offers a different context-memory and computation profile from a Transformer KV cache. In principle, it could be explored as a substrate for iterative state refinement, but ordinary token recurrence is not the same as reasoning recursion or continual weight learning.

### 2.3 Reported results and hardware distinction

| Reported quantity | Result | Qualification |
|---|---:|---|
| Largest evaluated model | 2.7B parameters | Published experiments at the billion-parameter scale |
| Training memory reduction | Up to 61% | Optimized implementation relative to its unoptimized comparison |
| Inference memory reduction | 11.5× at 14B parameters | Optimized BitBLAS comparison, not a demonstrated 14B reasoning checkpoint |
| Neuromorphic generation throughput | 5× | Relative to the paper's edge-GPU Transformer baseline |
| Neuromorphic energy efficiency | 28× lower energy use | Relative to the stated baseline |
| Publicized low-power demonstration | Approximately 100 generated units/s at 2.5 W | Specialized neuromorphic deployment; reporting varies between tokens and words |

These figures come from the paper and university announcement. None should be assumed to apply to the RTX 5060 Ti. Nor do they establish performance parity with contemporary instruction-tuned reasoning models.

### 2.4 Available implementation and checkpoints

- [GitHub: ridgerchu/matmulfreellm](https://github.com/ridgerchu/matmulfreellm)
- [Archival software release](https://doi.org/10.5281/zenodo.22501850)
- [Model collection on Hugging Face](https://huggingface.co/collections/ridger/matmulfree-lm)

| Checkpoint | Layers | Hidden size | Reported training tokens |
|---|---:|---:|---:|
| [370M](https://huggingface.co/ridger/MMfreeLM-370M) | 24 | 1,024 | 15B |
| [1.3B](https://huggingface.co/ridger/MMfreeLM-1.3B) | 24 | 2,048 | 100B |
| [2.7B](https://huggingface.co/ridger/MMfreeLM-2.7B) | 32 | 2,560 | 100B |

The public repository describes a Transformers-compatible implementation and archival release v0.1.0, based on commit f24cfe5. Inspect checkpoint licenses, actual weight formats, and dependency compatibility separately. The source code is Apache 2.0 according to the published paper.

## 3. What recursive self-improvement means here

There are several distinct trajectories; they must not be conflated.

| Mechanism | What changes | Persistence |
|---|---|---|
| Inference-time search | Candidate solutions and reasoning paths | Within a task |
| Contextual learning | Retrieved lessons, examples, and memory | Across sessions if stored |
| Harness evolution | Prompts, tools, workflow, or search strategy | Across task runs |
| Model adaptation | Selected model weights or adapters | Across checkpoints |
| Meta-learning | The ability to make beneficial future adaptations | Across learning cycles |

A model succeeding at a problem after several retries has not necessarily demonstrated RSI. A model improving its score after supervised training has learned, but it has not necessarily improved its own capacity for learning.

A stronger experimental standard is to show that, after a learning cycle, the system produces a greater held-out improvement with a subsequent identical resource allocation, with the evaluation controlled for task difficulty and leakage.

## 4. Research methods to combine

| Method | Research link | Proposed Wingnut role |
|---|---|---|
| MetaEvolve (2026) | [Teaching LLMs to Self-Evolve](https://arxiv.org/abs/2607.21971) | Teach refinement strategies from trajectories with measurable feedback. |
| Recursive Harness Self-Improvement (2026) | [RHI](https://arxiv.org/abs/2607.15524) | Optimize the agent loop and context management using revision histories. |
| Self-Evolving Harness (2026) | [Agent as Its Own Optimizer](https://arxiv.org/abs/2609.38372) | Explore multi-task improvement with a frozen model and independent evaluations. |
| HarnessEvolve (2026) | [Learning from Reference Trajectories](https://arxiv.org/abs/2609.00829) | Compare failed runs with validated reference trajectories and guard updates against regressions. |
| Self-Distillation Policy Optimization (2026) | [Reinforcement Learning via Self-Distillation](https://arxiv.org/abs/2601.20802) | Turn verified environmental feedback into more informative learning signals. |
| Absolute Zero Reasoner (2025) | [Absolute Zero](https://arxiv.org/abs/2505.03335) | Generate and solve progressively difficult problems with independent executable verification. |
| Self-Adapting Language Models (2025) | [SEAL](https://arxiv.org/abs/2506.10943) | Study controlled, model-proposed training examples and update directives. |
| Darwin Gödel Machine (2025) | [DGM](https://arxiv.org/abs/2505.22954) | Preserve diverse candidate harness implementations and select among tested branches. |
| AlphaEvolve (2025) | [AlphaEvolve](https://arxiv.org/abs/2506.13131) | Use measurable fitness rather than subjective judgments for algorithmic search. |
| Tiny Recursive Models (2025) | [Less Is More](https://arxiv.org/abs/2510.04871) | Motivate small-network iterative latent reasoning experiments. |
| Self-Play for Long Context (2025) | [SPELL](https://arxiv.org/abs/2509.23863) | Investigate multiple roles and curriculum scheduling for continual improvement. |

The combination is a new experimental proposal, not a claim that these methods have already been validated together on MatMul-free models. Some 2026 works are preprints and should be independently reproduced before relying on their quantitative claims.

## 5. Proposed architecture

```mermaid
flowchart TD
    A[Versioned MatMul-free checkpoint] --> P[Problem proposer]
    A --> S[Solver]
    A --> C[Critic]
    P --> T[Validated task curriculum]
    T --> S
    S --> V[Independent verifier]
    C --> V
    V --> D[Verified trajectories and failure records]
    D --> H[Candidate harness revisions]
    D --> W[Controlled weight adaptation]
    H --> E[Independent held-out evaluation]
    W --> E
    E -->|Accepted after approval| A
    E -->|Rejected| R[Archive and rollback]
```

### 5.1 Model roles

- **Proposer:** Suggests tasks and candidate variants at an appropriate difficulty.
- **Solver:** Produces candidate solutions under a fixed budget.
- **Critic:** Identifies likely errors and proposes corrections, without acting as the sole source of truth.
- **Independent verifier:** Checks outcomes using property tests, symbolic or numerical verification, exact solutions, and other external ground truth.
- **Harness optimizer:** Suggests changes to the context, workflow, and tools as reviewable candidates.
- **Training controller:** Uses verified successes and informative failures to prepare controlled adaptations.
- **Promotion gate:** Independently evaluates candidates before a human-approved version becomes the new baseline.

The model may propose changes within a bounded experimental project, but the evaluation harness, permissions, resource budgets, and promotion criteria remain outside its editable environment. No experimental candidate receives authority to modify these controls.

### 5.2 Three timescales

| Loop | Indicative cadence | Goal |
|---|---|---|
| Reasoning | Seconds | Explore and correct solutions. |
| Harness optimization | Minutes to hours | Improve the way problems are handled. |
| Weight adaptation | Hours to days | Internalize verified lessons. |

These are illustrative timescales, not measured runtimes.

### 5.3 Verified tasks

Begin with problems whose answers can be independently and cheaply verified:

- Generated arithmetic and symbolic identities.
- Small deterministic programming puzzles and pure functions with hidden tests.
- Sorting, scheduling, and constrained optimization on synthetic data.
- Small formal proof exercises with an independent proof checker.
- Benign numerical and algorithmic optimization tasks with correctness oracles.

Keep evaluation tasks separate from tasks used to generate training feedback. Use problem-family splits as well as example-level splits so a model cannot succeed solely by memorizing recurring templates.

## 6. Working with an energy budget instead of only parameter count

For a generation budget of length L tokens and observed throughput r tokens/sec, an idealized number of attempts in T seconds is:

```math
N = \left\lfloor\frac{rT}{L}\right\rfloor
```

For an illustrative one-hour generation-only budget with 1,000 tokens per attempt:

| Model | Assumed throughput | Idealized attempts/hour |
|---|---:|---:|
| Conventional comparator | 30 tokens/s | 108 |
| MatMul-free experimental model | 100 tokens/s | 360 |

These are hypothetical rates, not benchmark measurements of either model on the 5060 Ti. Actual throughput includes prompt processing, batching, state management, verification, and other overhead.

If attempts have independent success probability p and a perfect verifier, the probability of at least one success in k attempts is:

```math
P(\text{at least one success})=1-(1-p)^k
```

In practice, errors are often correlated, verifier coverage is imperfect, and additional samples can be redundant. The key empirical question is whether faster sampling yields enough *distinct, correct* solutions or useful feedback to outweigh inferior per-attempt quality and additional overhead.

Measure actual end-to-end costs, rather than extrapolating a neuromorphic inference benchmark directly into desktop training efficiency.

## 7. Experimental direction: latent recursive computation

A special architectural question is whether the recurrent state can be extended to support deliberate computation before an output token is emitted.

Conceptually:

```text
Input -> initial recurrent state -> refine -> refine -> decide -> output
```

Compare this with conventional autoregressive generation where additional reasoning usually requires additional visible tokens.

Research questions:

- Does additional internal computation improve exact-answer accuracy at fixed energy?
- Can shared recurrent refinement generalize across difficulty levels?
- Does the model learn when extra computation is warranted?
- Are learned recurrent representations stable across multiple refinement steps?
- Does latent recursion simply consume more compute without improving generalization?

Start with small synthetic reasoning tasks and explicitly bounded recurrence depth. Compare parameter-matched and compute-matched baselines, including ordinary multi-sample reasoning and token-based refinement.

This requires architectural modification and appropriate training; it is not a capability implied by the base model's recurrent architecture. TRM is inspiration from a different problem setting, not proof that latent recursion will transfer to general-purpose language modeling.

## 8. Hardware and numerical research

### 8.1 RTX 5060 Ti development platform

Start with the 370M model to reduce iteration cost, establish a reproducible local baseline, then test 1.3B and 2.7B only if compatible and useful. Match the exact environment and record GPU model, driver, CUDA, PyTorch, Triton, kernel versions, and configuration.

Benchmark:

- Prefill and decode throughput.
- Latency distribution, not just average throughput.
- Peak and steady-state VRAM.
- GPU power telemetry and integrated energy, when available.
- Full-system power at the wall where practical.
- Kernel occupancy, memory traffic, unpacking costs, and launch overhead.
- Training memory and optimizer cost.
- Correctness and numerical stability after optimization.

### 8.2 Ternary packing and arithmetic

The theoretical coding minimum for three equiprobable symbols is log2(3), approximately 1.585 bits per weight. Simple physical packing can use two bits per ternary weight. Neither figure is the actual total checkpoint footprint.

At exactly two bits per weight, the hypothetical raw packed storage is:

| Parameters | Raw storage estimate |
|---|---:|
| 370M | 92.5 MB |
| 1.3B | 325 MB |
| 2.7B | 675 MB |

These estimates omit non-ternary parameters, metadata, scales, alignment, activations, runtime buffers, and training state. The pretrained checkpoints should not be assumed to be stored in this physical format.

Compare packed ternary kernels against a supported, conventional GPU inference baseline. Explore fused normalization/quantization and BitBLAS where compatible, while accounting for the fact that GPU tensor cores can make conventional matrix multiplication exceptionally efficient.

### 8.3 Training is a separate bottleneck

A low-bit inference model may still require higher-precision master weights, gradients, optimizer moments, activations, and scaling factors. A tiny inference memory requirement does not imply cheap end-to-end training.

Start with frozen-model experiments. Explore adapter-based or selective adaptation only after confirming the architecture and training code support it without invalidating the ternary inference path. If adapter layers introduce conventional matrix multiplication, account for that overhead explicitly. Compare to quantization-aware adaptation instead of claiming the same efficiency by assumption.

### 8.4 Future hardware

Intel Loihi 2 is the neuromorphic platform underlying the research demonstration. The desktop GPU is the reproducible first-stage target. Specialized accelerators, FPGA prototypes, and custom dataflow architectures could be studied later if measured kernel characteristics justify them.

The larger Wingnut opportunity is to optimize the interaction between arithmetic, memory, reasoning workload, hardware, and learning — not just achieve a high token throughput score.

## 9. Experimental program

The following is a proposed research sequence, not completed work.

| Stage | Experiment | Success criterion |
|---|---|---|
| 0 | Reproduce an upstream baseline | Stable outputs and reproducible measurements |
| 1 | Compare baseline model families | Matched tasks, context, hardware, and initial resource budgets |
| 2 | Verified multi-attempt reasoning | More correct held-out solutions per unit cost than a one-attempt control |
| 3 | Frozen harness improvements | Gains transfer to unseen tasks without evaluator changes |
| 4 | Verified learning from feedback | Updated model improves held-out performance over appropriate training controls |
| 5 | Compare recurrent reasoning variants | Extra internal computation yields measurable quality/efficiency trade-offs |
| 6 | Study learning efficiency over repeated cycles | Evidence that later improvements are not explained by leakage, additional budget, or memorization |

### Essential controls

- Unmodified MatMul-free checkpoint.
- Similarly capable modern small Transformer under matched resource constraints.
- Frozen model with static harness.
- Frozen model with equal-budget search but no harness learning.
- Standard learning from fixed verified data.
- Candidate learning loop evaluated with fixed, external metrics.

Report parameter-matched comparisons separately from initial-capability-matched comparisons. An efficient weak system may not beat a stronger model even if its throughput is substantially higher.

### Reproducibility

- Pin source commits, model revisions, dependencies, and dataset seeds.
- Store raw telemetry, benchmark traces, run metadata and artifacts.
- Keep validation and final test datasets independent.
- Avoid using final-test results to choose candidate versions.
- Report negative results, variance, and uncertainty.
- Preserve a clean baseline and candidate history.

## 10. Metrics

Tokens per second is not the primary measure of a continuously learning system.

```math
\eta_{learn}=\frac{S_{after}-S_{before}}{E_{total}}
```

where S is a defined held-out performance score and E is measured end-to-end energy, including generation, verification, and training.

Additional metrics:

- Held-out score, exact-answer accuracy, and pass@k.
- Verified task successes per GPU-hour and per kWh.
- Time and energy required to reach a fixed quality threshold.
- Learning gain per billion generated tokens.
- Retention of previously solved task families.
- Generalization to unfamiliar problem families.
- Validated improvement versus total attempted modifications.
- Variability across repeated runs and random seeds.
- Change in learning gain under equal, repeated update budgets.

For the last metric, compare learning curves under comparable starting conditions, task distributions, and budgets; otherwise apparent acceleration may result from changes in difficulty or headroom.

## 11. Principal risks and limitations

| Risk | Consequence / experimental safeguard |
|---|---|
| Weak initial reasoning capability | Greater sampling may not recover solutions the model cannot reach; test starting competence. |
| Correlated sampling errors | Many attempts add little new information; measure solution diversity. |
| Synthetic-data degeneration | Repeated self-training duplicates mistakes; require validated informative data and external test tasks. |
| Reward hacking or evaluator manipulation | Independent immutable tests, hidden cases, and separate review. |
| Catastrophic forgetting | Retention benchmarks and checkpoint rollback. |
| Overfitting the harness | Use held-out problem families and enforce independent evaluation. |
| Latent reasoning instability | Bound compute and compare against equal-cost alternatives. |
| GPU inefficiency | Packed arithmetic may lose to optimized tensor cores; measure actual kernels and end-to-end throughput. |
| Training overhead | Inference savings may be dominated by backpropagation and optimizer memory. |
| Distillation-induced thinking collapse | Monitor difficult-task accuracy and calibration, not merely shorter reasoning traces. |

Relevant recent cautionary research:
- [Self-Play Only Evolves When Self-Synthetic Pipeline Ensures Learnable Information Gain](https://arxiv.org/abs/2603.02218)
- [On-Policy Self Distillation As Automatisation: When and Why Thinking Collapses in Reasoning Models](https://arxiv.org/abs/2612.17319)

Run experiments on synthetic, benign tasks within a restricted local environment. Keep external access, evaluator configuration, resource limits, and permissions outside candidate control. Require human review before promotion or deployment of persistent changes; stop and investigate unexpected regressions or behavior.

## 12. Recommended initial investigation

The starting stack should be the upstream MatMul-free 370M checkpoint, a small deterministic benchmark suite, an independent verification system, a conventional small-model baseline, and reproducible power and throughput telemetry.

Begin by measuring baseline inference. Evaluate whether extra low-cost attempts and externally managed harness refinements actually improve verified results. Then assess whether verified training examples lead to persistent learning without damaging previously demonstrated capabilities. Only after establishing these separate effects should the more experimental latent-recursion direction and repeated model adaptation be investigated.

The overarching question is:

> Can arithmetic-efficient small recurrent language models produce greater independently verified learning and problem-solving gains per unit of time and energy than conventional models, when evaluated under the same constraints?

If this is supported, a second question becomes meaningful:

> Does a system's ability to benefit from subsequent, equally budgeted learning cycles itself improve, without sacrificing generalization or evaluation integrity?

## 13. Conclusion

The most compelling opportunity is not the headline power figure by itself. It is the possibility of treating inexpensive model inference as a resource for verified exploration, and using those results to study the economics of continual learning.

A model need not outperform a much larger model at every task to be useful in this setting. It needs to produce sufficiently valuable, diverse, and verifiable work relative to the combined cost of generating, checking, and learning from it.

The approach remains speculative. The published MatMul-free work establishes an efficient architecture under particular experimental conditions; the RSI literature establishes distinct techniques under separate conditions. Their combination, its performance on the RTX 5060 Ti, and the existence of sustained recursive improvements must all be demonstrated experimentally.


