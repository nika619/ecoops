"""
ECOOPS — Sample project

Made-up data with the same shape as the GitLab and Gemini clients, so the full
analysis can run without keys. Every result is labelled as sample data.
"""

import os
from datetime import datetime, timedelta, timezone

_CI = os.path.join(os.path.dirname(__file__), "..", "..", "demo", "sample-ci.yml")

FILES = [
    ".gitlab-ci.yml", ".flake8", "README.md", "mkdocs.yml", "requirements.txt", "setup.py",
    "docs/index.md", "docs/guide.md", "src/app.py", "src/utils.py",
    "tests/test_app.py", "tests/test_utils.py",
]
_PUSHES = [
    ["src/app.py", "tests/test_app.py"], ["docs/guide.md"], ["README.md"], ["src/utils.py"],
    ["docs/index.md", "docs/guide.md"], ["tests/test_utils.py"], ["requirements.txt"],
    ["README.md", "docs/index.md"], ["src/app.py"], ["mkdocs.yml"],
]
_SECONDS = {"lint": 41, "build": 96, "test": 173, "security_scan": 88, "pages": 52, "deploy": 35}


class SampleGitLab:
    def get_project(self):
        return {"name_with_namespace": "Sample project (not real data)", "default_branch": "main"}

    def fetch_commits(self, per_page, ref_name):
        return [{"id": "sample"}]

    def get_file_content(self, path, ref):
        with open(_CI, encoding="utf-8") as f:
            return f.read()

    def list_repository_tree(self, ref):
        return [{"path": p, "type": "blob"} for p in FILES]

    def fetch_push_pipelines(self, ref, per_page):
        start = datetime(2026, 11, 2, 9, tzinfo=timezone.utc)
        return [{"id": i, "sha": str(i), "status": "success",
                 "created_at": (start + timedelta(hours=18 * i)).isoformat()}
                for i in reversed(range(40))]

    def get_pipeline(self, pipeline_id):
        return {"before_sha": str(pipeline_id - 1)}

    def changed_files(self, before, after):
        return _PUSHES[int(after) % len(_PUSHES)]

    def fetch_pipeline_jobs(self, pipeline_id):
        return [{"name": n, "status": "success", "duration": s + pipeline_id % 7}
                for n, s in _SECONDS.items()]

    def validate_ci_yaml(self, content):
        return {"valid": True, "errors": [], "note": "Sample only: the file was not sent to GitLab"}


class SampleGemini:
    def suggest_paths(self, jobs, files):
        python = ["src/**/*.py", "tests/**/*.py", "requirements.txt", "setup.py"]
        paths = {"lint": ["src/**/*.py", ".flake8"], "test": python,
                 "security_scan": ["src/**/*.py", "requirements.txt"]}
        return {name: paths[name] for name in jobs}
