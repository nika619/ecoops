"""Tests for the rules that decide, measure and edit."""

import pytest

from backend.services.optimizer import (
    CI_FILE, EcoopsError, add_rules, build_plan, clean_globs, matches, measure, parse_ci,
    protected_reason, rules_for, script_globs)

FILES = ["src/app.py", "src/lib/util.py", "tests/test_app.py", "README.md", "requirements.txt"]


def push(files, *jobs):
    return {"created_at": "2026-01-01T00:00:00Z", "files": files,
            "jobs": [{"name": n, "status": s, "duration": d} for n, s, d in jobs]}


@pytest.mark.parametrize("glob,path,expected", [
    ("src/*.py", "src/app.py", True),
    ("src/*.py", "src/lib/util.py", False),
    ("src/**/*.py", "src/app.py", True),
    ("src/**/*.py", "src/lib/util.py", True),
    ("**/*", "README.md", True),
    ("**/*", ".github/a.yml", True),
    ("*.{py,md}", "README.md", True),
    ("*.{py,md}", "a.txt", False),
    ("a.py", "aXpy", False),
    ("src/app.py", "src/app.py.bak", False),
])
def test_glob_matching(glob, path, expected):
    assert matches([glob], [path]) is expected


@pytest.mark.parametrize("bad", [
    None, [], "src/**/*", [1], ["/etc/passwd"], ["../x"], ["src/**/*", "../x"],
    ['a"\n  script: [evil]'], ["$HOME/*"], ["a" * 201], ["{a"], ["missing/**/*"],
])
def test_unusable_suggestions_are_refused_whole(bad):
    assert clean_globs(bad, FILES) is None


def test_folder_suggestions_become_globs():
    assert clean_globs(["src/", "./tests", "src/**"], FILES) == ["src/**/*", "tests/**/*"]


def test_paths_named_in_the_script_are_always_added():
    job = {"script": ["pip install -r requirements.txt", "flake8 ./src --max=1"]}
    assert script_globs(job, FILES) == ["requirements.txt", "src/**/*"]
    assert script_globs({"script": ["docker build ."]}, FILES) == ["**/*"]


@pytest.mark.parametrize("job,reason", [
    ({"script": ["x"], "only": ["main"]}, "own conditions"),
    ({"script": ["x"], "when": "manual"}, "own conditions"),
    ({"script": ["x"], "extends": ".base"}, "uses extends"),
    ({"script": ["x"], "environment": "prod"}, "uses environment"),
    ({"script": ["x"], "id_tokens": {}}, "uses id_tokens"),
    ({"script": ["x"], "stage": "deploy"}, "deploys"),
    ({"trigger": "other/project"}, "no script"),
])
def test_jobs_that_must_not_be_limited(job, reason):
    assert reason in protected_reason("job", {"stages": ["test", "deploy"], "job": job})


def test_a_job_that_others_need_is_protected():
    for link in ({"needs": ["build"]}, {"needs": [{"job": "build", "artifacts": True}]},
                 {"dependencies": ["build"]}, {"extends": "build"}):
        doc = {"build": {"script": ["x"], "stage": "build"}, "other": {"script": ["y"], **link}}
        assert protected_reason("build", doc) == "other depends on it"
    hidden = {"build": {"script": ["x"]}, ".base": {"needs": ["build"]}}
    assert protected_reason("build", hidden) == ".base depends on it"


def test_artifacts_protect_a_job_only_when_a_later_job_can_use_them():
    build = {"script": ["x"], "stage": "build", "artifacts": {"paths": ["dist/"]}}
    later = {"script": ["y"], "stage": "test"}
    assert "may use the files" in protected_reason("build", {"build": build, "later": later})
    assert protected_reason("build", {"build": build, "later": {**later, "dependencies": []}}) is None


def test_included_files_protect_every_job():
    assert "includes other files" in protected_reason("a", {"include": "x.yml", "a": {"script": ["x"]}})


def test_measure_uses_real_durations_and_counts_unknown_pushes_as_needed():
    history = [push(["README.md"], ("lint", "success", 60)),
               push(["src/app.py"], ("lint", "success", 90)),
               push(None, ("lint", "success", 30)),
               push(["README.md"], ("lint", "canceled", 30)),
               push(["README.md"], ("linter", "success", 30))]
    assert measure("lint", ["src/**/*"], history) == {
        "runs": 3, "skippable_runs": 1, "new_failures": 0,
        "minutes": 3.0, "skippable_minutes": 1.0}


def test_measure_adds_up_parallel_jobs():
    history = [push(["README.md"], ("test 1/2", "success", 60), ("test 2/2", "success", 60))]
    assert measure("test", ["src/**/*"], history)["skippable_minutes"] == 2.0


CI = """# keep this comment
stages: [test]

lint:   # and this one
  stage: test
  script:
    - flake8 src/

always:
  script: [echo ok]
"""


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_editing_adds_only_the_rules(newline):
    text = CI.replace("\n", newline)
    result = add_rules(text, "lint", ["src/**/*"])
    assert parse_ci(result)["lint"]["rules"] == rules_for(["src/**/*"])
    old, new = text.splitlines(), result.splitlines()
    assert [line for line in new if line in old] == old
    assert "\n" not in result.replace(newline, "")


def test_editing_refuses_a_change_that_would_reach_another_job():
    shared = "a: &a\n  script: [x]\nb:\n  <<: *a\n  stage: test\n"
    assert add_rules(shared, "a", ["src/**/*"]) is None
    assert add_rules("a: {script: [x]}\n", "a", ["src/**/*"]) is None


def test_reference_tag_is_understood():
    assert parse_ci("a:\n  script:\n    - !reference [.b, script]\n")["a"]["script"]


@pytest.mark.parametrize("text", ["a: [", "- a", "", "!!python/object/apply:os.system ['x']"])
def test_bad_ci_files_give_a_clear_error(text):
    with pytest.raises(EcoopsError):
        parse_ci(text)


def test_plan_limits_only_the_measured_job():
    history = [push(["README.md"], ("lint", "success", 60), ("always", "success", 5))]
    plan = build_plan(CI, FILES, {"lint": ["src/**/*.py"]}, history)
    lint, always = plan["jobs"]
    assert lint["limited"] and CI_FILE in lint["paths"] and "src/**/*" in lint["paths"]
    assert not always["limited"] and always["reason"] == "no usable file list was suggested"


def test_plan_keeps_a_job_that_caught_a_new_failure():
    history = [push(["src/app.py"], ("lint", "success", 60)),
               push(["README.md"], ("lint", "failed", 60))]
    plan = build_plan(CI, FILES, {"lint": ["src/**/*"]}, history)
    assert "caught 1 new failure" in plan["jobs"][0]["reason"]
    assert plan["optimized_yaml"] == CI


def test_plan_never_limits_every_job():
    ci = "a:\n  script: [flake8 src/]\nb:\n  script: [pytest tests/]\n"
    history = [push(["README.md"], ("a", "success", 60), ("b", "success", 120))]
    jobs = build_plan(ci, FILES, {"a": ["src/**/*"], "b": ["tests/**/*"]}, history)["jobs"]
    assert [j["limited"] for j in jobs] == [False, True]


def test_plan_without_suggestions_changes_nothing():
    history = [push(["README.md"], ("lint", "success", 60))]
    assert build_plan(CI, FILES, {}, history)["optimized_yaml"] == CI
