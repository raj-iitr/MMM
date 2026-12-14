"""LangGraph wiring: analyst -> reviewer -> validator -> approval.
If the analyst fails outright, the reviewer is skipped and the validator blocks."""
import json
import os
import time
from typing import Any, Callable, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

import agents
import approvals
from config import AUDIT_FILE, DEFAULT_REQUEST, LIMITATIONS
from data import current_allocation, input_hash
from validator import high_uncertainty_channels, validate


class State(TypedDict, total=False):
    use_llm: bool
    user_request: str
    approver: Optional[Callable]   # simulated approver client: hash -> signed request
    input_hash: str
    proposal: dict
    review: dict
    block_reasons: list
    validation_status: str
    proposal_hash: str
    approval: dict
    approval_status: str
    approval_note: str
    audit: list


def log(state: State, event: str, detail: Any):
    """Every step goes to the in-memory trail and to the audit file."""
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, "detail": detail}
    with open(os.getenv("AUDIT_FILE", AUDIT_FILE), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, default=str) + "\n")
    return state.get("audit", []) + [entry]


def analyst_node(s: State):
    audit = log(s, "user_request", s["user_request"])
    p = agents.analyst(s["use_llm"], s["user_request"])
    p["proposer_role"] = "agent"  # set by the system, not by the LLM
    return {"proposal": p, "audit": log({"audit": audit}, "analyst_proposal", p)}


def after_analyst(s: State):
    return "validator" if s["proposal"].get("error") else "reviewer"


def reviewer_node(s: State):
    r = agents.reviewer(s["proposal"], s["use_llm"])
    return {"review": r, "audit": log(s, "reviewer_verdict", r)}


def validator_node(s: State):
    reasons = validate(s["proposal"], s.get("review"), s["input_hash"])
    status = "BLOCKED" if reasons else "VALIDATED"
    return {"block_reasons": reasons, "validation_status": status,
            "audit": log(s, "validation", {"status": status, "reasons": reasons})}


def approval_node(s: State):
    """Simulated human approval, but with real checks: role, action, signature, proposal hash."""
    audit, note, approval = s["audit"], "", None
    if s["validation_status"] != "VALIDATED":
        return {"approval_status": "NOT_APPLICABLE", "approval_note": "", "audit": log(s, "approval", {"status": "NOT_APPLICABLE"})}
    p_hash = approvals.proposal_hash(s["proposal"]["allocation"], s["input_hash"], s["user_request"])
    status = "PENDING"
    if s.get("approver"):
        req = s["approver"](p_hash)
        ok, why = approvals.check(req, p_hash)
        if ok:
            approval = req
            status = "APPROVED" if req["action"] == "approve" else "REJECTED"
        else:
            note = f"Approval refused: {why}"
            audit = log(s, "approval_refused", {"reason": why, "request": req})
    detail = {"status": status, "note": note, "approver": (approval or {}).get("approver_id")}
    return {"approval_status": status, "approval_note": note, "proposal_hash": p_hash,
            "approval": approval, "audit": log({"audit": audit}, "approval", detail)}


def build_graph():
    g = StateGraph(State)
    for name, fn in [("analyst", analyst_node), ("reviewer", reviewer_node),
                     ("validator", validator_node), ("approval", approval_node)]:
        g.add_node(name, fn)
    g.add_edge(START, "analyst")
    g.add_conditional_edges("analyst", after_analyst, {"reviewer": "reviewer", "validator": "validator"})
    g.add_edge("reviewer", "validator")
    g.add_edge("validator", "approval")
    g.add_edge("approval", END)
    return g.compile()


def run(use_llm=True, approver=None, user_request=DEFAULT_REQUEST) -> dict:
    """approver: optional callable(proposal_hash) -> signed approval request (simulates a human client)."""
    h = input_hash()
    final = build_graph().invoke({"use_llm": use_llm, "approver": approver, "user_request": user_request,
                                  "input_hash": h, "audit": []})
    assert input_hash() == h, "inputs changed during run"
    p, review = final["proposal"], final.get("review") or {}
    blocked = final["validation_status"] == "BLOCKED"
    return {
        "current_allocation": current_allocation(),
        "recommended_allocation": p.get("allocation"),
        "rationale": p.get("rationale", []),
        "risk_flags": {"high_uncertainty_channels": high_uncertainty_channels(),
                       "agent_flagged": p.get("risk_flags", []),
                       "reviewer_concerns": review.get("concerns", [])},
        "review": review or None,
        "user_request": user_request,
        "validation_status": final["validation_status"],
        "approval_status": final["approval_status"],
        "approval_note": final.get("approval_note", ""),
        "approval": final.get("approval"),
        "proposal_hash": final.get("proposal_hash"),
        "input_hash": h,
        "block_reasons": final["block_reasons"] if blocked else [],
        "agent_source": {"analyst": p.get("source"), "reviewer": review.get("source")},
        "limitations": LIMITATIONS,
    }
