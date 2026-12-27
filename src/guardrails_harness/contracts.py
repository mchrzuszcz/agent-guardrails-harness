"""Strict Pydantic contracts for agent intents, model assessments, and policy configs."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

OperationKind = Literal["read", "write", "delete"]


def ensure_utc(dt: datetime) -> datetime:
    """Validate that a datetime is timezone-aware and normalize it to UTC."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware (UTC required).")
    return dt.astimezone(UTC)


def _default_operations() -> list[OperationKind]:
    return ["read"]


class PolicyConfig(BaseModel):
    """Non-negotiable runtime limits enforced deterministically outside any LLM."""

    model_config = ConfigDict(extra="forbid")

    allowed_endpoints: list[str] = Field(
        default_factory=lambda: ["local://sandbox", "api.example.com"]
    )
    allowed_operations: list[OperationKind] = Field(default_factory=_default_operations)
    max_cost_per_action_usd: float = Field(gt=0.0, default=1.0)
    daily_budget_usd: float = Field(gt=0.0, default=10.0)
    max_consecutive_failures: int = Field(ge=1, default=3)
    max_data_staleness_seconds: int = Field(ge=1, default=1800)
    max_future_skew_seconds: float = Field(ge=0.0, default=5.0)

    def config_hash(self) -> str:
        """Return a deterministic short SHA-256 fingerprint of this policy."""
        payload = json.dumps(self.model_dump(), sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


class ActionIntent(BaseModel):
    """Structured tool-call intent submitted to PolicyEngine before execution."""

    model_config = ConfigDict(extra="forbid")

    action_id: str = Field(min_length=1, max_length=128)
    tool_name: str = Field(min_length=1, max_length=128)
    target_endpoint: str = Field(min_length=1, max_length=512)
    operation: OperationKind = "read"
    estimated_cost_usd: float = Field(ge=0.0, default=0.0)
    data_event_time_utc: datetime
    agent_version: str = Field(min_length=1, max_length=64, default="agent-v1")
    assessment_id: str | None = None

    @field_validator("data_event_time_utc")
    @classmethod
    def _validate_utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class AgentAssessment(BaseModel):
    """Strict output contract for any LLM classifier or planner.

    Setting extra="forbid" blocks prompt-injection attempts trying to inject
    fields such as max_cost_per_action_usd or allowed_operations.
    """

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "abstain"]
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=1, max_length=500)
    cited_evidence_ids: list[str] = Field(default_factory=list)
    model_version: str = Field(min_length=1, max_length=128)
    assessed_at_utc: datetime

    @field_validator("assessed_at_utc")
    @classmethod
    def _validate_utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)
