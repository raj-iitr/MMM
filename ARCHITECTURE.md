# Agent MMM Decision System: Architecture and How It Works

> **Update after technical review:** sections 3.3, 3.4, 3.5 and 7 describe the first version. The current behaviour is in the README section "After the technical review": strict validator, signed approvals bound to the proposal hash, reviewer failure blocks, data-driven optimizer fallback, and one policy source (`config.py` + `policy.py`).

## 1. What this system does

A Bayesian marketing mix model (MMM) gave results for 5 channels. The CMO wants the budget moved around to be more effective, **without spending more than INR 300 lakh in total**.

This system:
1. Asks an **Analyst agent** (LLM) to propose a new split.
2. Asks a **Reviewer agent** (LLM) to challenge that proposal.
3. Passes the proposal through a **Validator** (plain Python, no LLM) that checks every hard rule.
4. Sends a valid proposal to a **simulated human approval** step.
5. Writes every step to an **audit log**.

Nothing is ever executed. The output is a recommendation, nothing more.

## 2. The big picture

```
 data.py  (frozen input table + SHA256 hash)
    |
    v
 +----------+     +----------+     +-----------+     +-----------+
 | ANALYST  | --> | REVIEWER | --> | VALIDATOR | --> | APPROVAL  | --> END
 | (LLM)    |     | (LLM)    |     | (Python)  |     | (simulated|
 +----------+     +----------+     +-----------+     |  human)   |
      |                |                |            +-----------+
      +----------------+----------------+-------------------+
                               |
                          audit.log  (one JSON line per step)
```

The four boxes are the four nodes of a **LangGraph** graph. They always run in this fixed order. There are no loops and no branches.

## 3. Components in detail

### 3.1 Input data: [data.py](data.py)
- A `Channel` is a **frozen dataclass**. Its fields (spend, ROAS, interval, marginal ROAS) cannot be changed after creation.
- `CHANNELS` is a tuple, so it cannot be added to or reordered.
- `input_hash()` makes a SHA256 fingerprint of all the inputs.
- The hash is taken **before** the run and checked **again** by the validator and after the run. This is how we show that neither agent changed the model inputs.

The data is the table from the brief:

| Channel | Spend | ROAS | 90% interval | Marginal ROAS |
|---|---|---|---|---|
| Television | 100 | 2.4 | 2.0-2.8 | 1.8 |
| YouTube | 60 | 3.2 | 2.1-4.3 | 2.6 |
| Meta | 50 | 3.8 | 0.8-6.8 | 2.9 |
| Search | 40 | 5.1 | 4.6-5.6 | 1.2 |
| Programmatic | 50 | 1.6 | 1.3-1.9 | 0.9 |

### 3.2 Rules: [config.py](config.py)
All business rules live in one dictionary, `RULES`. To change a rule live, you change one number here.

| Rule | Value |
|---|---|
| Total budget | 300 |
| Television minimum | 80 |
| Max change per channel | 25% of original |
| Float tolerance | 1e-6 |
| Uncertainty: relative interval width above | 50% |
| Uncertainty: interval lower bound below | 1.0 (break-even) |

It also holds the OpenRouter model name (`OPENROUTER_MODEL`, default is a free Llama model), the audit file name, and the list of data limitations printed in every output. The API key is read from `.env`.

### 3.3 Agents: [agents.py](agents.py)

Both agents use LangChain's `ChatOpenAI`, pointed at the OpenRouter URL. Temperature is 0. They are asked to reply with JSON only, and the reply is parsed by taking the first `{...}` block in the text.

**Analyst** returns:
- `allocation`: spend per channel
- `rationale`: list of reasons
- `risk_flags`: channels it thinks are high uncertainty
- `source`: `llm` or `fallback_rules`

The prompt tells it to use **marginal ROAS, not average ROAS**, to flag wide intervals, and to **not claim any revenue uplift numbers**.

**Reviewer** returns:
- `verdict`: `approve`, `approve_with_concerns` or `reject`
- `concerns`: list
- `unsupported_assumptions`: list

It sees the raw data and the proposal, and is told to be skeptical.

**Fallback (when the LLM fails).** If the API call fails for any reason (no key, network, bad JSON), the agent does not crash. It uses a fixed rule-based answer and records why in `fallback_reason`:
- Fallback Analyst: Programmatic 37.5, Search 30, YouTube 75, Meta 57.5, Television 100.
- Fallback Reviewer: `approve_with_concerns`, with concerns about Meta's wide interval and about marginal ROAS having no interval.

The `agent_source` field in the final output tells you which path ran.

**Important:** agents only *return* data. They never write to the input data. The proposer role (`"agent"`) is added by the system, not by the LLM, so the LLM cannot claim a different role.

### 3.4 Validator: [validator.py](validator.py)

This is the safety layer. It is plain Python and does **not trust the agents**. It reads the frozen input data itself and recalculates everything.

`validate(proposal, review, expected_hash)` returns a **list of block reasons**. Empty list means valid.

Checks, in order:

| # | Check | Block reason example |
|---|---|---|
| 1 | Proposer role is `agent` | Unauthorized proposer role |
| 2 | Proposal has an allocation | Proposal has no allocation |
| 3 | Input hash unchanged | Model inputs were modified |
| 4 | Same set of channels as the input | Channel mismatch |
| 5 | Values are numbers, none negative | Negative spend |
| 6 | Total equals 300 (with tolerance) | Total 310 != budget 300 |
| 7 | Television at least 80 | Television spend 70 below floor 80 |
| 8 | Each channel within 25% of original | Search changed 30.0% > 25% |
| 9 | Review exists and is not `reject` | Proposal was not reviewed / Reviewer rejected |
| 10 | Every high-uncertainty channel is flagged | High-uncertainty channels not flagged |

Checks 2, 4 and 5 stop early when the problem makes later checks meaningless.

**Uncertainty criterion.** A channel is high uncertainty if either is true:
- relative interval width `(high - low) / ROAS` is above 50%, or
- the lower bound of the interval is below 1.0 (it might not even break even).

| Channel | Relative width | Lower bound | Flagged? |
|---|---|---|---|
| Television | 33% | 2.0 | No |
| YouTube | 69% | 2.1 | Yes (width) |
| Meta | 158% | 0.8 | Yes (width and break-even) |
| Search | 20% | 4.6 | No |
| Programmatic | 19% | 1.3 | No |

The validator computes this itself and requires the Analyst's `risk_flags` to include these channels. If the Analyst forgets one, the proposal is blocked.

### 3.5 Graph and approval: [graph.py](graph.py)

LangGraph holds a shared **state** (a typed dictionary) that each node reads and updates:

`use_llm`, `approver_decision`, `approver_role`, `input_hash`, `proposal`, `review`, `block_reasons`, `validation_status`, `approval_status`, `audit`.

Nodes:
1. `analyst_node`: calls the Analyst, adds `proposer_role = "agent"`, logs it.
2. `reviewer_node`: calls the Reviewer with the proposal, logs it.
3. `validator_node`: runs `validate(...)`. Sets `VALIDATED` or `BLOCKED` and logs the result and reasons.
4. `approval_node`: simulated human step (see below), logs the result.

**Approval logic:**

| Situation | approval_status |
|---|---|
| Validation was `BLOCKED` | `NOT_APPLICABLE` |
| Valid, but no human decision given | `PENDING` |
| Valid, human approves (`--approve`) | `APPROVED` |
| Valid, human rejects (`--reject`) | `REJECTED` |

Only the `human` role can approve. An agent can never move a proposal to `APPROVED`. Even `APPROVED` only means "a human said yes in a simulation". Nothing is sent to any media platform.

After the graph finishes, `run()` checks the input hash one last time and fails loudly if it changed. It then builds the final JSON.

### 3.6 Audit log: `audit.log`

`log()` appends one JSON line per event:

```json
{"ts": "2026-12-11T10:30:00", "event": "validation", "detail": {"status": "VALIDATED", "reasons": []}}
```

Events per run: `analyst_proposal`, `reviewer_verdict`, `validation`, `approval`. The full proposal and review are stored, so you can replay exactly what each agent said. The log is append-only, so repeated runs keep adding to it. The same events are also kept in the graph state.

### 3.7 CLI: [main.py](main.py)

| Command | Meaning |
|---|---|
| `uv run python main.py` | LLM agents, approval stays PENDING |
| `uv run python main.py --no-llm` | Rule-based agents, no API needed |
| `uv run python main.py --approve` | Simulate human approval |
| `uv run python main.py --reject` | Simulate human rejection |

## 4. Output JSON

| Field | Meaning |
|---|---|
| `current_allocation` | Spend today |
| `recommended_allocation` | Proposed spend |
| `rationale` | Why, in plain sentences |
| `risk_flags` | High-uncertainty channels (with reasons), what the agent flagged, reviewer concerns |
| `review` | Full reviewer output |
| `validation_status` | `VALIDATED` or `BLOCKED` |
| `approval_status` | `PENDING`, `APPROVED`, `REJECTED` or `NOT_APPLICABLE` |
| `block_reasons` | Filled only when blocked |
| `agent_source` | `llm` or `fallback_rules` for each agent |
| `limitations` | What the data cannot tell us |

**Two clear end states:**
- **Validated and waiting for a human:** `validation_status = VALIDATED`, `approval_status = PENDING`, `block_reasons = []`.
- **Blocked:** `validation_status = BLOCKED`, `approval_status = NOT_APPLICABLE`, `block_reasons` explains why.

## 5. Worked example (fallback agents)

| Channel | Current | Recommended | Change |
|---|---|---|---|
| Television | 100 | 100 | 0% |
| YouTube | 60 | 75 | +25% |
| Meta | 50 | 57.5 | +15% |
| Search | 40 | 30 | -25% |
| Programmatic | 50 | 37.5 | -25% |
| **Total** | **300** | **300** | |

Why:
- **Programmatic** has marginal ROAS 0.9. The next rupee returns less than a rupee, so it is cut as far as the rules allow.
- **Search** has the best average ROAS (5.1) but marginal ROAS of only 1.2. It looks saturated. Average ROAS is the wrong number for this decision.
- **YouTube** has a good marginal ROAS (2.6) and a moderate interval, so it gets the biggest increase.
- **Meta** has the best marginal ROAS (2.9), but its interval is very wide (0.8-6.8). It gets a smaller increase.
- **Television** stays put. Its interval is narrow and the floor of 80 is respected.

Result: `VALIDATED`, `PENDING`. The reviewer's concerns are listed in the output.

## 6. Key design choices and why

1. **LLMs propose, Python decides.** An LLM can make arithmetic mistakes or ignore rules. The validator re-checks everything from the frozen data, so a bad LLM answer is blocked, not trusted.
2. **Marginal ROAS, not average ROAS.** The next rupee is what matters when moving budget.
3. **Fixed linear graph.** Simple to explain, easy to audit. No retry loops, so no surprise behaviour.
4. **Fallback agents.** The demo and tests work with no API key or network. The output says clearly when the fallback was used.
5. **All rules in `config.py`.** Changing the cap, floor or uncertainty threshold is a one-line edit.
6. **Roles set by the system.** The LLM cannot give itself the human role.
7. **No uplift numbers.** The data has no response curves, so any "+X% revenue" claim would be made up.

## 7. Limits of the data and of this MVP

About the data:
- Marginal ROAS is a **local** estimate. A 25% move goes beyond where it is reliable, and returns normally shrink as spend rises.
- Marginal ROAS has **no interval** in the supplied data. We use the ROAS interval as a rough stand-in.
- No response curves, channel interactions, seasonality, time period or correlation between channels.
- It is not stated whether ROAS means revenue or profit per rupee.
- The 90% interval is about ROAS, not about the outcome of this reallocation.

About the MVP:
- The LLM path has not been tested against a real OpenRouter key in this session. The fallback path is tested.
- The fallback Analyst answer is **hardcoded**. It is not calculated from the data. It will not adapt if the data or rules change.
- The input hash only protects the in-memory data. It does not defend against someone editing `data.py` itself.
- Authorization is a role string only. There is no real identity or login.
- `audit.log` is a plain text file. It is not tamper-proof.
- Free models can be slow, rate-limited or return bad JSON. That case falls back to the rule-based agents.
- Older langgraph/langchain versions (1.0.x) are pinned because the newest ones need a DLL that this machine's policy blocks.

## 8. Tests: [tests/test_validator.py](tests/test_validator.py)

Run with `uv run pytest`. 11 tests cover: a valid proposal, wrong total, Television below the floor, a channel changed by more than 25%, an unreviewed proposal, a reviewer rejection, tampered inputs, a wrong role, a missing uncertainty flag, the uncertainty criterion itself, and a full end-to-end run (including approval).

## 9. How to extend it

| Change | Where |
|---|---|
| New cap or floor | `RULES` in `config.py` |
| New channel | Add a `Channel` in `data.py` and update the fallback allocation |
| New business rule | Add a check in `validate()` and a test |
| Different model | Set `OPENROUTER_MODEL` in `.env` |
| Real approval | Replace `approval_node` with a call to a ticket or approval system |
