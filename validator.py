"""Deterministic validation layer. Never trusts the LLM agents."""
from config import RULES
from data import CHANNELS, current_allocation, input_hash


def high_uncertainty_channels(channels=CHANNELS, rules=RULES):
    """Flag if relative CI width > threshold OR CI lower bound < break-even."""
    flagged = {}
    for c in channels:
        width = (c.ci_high - c.ci_low) / c.roas
        reasons = []
        if width > rules["max_rel_ci_width"]:
            reasons.append(f"relative CI width {width:.0%} > {rules['max_rel_ci_width']:.0%}")
        if c.ci_low < rules["breakeven_roas"]:
            reasons.append(f"CI lower bound {c.ci_low} < break-even {rules['breakeven_roas']}")
        if reasons:
            flagged[c.name] = reasons
    return flagged


def validate(proposal, review, expected_hash, rules=RULES):
    """Returns a list of block reasons. Empty list = valid."""
    reasons = []
    current = current_allocation()
    rec = (proposal or {}).get("allocation")

    # Authorization: only an agent may propose; execution is never allowed here.
    if (proposal or {}).get("proposer_role") != "agent":
        reasons.append("Unauthorized proposer role")
    if not isinstance(rec, dict):
        return reasons + ["Proposal has no allocation"]

    # Inputs untouched
    if input_hash() != expected_hash:
        reasons.append("Model inputs were modified")

    # Channels
    if set(rec) != set(current):
        reasons.append(f"Channel mismatch: {sorted(set(rec) ^ set(current))}")
        return reasons
    try:
        rec = {k: float(v) for k, v in rec.items()}
    except (TypeError, ValueError):
        return reasons + ["Allocation contains non-numeric values"]
    if any(v < 0 for v in rec.values()):
        reasons.append("Negative spend")

    # Budget
    total = sum(rec.values())
    if abs(total - rules["total_budget"]) > rules["tolerance"]:
        reasons.append(f"Total {total} != budget {rules['total_budget']}")

    # Floors
    for ch, floor in rules["min_spend"].items():
        if rec[ch] < floor - rules["tolerance"]:
            reasons.append(f"{ch} spend {rec[ch]} below floor {floor}")

    # Max change
    for ch, orig in current.items():
        change = abs(rec[ch] - orig) / orig
        if change > rules["max_change_pct"] + rules["tolerance"]:
            reasons.append(f"{ch} changed {change:.1%} > {rules['max_change_pct']:.0%}")

    # Review must exist and not reject
    if not review or review.get("verdict") not in ("approve", "approve_with_concerns", "reject"):
        reasons.append("Proposal was not reviewed")
    elif review["verdict"] == "reject":
        reasons.append("Reviewer rejected the proposal: " + "; ".join(review.get("concerns", [])))

    # High-uncertainty channels must be flagged by the proposal
    missing = set(high_uncertainty_channels()) - set(proposal.get("risk_flags", []))
    if missing:
        reasons.append(f"High-uncertainty channels not flagged: {sorted(missing)}")

    return reasons
