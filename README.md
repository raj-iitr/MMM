# Agent MMM Decision System (MVP)

Flow (LangGraph): `analyst -> reviewer -> validator -> approval`. Every step is appended to `audit.log`.
- Analyst / Reviewer: LangChain `ChatOpenAI` on OpenRouter (free model). Falls back to rule-based agents if the API fails.
- Validator: plain Python, recomputes all rules from frozen input data (`validator.py`, rules in `config.py`).
- Approval: simulated. Nothing is ever executed.

## Run
```
uv sync
set OPENROUTER_API_KEY=...          (optional model override: OPENROUTER_MODEL)
uv run python main.py               # LLM agents, approval PENDING
uv run python main.py --no-llm      # rule-based agents, no API needed
uv run python main.py --approve     # simulate human approval (or --reject)
uv run pytest
```
Sample output: `sample_output.json`.

## Assumptions / not done
- Data is the brief's table (dummy). Marginal ROAS has no interval; ROAS interval used as proxy.
- Uncertainty flag: relative CI width > 50% or CI lower bound < 1.0 (Meta, YouTube).
- No uplift is claimed; output is directional only.
- LLM path not tested without a real OpenRouter key; fallback path is tested.
- Pinned older langgraph/langchain (1.0.x) because the newest `meteorjson` DLL is blocked by this machine's policy.
- Authorization is minimal: role strings only, no real identity.
