"""LangGraph wiring: analyst -> reviewer -> validator -> approval."""
import json
import os
import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

import agents
from config import AUDIT_FILE, DEFAULT_REQUEST, LIMITATIONS
from data import current_allocation, input_hash
from validator import high_uncertainty_channels, validate


class State(TypedDict, total=False):
    use_llm: bool
    user_request: str
    approval_note: str
    approver_decision: str      # "pending" | "approve" | "reject"
    approver_role: str
    input_hash: str
    proposal: dict
    review: dict
    block_reasons: list
    validation_status: str
    approval_status: str
    audit: list


def log(state: State, event: str, detail: Any):
    """Every step is appended to the in-memory trail and to audit.log."""
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, "detail": detail}
    with open(os.getenv("AUDIT_FILE", AUDIT_FILE), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return state.get("audit", []) + [entry]


def analyst_node(s: State):
    audit = log(s, "user_request", s["user_request"])
    p = agents.analyst(s["use_llm"], s["user_request"])
    p["proposer_role"] = "agent"  # set by the system, not by the LLM
    return {"proposal": p, "audit": log({"audit": audit}, "analyst_proposal", p)}


def reviewer_node(s: State):
    r = agents.reviewer(s["proposal"], s["use_llm"])
    return {"review": r, "audit": log(s, "reviewer_verdict", r)}


def validator_node(s: State):
    reasons = validate(s["proposal"], s.get("review"), s["input_hash"])
    status = "BLOCKED" if reasons else "VALIDATED"
    return {"block_reasons": reasons, "validation_status": status,
            "audit": log(s, "validation", {"status": status, "reasons": reasons})}


def approval_node(s: State):
    """Simulated human approval. Nothing is ever executed."""
    decision = s.get("approver_decision")
    note = ""
    if s["validation_status"] != "VALIDATED":
        status = "NOT_APPLICABLE"
    elif decision in ("approve", "reject") and s.get("approver_role") != "human":
        status = "PENDING"  # only a human may decide
        note = f"Unauthorized approval attempt by role '{s.get('approver_role')}' ignored."
    elif s.get("approver_role") != "human":
        status = "PENDING"
    else:
        status = {"approve": "APPROVED", "reject": "REJECTED"}.get(decision, "PENDING")
    audit = log(s, "approval", {"status": status, "note": note, "role": s.get("approver_role")})
    return {"approval_status": status, "approval_note": note, "audit": audit}


def build_graph():
    g = StateGraph(State)
    g.add_node("analyst", analyst_node)
    g.add_node("reviewer", reviewer_node)
    g.add_node("validator", validator_node)
    g.add_node("approval", approval_node)
    g.add_edge(START, "analyst")
    g.add_edge("analyst", "reviewer")
    g.add_edge("reviewer", "validator")
    g.add_edge("validator", "approval")
    g.add_edge("approval", END)
    return g.compile()


def run(use_llm=True, decision="pending", approver_role="human", user_request=DEFAULT_REQUEST) -> dict:
    h = input_hash()
    final = build_graph().invoke({
        "use_llm": use_llm, "approver_decision": decision, "approver_role": approver_role,
        "user_request": user_request,
        "input_hash": h, "audit": [],
    })
    assert input_hash() == h, "inputs changed during run"
    p = final["proposal"]
    blocked = final["validation_status"] == "BLOCKED"
    return {
        "current_allocation": current_allocation(),
        "recommended_allocation": p.get("allocation"),
        "rationale": p.get("rationale", []),
        "risk_flags": {"high_uncertainty_channels": high_uncertainty_channels(),
                       "agent_flagged": p.get("risk_flags", []),
                       "reviewer_concerns": final["review"].get("concerns", [])},
        "review": final["review"],
        "validation_status": final["validation_status"],
        "user_request": user_request,
        "approval_status": final["approval_status"],
        "approval_note": final.get("approval_note", ""),
        "block_reasons": final["block_reasons"] if blocked else [],
        "agent_source": {"analyst": p.get("source"), "reviewer": final["review"].get("source")},
        "limitations": LIMITATIONS,
    }
