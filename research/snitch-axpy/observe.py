"""Validate the optional Snitch TCDM observer, counting blocked port-cycles.

The primary partition includes 25 core ports. The SoC port participates in
arbitration but is tallied separately. A blocked port can retry for many
cycles. Counts cannot be converted to job time or summed with DMA stall time.
"""

from pathlib import Path
import re

CORE = (1 << 25) - 1
PS = 1000
WIDTHS = (26, 26, 130, 32, 32, 32, 4, 4, 4, 25, 25, 5, 5)
FIELDS = ("valid", "granted", "denied", "same_bank_loss", "dma_exclusion",
          "downstream_blocked", "mixed_overlap")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def classify(valid, granted, banks, demand, ready, downstream, dma, dma_grant, external):
    """Return core port masks. Mixed overlap is a subset of blocked-bank losses."""
    require(not granted & ~valid, "grant without a request")
    require(not external, "unexpected expansion request")
    require(dma == dma_grant, "wide request without immediate grant")
    occupied = sum(0xFF << (8*g) for g in range(4) if dma & (1 << g))
    require(occupied & downstream == occupied, "DMA lane not accepted")
    require(ready == downstream & ~occupied, "inconsistent narrow readiness")

    contenders = {}
    pending = valid
    while pending:
        # Visit active ports only. The observer zeros inactive bank fields.
        bit = pending & -pending
        shift = 5 * (bit.bit_length() - 1)
        bank = banks >> shift & 31
        banks &= ~(31 << shift)
        contenders[bank] = contenders.get(bank, 0) | bit
        pending ^= bit
    require(not banks, "address on inactive port")
    require(demand == sum(1 << b for b in contenders), "bank demand mismatch")

    same = wide = other = overlap = 0
    for bank, ports in contenders.items():
        winners = ports & granted
        if ready & (1 << bank):
            require(winners.bit_count() == 1, "expected one narrow winner")
            same |= ports ^ winners
        else:
            require(not winners, "grant at a closed bank")
            if occupied & (1 << bank):
                wide |= ports
            else:
                other |= ports
            if ports.bit_count() > 1:
                overlap |= ports
    denied = same | wide | other
    require(denied == valid & ~granted and
            denied.bit_count() == sum(x.bit_count() for x in (same, wide, other)),
            "inconsistent denial partition")
    return tuple(mask & CORE for mask in (valid, granted, denied, same, wide, other, overlap))


def rows(lines):
    require(next(lines, "") == "wingnut-tcdm-v1\n", "missing observer header")
    previous = None
    for line in lines:
        fields = line.split()
        require(line.endswith("\n") and len(fields) >= 2 and fields[1].isdecimal(), "malformed row")
        time = int(fields[1])
        if previous is None:
            require(time in (0, PS), "missing initial edge")
        else:
            require(time == previous + PS, f"edge discontinuity at {time} ps")
        previous = time
        if fields[0] == "R" and len(fields) == 2:
            yield time, None
            continue
        require(fields[0] == "T" and len(fields) == len(WIDTHS)+2, "wrong observer fields")
        values = []
        for token, width in zip(fields[2:], WIDTHS):
            require(len(token) == (width+3)//4 and re.fullmatch("[a-f0-9]+", token), "invalid mask")
            value = int(token, 16)
            require(value.bit_length() <= width, "oversize mask")
            values.append(value)
        yield time, values


def analyze(run_dir: Path, start_ps: int, stop_ps: int) -> dict:
    """Check every edge. Sum [start_ps, stop_ps), including the next lag check."""
    require(0 <= start_ps < stop_ps and start_ps % PS == stop_ps % PS == 0, "invalid time window")
    totals = {key + "_port_cycles": 0 for key in FIELDS}
    totals.update(cycles=0, dma_active_cycles=0, same_bank_loss_cycles=0,
                  soc_valid_port_cycles=0, soc_denied_port_cycles=0)
    expected = [0, 0, 0, 0]
    last = -1
    saw_reset = False
    with (run_dir / "wingnut-tcdm.log").open(encoding="ascii") as lines:
        for time, row in rows(lines):
            last = time
            if row is None:
                require(not start_ps <= time <= stop_ps, "reset within measured window")
                saw_reset = True
                expected = [0, 0, 0, 0]
                continue
            require(row[9:] == expected, f"delayed TCDM masks/counts disagree at {time} ps")
            try:
                masks = classify(*row[:9])
            except ValueError as exc:
                raise ValueError(f"{exc} at {time} ps") from exc
            active, _, blocked, lost, *_ = masks
            expected = [active, blocked, active.bit_count(), blocked.bit_count()]
            if start_ps <= time < stop_ps:
                require(saw_reset, "missing pre-window reset")
                totals["cycles"] += 1
                for name, mask in zip(FIELDS, masks):
                    totals[name + "_port_cycles"] += mask.bit_count()
                totals["same_bank_loss_cycles"] += bool(lost)
                totals["dma_active_cycles"] += bool(row[6])
                totals["soc_valid_port_cycles"] += row[0] >> 25
                totals["soc_denied_port_cycles"] += (row[0] & ~row[1]) >> 25
    require(last >= stop_ps and totals["cycles"] * PS == stop_ps - start_ps, "incomplete observation")
    return totals
