"""CLI: python main.py [--no-llm] [--approve | --reject] [--approver alice]"""
import argparse
import json

import approvals
from config import DEFAULT_REQUEST
from graph import run

ap = argparse.ArgumentParser()
ap.add_argument("--no-llm", action="store_true", help="skip OpenRouter: optimizer + deterministic reviewer")
ap.add_argument("--request", default=DEFAULT_REQUEST, help="the CMO request text")
ap.add_argument("--approver", default="alice", help="user id of the approver (see USERS in config.py)")
g = ap.add_mutually_exclusive_group()
g.add_argument("--approve", action="store_true", help="simulate this user approving")
g.add_argument("--reject", action="store_true", help="simulate this user rejecting")
a = ap.parse_args()

action = "approve" if a.approve else "reject" if a.reject else None
approver = (lambda h: approvals.make_request(a.approver, action, h)) if action else None
print(json.dumps(run(use_llm=not a.no_llm, approver=approver, user_request=a.request), indent=2))
