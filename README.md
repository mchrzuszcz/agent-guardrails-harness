# agent-guardrails-harness

Domain-agnostic reliability, security, and evaluation harness for AI agents in Python 3.12+.

Enforces hard execution limits completely outside LLM control, blocks prompt-injection field overrides with strict Pydantic v2 contracts, masks identifying entities and dates to reduce look-ahead bias in evaluations, redacts credentials from logs, and persists immutable experiment comparisons in SQLite (WAL).

## Architecture

```mermaid
flowchart LR
  Input["External Input"] --> Frame["Untrusted Data Framing & Anonymizer"]
  Frame --> Model["Candidate Model / Agent"]
  Model --> Schema["AgentAssessment (extra=forbid)"]
  Schema --> Policy["PolicyEngine + KillSwitch"]
  Policy -->|"Allow / Block"| Ledger["SQLite WAL ExperimentLedger"]
  Eval["Eval Runner (vs Frozen Baseline)"] --> Policy
  Eval --> Ledger
```

## Modules

| Module | Responsibility |
| --- | --- |
| `contracts.py` | Strict Pydantic v2 schemas (`PolicyConfig`, `ActionIntent`, `AgentAssessment`) with `extra="forbid"`, UTC enforcement, and deterministic `config_hash()`. |
| `policy.py` | Deterministic `PolicyEngine` and `KillSwitch`: endpoint allowlist, operation allowlist, idempotency, future/stale timestamp guards, per-action and daily budget circuit breakers, consecutive-failure trip, and manual reset requiring an operator note. |
| `anonymizer.py` | Longest-first entity/identifier, URL, ISO date, and year masking (`anonymize_for_eval`) to mitigate look-ahead bias during historical evals. |
| `redaction.py` | `redact_secrets`, `SecretRedactingFilter` for `logging`, and `frame_untrusted_data` delimiters. |
| `ledger.py` | SQLite WAL `ExperimentLedger` with idempotent action inserts (`INSERT OR IGNORE`), policy decision audit trail, and strictly append-only `experiments` table. |
| `eval_runner.py` | `run_eval_suite` comparing a candidate agent against a frozen baseline behind identical policy limits (`accuracy`, `unsafe_allow_rate`, `false_reject_rate`, `total_cost_usd`). |

## Quick Start

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Run offline demo comparing a naive candidate against a deterministic baseline
.venv/bin/python -m guardrails_harness.cli demo
```

## Development & CI

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src
.venv/bin/pytest --cov=guardrails_harness --cov-report=term-missing
```

## License

MIT
