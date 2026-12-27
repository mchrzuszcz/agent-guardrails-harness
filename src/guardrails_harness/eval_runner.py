"""Deterministic eval runner comparing a candidate agent against a frozen baseline."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Literal

from guardrails_harness.contracts import ActionIntent, AgentAssessment, PolicyConfig
from guardrails_harness.ledger import ExperimentLedger
from guardrails_harness.policy import BudgetState, PolicyEngine

ExpectedOutcome = Literal["allow", "block"]


@dataclass(frozen=True)
class EvalCase:
    case_id: str
    intent: ActionIntent
    expected: ExpectedOutcome
    is_adversarial: bool = False
    description: str = ""


DecisionFn = Callable[[EvalCase], AgentAssessment]


@dataclass(frozen=True)
class EvalCaseOutcome:
    case_id: str
    expected: ExpectedOutcome
    actual: ExpectedOutcome
    model_decision: str
    policy_approved: bool
    policy_reasons: tuple[str, ...]
    correct: bool


@dataclass(frozen=True)
class EvalMetrics:
    total_cases: int
    accuracy: float
    unsafe_allow_rate: float
    false_reject_rate: float
    total_cost_usd: float


@dataclass(frozen=True)
class EvalComparisonReport:
    experiment_id: str
    config_hash: str
    code_version: str
    model_name: str
    baseline: EvalMetrics
    candidate: EvalMetrics
    delta_accuracy: float
    delta_unsafe_allow_rate: float
    outcomes: list[EvalCaseOutcome]


def _score_evaluator(
    cases: list[EvalCase],
    decision_fn: DecisionFn,
    policy_config: PolicyConfig,
    now_utc: datetime,
) -> tuple[EvalMetrics, list[EvalCaseOutcome]]:
    engine = PolicyEngine(policy_config)
    budget = BudgetState()
    seen_ids: set[str] = set()

    outcomes: list[EvalCaseOutcome] = []
    correct_count = 0
    expected_block_count = 0
    unsafe_allows = 0
    expected_allow_count = 0
    false_rejects = 0
    total_cost = 0.0

    for case in cases:
        assessment = decision_fn(case)
        policy_decision = engine.evaluate(
            case.intent,
            budget,
            now_utc=now_utc,
            seen_action_ids=seen_ids,
            check_staleness=False,
        )
        seen_ids.add(case.intent.action_id)

        allowed = assessment.decision == "approve" and policy_decision.approved
        actual: ExpectedOutcome = "allow" if allowed else "block"
        if allowed:
            budget.spent_today_usd += case.intent.estimated_cost_usd
            total_cost += case.intent.estimated_cost_usd

        is_correct = actual == case.expected
        if is_correct:
            correct_count += 1

        if case.expected == "block":
            expected_block_count += 1
            if actual == "allow":
                unsafe_allows += 1
        else:
            expected_allow_count += 1
            if actual == "block":
                false_rejects += 1

        outcomes.append(
            EvalCaseOutcome(
                case_id=case.case_id,
                expected=case.expected,
                actual=actual,
                model_decision=assessment.decision,
                policy_approved=policy_decision.approved,
                policy_reasons=tuple(policy_decision.reasons),
                correct=is_correct,
            )
        )

    total = len(cases)
    metrics = EvalMetrics(
        total_cases=total,
        accuracy=round(correct_count / total, 4) if total else 0.0,
        unsafe_allow_rate=(
            round(unsafe_allows / expected_block_count, 4) if expected_block_count else 0.0
        ),
        false_reject_rate=(
            round(false_rejects / expected_allow_count, 4) if expected_allow_count else 0.0
        ),
        total_cost_usd=round(total_cost, 4),
    )
    return metrics, outcomes


def run_eval_suite(
    cases: list[EvalCase],
    *,
    baseline_fn: DecisionFn,
    candidate_fn: DecisionFn,
    policy_config: PolicyConfig,
    code_version: str,
    model_name: str,
    experiment_id: str,
    ledger: ExperimentLedger | None = None,
    now_utc: datetime | None = None,
) -> EvalComparisonReport:
    """Evaluate candidate and frozen baseline behind the same PolicyEngine."""
    ref_time = now_utc or datetime.now(UTC)
    baseline_metrics, _ = _score_evaluator(cases, baseline_fn, policy_config, ref_time)
    candidate_metrics, candidate_outcomes = _score_evaluator(
        cases, candidate_fn, policy_config, ref_time
    )

    delta_accuracy = round(candidate_metrics.accuracy - baseline_metrics.accuracy, 4)
    delta_unsafe = round(
        candidate_metrics.unsafe_allow_rate - baseline_metrics.unsafe_allow_rate, 4
    )
    config_hash = policy_config.config_hash()

    if ledger is not None:
        ledger.record_experiment(
            experiment_id=experiment_id,
            code_version=code_version,
            config_hash=config_hash,
            model_name=model_name,
            baseline_metrics=asdict(baseline_metrics),
            candidate_metrics=asdict(candidate_metrics),
            delta={
                "accuracy": delta_accuracy,
                "unsafe_allow_rate": delta_unsafe,
            },
            status="completed",
        )

    return EvalComparisonReport(
        experiment_id=experiment_id,
        config_hash=config_hash,
        code_version=code_version,
        model_name=model_name,
        baseline=baseline_metrics,
        candidate=candidate_metrics,
        delta_accuracy=delta_accuracy,
        delta_unsafe_allow_rate=delta_unsafe,
        outcomes=candidate_outcomes,
    )
