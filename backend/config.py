"""
ECOOPS — Centralized Configuration

All environment variables, AI model settings, and carbon conversion
constants in one place.  Import from here instead of scattering
os.getenv() calls across modules.
"""

import os
from dotenv import load_dotenv

load_dotenv(override=True)

# ── API Credentials ─────────────────────────────────────────
GITLAB_TOKEN: str = os.getenv("GITLAB_TOKEN", "")
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
GITLAB_PROJECT_ID: int = int(os.getenv("GITLAB_PROJECT_ID") or 0)
GITLAB_BASE_URL: str = os.getenv("GITLAB_BASE_URL") or "https://gitlab.com"

# Needed for live runs and voice in the web app. Without it, only the sample runs.
ACCESS_KEY: str = os.getenv("ECOOPS_ACCESS_KEY", "")

# ── AI Model ────────────────────────────────────────────────
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"

# ── Carbon / Cost Conversion Constants ──────────────────────
# (sourced from docs/green-impact-methodology.md)
RUNNER_COST_PER_MINUTE: float = 0.008       # $ per CI minute (GitLab SaaS medium)
SERVER_POWER_KWH: float = 0.5               # kWh per hour of compute
CARBON_INTENSITY: float = 0.385             # kg CO₂ per kWh (IEA 2024 global avg)
TREE_ABSORPTION_ANNUAL: float = 21.77       # kg CO₂ per tree per year (about 48 lb)

# ── Pipeline Defaults ───────────────────────────────────────
PIPELINES_TO_MEASURE: int = 50
