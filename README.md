# ECOOPS 🌱

[![CI](https://github.com/nika619/ecoops/actions/workflows/ci.yml/badge.svg)](https://github.com/nika619/ecoops/actions/workflows/ci.yml)

### Emission Cost Optimizer — Operations Pipeline System

**Finds the GitLab CI jobs that run when nothing they use has changed, measures what that cost from your own pipeline history, and opens a merge request that stops it.**

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

![ECOOPS dashboard showing the sample project](docs/images/global-matrix-dashboard.png)

*The dashboard running the built-in sample project. These figures are sample data, not a customer result.*

## The problem

A linter runs when only `README.md` changed. A test suite runs when only the docs changed. Each run costs minutes, money and energy. GitLab can skip such runs with `rules:changes`, but someone has to work out which files each job needs, and a wrong list can hide a real failure.

## How it works

```mermaid
graph LR
    A[GitLab API<br/>pushes, changed files,<br/>real job durations] --> B[Gemini suggests<br/>file paths per job]
    B --> C[Code checks paths<br/>and protects risky jobs]
    C --> D[Replay past pushes<br/>measure the savings]
    D --> E[Add rules, prove<br/>nothing else changed]
    E --> F{GitLab CI lint}
    F -- valid --> G[New branch and<br/>merge request]
    F -- invalid --> H[Stop, nothing written]
```

| Step | Done by | What happens |
|------|---------|--------------|
| 1 | GitLab API | Reads up to 50 finished push pipelines on the default branch: changed files, job results and recorded durations |
| 2 | Gemini | Suggests the file paths each eligible job depends on. This is the only thing the model decides |
| 3 | Code | Refuses unusable paths, adds every path named in the job's script, and replays the past pushes to count the runs that were not needed |
| 4 | GitLab CI lint | Checks the new file. If it is not valid, the run stops |
| 5 and 6 | GitLab API | Creates a new branch from the commit that was read, then opens a merge request for a person to review |

### What the model cannot do

Gemini never writes YAML, never reports a number and never picks which jobs are safe. Its answer is treated as untrusted input.

- **Jobs that stay unchanged:** jobs that deploy, already have conditions, use `extends`, `environment` or other settings ECOOPS does not know, are needed by another job, or make files that a later job may use.
- **A job that caught a new failure** in a run ECOOPS would have skipped stays unchanged.
- **At least one job always runs** on every push.
- **The edit is checked.** The new file is parsed and must equal the old one plus exactly the new rules. Comments and formatting stay as they were.

### What the numbers mean

- **Measured:** the runs and minutes that would not have been needed on your past pushes, from the durations GitLab recorded. A push whose changed files are unknown counts as needed.
- **Projected:** the monthly and yearly figures assume the next month looks like the measured period.
- **Estimated:** cost, energy and CO₂ use average conversion factors. See the [methodology](docs/green-impact-methodology.md).

## Quick start

You need Python 3.9+ and, for the React dashboard, Node.js 20.19+.

```bash
git clone https://github.com/nika619/ecoops.git
cd ecoops
pip install -r requirements.txt

# Try it now, no keys needed
python -m backend.ecoops --sample
```

### Run it on your project

```bash
cp .env.example .env   # then fill in GITLAB_TOKEN and GEMINI_API_KEY

python -m backend.ecoops --project-id YOUR_PROJECT_ID --dry-run   # changes nothing
python -m backend.ecoops --project-id YOUR_PROJECT_ID             # opens a merge request
python -m backend.ecoops --project-id YOUR_PROJECT_ID --json      # result as JSON
```

### Dashboard

```bash
cd frontend && npm ci && npm run build && cd ..
flask --app backend.web_app run --port 5001
```

Open http://localhost:5001 and press **Try the sample project**. Without the React build, the server shows a simpler 2D page. For frontend work, run `npm run dev` in `frontend/` next to the Flask server.

| Variable | Purpose |
|----------|---------|
| `GITLAB_TOKEN` | GitLab token with the `api` scope |
| `GEMINI_API_KEY` | Google Gemini API key |
| `ECOOPS_ACCESS_KEY` | Turns on live runs and voice in the dashboard. At least 16 characters |
| `GITLAB_PROJECT_ID` | Default project (optional) |
| `GITLAB_BASE_URL` | Your GitLab address (default `https://gitlab.com`) |
| `GEMINI_MODEL` | Model name (default `gemini-3.5-flash-lite`) |
| `CORS_ORIGINS` | Other sites that may call the API, separated by commas |

There is no hosted version at the moment.

## Security

- The GitLab token and the Gemini key stay on the server. Voice uses a single-use token that expires.
- Live runs and voice need the access key and are off if none is set. The sample is open to everyone and cannot write anything.
- Errors shown in the browser leave out internal details. The server log has them.

## Limits

- The paths are a suggestion. Review them in the merge request: a job that reads a file missing from its list will not run when that file changes.
- CI files that use `include` are read but not changed, because the included jobs are not visible.
- Only push pipelines on the default branch are measured. Merge request, scheduled, manual and tag pipelines keep their behaviour.
- Run progress is kept in memory, so the server must run as one process.

## Structure

```
backend/
  ecoops.py              command line
  web_app.py             API and dashboard server
  services/
    pipeline.py          the analysis, shared by both
    optimizer.py         safety rules, replay and YAML edit
    gemini_client.py     path suggestions and voice tokens
    reporter.py          savings and report
    sample.py            sample project
  utils/                 GitLab client and run log
frontend/                React dashboard
templates/, static/      2D dashboard
demo/                    sample CI file and app
docs/                    methodology and setup guide
.gitlab/                 GitLab Duo agents and flow
tests/
```

## Tests

```bash
pip install pytest
pytest -q tests
```

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch: `git checkout -b feature/amazing-feature`
3. Commit your changes: `git commit -m 'Add amazing feature'`
4. Push to the branch: `git push origin feature/amazing-feature`
5. Open a Merge Request

---

## 📄 License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.

---

<p align="center">
  <strong>🌱 ECOOPS</strong><br/>
  <em>Emission Cost Optimizer — Operations Pipeline System</em><br/>
  <em>Making CI/CD sustainable, one pipeline at a time.</em>
</p>


---

Built by [Mayank Tiwari](https://github.com/nika619) · [Hire me on Contra](https://contra.com/mayank_tiwari_a4vkcjsh)
