"""One place that turns RULES into bounds and prompt text. Used by validator, optimizer and agents."""
import math


def channel_bounds(channels, rules):
    """(low, high) allowed spend per channel, from every policy in RULES."""
    cap = rules["max_change_pct"]
    bounds = {}
    for c in channels:
        lo = max(c.spend * (1 - cap), rules["min_spend"].get(c.name, 0.0))
        hi = min(c.spend * (1 + cap), rules["max_spend"].get(c.name, math.inf))
        if c.name in rules["frozen_channels"]:
            lo = hi = c.spend
        bounds[c.name] = (lo, hi)
    if not sum(b[0] for b in bounds.values()) <= rules["total_budget"] <= sum(b[1] for b in bounds.values()):
        raise ValueError("Policies are infeasible: no allocation can meet the total budget")
    return bounds


def policy_text(channels, rules):
    """Rules as plain text for the LLM prompt, so prompt and validator cannot drift apart."""
    lines = [f"Total budget must stay exactly {rules['total_budget']:g} INR lakh.",
             f"Each channel may change by at most {rules['max_change_pct']:.0%} of its original spend."]
    lines += [f"{n} spend must be at least {v:g}." for n, v in rules["min_spend"].items()]
    lines += [f"{n} spend must be at most {v:g}." for n, v in rules["max_spend"].items()]
    lines += [f"{n} is frozen: keep its spend unchanged." for n in rules["frozen_channels"]]
    b = channel_bounds(channels, rules)
    lines.append("Allowed range per channel: " + "; ".join(f"{n} {lo:g} to {hi:g}" for n, (lo, hi) in b.items()) + ".")
    return " ".join(lines)
