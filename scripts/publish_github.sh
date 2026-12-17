#!/usr/bin/env bash
# Publish the local Wingnut repository to GitHub (Desalzes/wingnut).
# Requires authenticated GitHub CLI (`gh auth status`).

set -euo pipefail

REPO_SLUG="${WINGNUT_REPO_SLUG:-Desalzes/wingnut}"
echo "[wingnut-publish] Checking GitHub CLI authentication..."
gh auth status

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

echo "[wingnut-publish] Done. This repository links only to public resources."
