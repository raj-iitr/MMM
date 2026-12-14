"""Deterministic validation layer. Never trusts the agents. Fails closed: any error = BLOCKED."""
import math

from config import PROPOSER_ID, RULES
from data import CHANNELS, current_allocation, input_hash
from policy import channel_bounds

VERDICTS = {"approve", "approve_with_concerns", "reject"}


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


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate(proposal, review, expected_hash, rules=RULES):
    """Returns a list of block reasons. Empty list = valid. Never raises."""
    try:
        return _validate(proposal, review, expected_hash, rules)
    except Exception as e:  # fail closed
        return [f"Validator error, blocked for safety: {type(e).__name__}"]


def _validate(proposal, review, expected_hash, rules):
    if not isinstance(proposal, dict):
        return ["Proposal is not an object"]
    if proposal.get("error"):
        return [f"Analyst failed: {proposal['error']}"]
    reasons = []
    current = current_allocation()
    rec = proposal.get("allocation")

    if proposal.get("proposer_role") != "agent":
        reasons.append("Unauthorized proposer role")
    if input_hash() != expected_hash:
        reasons.append("Model inputs were modified")

    # ---- allocation shape: strict, before any arithmetic ----
    if not isinstance(rec, dict):
        return reasons + ["Proposal has no allocation"]
    if set(rec) != set(current):
        return reasons + [f"Channel mismatch: {sorted(map(str, set(rec) ^ set(current)))}"]
    bad = [k for k, v in rec.items() if not _is_number(v)]
    if bad:
        return reasons + [f"Non-numeric, NaN, infinite or boolean spend for: {sorted(bad)}"]
    if any(v < 0 for v in rec.values()):
        reasons.append("Negative spend")

    # ---- business rules ----
    total = sum(rec.values())
    if abs(total - rules["total_budget"]) > rules["tolerance"]:
        reasons.append(f"Total {total} != budget {rules['total_budget']}")
    tol = rules["tolerance"]
    for ch, floor in rules["min_spend"].items():
        if rec[ch] < floor - tol:
            reasons.append(f"{ch} spend {rec[ch]} below floor {floor}")
    for ch, top in rules["max_spend"].items():
        if rec[ch] > top + tol:
            reasons.append(f"{ch} spend {rec[ch]} above max {top}")
    for ch in rules["frozen_channels"]:
        if abs(rec[ch] - current[ch]) > tol:
            reasons.append(f"{ch} is frozen but was changed")
    for ch, orig in current.items():
        change = abs(rec[ch] - orig) / orig
        if change > rules["max_change_pct"] + tol:
            reasons.append(f"{ch} changed {change:.1%} > {rules['max_change_pct']:.0%}")

    # ---- independent review must exist, come from an accepted source, and not reject ----
    if not isinstance(review, dict):
        reasons.append("Proposal was not reviewed")
    else:
        verdict = review.get("verdict")
        if verdict == "error" or review.get("source") == "failed":
            reasons.append(f"Reviewer unavailable, no independent review: {review.get('error', 'unknown')}")
        elif verdict not in VERDICTS:
            reasons.append("Proposal was not reviewed (invalid verdict)")
        elif review.get("source") not in rules["accepted_review_sources"]:
            reasons.append(f"Review source '{review.get('source')}' is not accepted")
        elif verdict == "reject":
            reasons.append("Reviewer rejected the proposal: " + "; ".join(map(str, review.get("concerns", []))))

    # ---- uncertainty flags ----
    flags = proposal.get("risk_flags")
    if not isinstance(flags, list):
        reasons.append("risk_flags must be a list")
        flags = []
    missing = set(high_uncertainty_channels(CHANNELS, rules)) - set(flags)
    if missing:
        reasons.append(f"High-uncertainty channels not flagged: {sorted(missing)}")
    return reasons
