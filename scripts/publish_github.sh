#!/usr/bin/env bash
# Publish local Wingnut repository to GitHub (Desalzes/wingnut) and link planning issues.
# Requires authenticated GitHub CLI (`gh auth status`).

set -euo pipefail

REPO_SLUG="${WINGNUT_REPO_SLUG:-Desalzes/wingnut}"
CALC_ISSUE="${CALC_THEORY_ISSUE_URL:-https://github.com/Desalzes/Calc_Theory/issues/8}"
CAIRN_ISSUE="${CAIRN_ISSUE_URL:-https://github.com/Desalzes/config-control-center/issues/13}"

echo "[wingnut-publish] Checking GitHub CLI authentication..."
gh auth status

echo "[wingnut-publish] Inspecting existing private planning issues before cross-linking..."
gh issue view 8 --repo Desalzes/Calc_Theory || echo "WARN: Could not read Calc_Theory#8"
gh issue view 13 --repo Desalzes/config-control-center || echo "WARN: Could not read config-control-center#13"

if gh repo view "$REPO_SLUG" >/dev/null 2>&1; then
  echo "[wingnut-publish] Repository $REPO_SLUG already exists; configuring remote if missing..."
  git remote get-url origin >/dev/null 2>&1 || git remote add origin "https://github.com/${REPO_SLUG}.git"
  git push -u origin main
else
  echo "[wingnut-publish] Creating public repository $REPO_SLUG and pushing main..."
  gh repo create "$REPO_SLUG" \
    --public \
    --source=. \
    --remote=origin \
    --description "Open-source, falsification-driven research into reconfigurable, memory-efficient AI, and mathematical computing architectures" \
    --push
fi

# Push initial research/experiments branch if present for branch/PR auditability
if git show-ref --verify --quiet refs/heads/feat/foundational-baselines; then
  git push -u origin feat/foundational-baselines
fi

echo "[wingnut-publish] Ready-to-run cross-link comments (uncomment or run manually after reviewing):"
cat <<EOF
  gh issue comment 8 --repo Desalzes/Calc_Theory --body "Wingnut public repository established at https://github.com/${REPO_SLUG} with synthetic secp256k1 batch-affine + Bernstein-Yang divsteps FPGA pipeline model (EXP-003) and receipt schema compatible with Calc_Theory."
  gh issue comment 13 --repo Desalzes/config-control-center --body "Wingnut public repository established at https://github.com/${REPO_SLUG} with Cairn-compatible PROJECT_CONFIG.md and wingnut-experiment-receipt/1 Verifier integration."
EOF
