# Agent MMM Decision System

Two LLM agents plus a deterministic validator and a simulated human approval step, for re-splitting an INR 300 lakh marketing budget. Nothing is ever executed. More detail in `ARCHITECTURE.md`.

## Architecture overview
`analyst -> reviewer -> validator -> approval`, a fixed LangGraph graph. Every step is appended to an audit log.
- **Analyst (LLM):** proposes a new allocation and rationale.
- **Reviewer (LLM):** challenges it (`approve` / `approve_with_concerns` / `reject`).
- **Validator (plain Python):** re-checks budget total, TV floor (80), 25% cap, input hash, proposer role, review exists and is not a reject, uncertain channels flagged. Result: `VALIDATED` or `BLOCKED` with reasons.
- **Approval (simulated):** only the `human` role can approve/reject. Blocked proposals get `NOT_APPLICABLE`.
- If an LLM call fails or times out, the agent falls back to a rule-based answer, and the output says so (`agent_source`).

## Frameworks and models
Python 3.12, LangChain (`langchain-openai`), LangGraph, python-dotenv, pytest, uv. Model via OpenRouter, default `openrouter/free` (set `OPENROUTER_MODEL` to change).

## Install and run
```
uv sync                      # or: pip install -r requirements.txt
copy .env.example .env       # then put your key in .env
uv run python main.py                       # LLM agents, approval PENDING
uv run python main.py --no-llm              # rule-based agents, no API needed
uv run python main.py --approve             # simulated human approval (or --reject)
uv run python main.py --approve --as-role agent   # unauthorized attempt, ignored + logged
uv run python main.py --request "your text"
uv run python scenarios.py                  # regenerates outputs/ and logs/ (incl. blocked runs)
uv run pytest                               # 16 tests
```

## Environment variables
| Name | Required | Meaning |
|---|---|---|
| `OPENROUTER_API_KEY` | for LLM mode | OpenRouter key |
| `OPENROUTER_MODEL` | no | model slug, default `openrouter/free` |
| `AUDIT_FILE` | no | audit log path, default `audit.log` |

## Files
- `data/mmm_input.json` - original MMM input. `samples/requests.json` - sample user requests.
- `outputs/` - generated recommendations (valid, approved, blocked cases). `logs/` - audit logs for each, including rejected recommendations.
- `tests/test_validator.py` - success, invalid budget, constraint violations, unauthorized approval, agent failure/timeout, audit log, output shape.
- `AI_DISCLOSURE.md` - AI assistance disclosure.

## Key design decisions
- LLMs propose and challenge; Python enforces. The validator trusts nothing from the agents.
- Decisions use marginal ROAS, not average ROAS (Search has high ROAS but is saturated).
- Uncertainty flag: relative interval width > 50% or interval lower bound < 1.0 (flags Meta, YouTube).
- Inputs are frozen and SHA256-hashed; hash checked before and after the run.
- All rules live in `config.py`. No uplift number is claimed.

## Known limitations / incomplete
- Sample outputs were made with the rule-based fallback agents. The live LLM path has not been captured in the samples.
- LLM replies are parsed from prompt-requested JSON, not enforced structured output (Pydantic schema not added yet).
- Prompt text states the rules as fixed numbers; it is not built from `config.py`.
- Fallback proposal is hardcoded, not computed from data.
- Authorization is role strings only (no real identity). The audit log is a plain file, not tamper-proof.
- Marginal ROAS is local and has no interval; no response curves, interactions, seasonality or time period were given.
- Older langgraph/langchain (1.0.x) are pinned because the newest need a DLL blocked on the author's machine.
