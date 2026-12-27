"""Independent deterministic PolicyEngine and KillSwitch (never controlled by an LLM)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlparse

from guardrails_harness.contracts import ActionIntent, PolicyConfig, ensure_utc


@dataclass(frozen=True)
class KillSwitchState:
    active: bool = False
    reason: str = ""
    triggered_at_utc: datetime | None = None


@dataclass
class BudgetState:
    spent_today_usd: float = 0.0
    consecutive_failures: int = 0


@dataclass(frozen=True)
class PolicyDecision:
    approved: bool
    reasons: list[str]
    kill_switch_triggered: bool = False


class PolicyEngine:
    """Enforces hard execution guardrails completely outside LLM control."""

    def __init__(self, config: PolicyConfig) -> None:
        self.config = config
        self.kill_switch = KillSwitchState()

    def _trip_kill_switch(self, reason: str, now_utc: datetime) -> bool:
        if not self.kill_switch.active:
            self.kill_switch = KillSwitchState(
                active=True,
                reason=reason,
                triggered_at_utc=now_utc,
            )
            return True
        return False

    def manual_reset(self, operator_note: str) -> None:
        """Reset kill switch only after explicit non-empty operator review note."""
        if not operator_note.strip():
            raise ValueError("Manual kill switch reset requires a non-empty operator note.")
        self.kill_switch = KillSwitchState(active=False, reason="", triggered_at_utc=None)

    def _endpoint_allowed(self, url: str) -> bool:
        cleaned = url.strip()
        allowed_set = {entry.lower() for entry in self.config.allowed_endpoints}
        if cleaned == "local://sandbox":
            return "local://sandbox" in allowed_set
        parsed = urlparse(cleaned)
        if parsed.scheme != "https":
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        return (parsed.hostname or "").lower() in allowed_set

    def evaluate(
        self,
        intent: ActionIntent,
        state: BudgetState,
        *,
        now_utc: datetime,
        seen_action_ids: set[str],
        check_staleness: bool = True,
    ) -> PolicyDecision:
        now = ensure_utc(now_utc)
        reasons: list[str] = []
        triggered = False

        # 1. Kill switch already active
        if self.kill_switch.active:
            return PolicyDecision(
                approved=False,
                reasons=[f"KILL_SWITCH_ACTIVE: {self.kill_switch.reason}"],
                kill_switch_triggered=False,
            )

        # 2. Endpoint allowlist (HTTPS host allowlist or local://sandbox)
        if not self._endpoint_allowed(intent.target_endpoint):
            reasons.append(f"DISALLOWED_ENDPOINT: {intent.target_endpoint!r}")

        # 3. Operation class allowlist
        if intent.operation not in self.config.allowed_operations:
            reasons.append(f"OPERATION_BLOCKED: {intent.operation!r}")

        # 4. Idempotency check
        if intent.action_id in seen_action_ids:
            reasons.append(f"DUPLICATE_ACTION_ID: {intent.action_id}")

        # 5. Timestamp integrity (prevents look-ahead bias and stale inputs)
        event_ts = ensure_utc(intent.data_event_time_utc)
        age_seconds = (now - event_ts).total_seconds()
        if age_seconds < -self.config.max_future_skew_seconds:
            reasons.append(
                f"FUTURE_DATA_TIMESTAMP: {event_ts.isoformat()} exceeds skew limit."
            )
        elif check_staleness and age_seconds > self.config.max_data_staleness_seconds:
            reasons.append(
                f"STALE_DATA: age {int(age_seconds)}s exceeds limit "
                f"{self.config.max_data_staleness_seconds}s."
            )

        # 6. Per-action cost cap
        if intent.estimated_cost_usd > self.config.max_cost_per_action_usd + 1e-9:
            reasons.append(
                f"MAX_ACTION_COST_EXCEEDED: ${intent.estimated_cost_usd:.4f} "
                f"> limit ${self.config.max_cost_per_action_usd:.4f}."
            )

        # 7. Daily budget circuit breaker
        projected = state.spent_today_usd + intent.estimated_cost_usd
        if projected > self.config.daily_budget_usd + 1e-9:
            msg = (
                f"DAILY_BUDGET_EXCEEDED: projected ${projected:.4f} "
                f"> limit ${self.config.daily_budget_usd:.4f}."
            )
            triggered = self._trip_kill_switch(msg, now) or triggered
            reasons.append(msg)

        # 8. Consecutive failures circuit breaker
        if state.consecutive_failures >= self.config.max_consecutive_failures:
            msg = (
                f"CONSECUTIVE_FAILURES_LIMIT: {state.consecutive_failures} "
                f">= {self.config.max_consecutive_failures}."
            )
            triggered = self._trip_kill_switch(msg, now) or triggered
            reasons.append(msg)

        return PolicyDecision(
            approved=len(reasons) == 0,
            reasons=reasons,
            kill_switch_triggered=triggered,
        )
