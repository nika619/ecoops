# AGENTS.md — ECOOPS

> This file provides cross-tool agent instructions for the ECOOPS project.

## Project Context

ECOOPS (Emission Cost Optimizer — Operations Pipeline System) is a CI/CD sustainability tool built on the GitLab Duo Agent Platform. It analyzes pipeline history, identifies wasted compute (jobs that run on irrelevant commits), and optimizes `.gitlab-ci.yml` configurations with `rules:changes:` blocks.

The frontend is a React + WebGL (Cobe) dashboard with:
- **4 interactive views**: Overview (globe), Savings (metrics), Paths (jobs and their files), Jobs (every job and why it changed or not)
- **Voice AI**: Real-time bidirectional voice via Gemini 2.5 Flash Native Audio (`VoiceAgent.ts`)
- **Chat interface**: Text-based chat with the ECOOPS AI assistant (`ChatBox.tsx`)

## Repository Layout

- `.gitlab/agents/` — System prompts for each custom agent
- `.gitlab/flows/` — Flow configuration YAML
- `backend/` — Flask API and CLI. Both call `backend/services/pipeline.py`
- `backend/services/optimizer.py` — Safety rules, measurement and the YAML edit. No AI here
- `frontend/src/globalmatrix/` — Main dashboard (GlobalMatrixApp.tsx)
- `frontend/src/voice/` — Voice AI engine (VoiceAgent.ts)
- `frontend/src/components/` — UI components (VoiceMicButton, ChatBox, ErrorBoundary)
- `demo/` — Sample project and sample CI file for the demo
- `docs/` — Methodology documentation and setup guides
- `templates/` — Report templates

## Agent Guidelines

### When analyzing CI pipelines:
- Always fetch at least 50 pipeline runs for statistical significance
- Cross-reference commit diffs with job execution to identify waste
- Use file path patterns (globs) that are as specific as possible
- Never suggest removing jobs — only add `rules:changes:` blocks

### When optimizing YAML:
- Preserve ALL existing job configurations (scripts, stages, artifacts, etc.)
- Always include `.gitlab-ci.yml` in `rules:changes:` paths (so CI config changes still trigger jobs)
- Always validate optimized YAML with `ci_linter` before committing
- Use descriptive comments: `# ECOOPS: Added rules:changes to reduce waste`

### When reporting impact:
- Use standard conversion factors from `docs/green-impact-methodology.md`
- Keep measured, projected and estimated figures apart
- Always show both absolute numbers and percentages
- Include the tree equivalency for relatability
- Be transparent about estimation methodology

## Key Conventions

- Branch naming: `ecoops/optimize-<date>-<time>`, always new
- MR title format: `🌱 ECOOPS: Optimize pipeline to save [X] CI minutes/month`
- All calculations should use per-month projections for consistency
- CO₂ values in kilograms, energy in kWh, cost in USD
