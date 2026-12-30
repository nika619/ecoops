"""
ECOOPS — Optimizer

Decides which CI jobs can be limited to the files they use, measures what that
would have saved on real past pipelines, and edits the CI file.

Everything here is plain code with no network or AI calls. Gemini only suggests
file paths; this module checks them and does the rest.
"""

import re
from typing import Dict, List, Optional

import yaml

RESERVED = {
    "default", "include", "stages", "variables", "workflow", "image",
    "services", "cache", "before_script", "after_script", "spec",
}
# A job is only edited when every key it uses is on this list.
EDITABLE_KEYS = {
    "stage", "script", "before_script", "after_script", "image", "services",
    "variables", "cache", "artifacts", "tags", "allow_failure", "retry",
    "timeout", "interruptible", "coverage", "parallel", "needs",
    "dependencies",
}
CONDITION_KEYS = {"rules", "only", "except", "when"}
DEPLOY_NAME = re.compile(r"deploy|release|publish|rollback|^pages$", re.I)
SAFE_GLOB = re.compile(r"^[\w.@+\-*/?{},]+$")
CI_FILE = ".gitlab-ci.yml"
MAX_GLOBS = 45  # GitLab allows 50 per rule


class EcoopsError(Exception):
    """A problem whose message is safe and useful to show to the user."""


class _Loader(yaml.SafeLoader):
    """SafeLoader that also understands GitLab's !reference tag."""


_Loader.add_constructor(
    "!reference",
    lambda loader, node: {"!reference": loader.construct_sequence(node, deep=True)})


def parse_ci(text: str) -> Dict:
    try:
        doc = yaml.load(text, Loader=_Loader)
    except (yaml.YAMLError, RecursionError) as e:
        raise EcoopsError("The CI file is not valid YAML.") from e
    if not isinstance(doc, dict):
        raise EcoopsError("The CI file has no jobs.")
    return doc


def find_jobs(doc: Dict) -> Dict[str, Dict]:
    return {
        name: job for name, job in doc.items()
        if isinstance(job, dict) and isinstance(name, str)
        and name not in RESERVED and not name.startswith(".")
    }


def _strings(value) -> set:
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return set().union(*map(_strings, value))
    return set()


def protected_reason(name: str, doc: Dict) -> Optional[str]:
    """Why this job must keep running on every push, or None if it can be limited."""
    jobs = find_jobs(doc)
    job = jobs[name]
    # shortcut: included files are not resolved, use GitLab's merged_yaml if needed
    if "include" in doc:
        return "the CI file includes other files that may depend on this job"
    conditions = sorted(CONDITION_KEYS & job.keys())
    if conditions:
        return f"it already sets its own conditions ({', '.join(conditions)})"
    if "script" not in job:
        return "it has no script of its own"
    if DEPLOY_NAME.search(name) or DEPLOY_NAME.search(str(job.get("stage", ""))):
        return "it deploys or releases"
    other_keys = sorted(map(str, job.keys() - EDITABLE_KEYS))
    if other_keys:
        return f"it uses {', '.join(other_keys)}"

    for other, body in doc.items():
        if other == name or not isinstance(body, dict):
            continue
        for key in ("needs", "dependencies", "extends"):
            if name in _strings(body.get(key)):
                return f"{other} depends on it"

    if (job.get("artifacts") or {}).get("paths"):
        stages = [".pre", *(doc.get("stages") or ["build", "test", "deploy"]), ".post"]

        def order(j):
            stage = j.get("stage", "test")
            return stages.index(stage) if stage in stages else -1
        for other, body in jobs.items():
            if (order(body) > order(job) and "needs" not in body
                    and "dependencies" not in body):
                return f"{other} may use the files it produces"
    return None


def glob_regex(glob: str) -> "re.Pattern":
    """Translate a GitLab `changes` glob: * stops at /, **/ crosses folders."""
    out, i, depth = "", 0, 0
    while i < len(glob):
        char = glob[i]
        if glob.startswith("**/", i) and (i == 0 or glob[i - 1] in "/{,"):
            out, i = out + "(?:.*/)?", i + 3
            continue
        if char == "*":
            out += "[^/]*"
        elif char == "?":
            out += "[^/]"
        elif char == "{":
            out, depth = out + "(?:", depth + 1
        elif char == "}":
            out, depth = out + ")", depth - 1
        elif char == "," and depth:
            out += "|"
        else:
            out += re.escape(char)
        i += 1
    return re.compile(out + r"\Z")


def matches(globs: List[str], files: List[str]) -> bool:
    patterns = [glob_regex(g) for g in globs]
    return any(p.match(f) for p in patterns for f in files)


def _folders(files: List[str]) -> set:
    return {f[:i] for f in files for i, c in enumerate(f) if c == "/"}


def script_globs(job: Dict, files: List[str]) -> List[str]:
    """Paths the job names itself, so they are never left to the AI."""
    text = "\n".join(_strings([job.get(k) for k in
                               ("before_script", "script", "after_script", "cache", "variables")]))
    known, folders, found = set(files), _folders(files), set()
    for token in re.split(r"[\s\"'=:;,()<>|&`]+", text):
        if token in (".", "./"):
            return ["**/*"]
        token = token.removeprefix("./").rstrip("/")
        if token in known:
            found.add(token)
        elif token in folders:
            found.add(f"{token}/**/*")
    return sorted(found)


def clean_globs(paths, files: List[str]) -> Optional[List[str]]:
    """Normalise suggested globs. None if any is unusable: dropping one could skip a needed run."""
    if not isinstance(paths, list) or not paths:
        return None
    folders, result = _folders(files), set()
    for path in paths:
        if (not isinstance(path, str) or len(path) > 200 or not SAFE_GLOB.match(path)
                or path.startswith("/") or ".." in path.split("/")):
            return None
        path = path.removeprefix("./").rstrip("/")
        if path == "**" or path.endswith("/**"):
            path += "/*"
        elif path in folders:
            path += "/**/*"
        try:
            glob_regex(path)
        except re.error:
            return None
        result.add(path)
    return sorted(result) if matches(sorted(result), files) else None


def measure(name: str, globs: List[str], history: List[Dict]) -> Dict:
    """Replay past pushes: which runs of this job touched none of its files?

    `history` is oldest first. A push whose changed files are unknown counts as needed.
    """
    runs = skippable = new_failures = 0
    seconds = skippable_seconds = 0.0
    previous = None
    for push in history:
        jobs = [j for j in push["jobs"]
                if (j["name"] == name or j["name"].startswith((name + " ", name + ": ")))
                and j.get("duration") and j["status"] in ("success", "failed")]
        if not jobs:
            continue
        status = "failed" if any(j["status"] == "failed" for j in jobs) else "success"
        spent = sum(j["duration"] for j in jobs)
        runs += 1
        seconds += spent
        if push["files"] is not None and not matches(globs, push["files"]):
            skippable += 1
            skippable_seconds += spent
            if status == "failed" and previous == "success":
                new_failures += 1
        previous = status
    return {
        "runs": runs, "skippable_runs": skippable, "new_failures": new_failures,
        "minutes": round(seconds / 60, 2),
        "skippable_minutes": round(skippable_seconds / 60, 2),
    }


def rules_for(globs: List[str]) -> List[Dict]:
    """Limit push pipelines only. Every other pipeline type behaves as before."""
    return [
        {"if": '$CI_PIPELINE_SOURCE == "merge_request_event"', "when": "never"},
        {"if": '$CI_PIPELINE_SOURCE != "push" || $CI_COMMIT_TAG'},
        {"changes": globs},
    ]


def add_rules(text: str, name: str, globs: List[str]) -> Optional[str]:
    """Insert rules into one job, leaving every other character alone.

    Returns None unless the result parses to the original plus exactly these rules.
    """
    before = parse_ci(text)
    root = yaml.compose(text, Loader=_Loader)
    key, body = next((k, v) for k, v in root.value if k.value == name)
    if body.start_mark.line == key.start_mark.line:
        return None  # inline or anchored job
    pad = " " * body.start_mark.column
    newline = "\r\n" if "\r\n" in text else "\n"
    block = [f"{pad}# ECOOPS: on a push, run only when these files change",
             f"{pad}rules:"]
    for rule in rules_for(globs):
        if "if" in rule:
            block.append(f"{pad}  - if: '{rule['if']}'")
            if "when" in rule:
                block.append(f"{pad}    when: {rule['when']}")
        else:
            block.append(f"{pad}  - changes:")
            block += [f'{pad}      - "{g}"' for g in rule["changes"]]
    lines = text.splitlines(keepends=True)
    at = body.start_mark.line
    result = "".join(lines[:at]) + newline.join(block) + newline + "".join(lines[at:])

    expected = {**before, name: {**before[name], "rules": rules_for(globs)}}
    try:
        return result if parse_ci(result) == expected else None
    except EcoopsError:
        return None


def build_plan(ci_text: str, files: List[str], suggestions: Dict[str, List[str]],
               history: List[Dict]) -> Dict:
    """Combine suggested paths, safety rules and measured history into one plan."""
    doc = parse_ci(ci_text)
    jobs = find_jobs(doc)
    rows, new_yaml = [], ci_text

    for name, job in jobs.items():
        reason = protected_reason(name, doc)
        globs = []
        if not reason:
            suggested = clean_globs(suggestions.get(name), files)
            if suggested is None:
                reason = "no usable file list was suggested"
            else:
                globs = sorted({*suggested, *script_globs(job, files), CI_FILE})
                if len(globs) > MAX_GLOBS:
                    reason = "it depends on too many paths"
        result = measure(name, globs or ["**/*"], history)
        if not reason and not result["skippable_runs"]:
            reason = "no past run could have been skipped"
        if not reason and result["new_failures"]:
            reason = (f"it caught {result['new_failures']} new failure(s) on pushes "
                      "that these paths would have skipped")
        rows.append({"name": name, "stage": job.get("stage", "test"), "reason": reason,
                     "paths": globs, **result})

    # A push that skips every job creates no pipeline, which can block a merge.
    limited = [r for r in rows if not r["reason"]]
    always_on = any(r["reason"] and not CONDITION_KEYS & jobs[r["name"]].keys() for r in rows)
    if limited and not always_on:
        min(limited, key=lambda r: r["skippable_minutes"])["reason"] = \
            "one job always runs, so every push still gets a pipeline"

    for row in rows:
        if not row["reason"]:
            edited = add_rules(new_yaml, row["name"], row["paths"])
            if edited is None:
                row["reason"] = "its YAML could not be edited safely"
            else:
                new_yaml = edited
        row["limited"] = not row["reason"]
        if not row["limited"]:
            row["skippable_runs"], row["skippable_minutes"] = 0, 0.0
    return {"jobs": rows, "optimized_yaml": new_yaml}
