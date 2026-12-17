# Wingnut Project Charter & Contributor Impact Pledge

> **Draft Governance Notice (Not a Security Offering or Employment Contract)**:
> This Charter states the good-faith operational norms, attribution standards, and discretionary funding allocation goals of the open-source Wingnut research project (`Desalzes/wingnut`). **Verified Impact Points (VIPs) are non-transferable attribution records for open-source engineering contributions. They are NOT shares, equity, ownership interests, debt, tokens, investment contracts, or securities, carry zero voting or dividend rights, and have no cash redemption value.** Maintainers should review any binding grant subaward or bounty payout agreement with qualified legal and tax counsel prior to disbursing funds.

---

## 1. Purpose: Turning Spare AI & Compute Credits Into Verified Hardware Science

Millions of developers, students, and researchers hold monthly AI coding-agent allowances, CI minutes, and local GPU/CPU cycles that expire unused. Wingnut packages open problems in **mathematical hardware accelerators**, **memory-efficient AI inference**, and **reconfigurable LUT/DSP circuit synthesis** into hermetically verified **Challenge Capsules (`capsules/CAP-xxx/`)**.

Anyone can point a local coding agent or evolutionary script at a capsule, search for a better circuit or memory policy, and open a pull request containing **only** the bounded candidate artifact (`submission.py` or synthesizable RTL). Deterministic verification gates (`wingnut_bench`, exhaustive truth-table / algebraic checks, and `Yosys` + `nextpnr`) certify every improvement automatically without trusting self-reported benchmarks.

---

## 2. Verified Impact Ledger Rules (`results/impact_ledger.json`)

1. **How Verified Impact Points (VIPs) Are Earned**:
   - **Pareto Frontier Advance (`+10` to `+100` VIPs)**: Merging a PR whose submission passes all functional equivalence, AST sandbox, and held-out seed gates while improving a capsule's primary objective metric over the current `main`-branch champion by at least **`2.0%`**. Points scale proportionally with percentage improvement (`floor(10 + 250 * rel_gain)`, capped at `100` VIPs per PR).
   - **Falsification & Bug Bounties (`+25` VIPs)**: Submitting a reproducible counterexample or formal proof that refutes an open hypothesis in `docs/architecture-tracks.md` or exposes an unsoundness bug in a capsule verifier.
   - **RTL & Board Verification Milestones (`+50` to `+150` VIPs)**: Advancing a `SOFTWARE_TRACE_SIM` capsule winner to `CYCLE_ACCURATE_RTL_SIM` (`Verilator`), `SYNTHESIS_PNR_ESTIMATE` (5-seed `Yosys` + `nextpnr-ecp5`), or `FPGA_MEASURED` hardware receipts.
2. **Strict Non-Financial Nature of VIPs**:
   - VIPs exist solely inside `results/impact_ledger.json` as an immutable cryptographic citation log linking GitHub handles and commit SHAs to verified engineering deltas.
   - VIPs **cannot** be bought, sold, transferred, assigned, pledged, or traded on any market. Attempting to sell or transfer a GitHub account's ledger position voids eligibility for project recognition and bounties.
3. **Clean Inbound Open-Source Licensing at Merge**:
   - Every merged contribution is licensed irrevocably under `Apache-2.0` (software/algorithms), `Solderpad Hardware License v2.1` (RTL/gateware), and `CC-BY-4.0` (documentation) upon PR merge (`CONTRIBUTING.md`). This guarantees that Wingnut remains permanently open-source and eligible for public-goods grants (`NLnet`, `EF ESP`, `Zcash ZCG`) and future silicon tapeouts without IP encumbrance.

---

## 3. Tangible Allocation Pledge ("What Gets Done When Funding Lands")

If Wingnut receives external sponsorships, ecosystem awards, or commercial IP licensing proceeds, project leadership pledges to prioritize incoming funds in the following order:

### Tier 1 -- Physical Open Silicon & FPGA Testbed Pool
The first **\$1,500 per calendar year** of unrestricted sponsorships (`GitHub Sponsors`, community donations, or fiscal-sponsor microgrants) is earmarked exclusively for **physical experimental validation of top leaderboard designs**:
- Funding **Tiny Tapeout 130 nm CMOS ASIC shuttle tiles** (`SKY130`, `IHP SG13G2`, or `GF180MCU`, ~\$100--\$300/tile) implementing the #1 formally verified circuit from hardware capsules (`CAP-001`, `CAP-003`), crediting the winning contributor's handle in the chip documentation and shipping an evaluation board or die artifact when budget permits.
- Acquiring shared open-toolchain FPGA target boards (`Lattice ECP5` Colorlight/ULX3S) for automated hardware-in-the-loop regression testing.

### Tier 2 -- Automatic Co-Authorship & Academic Attribution (`CITATION.cff`)
Any contributor accumulating **`>= 25` VIPs** (or improving any capsule champion by **`>= 5.0%`**) within a release cycle is automatically invited as a named co-author on Wingnut's archived Zenodo DOI benchmark releases, arXiv technical reports, and open-silicon workshop submissions (*WOSET*, *FOSSi Latch-Up*, *ORConf*).

### Tier 3 -- Discretionary Retroactive Contributor Bounty Pool
When Wingnut receives **unrestricted** external funding -- specifically unrestricted corporate sponsorships, ecosystem Retroactive Public Goods Funding (`RetroPGF` / `Drips` PR waves), or net commercial IP licensing revenue (*explicitly excluding restricted cost-recovery research grants such as NLnet MoUs or federal awards whose statutes dictate direct milestone billing*):
- **25% of unrestricted net receipts** is earmarked for a **Retroactive Contributor Bounty Pool**.
- Distributions from this pool are paid strictly as **discretionary independent-contractor milestone bonuses** to active contributors recorded in `results/impact_ledger.json` over the preceding **24 months**, weighted by verified ledger impact and subject to:
  1. Completion of lawful identity verification (KYC/OFAC sanctions check) and tax documentation (`IRS Form W-9` for U.S. persons or `Form W-8BEN` for eligible non-U.S. persons) within 60 days of notice;
  2. A per-capsule payout cap so single synthetic benchmarks cannot drain long-term R&D reserves; and
  3. Unclaimed or KYC-ineligible allocations rolling forward into the Tier 1 Open Silicon & FPGA Testbed Pool.

---

## 4. Path to Named Grant Milestones & Core Co-Founder Roles

- **Named Grant Co-Proposers**: Contributors with strong verified records in `results/impact_ledger.json` receive first priority to join upcoming `NLnet`, `Ethereum Foundation ESP`, or `Zcash Community Grants` milestone applications as paid, named technical contributors.
- **Core Co-Founder Track**: Actual corporate equity (if a separate for-profit LLC or C-Corp is later formed for `NSF 26-510` SBIR/STTR or commercial ASIC hardening) is **never** distributed automatically via GitHub PRs. It is reserved strictly for vetted, identity-verified long-term human partners entering a formal written co-founder agreement with multi-year reverse vesting and SBIR ownership compliance.
