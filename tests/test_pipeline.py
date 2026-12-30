"""Tests for the shared analysis: what it writes to GitLab, and when it refuses to."""

import pytest
import requests

from backend.services.optimizer import EcoopsError
from backend.services.pipeline import run
from backend.services.sample import SampleGemini, SampleGitLab


class RecordingGitLab(SampleGitLab):
    def __init__(self, lint=None):
        self.calls, self.lint = [], {"valid": True} if lint is None else lint

    def validate_ci_yaml(self, content):
        if isinstance(self.lint, Exception):
            raise self.lint
        return self.lint

    def create_branch(self, name, ref):
        self.calls.append(("branch", name, ref))

    def create_commit(self, branch, message, actions):
        self.calls.append(("commit", branch, actions))

    def create_merge_request(self, **kwargs):
        self.calls.append(("mr", kwargs["source_branch"], kwargs["target_branch"]))
        return {"web_url": "https://gitlab.example/mr/1"}


def test_dry_run_changes_nothing():
    gitlab = RecordingGitLab()
    result = run(gitlab, SampleGemini(), dry_run=True)
    assert gitlab.calls == [] and result["mr_url"] is None
    assert result["jobs_optimized"] == 3


def test_live_run_branches_from_the_commit_it_read():
    gitlab = RecordingGitLab()
    result = run(gitlab, SampleGemini(), dry_run=False)
    (_, branch, ref), (_, committed, actions), (_, source, target) = gitlab.calls
    assert branch == committed == source and branch.startswith("ecoops/optimize-")
    assert (ref, target) == ("sample", "main")
    assert actions[0]["content"] == result["optimized_yaml"]
    assert result["mr_url"] == "https://gitlab.example/mr/1"


@pytest.mark.parametrize("lint,error", [
    ({"valid": False, "errors": ["bad stage"]}, EcoopsError),
    ({}, EcoopsError),
    (requests.HTTPError("403"), requests.HTTPError),
])
def test_nothing_is_written_unless_gitlab_accepts_the_file(lint, error):
    gitlab = RecordingGitLab(lint)
    with pytest.raises(error):
        run(gitlab, SampleGemini(), dry_run=False)
    assert gitlab.calls == []


def test_dry_run_says_not_checked_when_gitlab_cannot_check():
    logs = []
    result = run(RecordingGitLab(requests.HTTPError("401")), SampleGemini(), dry_run=True,
                 emit=lambda event, data: logs.append(data.get("message", "")))
    assert result["lint_valid"] is None
    assert any(m.startswith("Not checked") for m in logs)
    assert not any("Not valid" in m or "accepts" in m for m in logs)


def test_dry_run_reports_a_rejected_file():
    result = run(RecordingGitLab({"valid": False, "errors": ["bad"]}), SampleGemini(), dry_run=True)
    assert result["lint_valid"] is False


def test_a_failed_commit_is_not_reported_as_success():
    gitlab = RecordingGitLab()
    gitlab.create_commit = lambda **kwargs: (_ for _ in ()).throw(requests.HTTPError("400"))
    with pytest.raises(requests.HTTPError):
        run(gitlab, SampleGemini(), dry_run=False)
    assert [c[0] for c in gitlab.calls] == ["branch"]


def test_no_history_is_an_error_not_a_guess():
    gitlab = RecordingGitLab()
    gitlab.fetch_push_pipelines = lambda ref, per_page: []
    with pytest.raises(EcoopsError, match="nothing to measure"):
        run(gitlab, SampleGemini())


def test_savings_come_from_recorded_durations():
    result = run(SampleGitLab(), SampleGemini())
    metrics, jobs = result["metrics"], result["jobs"]
    assert metrics["total_wasted_runs"] == sum(j["skippable_runs"] for j in jobs) == 72
    assert metrics["total_wasted_minutes"] == pytest.approx(
        sum(j["skippable_minutes"] for j in jobs), abs=0.05)
    assert result["savings"]["monthly"]["minutes_saved"] == round(
        metrics["total_wasted_minutes"] * 30 / metrics["days_analyzed"])
