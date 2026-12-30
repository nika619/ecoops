"""
ECOOPS — Pipeline

The one analysis used by both the CLI and the web app.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional

import requests

from backend.config import PIPELINES_TO_MEASURE
from backend.services.optimizer import (
    CI_FILE, EcoopsError, build_plan, find_jobs, parse_ci, protected_reason)
from backend.services.reporter import (
    calculate_savings, generate_impact_report, job_table, summarize)


def fetch_history(gitlab, ref: str) -> List[Dict]:
    """Past pushes with their changed files and real job durations, oldest first."""
    pipelines = [p for p in gitlab.fetch_push_pipelines(ref, PIPELINES_TO_MEASURE)
                 if p["status"] in ("success", "failed")]

    def load(p):
        detail = gitlab.get_pipeline(p["id"])
        return {"created_at": p["created_at"],
                "files": gitlab.changed_files(detail.get("before_sha"), p["sha"]),
                "jobs": gitlab.fetch_pipeline_jobs(p["id"])}
    with ThreadPoolExecutor(max_workers=6) as pool:
        history = list(pool.map(load, reversed(pipelines)))
    history = [h for h in history if h["jobs"]]
    if not history:
        raise EcoopsError(f"No finished push pipelines on {ref}, so there is nothing to measure.")
    return history


def run(gitlab, gemini, dry_run: bool = True, branch: Optional[str] = None,
        emit: Callable[[str, Dict], None] = lambda event, data: None) -> Dict:
    """Analyze a project and, unless dry_run, open a merge request."""
    def step(number, title, status, **detail):
        emit("step", {"step": number, "title": title, "status": status, "detail": detail})

    def log(message):
        emit("log", {"message": message})

    title = "Reading pipelines, changed files and the CI file"
    step(1, title, "running")
    project = gitlab.get_project()
    ref = project.get("default_branch") or "main"
    # Read and branch from one commit, so a push in between cannot be overwritten.
    base = gitlab.fetch_commits(per_page=1, ref_name=ref)[0]["id"]
    ci_yaml = gitlab.get_file_content(CI_FILE, ref=base)
    files = [i["path"] for i in gitlab.list_repository_tree(ref=base) if i["type"] == "blob"]
    log(f"{project['name_with_namespace']}: {len(files)} files")
    history = fetch_history(gitlab, ref)
    log(f"Read {len(history)} finished push pipelines with their job durations")
    step(1, title, "done", commits=len(history), tree_items=len(files))

    title = "Finding the files each job needs"
    step(2, title, "running")
    doc = parse_ci(ci_yaml)
    jobs = find_jobs(doc)
    editable = {n: j for n, j in jobs.items() if not protected_reason(n, doc)}
    log(f"{len(editable)} of {len(jobs)} jobs can be limited safely")
    suggestions = gemini.suggest_paths(editable, files) if editable else {}
    step(2, title, "done")

    title = "Measuring savings and writing the rules"
    step(3, title, "running")
    plan = build_plan(ci_yaml, files, suggestions, history)
    limited = [j for j in plan["jobs"] if j["limited"]]
    metrics = summarize(plan["jobs"], history)
    for j in plan["jobs"]:
        log(f"{j['name']}: " + (f"{j['skippable_runs']} of {j['runs']} runs not needed"
                                if j["limited"] else f"unchanged, {j['reason']}"))
    step(3, title, "done", jobs_count=len(limited))

    title = "Checking the new file with GitLab"
    step(4, title, "running")
    lint_errors: List[str] = []
    try:
        lint = gitlab.validate_ci_yaml(plan["optimized_yaml"])
        lint_valid = lint.get("valid") is True
        lint_errors = lint.get("errors") or []
    except requests.RequestException:
        if not dry_run:
            raise
        lint_valid = None  # not checked, which is not the same as rejected
    if lint_valid is None:
        log("Not checked: GitLab could not check the file (this needs a token)")
    else:
        log(lint.get("note", "GitLab accepts the new file") if lint_valid else f"Not valid: {'; '.join(lint_errors)}")
    step(4, title, "done", valid=lint_valid)

    result = {
        "project": project["name_with_namespace"],
        "commits_analyzed": len(history),
        "jobs_optimized": len(limited),
        "jobs": plan["jobs"],
        "metrics": metrics,
        "savings": calculate_savings(metrics),
        "waste_analysis": job_table(plan["jobs"]),
        "report": generate_impact_report(
            project["name_with_namespace"], plan["jobs"], metrics),
        "original_yaml": ci_yaml,
        "optimized_yaml": plan["optimized_yaml"],
        "lint_valid": lint_valid,
        "mr_url": None,
        "dry_run": dry_run,
    }
    if dry_run or not limited:
        log("Dry run: nothing was changed" if dry_run else "No job can be limited, so no merge request")
        return result
    if not lint_valid:
        raise EcoopsError("GitLab rejected the new CI file, so nothing was changed: "
                          + "; ".join(lint_errors))

    title = "Creating the branch and commit"
    step(5, title, "running")
    branch = branch or f"ecoops/optimize-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    gitlab.create_branch(branch, ref=base)
    gitlab.create_commit(
        branch=branch,
        message=f"Run {len(limited)} CI job(s) only when their files change",
        actions=[{"action": "update", "file_path": CI_FILE, "content": plan["optimized_yaml"]}])
    step(5, title, "done")

    title = "Opening the merge request"
    step(6, title, "running")
    mr = gitlab.create_merge_request(
        source_branch=branch, target_branch=ref,
        title=f"🌱 ECOOPS: run {len(limited)} CI job(s) only when their files change",
        description=result["report"])
    result["mr_url"] = mr["web_url"]
    log(f"Merge request: {mr['web_url']}")
    step(6, title, "done", mr_url=mr["web_url"])
    return result
