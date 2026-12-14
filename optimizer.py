"""Data-driven proposal (used when the LLM analyst fails or in --no-llm mode).
Greedy transfer from the lowest to the highest uncertainty-adjusted marginal ROAS, inside policy bounds.
With linear returns this greedy is the exact optimum, so it is also easy to explain."""
from config import RULES
from data import CHANNELS
from policy import channel_bounds
from validator import high_uncertainty_channels


def adjusted_scores(channels, rules):
    """mROAS shrunk by interval width: wide interval = less trust in the point estimate."""
    return {c.name: c.mroas * (1 - rules["uncertainty_penalty"] * min(1.0, (c.ci_high - c.ci_low) / c.roas))
            for c in channels}


def propose(channels=CHANNELS, rules=RULES):
    bounds = channel_bounds(channels, rules)
    scores = adjusted_scores(channels, rules)
    alloc = {c.name: float(c.spend) for c in channels}
    for n, (lo, hi) in bounds.items():
        if not lo - 1e-9 <= alloc[n] <= hi + 1e-9:
            raise ValueError(f"Current spend of {n} is outside policy bounds; cannot rebalance safely")
    rationale = [f"Score = marginal ROAS x (1 - {rules['uncertainty_penalty']} x min(1, relative CI width)). "
                 + ", ".join(f"{n} {v:.2f}" for n, v in sorted(scores.items(), key=lambda kv: -kv[1])) + "."]
    while True:
        donors = sorted((n for n in alloc if alloc[n] > bounds[n][0] + 1e-9), key=lambda n: scores[n])
        receivers = sorted((n for n in alloc if alloc[n] < bounds[n][1] - 1e-9), key=lambda n: -scores[n])
        pair = next(((d, r) for r in receivers for d in donors
                     if d != r and scores[r] - scores[d] >= rules["min_score_gap"]), None)
        if pair is None:
            break
        d, r = pair
        amt = min(alloc[d] - bounds[d][0], bounds[r][1] - alloc[r])
        alloc[d] -= amt
        alloc[r] += amt
        rationale.append(f"Moved {amt:g} from {d} (score {scores[d]:.2f}) to {r} (score {scores[r]:.2f}).")
    held = [n for n in alloc if abs(alloc[n] - next(c.spend for c in channels if c.name == n)) < 1e-9]
    rationale.append("Unchanged (no transfer beats the minimum score gap): " + ", ".join(held) + ".")
    return {"allocation": {n: v for n, v in alloc.items()}, "rationale": rationale,
            "risk_flags": sorted(high_uncertainty_channels(channels, rules)), "source": "optimizer"}
