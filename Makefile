# Wingnut: the three refinery stages, each with its own gate.
#
#   make check-stage1   Discovery capsules. Pure standard library, no install.
#   make check-stage2   Formal hardware kernel. Needs the pinned EDA toolchain.
#   make check-stage3   Physical lowering to ECP5. Needs the pinned toolchain.
#   make check-all      All three, in order.
#
# Stage 1 is what an external contributor runs and must never need anything
# beyond python3. Stages 2 and 3 need Amaranth, Z3 and the pinned oss-cad-suite:
#   ./scripts/install_formal_eda.sh install

# Stage 1 runs on any python3. Stages 2 and 3 need Amaranth and Z3, so a local
# .venv is used when there is one. Override with: make check-stage2 PYTHON=...
PYTHON ?= $(shell test -x .venv/bin/python && echo .venv/bin/python || echo python3)
STDLIB_PYTHON ?= python3
HOLDOUT_BASE ?= origin/main
HOLDOUT_OFFSETS ?= 1 77
PNR_SEEDS ?= 1 2 3 4 5

# Private references that must never reach a public tracked file.
CLEANROOM_PATTERN := drive\.google|goblin|Calc_Theory/issues|config-control-center/issues|futures_daytrading

.PHONY: help check-all check-stage1 check-stage2 check-stage3 \
        test cleanroom leaderboard eda-check receipt clean

help:
	@echo "Wingnut stage gates:"
	@echo "  make check-stage1   capsule tests, strict scoring, holdout gate, clean-room grep"
	@echo "  make check-stage2   formal kernel seed, mutant canary, CAP-004/005"
	@echo "  make check-stage3   Track 3 bit-exact RTL tests and ECP5 synthesis"
	@echo "  make check-all      all three in order"
	@echo "  make eda-check      verify the pinned EDA toolchain"
	@echo "  make receipt        full synthesis + 5-seed PnR receipt (slow)"

check-all: check-stage1 check-stage2 check-stage3
	@echo "All three stage gates passed."

# ---------------------------------------------------------------------------
# Stage 1: discovery capsules (zero install)
# ---------------------------------------------------------------------------
check-stage1: cleanroom
	@echo "== stage 1: unit tests (bare $(STDLIB_PYTHON), no packages) =="
	$(STDLIB_PYTHON) -m unittest discover -s tests
	@echo "== stage 1: registry artifact hashes =="
	$(STDLIB_PYTHON) -m wingnut_registry verify --root .
	@echo "== stage 1: capsule scores (strict) =="
	$(STDLIB_PYTHON) -m wingnut_bench evaluate --all --strict > /dev/null
	@echo "== stage 1: holdout gate at offsets $(HOLDOUT_OFFSETS) =="
	$(STDLIB_PYTHON) -m wingnut_bench.holdout_gate --base-ref $(HOLDOUT_BASE) --offsets $(HOLDOUT_OFFSETS) > /dev/null
	@echo "Stage 1 OK."

# A public repository must not leak private issue links, workstation names,
# home paths, private cloud storage links or unrelated private work.
cleanroom:
	@echo "== clean-room check =="
	@if git grep -ilE '$(CLEANROOM_PATTERN)' -- . ':!LICENSES' ':!Makefile' > /dev/null 2>&1; then \
		echo "FAIL: private references found in tracked files:"; \
		git grep -ilE '$(CLEANROOM_PATTERN)' -- . ':!LICENSES' ':!Makefile'; \
		exit 1; \
	fi
	@if git grep -nE '/home/[a-z]|/Users/[a-z]' -- . ':!Makefile' > /dev/null 2>&1; then \
		echo "FAIL: absolute home directory paths in tracked files:"; \
		git grep -nE '/home/[a-z]|/Users/[a-z]' -- . ':!Makefile'; \
		exit 1; \
	fi
	@echo "Clean-room OK (0 hits)."

# ---------------------------------------------------------------------------
# Stage 2: formal hardware kernel
# ---------------------------------------------------------------------------
check-stage2: eda-check
	@echo "== stage 2: trust gates, seed suite and mutant canary =="
	@eval "$$(./scripts/install_formal_eda.sh env)" && \
		WINGNUT_REQUIRE_FORMAL_TOOLCHAIN=1 $(PYTHON) -m unittest tests.test_wingnut_formal_seed -v
	@eval "$$(./scripts/install_formal_eda.sh env)" && \
		$(PYTHON) -m wingnut_formal verify-seed > /dev/null
	@eval "$$(./scripts/install_formal_eda.sh env)" && \
		$(PYTHON) -m wingnut_formal evaluate --all > /dev/null
	@echo "Stage 2 OK."

eda-check:
	@./scripts/install_formal_eda.sh check

# ---------------------------------------------------------------------------
# Stage 3: physical lowering to ECP5
# ---------------------------------------------------------------------------
check-stage3: eda-check
	@echo "== stage 3: CAP-001 schedule bridge =="
	$(PYTHON) -m unittest tests.test_cap001_bridge
	$(PYTHON) -m rtl.track3.cap001_bridge
	@echo "== stage 3: cycle-accurate RTL equivalence =="
	$(PYTHON) -m unittest tests.test_track3_rtl
	@echo "== stage 3: ECP5 synthesis with the pinned Yosys =="
	@eval "$$(./scripts/install_formal_eda.sh env)" && \
		$(PYTHON) -m rtl.track3.run_ecp5_pnr --synth-only
	@echo "Stage 3 OK (synthesis only; 'make receipt' adds place and route)."

# Full receipt: synthesis plus multi-seed place and route. Minutes, not seconds.
receipt: eda-check
	@eval "$$(./scripts/install_formal_eda.sh env)" && \
		$(PYTHON) -m rtl.refinery_receipt --seeds $(PNR_SEEDS) --write

leaderboard:
	$(PYTHON) -m wingnut_bench render-leaderboard --write

test:
	$(PYTHON) -m unittest discover -s tests -v

clean:
	rm -rf build/rtl_track3
