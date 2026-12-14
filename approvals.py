"""Authorization and integrity for approvals.
- Role comes from the server-side USERS table, never from the caller.
- Permission is per action (approve / reject).
- The approval is an HMAC signature over (proposal hash, approver, action): it only fits ONE exact proposal.
- The proposer cannot approve its own proposal.
Limit: HMAC with a shared secret is a stand-in for real identity (SSO) and signatures."""
import hashlib
import hmac
import json
import os

from config import PERMISSIONS, PROPOSER_ID, RULES, USERS


def _secret() -> bytes:
    return os.getenv("APPROVAL_SECRET", "dev-only-secret").encode()


def proposal_hash(allocation: dict, input_hash: str, user_request: str) -> str:
    raw = json.dumps({"allocation": allocation, "input_hash": input_hash, "request": user_request,
                      "rules": RULES}, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _sig(approver_id: str, action: str, p_hash: str) -> str:
    return hmac.new(_secret(), f"{p_hash}|{approver_id}|{action}".encode(), hashlib.sha256).hexdigest()


def make_request(approver_id: str, action: str, p_hash: str) -> dict:
    """What an approver's client would send after looking at the proposal hash."""
    return {"approver_id": approver_id, "action": action, "proposal_hash": p_hash,
            "signature": _sig(approver_id, action, p_hash)}


def check(request, p_hash: str):
    """Returns (ok, reason)."""
    if not isinstance(request, dict):
        return False, "No approval request"
    try:
        who, action, ph, sig = (request[k] for k in ("approver_id", "action", "proposal_hash", "signature"))
    except KeyError as e:
        return False, f"Approval request missing {e}"
    if action not in PERMISSIONS:
        return False, f"Unknown action '{action}'"
    if who not in USERS:
        return False, f"Unknown approver '{who}'"
    if who == PROPOSER_ID:
        return False, "The proposer cannot approve its own proposal"
    if USERS[who] not in PERMISSIONS[action]:
        return False, f"Role '{USERS[who]}' is not allowed to {action}"
    if ph != p_hash:
        return False, "Approval was for a different proposal (hash mismatch)"
    if not isinstance(sig, str) or not hmac.compare_digest(sig, _sig(who, action, p_hash)):
        return False, "Invalid approval signature"
    return True, ""


def verify_for_execution(output: dict) -> None:
    """Gate before any (future) real execution. Raises unless the approved record is intact."""
    if output.get("approval_status") != "APPROVED":
        raise PermissionError("Not approved")
    p_hash = proposal_hash(output["recommended_allocation"], output["input_hash"], output["user_request"])
    if p_hash != output.get("proposal_hash"):
        raise PermissionError("Recommendation changed after approval")
    ok, why = check(output.get("approval"), p_hash)
    if not ok or output["approval"]["action"] != "approve":
        raise PermissionError(why or "Not an approval")
