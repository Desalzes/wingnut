"""Descriptive paired comparisons. Flags are screening rules, not significance tests."""
from statistics import median


def paired(pairs, active):
    ratios = [base / candidate for base, candidate in pairs]
    flags = []
    if len(ratios) < 5:
        flags.append("few_pairs")
    if not active:
        flags.append("no_policy_activity")
    if min(ratios) <= 1 <= max(ratios):
        flags.append("mixed_or_tied")
    if max(ratios) / min(ratios) > 1.2:
        flags.append("wide_spread")
    return dict(paired_median=round(median(ratios), 4),
                paired_range=[round(min(ratios), 4), round(max(ratios), 4)],
                wins=sum(x > 1 for x in ratios), pairs=len(ratios), flags=flags)
