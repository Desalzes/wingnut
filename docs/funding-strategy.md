# Funding, Organizational Structure, and Contributor Strategy (Verified December 2026)

This document addresses Foundational Question **G** (Could Wingnut become a funded organization?) and **Section 8** (Funding and contributor strategy for an organizer without a hardware team or custom silicon budget). All grant lifecycles, statutory reauthorizations, and shuttle prices are verified as of **December 2026**.

> **Core Financial Guardrail**: Do **not** incorporate a company, hire legal counsel, pay cloud EDA bills, or buy datacenter FPGA cards today. Unincorporated solo individuals in the United States are immediately eligible for the highest-probability early open-source grants (`NLnet`, `EF ESP`, `Zcash ZCG`) at `$0` administrative cost.

---

## 1. Three Critical 2025--2026 Landscape Shifts

Older open-hardware startup guides contain three outdated assumptions that must be corrected in Wingnut's strategy:

1. **Legacy NLnet NGI Zero Commons, Core, and Entrust Calls Are Closed**:
   - `NGI Zero Entrust` closed its final call in December 2023 (concluding operations January 31, 2026); `NGI Zero Core` closed October 1, 2024; and `NGI Zero Commons Fund` closed its **13th and final call on June 1, 2026**.
   - **Active Successor Calls**: NLnet still runs bi-monthly calls on the **3rd of every odd month at 12:00 CET** (next deadlines: **January 3, 2027** and **March 3, 2027**) via its philanthropic **General Open Call (`Other / open call`)** and the EUR 7M **Restack Fund** (`https://nlnet.nl/restack/`). *Important U.S. solo caveat*: EU-backed `Restack` enforces a **60% Horizon Europe budget rule** unless granted an exceptional-expertise waiver; a solo U.S. founder should submit to NLnet's non-EU **`Other / open call`** or partner with a European open-silicon contributor receiving `>= 60%` of a joint `Restack` budget.
2. **Efabless Shut Down (March 1, 2025) -- Free Google Open MPW Shuttles Ended**:
   - Efabless Corporation ceased operations in March 2025, and FOSSi Foundation forked OpenLane 2 into **LibreLane** (`Apache-2.0`).
   - Affordable physical silicon validation now runs through **Tiny Tapeout** (`https://tinytapeout.com`, **`~$100`--`$300` per tile + RP2040 demo board**, NDA-free, open to individuals) across **ChipFoundry (`SKY130`)**, **IHP (`SG13G2` 130 nm BiCMOS)**, and **wafer.space (`GF180MCU`)**. Full standalone MPW dies cost `$7,000` (`wafer.space` GF180, 1,000 dies) or `$14,950` (`ChipFoundry` SKY130 `chipIgnite`, 100 QFN parts).
3. **U.S. Federal SBIR/STTR Lapsed for >6 Months, Then Reauthorized Through 2031**:
   - Federal SBIR/STTR authority expired September 30, 2025, freezing awards until Congress enacted the **Small Business Innovation and Economic Security Act (`S. 3971`, Public Law `119-83`) on April 13, 2026** (reauthorized through **September 30, 2031**).
   - NSF relaunched America's Seed Fund on May 22, 2026 under solicitation **`NSF 26-510`** (and companion scientific-instrumentation pilot **`NSF 26-511`**), offering up to **`$305,000` Phase I** (`6`--`18` months; next full-proposal deadlines **March 4, 2027** and **July 7, 2027** after an approved Project Pitch).

---

## 2. Verified Grant & Funding Source Evaluation Matrix

| Funding Source | Current Status & Cadence | Award Range | Entity / Team / Prototype Required? | IP & Licensing Mandate | Verdict & Required Evidence Before Applying |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **NLnet Foundation (`General Open Call` / `Restack`)** `https://nlnet.nl/funding.html` | **Active**; odd months on the 3rd (`Jan 3, 2027`, `Mar 3, 2027`) | **EUR 5,000 -- EUR 50,000** initial (`up to EUR 150k` follow-on; milestone MoU, `0%` equity) | **No entity or team required** (individuals invoice per milestone); simulation + clear RTL plan suffices | **100% FOSS / Open Hardware** + open-access docs; human-written proposal + AI code disclosure | **TOP PRIORITY (Target Mar 3, 2027)**: Complete Phase 1 Amaranth RTL + 5-seed `nextpnr-ecp5` PnR for `H3.1`/`H2.3` first so the proposal cites real post-PnR numbers. |
| **Ethereum Foundation ESP (`Wishlist` & `RFPs`)** `https://esp.ethereum.foundation/applicants` | **Active**; rolling Wishlist/RFPs (`3`--`6 wk` review) + periodic `$1.5M`--`$2M` Academic rounds | Scoped per RFP / project (`$10k`--`$100k+` typical, paid in ETH) | **Individuals eligible** (KYC + formal grant letter; no company needed) | **Non-commercial / Open-Source (`CROPS`)** | **HIGH FIT FOR TRACK 3**: Apply once `H3.1`/`H3.2` modular/ECC/MSM building blocks map directly to an active EF Cryptography/ZK Wishlist item. |
| **Zcash Community Grants (`ZCG`)** `https://zcashcommunitygrants.org` | **Active**; rolling GitHub + 7-day public Forum review, bi-weekly committee votes | **`$3,000` -- `$100,000+`** (historical up to `$750k`; milestone payouts in ZEC; KYC `>$50k`) | **Individuals eligible** (no company required) | Permissive open-source expected for public goods | **VIABLE TRACK 3 NICHE**: Pitch only if extending Wingnut's modular/batch-affine ring to Pasta/BLS12-381 curves used in Halo2 ZK proving. |
| **Sovereign Tech Agency (`STA`, formerly STF)** | **Active** (Fund `> EUR 50k`; Resilience; Fellowship) | `EUR 195k`--`EUR 600k` typical | **DISQUALIFIED TODAY**: Requires existing widely deployed critical FOSS infrastructure (`Prevalence`) | 100% FOSS | **DO NOT APPLY**: STA explicitly rejects prototypes and greenfield research. Revisit only if Wingnut tooling gains broad downstream dependency adoption. |
| **OSHWA Certification & Trailblazers** | Certification active (`$0`); Trailblazers closed to independents | `$0` (Certification badge only) | Trailblazers required **university affiliation** and barred hardware R&D | OSHWA-compliant open hardware | Register for free **OSHWA Certification** once FPGA carrier/RTL releases; skip Trailblazers as a funding source. |
| **FOSSi Foundation (`GSoC Umbrella`)** `https://fossi-foundation.org/gsoc` | Annual January project ideas call for Summer cohorts | Google pays student/beginner contributors directly | Active public OSS silicon repo + **2 mentors (`>= 2 hrs/wk` each)** | OSI-approved FOSS | **CONTRIBUTOR MULTIPLIER (Jan 2027)**: Cannot pay founder living costs, but funds summer RTL/verification contributors under FOSSi's umbrella. |
| **NSF SBIR / STTR (`NSF 26-510`)** & DARPA SBIR | **Active** (`Mar 4, 2027` & `Jul 7, 2027` deadlines; Project Pitch any time) | Up to **`$305,000`** Phase I (`$1.25M` Phase II) | **HARD BLOCKERS**: For-profit U.S. LLC/Corp, SAM/UEI, commercial revenue model, and **PI `>= 51%` employed by small business** (`<= 19.6 hrs/wk` outside job!) | Company retains IP (Bayh-Dole); open-core allowed if commercial revenue model is credible | **DEFER TO MONTH 9+**: Only viable if transitioning to `>= 51%` primary employment on Wingnut (or recruiting a dedicated `>= 51%` PI) with a dual open-core / commercial ASIC IP thesis. |
| **Crowd Supply** `https://www.crowdsupply.com` | Rolling intake (`~2 wk` review; `>90%` rejection rate) | Backer pre-orders + Mouser distribution | **Requires physical working EVT prototype**, 5-part MPN BOM, and manufacturing plan | Open hardware friendly; rejects R&D/software-only | **DEFER TO PHASE 3**: Viable only if shipping a physical Wingnut FPGA/ASIC evaluation stick. |
| **GitHub Sponsors** | Immediate (`0%` fee on personal sponsors, `<= 6%` orgs) | Micro-patronage | Individual GitHub account (`$0` setup) | Any | Enable upon publishing `Desalzes/wingnut` for zero-friction community patronage. |

---

## 3. Organizational Structure & Fiscal Sponsorship Progression

1. **Stage 1 (Months 0--3): Unincorporated Solo Project (`$0` cost, `0%` fee)**
   - Operate directly under personal name / GitHub handle `Desalzes`. Eligible immediately for **NLnet** (milestone invoices paid directly to individuals), **EF ESP**, **Zcash ZCG**, and **GitHub Sponsors**.
2. **Stage 2 (Months 3--9, Optional): 501(c)(3) Fiscal Sponsorship via Hack Club HCB (`7%` flat fee)**
   - If philanthropic donors, corporate gift-matching programs, or U.S. foundations require a **501(c)(3) tax-deductible receipt** (or shared multi-contributor project banking), apply to **Hack Club HCB** (`https://hcb.hackclub.com`, sponsored by The Hack Foundation, 501(c)(3), `2`--`5` day onboarding, explicitly accepts adult-led open-source software/hardware research at `7%` fee and `$0` fixed cost).
   - *Why HCB beats alternatives early*: **Open Source Collective** (`10%` fee) is a `501(c)(6)` trade association whose donations are **not** tax-deductible; **Software in the Public Interest (SPI)** (`5%` fee) and **NumFOCUS** (`~10%` fee, requires `>= 4` multi-institutional contributors) reject brand-new solo repositories.
3. **Stage 3 (Month 9+, Conditional): Single-Member LLC (e.g., North Carolina LLC)**
   - Form a for-profit LLC **only** if an **NSF `26-510` / DARPA SBIR Project Pitch is officially invited** or before signing commercial hardware/IP contracts. Convert to a Delaware C-Corp **only** if raising institutional venture equity (which is neither necessary nor recommended for open-source architecture research).

---

## 4. Contributor, Skills, and Cofounder Strategy (Section 8)

Organizing credible hardware architecture research without a pre-existing silicon engineering team succeeds when the founder supplies **rigorous problem framing, bit-exact mathematical oracles, reproducible baselines, and ruthless falsification**, making it frictionless for domain specialists to plug in and co-author publishable artifacts.

### 1. Division of Responsibilities: AI Agents vs. Organizer vs. Human Specialists

| Task Category | Can AI Agents Perform Reliably? | Role of Founder / Organizer | When Experienced Human Engineers Are Mandatory |
| :--- | :--- | :--- | :--- |
| **Mathematical Oracles, Golden Test Vectors & Statistical Harness** | **Yes** (under deterministic unit tests + negative controls) | Define problem capsules, falsification thresholds, and matched baselines (`EXP-001..003`) | Reviewing subtle cryptographic constant-time / side-channel threat models if targeting security claims |
| **Parameterized `Amaranth HDL` / `SystemVerilog` Module Drafting & `cocotb` Harnesses** | **Yes (80% drafting leverage)** when gated by `Verilator` + `Yosys` | Orchestrate clean-room generate/critique/verify loops in the private orchestration project | **Timing closure & DSP inference debugging**: resolving multi-seed `nextpnr`/`Vivado` routing congestion, inferred BRAM read-first/write-first hazards, and CDC FIFOs |
| **Board-Level Bring-Up, High-Speed DDR/PCIe PHYs & Power Telemetry** | **No** (high hallucination risk on physical pinouts, voltage rails, and signal integrity) | Run scripted Linux host benchmarks and record power-meter receipts | **Mandatory Human FPGA/Hardware Engineer**: physical board bring-up, logic-analyzer/ILA trace debugging, shunt power instrumentation, and custom PCB carriers |
| **ASIC Tapeout (`Tiny Tapeout` vs. Full MPW `$7k`--`$15k`)** | **Partial** (`LibreLane` automated digital flow handles small 1-tile digital macros) | Scope self-contained digital tile (`<= 2,000` gates) | **Mandatory Human VLSI Reviewer before any `$7k`--`$15k` standalone MPW**: DRC/LVS signoff, clock-tree hold margin across PVT corners, padring ESD, and packaging |

### 2. The First Three Technical Collaborator Profiles to Recruit (In Priority Order)

1. **Profile 1 (Month 2): Open-Source FPGA / RTL Engineer (`Amaranth` / `SystemVerilog` + `Yosys`/`nextpnr-ecp5` + `LiteX`)**
   - *Initial bounded milestone*: Review and close timing (`>= 125 MHz` on `LFE5U-45F`/`85F`) on the `H3.1`/`H3.2` `16x17`-bit redundant `secp256k1` multiplier + `divsteps` ring and measure real board power on a `$40` Colorlight i9 / ULX3S.
   - *Where to recruit*: **FOSSi Foundation** (`Latch-Up` North America, `ORConf` Europe, FOSSi Matrix/IRC channels), **Amaranth HDL** & **LiteX** GitHub discussions/IRC, **Tiny Tapeout** Discord (active overlap of industry RTL engineers building open tiles).
2. **Profile 2 (Month 3--4): Systems / Local-LLM Runtime Engineer (`Linux io_uring`, `CUDA DMA`, `llama.cpp`/`T-MAC`)**
   - *Initial bounded milestone*: Implement `H2.2` dual-queue `io_uring` + confidence-gated PCIe MoE prefetch benchmark on real 100B+ quantized checkpoints.
   - *Where to recruit*: Local LLM inference developer communities (`llama.cpp`, `bitnet.cpp`, `T-MAC` issue trackers) attracted by `EXP-002`'s concrete PCIe queue-pollution finding.
3. **Profile 3 (Month 5--6, Optional Academic Co-PI / Graduate Student)**:
   - *Why*: Unlocks **NSF STTR**, academic FPGA cluster access (e.g., AMD/Xilinx Heterogeneous Accelerated Compute Clusters **HACC** with free remote Alveo U280/U55C HBM2 boards!), and workshop paper co-authorship (*WOSET* -- Workshop on Open-Source EDA Technology, *FPL*, *FCCM*, *HEART*, *IACR TCHES* short notes).
   - *Pitch rule*: Never email faculty or senior engineers asking to "brainstorm AI chip ideas." Send a 5-sentence note linking **a public repository with a passing `Verilator` + `nextpnr` synthesis receipt and one sharp, falsifiable open question** (e.g., *"We proved `B=256` BRAM batching + `divsteps` cuts `secp256k1` `SOTA+` field multiplies by `5.18x` over our CUDA baseline and closes at `X MHz` on ECP5; would a masters student in your lab want to co-author a comparison on HBM-backed Alveo?"*).

### 3. Preserving Open IP Without Closing Future Commercial Options

By choosing **`Apache-2.0` (software) + `Solderpad Hardware License v2.1` (RTL)** with clear inbound PR licensing (`CONTRIBUTING.md`) rather than copyleft `GPL`/`CERN-OHL-S`:
- **100% Grant Eligible**: Satisfies `NLnet`, `EF ESP`, `Zcash ZCG`, and `FOSSi` open-source mandates completely.
- **Academic & Industry Friendly**: Universities and semiconductor engineers can contribute without corporate legal bans on viral copyleft RTL.
- **Open-Core Commercial Option Preserved**: If a specific Wingnut accelerator later warrants an `NSF 26-510` SBIR company, the open-source ISA, simulator, and baseline ECP5 RTL remain permanently open public goods while the company sells commercial value-adds (foundry-specific `TSMC 12nm/7nm` hardened physical macros, multi-die PCIe/CXL DMA integration, formal safety certification packages, or turnkey enterprise support).
