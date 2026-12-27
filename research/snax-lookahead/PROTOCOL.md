# Check a cache-line boundary in the scratchpad conversion comparison

**EXP-074 · H2.11 · CYCLE_ACCURATE_RTL_SIM**

The [previous study](../snax-pack/README.md) stopped on an illegal-input control before any legal observation. Keep that result inconclusive. This prospective replication uses two new builds and checks one additional possible read address in the fixed loaded image. It asks the same quantitative question under a corrected observation rule. No changes to the design, firmware, layout, fixture, job order, cycle boundary or threshold.

## What stays fixed

Incorporate the full [EXP-073 protocol](../snax-pack/PROTOCOL.md), [prior art](../snax-pack/BACKGROUND.md), registered payload, and [fixed drain](../snax-drain/PROTOCOL.md). The immutable input digests, commands and limits are inherited through [protocol.json](protocol.json). Both harts perform the software conversion. The other path uses one 8 × 8 byte staging block. Both arms have the same hardware present and use eight read credits. Charge the difference between marker 0x51 and the committed success tag. Include all conversion, status, data movement, synchronization, table generation and output retirement. Observe the host exit and 100 further rising edges, with at least 16 quiet edges at the end. The extra observation interval does not change the score.

Before any integrated run, bind two clean builds, common ELF, installed sources, both driver relinks per lab, all prior preflight controls and the additional reader controls. The linked application must match the original ELF digest. Verify the stopped software control against **all 11** path-independent file digests in [the earlier record](../snax-pack-report/stopped.json) independently in each new lab. Require the twelfth file to name the exact local application. Do this before allowing the next job. No historical observation may fill a row.

## The single change in bus coverage

The pinned [L0 predictor](https://github.com/KULeuven-MICAS/cluster_icache/blob/d94589ebb6a9fd6b487dcf3a6534ba784b2a37ec/src/snitch_icache_l0.sv#L289-L395) considers the next line when its predecoder sees no predicted jump. It ignores indirect returns. The [refill](https://github.com/KULeuven-MICAS/cluster_icache/blob/d94589ebb6a9fd6b487dcf3a6534ba784b2a37ec/src/snitch_icache_refill.sv#L84-L119) can select a 32-byte half of a 64-byte beat. A bus transaction alone cannot establish a requester or executed program counter.

- Keep all existing boot and payload restrictions. For other wide traffic require reads starting on 32-byte boundaries in `[0x80000000,0x80002d20]`, with a single additional permitted start at `0x80002d40`. Permit zero or one commit there in a job. This is a conservative bound for this binary. No later or repeated start, no store and no larger executable range.
- Before the first offer for that additional line require successful reads at `0x80002d00` and then `0x80002d20`. Count a stalled offer only on grant. Enforce the same held request, reset, service, accounting and quiet rules. Allow interleaved traffic. Do not prescribe a spacing or place the extra read on a particular side of the host exit.
- Compare **all 64 bytes** at each accepted image read against the aligned loaded bytes. The beat at `0x80002d00` straddles the executable end at `0x80002d38`. All bytes starting at `0x80002d40` through `0x80002d7f` must be in the read-only segment. Only the original executable bytes and boot instructions are eligible for the existing instruction check. Preserve the entire raw trace. Check missing predecessors, wrong halves, altered bytes including the unselected half, delayed grants, duplicate commits, writes, out-of-range starts and changed historical files on synthetic inputs before launch.

## Order and decision

In each build first use the original first-low and last-high illegal trits in order, software then hardware at bypass. Then trace software and hardware at bypass and gap 16. Finally use gaps 0, 1, 4 and 16 in order. For each, run software, hardware, hardware, software on fresh resets. Preserve the 24 named jobs from the parent kit. Stop on any error or disagreement. Do not resume or replace observations. Verify the complete first matrix before starting the second. Require both repetitions, traced controls, bypass and gap-one parity, and exact agreement across labs, including all raw digests except the independently checked application path.

Require **100 × hardware cycles ≤ 80 × software cycles** at gap four on both paired resets in both builds. Any valid primary miss falsifies H2.11. Failed controls, missing evidence, a timeout, protocol or answer error, build changes or inconsistent observations make the comparison inconclusive. The result speaks only to this workload and simulation. It does not estimate frequency, resources, model accuracy, silicon performance or parallel cluster scaling.
