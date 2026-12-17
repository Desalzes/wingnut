#!/usr/bin/env bash
# Install (or check) the one pinned EDA toolchain Wingnut's Stage 2 and Stage 3
# receipts are produced with: a single YosysHQ oss-cad-suite release and a
# single Lean 4 release, both verified by SHA-256.
#
# Why pinned: `apt yosys` and `yowasp-yosys` disagree. The WASM build ships a
# broken `/yosys-abc` path that fails inside `synth_ecp5`, and distro builds
# differ by release, so the same RTL reports different cell counts on different
# machines. Every `SYNTHESIS_PNR_ESTIMATE` receipt in this repository names the
# tool version string below; a receipt produced with anything else is not
# comparable and must not be committed.
#
#   ./scripts/install_formal_eda.sh install   # download, verify, unpack
#   ./scripts/install_formal_eda.sh check     # verify what is installed
#   eval "$(./scripts/install_formal_eda.sh env)"   # put it on PATH
#
# Override the install root with WINGNUT_EDA_ROOT (default ~/.cache/wingnut-eda).

set -euo pipefail

OSS_CAD_TAG="2026-12-16"
OSS_CAD_TARBALL="oss-cad-suite-linux-x64-20261216.tgz"
OSS_CAD_URL="https://github.com/YosysHQ/oss-cad-suite-build/releases/download/${OSS_CAD_TAG}/${OSS_CAD_TARBALL}"
OSS_CAD_SHA256="52d40f6797973d3a07b9f3575e3298188a917503537171ba45fbaa7349e757dc"

LEAN_VERSION="v4.37.0"
LEAN_TARBALL="lean-4.37.0-linux.tar.zst"
LEAN_URL="https://github.com/leanprover/lean4/releases/download/${LEAN_VERSION}/${LEAN_TARBALL}"
LEAN_SHA256="7b808df6098591a7f3ce1d473e7a6d55043683fc9fb35242db744ce871f25a43"

# Exact strings the pinned binaries must report. Stage 2 and Stage 3 receipts
# record these; a mismatch means the receipt is not reproducible.
EXPECT_YOSYS="Yosys 0.72+19 (git sha1 d7ebcc3a7"
EXPECT_NEXTPNR="nextpnr-0.11.1-181-gd8576b42"
EXPECT_LEAN="Lean (version 4.37.0"

ROOT="${WINGNUT_EDA_ROOT:-$HOME/.cache/wingnut-eda}"
OSS_CAD_BIN="$ROOT/oss-cad-suite/bin"
LEAN_BIN="$ROOT/lean-$LEAN_VERSION/bin"

log() { printf '[wingnut-eda] %s\n' "$*" >&2; }
die() { printf '[wingnut-eda] ERROR: %s\n' "$*" >&2; exit 1; }

need() { command -v "$1" >/dev/null 2>&1 || die "missing required tool: $1"; }

fetch_verify() {
  local url="$1" out="$2" want="$3"
  if [ -f "$out" ] && [ "$(sha256sum "$out" | cut -d' ' -f1)" = "$want" ]; then
    log "already downloaded and verified: $(basename "$out")"
    return 0
  fi
  log "downloading $(basename "$out") ..."
  curl -fsSL -o "$out.part" "$url"
  local got
  got="$(sha256sum "$out.part" | cut -d' ' -f1)"
  [ "$got" = "$want" ] || { rm -f "$out.part"; die "SHA-256 mismatch for $(basename "$out"): got $got, expected $want"; }
  mv "$out.part" "$out"
  log "verified $(basename "$out")"
}

install_all() {
  need curl; need sha256sum; need tar
  mkdir -p "$ROOT"

  fetch_verify "$OSS_CAD_URL" "$ROOT/$OSS_CAD_TARBALL" "$OSS_CAD_SHA256"
  if [ ! -x "$OSS_CAD_BIN/yosys" ]; then
    log "unpacking oss-cad-suite $OSS_CAD_TAG ..."
    tar -xzf "$ROOT/$OSS_CAD_TARBALL" -C "$ROOT"
  fi

  fetch_verify "$LEAN_URL" "$ROOT/$LEAN_TARBALL" "$LEAN_SHA256"
  if [ ! -x "$LEAN_BIN/lean" ]; then
    need zstd
    log "unpacking Lean $LEAN_VERSION ..."
    mkdir -p "$ROOT/lean-$LEAN_VERSION"
    tar --use-compress-program=unzstd -xf "$ROOT/$LEAN_TARBALL" \
      -C "$ROOT/lean-$LEAN_VERSION" --strip-components=1
  fi

  check_all
}

check_one() {
  local label="$1" bin="$2" want="$3"; shift 3
  if [ ! -x "$bin" ]; then
    log "MISSING  $label ($bin)"
    return 1
  fi
  local got
  got="$("$bin" "$@" 2>&1 | head -2 | tr '\n' ' ')"
  case "$got" in
    *"$want"*) log "OK       $label: $want" ;;
    *) log "MISMATCH $label: expected '$want', got '$got'"; return 1 ;;
  esac
}

check_all() {
  local rc=0
  check_one "yosys" "$OSS_CAD_BIN/yosys" "$EXPECT_YOSYS" --version || rc=1
  check_one "nextpnr-ecp5" "$OSS_CAD_BIN/nextpnr-ecp5" "$EXPECT_NEXTPNR" --version || rc=1
  # Lean may also come from elan; accept either, prefer the pinned tarball.
  if [ -x "$LEAN_BIN/lean" ]; then
    check_one "lean" "$LEAN_BIN/lean" "$EXPECT_LEAN" --version || rc=1
  elif [ -x "$HOME/.elan/toolchains/leanprover--lean4---$LEAN_VERSION/bin/lean" ]; then
    check_one "lean (elan)" "$HOME/.elan/toolchains/leanprover--lean4---$LEAN_VERSION/bin/lean" "$EXPECT_LEAN" --version || rc=1
  else
    log "MISSING  lean $LEAN_VERSION"
    rc=1
  fi
  [ "$rc" -eq 0 ] && log "pinned toolchain verified" || log "pinned toolchain incomplete; run: $0 install"
  return "$rc"
}

print_env() {
  echo "export PATH=\"$OSS_CAD_BIN:\$PATH\""
  if [ -x "$LEAN_BIN/lean" ]; then
    echo "export LEAN_BIN=\"$LEAN_BIN/lean\""
  elif [ -x "$HOME/.elan/toolchains/leanprover--lean4---$LEAN_VERSION/bin/lean" ]; then
    echo "export LEAN_BIN=\"$HOME/.elan/toolchains/leanprover--lean4---$LEAN_VERSION/bin/lean\""
  fi
  echo "export WINGNUT_EDA_PIN=\"oss-cad-suite-$OSS_CAD_TAG\""
}

case "${1:-check}" in
  install) install_all ;;
  check)   check_all ;;
  env)     print_env ;;
  pin)     printf '%s\n' "oss-cad-suite $OSS_CAD_TAG sha256:$OSS_CAD_SHA256" "lean $LEAN_VERSION sha256:$LEAN_SHA256" ;;
  *)       die "usage: $0 {install|check|env|pin}" ;;
esac
