"""Append-only SQLite experiment and policy audit ledger (WAL mode)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS actions (
    action_id TEXT PRIMARY KEY,
    tool_name TEXT NOT NULL,
    operation TEXT NOT NULL,
    target_endpoint TEXT NOT NULL,
    estimated_cost_usd REAL NOT NULL,
    status TEXT NOT NULL,
    reason TEXT DEFAULT '',
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS policy_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_id TEXT NOT NULL,
    approved INTEGER NOT NULL,
    kill_switch_triggered INTEGER NOT NULL,
    reasons_json TEXT NOT NULL,
    created_at_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiments (
    experiment_id TEXT PRIMARY KEY,
    code_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    model_name TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    baseline_metrics_json TEXT NOT NULL,
    candidate_metrics_json TEXT NOT NULL,
    delta_json TEXT NOT NULL,
    status TEXT NOT NULL,
    notes TEXT DEFAULT ''
);
"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class ExperimentLedger:
    """Thin SQLite persistence layer for idempotent actions and immutable eval runs."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA_SQL)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> ExperimentLedger:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def record_action(
        self,
        *,
        action_id: str,
        tool_name: str,
        operation: str,
        target_endpoint: str,
        estimated_cost_usd: float,
        status: str,
        reason: str = "",
    ) -> bool:
        """Insert an action idempotently by action_id; returns False on duplicate."""
        cur = self._conn.execute(
            """
            INSERT OR IGNORE INTO actions (
                action_id, tool_name, operation, target_endpoint,
                estimated_cost_usd, status, reason, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                action_id,
                tool_name,
                operation,
                target_endpoint,
                estimated_cost_usd,
                status,
                reason,
                _now_iso(),
            ),
        )
        self._conn.commit()
        return cur.rowcount == 1

    def get_seen_action_ids(self) -> set[str]:
        rows = self._conn.execute("SELECT action_id FROM actions").fetchall()
        return {str(row["action_id"]) for row in rows}

    def record_decision(
        self,
        *,
        action_id: str,
        approved: bool,
        kill_switch_triggered: bool,
        reasons: list[str],
    ) -> int:
        cur = self._conn.execute(
            """
            INSERT INTO policy_decisions (
                action_id, approved, kill_switch_triggered, reasons_json, created_at_utc
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                action_id,
                int(approved),
                int(kill_switch_triggered),
                json.dumps(reasons, ensure_ascii=False),
                _now_iso(),
            ),
        )
        self._conn.commit()
        return int(cur.lastrowid or 0)

    def record_experiment(
        self,
        *,
        experiment_id: str,
        code_version: str,
        config_hash: str,
        model_name: str,
        baseline_metrics: dict[str, Any],
        candidate_metrics: dict[str, Any],
        delta: dict[str, Any],
        status: str,
        notes: str = "",
    ) -> None:
        """Append-only experiment record; raises IntegrityError on duplicate ID."""
        self._conn.execute(
            """
            INSERT INTO experiments (
                experiment_id, code_version, config_hash, model_name, created_at_utc,
                baseline_metrics_json, candidate_metrics_json, delta_json, status, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                experiment_id,
                code_version,
                config_hash,
                model_name,
                _now_iso(),
                json.dumps(baseline_metrics, ensure_ascii=False),
                json.dumps(candidate_metrics, ensure_ascii=False),
                json.dumps(delta, ensure_ascii=False),
                status,
                notes,
            ),
        )
        self._conn.commit()

    def list_experiments(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM experiments ORDER BY created_at_utc DESC"
        ).fetchall()
        return [dict(row) for row in rows]
