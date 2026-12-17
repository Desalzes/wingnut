# Wingnut Session Prompt

Wingnut runs two separate loops. Pick the one that matches what you are doing;
they do not share a branch naming scheme, a review path, or a scope of edits.

---

## Loop 1: External contributor (credit burner)

For anyone, human or coding agent, spending spare tokens on a challenge
capsule. One submission file, one command, one pull request.

1. Read `AGENTS.md` and `capsules/<CAP-ID>/capsule.json` (cost formula,
   `champion_score`, `lower_is_better`, line limit).
2. Branch: `git switch -c feat/<cap-id>-<handle> origin/main`.
3. Record the starting score: `python3 -m wingnut_bench evaluate <CAP-ID>`.
4. Iterate. Each round: state one hypothesis, edit **only**
   `capsules/<CAP-ID>/submission.py`, re-evaluate, keep the change if the score
   improved and stays exact, otherwise revert it and write down the dead end.
5. Stop at `VERIFIED_IMPROVEMENT` (a `>= 2%` gain) or when the budget runs out.
6. Before the pull request, confirm the gain survives off the public seed:
   `python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77`
   then `python3 -m unittest discover -s tests`.
7. In the pull request give the method, a score table at offsets `0`, `1` and
   `77`, the evidence tier, the dead ends, and which parts were AI-assisted.

Constraints the gate enforces, not suggestions: standard library only,
`<= 250` non-comment lines, deterministic, under `5.0 s`, no filesystem,
network, subprocess or reflection. See `SECURITY.md` for how submissions are
isolated and `docs/GRAVEYARD.md` for ideas already falsified.

Claude Code users: the `.claude/` kit (`wingnut-capsule-loop`,
`wingnut-submit`, `wingnut-reproduce`) automates exactly these steps. It is a
convenience; CI does not depend on it.

---

## Loop 2: Maintainer engineering work

For work on the verifiers, the formal kernel, the RTL, CI, or the docs.

- One concern per branch, named `fix/*`, `feat/*` or `chore/*`, stacked off
  `main`. No omnibus branches, no multi-repo satellites: everything lives in
  this repository.
- Never edit a capsule `submission.py` in the same pull request as verifier or
  scoring code. CI rejects that combination, and for good reason: the scorer
  and the thing being scored need separate review.
- Changing a verifier means re-scoring every capsule and saying in the pull
  request whether any champion score moved. A score change needs
  `LEADERBOARD.md`, `capsule.json` and `results/impact_ledger.json` to agree.
- Every performance or capacity claim carries an evidence tier:
  `SOFTWARE_TRACE_SIM`, `CYCLE_ACCURATE_RTL_SIM`, or `SYNTHESIS_PNR_ESTIMATE`.
  A simulated number never gets reported as a synthesis result.
- Hardware claims come from one pinned `oss-cad-suite` release
  (`scripts/install_formal_eda.sh`), recorded with its version string and
  SHA-256 digest, so a receipt can be reproduced rather than taken on trust.
- Heavy synthesis or place-and-route runs on a shared Linux workstation belong
  inside cgroup memory bounds (`systemd-run --user --scope -p MemoryMax=18G
  -p MemorySwapMax=0 nice -n 15 <cmd>`).

### Gates

```bash
make check-stage1   # capsules: unit tests, evaluate --all --strict, holdout gate, clean-room grep
make check-stage2   # formal kernel: wingnut_formal verify-seed + evaluate --all
make check-stage3   # RTL: Amaranth bit-exact tests + synth_ecp5 / nextpnr-ecp5
```

### Public repository hygiene

This repository is public. Nothing tracked here may contain private repository
issue links, workstation hostnames or home directory paths, references to
unrelated private work, or private cloud storage links. Upstream private work
is cited by role (`private-math-repo`, `private-llm-lab`), never by link, and
no code or data crosses from it into this repository.
