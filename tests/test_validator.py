"""Validator: business rules and malformed input (must never raise, must fail closed)."""
import copy
import math

import pytest

from config import RULES
from data import input_hash
from validator import high_uncertainty_channels, validate

H = input_hash()
GOOD = {"proposer_role": "agent", "risk_flags": ["Meta", "YouTube"],
        "allocation": {"Television": 100, "YouTube": 75, "Meta": 57.5, "Search": 30, "Programmatic": 37.5}}
REVIEW = {"verdict": "approve_with_concerns", "concerns": [], "source": "llm"}


def check(alloc_changes=None, review=REVIEW, rules=RULES, **over):
    p = copy.deepcopy(GOOD)
    p["allocation"].update(alloc_changes or {})
    p.update(over)
    return validate(p, review, H, rules)


def test_valid():
    assert check() == []

def test_wrong_total():
    assert any("Total" in r for r in check({"Meta": 60}))

def test_tv_floor():
    assert any("floor" in x for x in check({"Television": 70, "Meta": 87.5}))

def test_over_25_pct():
    assert any("changed" in r for r in check({"Search": 52, "Programmatic": 15.5}))

def test_unreviewed_blocked():
    assert "Proposal was not reviewed" in validate(GOOD, None, H)

def test_reviewer_reject_blocks():
    assert validate(GOOD, {"verdict": "reject", "concerns": ["x"], "source": "llm"}, H)

def test_tampered_inputs():
    assert "Model inputs were modified" in validate(GOOD, REVIEW, "bad-hash")

def test_unauthorized_role():
    assert "Unauthorized proposer role" in check(proposer_role="human")

def test_missing_uncertainty_flag():
    assert any("not flagged" in r for r in check(risk_flags=[]))

def test_flag_criterion():
    assert set(high_uncertainty_channels()) == {"Meta", "YouTube"}


# ---- malformed input: the bypasses ----
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, "50", None, True, [50], {"a": 1}])
def test_bad_values_blocked(bad):
    assert check({"Meta": bad}), f"{bad!r} must be blocked"

def test_nan_does_not_slip_through_total():
    r = check({"Meta": math.nan})
    assert any("Non-numeric" in x for x in r)

@pytest.mark.parametrize("proposal", [None, [], "x", 5, {}, {"proposer_role": "agent"},
                                      {"proposer_role": "agent", "allocation": []},
                                      {"proposer_role": "agent", "allocation": {"Television": 300}}])
def test_malformed_proposals_never_raise(proposal):
    assert validate(proposal, REVIEW, H)

@pytest.mark.parametrize("review", [None, [], "ok", {}, {"verdict": "maybe", "source": "llm"},
                                    {"verdict": "approve", "source": "unknown"}, {"verdict": "approve"}])
def test_malformed_reviews_blocked(review):
    assert validate(GOOD, review, H)

def test_extra_and_missing_channels():
    p = copy.deepcopy(GOOD); p["allocation"]["Radio"] = 0
    assert any("mismatch" in r for r in validate(p, REVIEW, H))
    p = copy.deepcopy(GOOD); del p["allocation"]["Meta"]
    assert any("mismatch" in r for r in validate(p, REVIEW, H))

def test_risk_flags_wrong_type():
    assert any("risk_flags" in r for r in check(risk_flags="Meta"))

def test_negative_spend():
    assert any("Negative" in r for r in check({"Programmatic": -5, "Meta": 92.5}))

def test_analyst_error_blocks():
    assert any("Analyst failed" in r for r in validate({"error": "boom"}, None, H))

def test_failed_reviewer_blocks():
    r = validate(GOOD, {"verdict": "error", "source": "failed", "error": "timeout"}, H)
    assert any("Reviewer unavailable" in x for x in r)


# ---- new policies come from config only ----
def test_new_policy_max_spend_and_frozen():
    rules = {**RULES, "max_spend": {"YouTube": 70}, "frozen_channels": ["Search"]}
    r = check(rules=rules)
    assert any("above max" in x for x in r) and any("frozen" in x for x in r)
