"""
ECOOPS — Emission Cost Optimizer — Operations Pipeline System

Usage:
  python -m backend.ecoops --project-id 12345 --dry-run
  python -m backend.ecoops --project-id 12345
  python -m backend.ecoops --sample
"""

import argparse
import json
import logging
import sys

import requests

from backend import config
from backend.services.gemini_client import GeminiClient
from backend.services.optimizer import EcoopsError
from backend.services.pipeline import run
from backend.services.sample import SampleGemini, SampleGitLab
from backend.utils.gitlab_client import GitLabClient
from backend.utils.run_logger import save_run_log

logger = logging.getLogger("ecoops")


def show(event: str, data: dict) -> None:
    if event == "log":
        logger.info("   %s", data["message"])
    elif data["status"] == "running":
        logger.info("\n%s. %s", data["step"], data["title"])


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="ECOOPS — CI/CD Pipeline Optimizer")
    parser.add_argument("--project-id", type=int, default=config.GITLAB_PROJECT_ID,
                        help="GitLab project ID")
    parser.add_argument("--dry-run", action="store_true", help="Analyze only, change nothing")
    parser.add_argument("--sample", action="store_true",
                        help="Run on made-up data, no keys needed")
    parser.add_argument("--branch", help="Name of the new branch (default: a unique name)")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON")
    args = parser.parse_args()
    # Progress goes to stderr, so --json output can be piped.
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if args.sample:
        clients = SampleGitLab(), SampleGemini()
    else:
        missing = [name for name, value in (
            ("GITLAB_TOKEN", config.GITLAB_TOKEN), ("GEMINI_API_KEY", config.GEMINI_API_KEY),
            ("--project-id", args.project_id)) if not value]
        if missing:
            logger.error("Missing: %s", ", ".join(missing))
            return 1
        clients = (GitLabClient(config.GITLAB_TOKEN, args.project_id, config.GITLAB_BASE_URL),
                   GeminiClient(config.GEMINI_API_KEY))

    try:
        result = run(*clients, dry_run=args.dry_run or args.sample, branch=args.branch, emit=show)
    except (EcoopsError, requests.RequestException) as e:
        logger.error("\nStopped: %s", e)
        return 1
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print("\n" + result["report"])
        if result["dry_run"]:
            print("\n## New CI file\n\n" + result["optimized_yaml"])
    if not args.sample:
        logger.info("Run log: %s", save_run_log(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
