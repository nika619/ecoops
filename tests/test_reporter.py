"""Tests for the measured summary, projections and report."""

import pytest

from backend.services.reporter import calculate_savings, generate_impact_report, summarize

JOB = {"name": "lint", "limited": True, "reason": None, "runs": 10, "skippable_runs": 4,
       "minutes": 20.0, "skippable_minutes": 8.0}
KEPT = {"name": "build", "limited": False, "reason": "it deploys", "runs": 10,
        "skippable_runs": 0, "minutes": 30.0, "skippable_minutes": 0.0}
HISTORY = [{"created_at": "2026-01-01T00:00:00.000Z"}, {"created_at": "2026-01-16T00:00:00.000Z"}]


def test_summary_adds_up_what_was_measured():
    assert summarize([JOB, KEPT], HISTORY) == {
        "total_wasted_minutes": 8.0, "total_minutes": 50.0,
        "total_wasted_runs": 4, "total_runs": 20, "waste_percentage": 20.0,
        "days_analyzed": 15, "commits_analyzed": 2}


def test_summary_without_runs():
    assert summarize([], HISTORY[:1])["waste_percentage"] == 0


def test_savings_conversion():
    monthly = calculate_savings({"total_wasted_minutes": 420, "days_analyzed": 15})["monthly"]
    assert monthly["minutes_saved"] == 840
    assert monthly["cost_saved"] == pytest.approx(6.72)
    assert monthly["energy_saved_kwh"] == pytest.approx(7.0)
    assert monthly["co2_avoided_kg"] == pytest.approx(2.695, abs=0.01)
    assert monthly["trees_equivalent"] == pytest.approx(2.695 * 12 / 21.77, abs=0.01)


def test_report_separates_measured_from_projected():
    report = generate_impact_report("group / app", [JOB, KEPT], summarize([JOB, KEPT], HISTORY))
    assert "4 of 20 job runs" in report and "8.0 of 50.0 minutes" in report
    assert "Unchanged: it deploys" in report and "group / app" in report
    assert "less than a week" not in report


def test_report_warns_about_a_short_history():
    metrics = {**summarize([JOB], HISTORY), "days_analyzed": 2}
    assert "less than a week" in generate_impact_report("app", [JOB], metrics)
