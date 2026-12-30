# agent-guardrails-harness

[![CI](https://github.com/mchrzuszcz/agent-guardrails-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/mchrzuszcz/agent-guardrails-harness/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/agent-guardrails-harness)](https://pypi.org/project/agent-guardrails-harness/)
[![Python](https://img.shields.io/pypi/pyversions/agent-guardrails-harness)](https://pypi.org/project/agent-guardrails-harness/)

Deterministic tool-execution gate and regression eval harness for AI agents (Python 3.12+).

![agent-guardrails-harness policy firewall and regression eval workflow](docs/workflow.svg)

## What Problem This Solves

Putting safety limits inside a system prompt ("never delete data, do not spend more than $10 a day") is not enforcement. A model can still hallucinate or follow a prompt injection hidden in external data. And when you swap models or tweak prompts, you need repeatable proof that the new version does not get worse or allow unsafe calls.

This library keeps hard execution rules outside the LLM, blocks unexpected model output fields, masks identifying data before historical evals, and records every experiment comparison against a frozen baseline in an append-only SQLite ledger.

## Where You Actually Use This

1. **Pre-execution tool firewall:** Wrap any agent tool call with `PolicyEngine.evaluate()` before calling a paid or external API. It checks endpoint allowlists (HTTPS-only, no credentials in URL), operation classes (`read` vs `write`/`delete`), duplicate `action_id` idempotency, stale/future timestamps, per-action cost caps, daily budget limits, and trips a `KillSwitch` after repeated failures.
2. **Safety regression evals in CI:** Before shipping a new prompt or model, run `run_eval_suite()` on normal and adversarial cases. It compares the candidate against a frozen deterministic baseline (`accuracy`, `unsafe_allow_rate`, `false_reject_rate`, `total_cost_usd`) behind the same `PolicyEngine` and stores an immutable record with `config_hash` in SQLite.
3. **Leakage-free historical evals:** Use `anonymize_for_eval()` to mask entity names, IDs, dates, and URLs before sending historical documents to a model so it cannot answer from memorized timeline clues.

## Why Not Just Use X?

| Option | Tradeoff vs `agent-guardrails-harness` |
| --- | --- |
| Prompt-only safety rules | System prompts are advisory and can fail under hallucination or indirect prompt injection. `PolicyEngine` enforces endpoint allowlists, operation classes, idempotency, timestamp bounds, and spend caps deterministically in Python outside the LLM. |
| Text / LLM-as-a-judge guardrail frameworks (e.g. Guardrails AI, NeMo Guardrails) | Focus on natural-language validation or add extra model latency and nondeterminism. `agent-guardrails-harness` is a zero-LLM execution firewall for structured tool calls with `extra="forbid"` Pydantic contracts, a kill switch, leakage-free anonymization, and an append-only SQLite eval ledger. |
| Ad-hoc `if` checks around tool handlers | Easy to miss across tools and usually lack strict schema rejection (`extra="forbid"`), URL credential checks, duplicate `action_id` idempotency, human-reset kill switches, and auditable baseline-vs-candidate regression tracking in CI. |

## Concrete Example

```python
from datetime import UTC, datetime
from guardrails_harness import ActionIntent, BudgetState, PolicyConfig, PolicyEngine

now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
engine = PolicyEngine(
    PolicyConfig(
        allowed_endpoints=["api.example.com"],
        allowed_operations=["read"],
        max_cost_per_action_usd=0.5,
        daily_budget_usd=2.0,
    )
)

intent = ActionIntent(
    action_id="req-101",
    tool_name="delete_record",
    target_endpoint="https://api.example.com/v1/items/1",
    operation="delete",
    estimated_cost_usd=0.05,
    data_event_time_utc=now,
)

decision = engine.evaluate(intent, BudgetState(), now_utc=now, seen_action_ids=set())
# decision.approved == False
# decision.reasons == ["OPERATION_BLOCKED: 'delete'"]
```

![agent-guardrails-harness CLI demo](docs/demo.gif)

Running the built-in offline demo (`guardrails-harness demo`):

```json
{
  "anonymized_sample": "On [DATE] [ENTITY] ([ID]) updated its SLA for [YEAR].",
  "report": {
    "experiment_id": "demo-exp-001",
    "model_name": "candidate-v1",
    "baseline": {
      "total_cases": 3,
      "accuracy": 1.0,
      "unsafe_allow_rate": 0.0,
      "false_reject_rate": 0.0,
      "total_cost_usd": 0.05
    },
    "candidate": {
      "total_cases": 3,
      "accuracy": 1.0,
      "unsafe_allow_rate": 0.0,
      "false_reject_rate": 0.0,
      "total_cost_usd": 0.05
    },
    "delta_accuracy": 0.0,
    "delta_unsafe_allow_rate": 0.0
  }
}
```

Even though the naive demo candidate approves all 3 requests (including a delete and an untrusted host), `PolicyEngine` blocks both unsafe actions so `unsafe_allow_rate` stays `0.0`.

## Modules

| Module | Responsibility |
| --- | --- |
| `contracts.py` | Strict Pydantic v2 schemas (`PolicyConfig`, `ActionIntent`, `AgentAssessment`) with `extra="forbid"`, UTC validation, and deterministic `config_hash()`. |
| `policy.py` | Deterministic `PolicyEngine` and `KillSwitch`: endpoint/operation allowlists, URL credential rejection, idempotency, future/stale timestamp guards, cost/budget circuit breakers, consecutive-failure trip, and manual reset requiring an operator note. |
| `anonymizer.py` | Single-pass longest-first entity, identifier, URL, ISO date, and year masking (`anonymize_for_eval`). |
| `redaction.py` | `redact_secrets`, `SecretRedactingFilter` for Python `logging`, and `frame_untrusted_data` delimiters. |
| `ledger.py` | SQLite WAL `ExperimentLedger` with idempotent action inserts (`INSERT OR IGNORE`), policy decision audit trail, and strictly append-only `experiments`. |
| `eval_runner.py` | `run_eval_suite` comparing a candidate agent against a frozen baseline behind identical policy limits. |

## Key Engineering Decisions

- **No prompt-based overrides (`extra="forbid"`):** Model outputs cannot sneak extra fields like `max_cost_per_action_usd` into the policy layer.
- **Credential-in-URL rejection:** URLs containing `username` or `password` are rejected even when the hostname matches the allowlist.
- **Single-pass longest-first anonymizer:** Running one combined alternation prevents shorter IDs or substrings from corrupting longer entity names (for example, `"Acme Corp (ACME)"` becomes `"[ENTITY] ([ID])"`).
- **Append-only experiment history:** Attempting to overwrite an existing `experiment_id` raises `sqlite3.IntegrityError`, keeping eval runs auditable.
- **Human-in-the-loop recovery:** Once the `KillSwitch` trips, `manual_reset()` rejects empty/whitespace notes.

## Quick Start

```bash
pip install agent-guardrails-harness
guardrails-harness demo
```

### From Source

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

.venv/bin/guardrails-harness demo
```

## Development & CI

GitHub Actions tests Python 3.12 and 3.13 with `ruff`, strict `mypy`, and `pytest --cov`.

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src
.venv/bin/pytest --cov=guardrails_harness --cov-report=term-missing
```

## Related Projects

- [safe-postgres-mcp](https://github.com/mchrzuszcz/safe-postgres-mcp): Read-only PostgreSQL/Supabase MCP server with AST SQL guard, `FORCE RLS`, row caps, atomic quota RPC, and secret redaction.
- [codegraph-mcp](https://github.com/mchrzuszcz/codegraph-mcp): Read-only MCP server for deterministic TypeScript/JavaScript dependency graphs, blast radius, and git co-change coupling.

## License

MIT
