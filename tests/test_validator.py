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
