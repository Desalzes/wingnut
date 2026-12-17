#!/usr/bin/env bash
# Wingnut <-> Google Drive rclone mirror helper (modeled on calc_theory_sync.sh).

set -euo pipefail

RCLONE_REMOTE="${WINGNUT_RCLONE_REMOTE:-gdrive}"
REPO_DIR="${WINGNUT_REPO_DIR:-$HOME/projects/wingnut}"
DRIVE_DIR="${WINGNUT_DRIVE_DIR:-Wingnut Workspace}"

cmd="${1:-dry-run}"

case "$cmd" in
  mirror)
    rclone sync \
      --max-size 10M \
      --exclude ".git/**" \
      --exclude "__pycache__/**" \
      --exclude ".venv/**" \
      --exclude "*.sqlite-wal" \
      --exclude "*.sqlite-shm" \
      "$REPO_DIR" "${RCLONE_REMOTE}:${DRIVE_DIR}/repo-mirror"
    ;;
  dry-run)
    rclone sync --dry-run \
      --max-size 10M \
      --exclude ".git/**" \
      --exclude "__pycache__/**" \
      "$REPO_DIR" "${RCLONE_REMOTE}:${DRIVE_DIR}/repo-mirror"
    ;;
  *)
    echo "Usage: $0 {mirror|dry-run}" >&2
    exit 1
    ;;
esac
