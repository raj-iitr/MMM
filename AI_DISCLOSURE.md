# AI Coding Assistance Disclosure

**Tool used:** Claude Code (Claude Sonnet) inside VS Code.

## Substantially AI-generated
- All Python source: `agents.py`, `graph.py`, `validator.py`, `data.py`, `config.py`, `main.py`, `scenarios.py`.
- The tests in `tests/test_validator.py`.
- `README.md`, `ARCHITECTURE.md`, the sample inputs and the generated outputs/logs.

## Designed / decided by me (the candidate)
- Chose the stack: LangChain + LangGraph, OpenRouter free models, `uv` for the project.
- Scoped it as a simple MVP: a fixed linear flow of analyst, reviewer, validator, approval.
- Chose to keep the LLMs for judgment only and put all hard rules in plain Python.
- Reviewed the architecture and asked for the structured-output and prompt/test split questions.

## Modified / debugged by me
- Ran the app end to end and found the default free model had been withdrawn (404 error). The system fell back safely and I switched models via `.env`.
- Debugged the git authentication problem when pushing.
- (Add here anything else you personally changed before submitting.)

## Honest notes
- The pinned older langgraph/langchain versions were chosen by the assistant to get around a DLL blocked by this machine's policy.
- The live LLM path was only run by me; the sample outputs in `outputs/` come from the rule-based fallback agents.
