"""R0.5: Reviewer calibration bar stays gated/waived, and nightly workflow tracks the golden + intent suites."""
from __future__ import annotations

from pathlib import Path

import yaml

from cutcraft.brain.reviewer import CALIBRATION_BAR, CALIBRATION_STATUS, calibration_cleared

ROOT = Path(__file__).resolve().parents[1]


def test_reviewer_auto_improve_bar_is_closed_until_calibrated():
    assert CALIBRATION_STATUS == "waived"
    assert CALIBRATION_BAR == {"min_kappa": 0.70, "min_raters": 3, "min_edits": 30}
    assert calibration_cleared(None) is False
    assert calibration_cleared(0.95, raters=3, edits=30) is True
    assert calibration_cleared(0.70, raters=3, edits=30) is True
    assert calibration_cleared(0.69, raters=3, edits=30) is False
    assert calibration_cleared(0.90, raters=2, edits=30) is False
    assert calibration_cleared(0.90, raters=3, edits=29) is False


def test_nightly_workflow_runs_the_offline_golden_and_intent_suites():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "nightly.yml").read_text(encoding="utf-8"))
    runs = "\n".join(str(step.get("run", "")) for job in wf["jobs"].values() for step in job.get("steps", []))
    assert "cutcraft eval-golden" in runs and "--kind preview" in runs
    assert "cutcraft eval-intent" in runs
    assert "upload-artifact" in (ROOT / ".github" / "workflows" / "nightly.yml").read_text(encoding="utf-8")
