"""Runs demo scenarios (good, blocked, unauthorized, agent failure) and saves
outputs/<name>.json and logs/<name>.log. Uses rule-based agents; bad proposals are injected
to show the validator blocking them.   Run: uv run python scenarios.py"""
import json
import os
import pathlib

import agents
import approvals
import graph

GOOD = {"Television": 100, "YouTube": 75, "Meta": 57.5, "Search": 30, "Programmatic": 37.5}
FLAGS = ["Meta", "YouTube"]


def fake_analyst(alloc, flags=FLAGS):
    def f(use_llm=True, user_request=""):
        return {"allocation": alloc, "rationale": ["injected test proposal"], "risk_flags": flags, "source": "llm"}
    return f


REAL_ANALYST, REAL_REVIEWER = agents.analyst, agents.reviewer
SCENARIOS = {
    "01_valid_awaiting_approval": dict(),
    "02_valid_human_approved": dict(who="alice", action="approve"),
    "03_blocked_wrong_total": dict(alloc={**GOOD, "Meta": 70}),
    "04_blocked_tv_below_floor": dict(alloc={**GOOD, "Television": 70, "Meta": 87.5}),
    "05_blocked_over_25pct": dict(alloc={**GOOD, "Search": 52, "Programmatic": 15.5}),
    "06_blocked_reviewer_rejects": dict(reject=True),
    "07_blocked_missing_uncertainty_flag": dict(alloc=GOOD, flags=[]),
    "08_unauthorized_approval_attempt": dict(who="bob", action="approve"),
    "09_reviewer_failure_blocked": dict(llm_down=True),
    "10_valid_human_rejected": dict(who="carol", action="reject"),
}
REQUESTS = json.load(open("samples/requests.json"))

for name, sc in SCENARIOS.items():
    log = pathlib.Path("logs") / f"{name}.log"
    log.unlink(missing_ok=True)
    os.environ["AUDIT_FILE"] = str(log)
    agents.analyst = fake_analyst(sc["alloc"], sc.get("flags", FLAGS)) if "alloc" in sc else REAL_ANALYST
    if sc.get("reject"):
        agents.reviewer = lambda p, use_llm=True: {"verdict": "reject", "concerns": ["Evidence too weak for these moves."],
                                                  "unsupported_assumptions": [], "source": "llm"}
    else:
        agents.reviewer = REAL_REVIEWER
    if sc.get("llm_down"):  # simulate timeout from the model provider
        def boom():
            raise TimeoutError("simulated OpenRouter timeout")
        agents._llm = boom
    approver = (lambda h, sc=sc: approvals.make_request(sc["who"], sc["action"], h)) if "who" in sc else None
    out = graph.run(use_llm=bool(sc.get("llm_down")), approver=approver, user_request=REQUESTS[0]["text"])
    pathlib.Path("outputs", f"{name}.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"{name:42s} validation={out['validation_status']:9s} approval={out['approval_status']}"
          + (f"  reasons={out['block_reasons']}" if out["block_reasons"] else ""))
