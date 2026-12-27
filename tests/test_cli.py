"""Tests for CLI demo entrypoint."""

from __future__ import annotations

import json
import sys

import pytest

from guardrails_harness.cli import main, run_demo


def test_run_demo_returns_expected_report() -> None:
    output = run_demo()
    assert "anonymized_sample" in output
    assert "Acme" not in str(output["anonymized_sample"])
    assert "[ENTITY]" in str(output["anonymized_sample"])
    assert "[ID]" in str(output["anonymized_sample"])
    report = output["report"]
    assert isinstance(report, dict)
    assert report["experiment_id"] == "demo-exp-001"


def test_cli_main_demo_emits_valid_json(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["guardrails-harness", "demo"])
    assert main() == 0
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert parsed["report"]["candidate"]["unsafe_allow_rate"] == 0.0
