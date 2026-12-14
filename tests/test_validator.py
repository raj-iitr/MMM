import copy
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from data import input_hash
from graph import run
from validator import high_uncertainty_channels, validate

H = input_hash()
GOOD = {"proposer_role": "agent", "risk_flags": ["Meta", "YouTube"],
        "allocation": {"Television": 100, "YouTube": 75, "Meta": 57.5, "Search": 30, "Programmatic": 37.5}}
REVIEW = {"verdict": "approve_with_concerns", "concerns": []}


def check(alloc_changes=None, **over):
    p = copy.deepcopy(GOOD)
    p["allocation"].update(alloc_changes or {})
    p.update(over)
    return validate(p, over.get("review_", REVIEW), H)


def test_valid():
    assert check() == []

def test_wrong_total():
    assert any("Total" in r for r in check({"Meta": 60}))

def test_tv_floor():
    r = check({"Television": 70, "Meta": 87.5})
    assert any("floor" in x for x in r)

def test_over_25_pct():
    assert any("changed" in r for r in check({"Search": 52, "Programmatic": 15.5}))

def test_unreviewed_blocked():
    assert "Proposal was not reviewed" in validate(GOOD, None, H)

def test_reviewer_reject_blocks():
    assert validate(GOOD, {"verdict": "reject", "concerns": ["x"]}, H)

def test_tampered_inputs():
    assert "Model inputs were modified" in validate(GOOD, REVIEW, "bad-hash")

def test_unauthorized_role():
    assert "Unauthorized proposer role" in check(proposer_role="human")

def test_missing_uncertainty_flag():
    assert any("not flagged" in r for r in check(risk_flags=[]))

def test_flag_criterion():
    assert set(high_uncertainty_channels()) == {"Meta", "YouTube"}

def test_end_to_end_fallback(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = run(use_llm=False)
    assert out["validation_status"] == "VALIDATED" and out["approval_status"] == "PENDING"
    assert run(use_llm=False, decision="approve")["approval_status"] == "APPROVED"


# ---- extra tests: unauthorized approval, agent failure/timeout, blocked flow, output shape ----
import agents
import json as _json


def test_unauthorized_approval_attempt(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = run(use_llm=False, decision="approve", approver_role="agent")
    assert out["approval_status"] == "PENDING"
    assert "Unauthorized" in out["approval_note"]
    assert "Unauthorized approval attempt" in (tmp_path / "audit.log").read_text()


def test_agent_timeout_falls_back(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "x")
    def boom():
        raise TimeoutError("timeout")
    monkeypatch.setattr(agents, "_llm", boom)
    out = run(use_llm=True)
    assert out["agent_source"] == {"analyst": "fallback_rules", "reviewer": "fallback_rules"}
    assert out["validation_status"] == "VALIDATED"


def test_blocked_flow_has_reason_and_no_approval(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bad = dict(GOOD["allocation"], Television=70, Meta=87.5)
    monkeypatch.setattr(agents, "analyst", lambda use_llm=True, user_request="": {
        "allocation": bad, "rationale": [], "risk_flags": ["Meta", "YouTube"]})
    out = run(use_llm=False, decision="approve")
    assert out["validation_status"] == "BLOCKED"
    assert out["approval_status"] == "NOT_APPLICABLE"
    assert out["block_reasons"]


def test_output_has_required_fields(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = run(use_llm=False)
    for k in ["current_allocation", "recommended_allocation", "rationale", "risk_flags",
              "validation_status", "approval_status", "block_reasons"]:
        assert k in out
    _json.dumps(out)  # must be serialisable


def test_audit_log_has_all_events(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run(use_llm=False)
    events = [_json.loads(l)["event"] for l in (tmp_path / "audit.log").read_text().splitlines()]
    assert events == ["user_request", "analyst_proposal", "reviewer_verdict", "validation", "approval"]
