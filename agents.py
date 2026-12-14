"""Analyst and Reviewer. Failure rules:
- Analyst LLM fails -> data-driven optimizer proposal (still reviewed + validated).
- Reviewer LLM fails -> verdict "error": the validator BLOCKS. A failed reviewer never approves.
- --no-llm mode uses the optimizer and a deterministic reviewer (real checks, can reject)."""
import json
import os
import re

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

import optimizer
from config import BASE_URL, MODEL, RULES
from data import CHANNELS, current_allocation
from policy import policy_text
from schemas import AnalystOut, ReviewOut
from validator import high_uncertainty_channels


def _llm():
    return ChatOpenAI(model=MODEL, base_url=BASE_URL, api_key=os.environ["OPENROUTER_API_KEY"],
                      temperature=0, timeout=60, max_retries=1)


def _ask(system: str, user: str, schema):
    """LLM call -> JSON -> strict schema. Any problem raises, which callers treat as agent failure."""
    text = _llm().invoke([SystemMessage(content=system), HumanMessage(content=user)]).content
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("No JSON in model reply")
    return schema.model_validate(json.loads(match.group(0))).model_dump()


def _table():
    return json.dumps([c.__dict__ for c in CHANNELS])


def analyst(use_llm=True, user_request="") -> dict:
    reason = "LLM disabled"
    if use_llm:
        try:
            out = _ask(
                "You are an MMM analyst. Reply with JSON only: "
                '{"allocation": {channel: spend}, "rationale": [str], "risk_flags": [channels with high uncertainty]}. '
                + policy_text(CHANNELS, RULES) +
                " Use marginal ROAS, not average ROAS. Flag channels with wide credible intervals. "
                "Do not claim any revenue uplift numbers.",
                f"User request: {user_request}\nData (spend in INR lakh): {_table()}", AnalystOut)
            out["source"] = "llm"
            return out
        except Exception as e:
            reason = f"LLM failed: {type(e).__name__}: {e}"
    try:
        p = optimizer.propose()
        p["fallback_reason"] = reason
        return p
    except Exception as e:  # even the optimizer failed (e.g. infeasible policies)
        return {"error": f"{reason}; optimizer failed: {type(e).__name__}: {e}", "source": "failed"}


def deterministic_review(proposal: dict) -> dict:
    """Rule-based reviewer used offline. It really checks the proposal and can reject."""
    cur = current_allocation()
    delta = {k: proposal["allocation"][k] - cur[k] for k in cur}
    m = {c.name: c.mroas for c in CHANNELS}
    flagged = high_uncertainty_channels()
    concerns, verdict = [], "approve_with_concerns"
    for ch, why in flagged.items():
        if delta[ch] > 0:
            concerns.append(f"Increases {ch} by {delta[ch]:g} although uncertainty is high ({'; '.join(why)}).")
    up = [k for k, v in delta.items() if v > 1e-9]
    down = [k for k, v in delta.items() if v < -1e-9]
    bad = [(d, u) for d in down for u in up if m[d] > m[u]]
    if bad:
        verdict = "reject"
        concerns.append("Moves money from higher to lower marginal ROAS: " + ", ".join(f"{d}->{u}" for d, u in bad))
    concerns.append("Marginal ROAS has no interval of its own; gains from large moves may be overstated.")
    return {"verdict": verdict, "concerns": concerns,
            "unsupported_assumptions": ["Marginal ROAS stays constant over the move.",
                                        "No channel interactions or seasonality."],
            "source": "deterministic"}


def reviewer(proposal: dict, use_llm=True) -> dict:
    if not use_llm:
        return deterministic_review(proposal)
    try:
        out = _ask(
            "You are a skeptical decision reviewer for an MMM budget proposal. Reply with JSON only: "
            '{"verdict": "approve"|"approve_with_concerns"|"reject", "concerns": [str], '
            '"unsupported_assumptions": [str]}. Rules the proposal must follow: ' + policy_text(CHANNELS, RULES) +
            " Check the evidence against the data, uncertainty, and any unsupported performance claims.",
            f"Data: {_table()}\nProposal: {json.dumps(proposal)}", ReviewOut)
        out["source"] = "llm"
        return out
    except Exception as e:
        return {"verdict": "error", "concerns": [], "unsupported_assumptions": [], "source": "failed",
                "error": f"{type(e).__name__}: {e}"}
