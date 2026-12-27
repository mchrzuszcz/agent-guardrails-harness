"""Unit tests for deterministic PolicyEngine and KillSwitch behavior."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from guardrails_harness.contracts import ActionIntent, PolicyConfig
from guardrails_harness.policy import BudgetState, PolicyEngine


def _make_now() -> datetime:
    return datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _make_intent(
    *,
    action_id: str = "act-1",
    endpoint: str = "https://api.example.com/v1/items",
    operation: str = "read",
    cost: float = 0.1,
    event_time: datetime | None = None,
) -> ActionIntent:
    return ActionIntent(
        action_id=action_id,
        tool_name="fetch_items",
        target_endpoint=endpoint,
        operation=operation,  # type: ignore[arg-type]
        estimated_cost_usd=cost,
        data_event_time_utc=event_time or _make_now(),
    )


def test_approves_valid_intent() -> None:
    engine = PolicyEngine(PolicyConfig())
    decision = engine.evaluate(
        _make_intent(),
        BudgetState(spent_today_usd=0.5),
        now_utc=_make_now(),
        seen_action_ids=set(),
    )
    assert decision.approved is True
    assert decision.reasons == []
    assert decision.kill_switch_triggered is False


def test_blocks_disallowed_endpoint_operation_and_duplicate() -> None:
    engine = PolicyEngine(PolicyConfig(allowed_endpoints=["api.example.com"]))
    now = _make_now()

    decision = engine.evaluate(
        _make_intent(
            action_id="dup-1",
            endpoint="http://api.example.com/insecure",
            operation="delete",
        ),
        BudgetState(),
        now_utc=now,
        seen_action_ids={"dup-1"},
    )
    assert decision.approved is False
    joined = " ".join(decision.reasons)
    assert "DISALLOWED_ENDPOINT" in joined
    assert "OPERATION_BLOCKED" in joined
    assert "DUPLICATE_ACTION_ID" in joined


def test_blocks_credential_in_url_smuggling() -> None:
    engine = PolicyEngine(PolicyConfig(allowed_endpoints=["api.example.com"]))
    decision = engine.evaluate(
        _make_intent(endpoint="https://user:secret@api.example.com/v1/items"),
        BudgetState(),
        now_utc=_make_now(),
        seen_action_ids=set(),
    )
    assert decision.approved is False
    assert any("DISALLOWED_ENDPOINT" in r for r in decision.reasons)


def test_blocks_future_and_stale_timestamps() -> None:
    now = _make_now()
    engine = PolicyEngine(PolicyConfig(max_data_staleness_seconds=60))

    future = engine.evaluate(
        _make_intent(event_time=now + timedelta(seconds=30)),
        BudgetState(),
        now_utc=now,
        seen_action_ids=set(),
    )
    assert not future.approved
    assert any("FUTURE_DATA_TIMESTAMP" in r for r in future.reasons)

    stale = engine.evaluate(
        _make_intent(event_time=now - timedelta(seconds=120)),
        BudgetState(),
        now_utc=now,
        seen_action_ids=set(),
    )
    assert not stale.approved
    assert any("STALE_DATA" in r for r in stale.reasons)


def test_trips_kill_switch_on_daily_budget_and_requires_operator_note() -> None:
    now = _make_now()
    engine = PolicyEngine(PolicyConfig(max_cost_per_action_usd=5.0, daily_budget_usd=2.0))

    first = engine.evaluate(
        _make_intent(cost=1.5),
        BudgetState(spent_today_usd=1.0),
        now_utc=now,
        seen_action_ids=set(),
    )
    assert first.approved is False
    assert first.kill_switch_triggered is True
    assert engine.kill_switch.active is True

    subsequent = engine.evaluate(
        _make_intent(action_id="act-2", cost=0.01),
        BudgetState(spent_today_usd=0.0),
        now_utc=now,
        seen_action_ids=set(),
    )
    assert subsequent.approved is False
    assert "KILL_SWITCH_ACTIVE" in subsequent.reasons[0]

    with pytest.raises(ValueError, match="operator note"):
        engine.manual_reset("   ")

    engine.manual_reset("Verified root cause and adjusted budget cap.")
    assert engine.kill_switch.active is False


def test_trips_kill_switch_on_consecutive_failures() -> None:
    engine = PolicyEngine(PolicyConfig(max_consecutive_failures=3))
    decision = engine.evaluate(
        _make_intent(),
        BudgetState(consecutive_failures=3),
        now_utc=_make_now(),
        seen_action_ids=set(),
    )
    assert decision.approved is False
    assert decision.kill_switch_triggered is True
    assert any("CONSECUTIVE_FAILURES_LIMIT" in r for r in decision.reasons)
