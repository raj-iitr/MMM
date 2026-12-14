"""CLI: python main.py [--no-llm] [--approve | --reject]"""
import argparse
import json

from config import DEFAULT_REQUEST
from graph import run

ap = argparse.ArgumentParser()
ap.add_argument("--no-llm", action="store_true", help="skip OpenRouter, use rule-based agents")
ap.add_argument("--request", default=DEFAULT_REQUEST, help="the CMO request text")
ap.add_argument("--as-role", default="human", help="role of the approver (only 'human' may approve)")
g = ap.add_mutually_exclusive_group()
g.add_argument("--approve", action="store_true", help="simulate human approval")
g.add_argument("--reject", action="store_true", help="simulate human rejection")
a = ap.parse_args()

decision = "approve" if a.approve else "reject" if a.reject else "pending"
print(json.dumps(run(use_llm=not a.no_llm, decision=decision, approver_role=a.as_role, user_request=a.request), indent=2))
