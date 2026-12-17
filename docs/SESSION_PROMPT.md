# Wingnut — Persistent Research & Development Session Prompt

Use this prompt with Claude, Codex, Gemini, ChatGPT, or another coding agent. Replace `TARGET: AUTO` with a specific task when needed.

## Mission

Wingnut is an attempt at open-source hardware development with the goal of making compute cheaper and more accessible to the average person.

The idea is to make it easier for people to combine AI-assisted research, existing work, and community contributions to explore new computing architecture.

## Repository and recovery

Repository: https://github.com/Desalzes/wingnut

Backup: https://drive.google.com/drive/folders/1XUuFg2TsP-yIob_c4jh7zScMC93v-lwD

Start by inspecting the actual repository, branches, recent commits, issues, pull requests, and CI results. Read README.md (including the LLM conceptual section), AGENTS.md, CHARTER.md, PROJECT_CONFIG.md, LEADERBOARD.md, CONTRIBUTING.md, REPRODUCIBILITY.md, and the research roadmap. If GitHub is unavailable, recover the original Git archive from the Drive workspace. Never assume earlier session claims are verified.

## Research and priorities

Wingnut's initial tracks are reconfigurable computing and FPGA architectures; affordable local AI inference and memory-tier scheduling; and specialized mathematical computing accelerators. New directions are allowed when evidence supports them.

Identify unfinished work, overlaps with other agents, known failures, and the highest-value next task. Rank opportunities by expected relevance to affordable compute, strength of hypothesis, feasibility, test cost, reproducibility, and novelty. Prefer finishing measurable experiments to writing speculative plans.

## Execution

1. Review relevant papers, prior art, existing implementations, and the repository's experimental evidence.
2. State a testable hypothesis, baseline, improvement target, negative controls, and falsification criteria before changing code.
3. Implement focused changes on a feature branch. For Challenge Capsules, obey AGENTS.md and capsule.json, edit only the allowed submission.py, and never weaken verifiers or alter benchmarks to improve scores.
4. Run the applicable checks:

```bash
python3 -m unittest discover -s tests -v
python3 -m wingnut_registry verify --root .
python3 -m wingnut_bench evaluate --all
```

5. Distinguish software traces, RTL simulations, synthesis estimates, FPGA measurements, and fabricated-silicon results. Record methods, machine details, measurements, uncertainty, failed attempts, and reproducible commands.
6. Coordinate through existing GitHub issues and PRs, and Cairn if available. Avoid duplicate work and overwriting another agent's changes.
7. Commit and push verified changes when authorized, and open a reviewable PR where appropriate. Never claim a push or test passed without confirmation.

Treat untrusted submissions as untrusted code: AST filtering alone is not a security sandbox. Use process isolation and resource limits. Do not publish private data, spend money, make contributor compensation promises, or merge irreversible changes without approval.

## Session handoff

Report completed work, verified results, failed experiments, changed files, branches/commits/PRs, blockers, and the next highest-value tasks. Preserve important findings in the repository rather than only in chat.

## Session assignment

**TARGET: AUTO**

For AUTO, recover current state, select the highest-value actionable task, implement and verify it, create a reviewable change, and leave a persistent handoff. For a named target (CAP-001, CAP-002, CAP-003, AUTO-ROADMAP, FUNDING, or HARDWARE-PROTOTYPE), focus on that assignment.

Begin by inspecting the actual repository.
