"""Optimizer, policy, agent failure, approvals and the end-to-end graph."""
import copy
import dataclasses
import json
import random

import pytest

import agents
import approvals
import data
import optimizer
from config import RULES
from data import CHANNELS
from graph import run
from policy import channel_bounds, policy_text
from validator import validate

GOODALLOC = {"Television": 100, "YouTube": 75, "Meta": 57.5, "Search": 30, "Programmatic": 37.5}


def alice(action="approve", who="alice"):
    return lambda h: approvals.make_request(who, action, h)


@pytest.fixture(autouse=True)
def in_tmp(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")


# ---------------- success + audit + shape ----------------
def test_success_offline_pending_then_approved():
    out = run(use_llm=False)
    assert (out["validation_status"], out["approval_status"]) == ("VALIDATED", "PENDING")
    assert run(use_llm=False, approver=alice())["approval_status"] == "APPROVED"
    assert run(use_llm=False, approver=alice("reject", "carol"))["approval_status"] == "REJECTED"

def test_output_fields_and_json():
    out = run(use_llm=False)
    for k in ["current_allocation", "recommended_allocation", "rationale", "risk_flags",
              "validation_status", "approval_status", "block_reasons", "proposal_hash"]:
        assert k in out
    json.dumps(out)

def test_audit_events(tmp_path):
    run(use_llm=False, approver=alice())
    ev = [json.loads(l)["event"] for l in (tmp_path / "audit.log").read_text().splitlines()]
    assert ev == ["user_request", "analyst_proposal", "reviewer_verdict", "validation", "approval"]


# ---------------- authorization / integrity ----------------
@pytest.mark.parametrize("who,action", [("bob", "approve"), ("carol", "approve"), ("agent", "approve"),
                                        ("mallory", "approve"), ("bob", "reject")])
def test_unauthorized_approval_refused(who, action, tmp_path):
    out = run(use_llm=False, approver=alice(action, who))
    assert out["approval_status"] == "PENDING" and "refused" in out["approval_note"]
    assert "approval_refused" in (tmp_path / "audit.log").read_text()

def test_approval_for_other_proposal_refused():
    out = run(use_llm=False, approver=lambda h: approvals.make_request("alice", "approve", "0" * 64))
    assert out["approval_status"] == "PENDING" and "hash" in out["approval_note"]

def test_forged_signature_refused():
    def forged(h):
        r = approvals.make_request("alice", "approve", h); r["signature"] = "00" * 32; return r
    assert run(use_llm=False, approver=forged)["approval_status"] == "PENDING"

def test_signature_not_reusable_for_other_action():
    def swap(h):
        r = approvals.make_request("carol", "reject", h); r["action"] = "approve"; return r
    assert run(use_llm=False, approver=swap)["approval_status"] == "PENDING"

@pytest.mark.parametrize("req", [None, "x", {}, {"approver_id": "alice"}])
def test_malformed_approval_requests(req):
    assert run(use_llm=False, approver=lambda h: req)["approval_status"] == "PENDING"

def test_blocked_proposal_cannot_be_approved(monkeypatch):
    bad = dict(GOODALLOC, Television=70, Meta=87.5)
    monkeypatch.setattr(agents, "analyst", lambda use_llm=True, user_request="": {
        "allocation": bad, "rationale": [], "risk_flags": ["Meta", "YouTube"], "source": "llm"})
    out = run(use_llm=False, approver=alice())
    assert out["validation_status"] == "BLOCKED" and out["approval_status"] == "NOT_APPLICABLE" and out["block_reasons"]

def test_execution_gate_detects_tampering():
    out = run(use_llm=False, approver=alice())
    approvals.verify_for_execution(out)                       # intact: ok
    tampered = copy.deepcopy(out); tampered["recommended_allocation"]["Meta"] += 1
    with pytest.raises(PermissionError):
        approvals.verify_for_execution(tampered)
    with pytest.raises(PermissionError):
        approvals.verify_for_execution(run(use_llm=False))    # pending: not executable


# ---------------- agent failure and recovery ----------------
def _boom():
    raise TimeoutError("simulated timeout")

def test_reviewer_failure_blocks(monkeypatch):
    monkeypatch.setattr(agents, "_llm", _boom)
    out = run(use_llm=True, approver=alice())
    assert out["agent_source"]["reviewer"] == "failed"
    assert out["validation_status"] == "BLOCKED" and out["approval_status"] == "NOT_APPLICABLE"
    assert any("Reviewer unavailable" in r for r in out["block_reasons"])

def test_analyst_failure_uses_optimizer_but_still_needs_review(monkeypatch):
    monkeypatch.setattr(agents, "_llm", _boom)
    out = run(use_llm=True)
    assert out["agent_source"]["analyst"] == "optimizer"       # recovered
    assert out["validation_status"] == "BLOCKED"                # but no review -> no approval path

def test_analyst_total_failure_skips_reviewer(monkeypatch):
    monkeypatch.setattr(agents, "analyst", lambda use_llm=True, user_request="": {"error": "dead", "source": "failed"})
    out = run(use_llm=True)
    assert out["validation_status"] == "BLOCKED" and out["review"] is None

def test_llm_garbage_reply_is_failure(monkeypatch):
    class Fake:
        def __init__(self, t): self.t = t
        def invoke(self, _): return type("R", (), {"content": self.t})()
    for text in ["no json here", '{"allocation": {"Meta": NaN}, "rationale": [], "risk_flags": []}',
                 '{"verdict": "maybe", "concerns": [], "unsupported_assumptions": []}', "{}"]:
        monkeypatch.setattr(agents, "_llm", lambda t=text: Fake(t))
        assert agents.reviewer({"allocation": GOODALLOC}, True)["source"] == "failed"
        assert agents.analyst(True, "x")["source"] == "optimizer"

def test_llm_valid_reply_accepted(monkeypatch):
    class Fake:
        def invoke(self, _):
            return type("R", (), {"content": '```json\n{"verdict":"approve","concerns":[],"unsupported_assumptions":[]}\n```'})()
    monkeypatch.setattr(agents, "_llm", lambda: Fake())
    assert agents.reviewer({"allocation": GOODALLOC}, True)["source"] == "llm"

def test_deterministic_reviewer_can_reject():
    wrong_way = dict(GOODALLOC, Television=125, YouTube=45, Meta=50, Search=40, Programmatic=40)
    assert agents.deterministic_review({"allocation": wrong_way})["verdict"] == "reject"


# ---------------- data-driven optimizer ----------------
def check_valid(alloc, rules=RULES, channels=CHANNELS):
    b = channel_bounds(channels, rules)
    assert abs(sum(alloc.values()) - rules["total_budget"]) < 1e-6
    for n, v in alloc.items():
        assert b[n][0] - 1e-6 <= v <= b[n][1] + 1e-6

def test_optimizer_respects_constraints():
    p = optimizer.propose()
    check_valid(p["allocation"])
    assert validate({**p, "proposer_role": "agent"}, agents.deterministic_review(p), data.input_hash()) == []

def test_optimizer_responds_to_inputs():
    base = optimizer.propose()["allocation"]
    chs = tuple(dataclasses.replace(c, mroas=3.5) if c.name == "Programmatic" else c for c in CHANNELS)
    assert optimizer.propose(chs)["allocation"] != base
    assert optimizer.propose(chs)["allocation"]["Programmatic"] > base["Programmatic"]

def test_optimizer_responds_to_policy():
    rules = {**RULES, "frozen_channels": ["Search"], "max_spend": {"YouTube": 70}}
    a = optimizer.propose(CHANNELS, rules)["allocation"]
    assert a["Search"] == 40 and a["YouTube"] <= 70
    check_valid(a, rules)

def test_optimizer_property_random_data():
    rnd = random.Random(1)
    for _ in range(200):
        chs = tuple(dataclasses.replace(c, spend=rnd.uniform(20, 120), mroas=rnd.uniform(0.2, 4),
                                        roas=(r := rnd.uniform(1, 5)), ci_low=r * 0.5, ci_high=r * rnd.uniform(0.6, 2))
                    for c in CHANNELS)
        rules = {**RULES, "total_budget": sum(c.spend for c in chs), "min_spend": {}}
        a = optimizer.propose(chs, rules)["allocation"]
        check_valid(a, rules, chs)

def test_infeasible_policy_is_error():
    with pytest.raises(ValueError):
        channel_bounds(CHANNELS, {**RULES, "max_spend": {n: 10 for n in [c.name for c in CHANNELS]}})


# ---------------- policy consistency ----------------
def test_prompt_follows_rules():
    t = policy_text(CHANNELS, {**RULES, "max_change_pct": 0.1, "min_spend": {"Television": 90}})
    assert "10%" in t and "Television spend must be at least 90" in t and "25%" not in t
