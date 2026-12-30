# ECOOPS Frontend

> React + TypeScript + Vite

## Features

- **4 views**:
  - **OVERVIEW** — Projected savings over a decorative globe
  - **SAVINGS** — Measured runs and minutes, then projections
  - **PATHS** — Which files start each limited job
  - **JOBS** — Every job, and why it changed or not
- **🎤 Voice AI** — Real-time bidirectional voice via Gemini 2.5 Flash Native Audio WebSocket
  - Always-on listening (no re-clicking the mic)
  - Barge-in support (interrupt the AI mid-sentence)
  - AudioWorklet-based 16kHz PCM capture
- **💬 Chat Interface** — Collapsible text chat panel
- **📡 Live Analysis** — SSE-powered real-time progress from Flask backend

## Architecture

```
src/
├── main.tsx                    # Entry point
├── globalmatrix/
│   └── GlobalMatrixApp.tsx     # Main dashboard (views, run form, log)
├── voice/
│   └── VoiceAgent.ts           # Gemini 2.5 Flash Native Audio client
├── components/
│   ├── VoiceMicButton.tsx      # Floating mic button with state animations
│   ├── ChatBox.tsx             # Collapsible chat panel
│   └── ErrorBoundary.tsx       # React error boundary
├── api.ts                      # Backend API client (SSE + REST)
└── index.css                   # Global styles + animations

public/
└── pcm-worklet.js              # AudioWorklet for 16kHz PCM capture
```

## Setup

```bash
npm install
npm run dev
# → http://localhost:5173
```

Requires the Flask backend running on port 5001 (`flask --app backend.web_app run --port 5001`).

## Environment Variables

Set in `../.env`:
```env
ECOOPS_ACCESS_KEY=xxx  # Required for live runs and voice
GEMINI_API_KEY=xxx     # Stays on the server
GITLAB_TOKEN=xxx       # Required for pipeline analysis
GITLAB_PROJECT_ID=xxx  # Target project
```
