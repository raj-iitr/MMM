"""Analyst and Reviewer agents (LangChain + OpenRouter), with a rule-based fallback."""
import json
import os
import re

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from config import BASE_URL, MODEL, RULES
from data import CHANNELS, current_allocation
from validator import high_uncertainty_channels


def _llm():
    return ChatOpenAI(model=MODEL, base_url=BASE_URL, api_key=os.environ["OPENROUTER_API_KEY"],
                      temperature=0, timeout=60, max_retries=1)


def _ask_json(system: str, user: str) -> dict:
    text = _llm().invoke([SystemMessage(content=system), HumanMessage(content=user)]).content
    match = re.search(r"\{.*\}", text, re.DOTALL)
    return json.loads(match.group(0))


def _table():
    return json.dumps([c.__dict__ for c in CHANNELS])


def analyst(use_llm=True, user_request="") -> dict:
    """Propose a new allocation. Returns dict; 'source' tells us LLM or fallback."""
    flags = high_uncertainty_channels()
    if use_llm:
        try:
            out = _ask_json(
                "You are an MMM analyst. Reply with JSON only: "
                '{"allocation": {channel: spend}, "rationale": [str], "risk_flags": [channels with high uncertainty]}. '
                "Rules: total must stay 300 INR lakh; Television >= 80; each channel changes by at most 25%. "
                "Use marginal ROAS, not average ROAS. Flag channels with wide credible intervals. "
                "Do not claim any revenue uplift numbers.",
                f"User request: {user_request}\nData (spend in INR lakh): {_table()}")
            out["source"] = "llm"
            return out
        except Exception as e:  # network, key, parse errors
            fallback_reason = f"LLM failed: {type(e).__name__}: {e}"
    else:
        fallback_reason = "LLM disabled"
    # Fallback: shift money from low marginal ROAS channels to higher ones.
    alloc = current_allocation()
    alloc.update({"Programmatic": 37.5, "Search": 30.0, "YouTube": 75.0, "Meta": 57.5})
    return {
        "allocation": alloc,
        "rationale": [
            "Programmatic has marginal ROAS 0.9 (<1): cut by the maximum 25%.",
            "Search has high average ROAS (5.1) but low marginal ROAS (1.2): it looks saturated, so cut by 25%.",
            "YouTube (mROAS 2.6, moderate uncertainty) gets the largest increase, capped at +25%.",
            "Meta has the highest mROAS (2.9) but a very wide interval (0.8-6.8): only a smaller increase.",
            "Television unchanged (floor 80 respected, narrow interval).",
        ],
        "risk_flags": sorted(flags),
        "source": "fallback_rules",
        "fallback_reason": fallback_reason,
    }


def reviewer(proposal: dict, use_llm=True) -> dict:
    """Challenge the proposal. Returns verdict + concerns."""
    if use_llm:
        try:
            out = _ask_json(
                "You are a skeptical decision reviewer for an MMM budget proposal. Reply with JSON only: "
                '{"verdict": "approve"|"approve_with_concerns"|"reject", "concerns": [str], '
                '"unsupported_assumptions": [str]}. Check the evidence against the data, uncertainty, '
                "and any unsupported performance claims.",
                f"Data: {_table()}\nProposal: {json.dumps(proposal)}")
            out["source"] = "llm"
            return out
        except Exception as e:
            reason = f"LLM failed: {type(e).__name__}: {e}"
    else:
        reason = "LLM disabled"
    return {
        "verdict": "approve_with_concerns",
        "concerns": [
            "Meta increase relies on a very wide credible interval (0.8-6.8); lower bound is below break-even.",
            "Marginal ROAS has no uncertainty interval; the gain from large moves may be overstated.",
        ],
        "unsupported_assumptions": [
            "Marginal ROAS stays constant across a 25% spend change.",
            "No channel interactions or seasonality.",
        ],
        "source": "fallback_rules",
        "fallback_reason": reason,
    }
