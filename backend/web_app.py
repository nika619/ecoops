"""
ECOOPS — Web Dashboard

Usage:
  flask --app backend.web_app run --port 5001

Anyone can run the sample project. Live runs and voice use the server's GitLab
and Gemini keys, so they need ECOOPS_ACCESS_KEY.
"""

import hmac
import json
import logging
import os
import secrets
import threading
from collections import OrderedDict

import requests
from flask import Flask, Response, jsonify, render_template, request, send_from_directory

from backend import config
from backend.services.gemini_client import GeminiClient
from backend.services.optimizer import EcoopsError
from backend.services.pipeline import run
from backend.services.sample import SampleGemini, SampleGitLab
from backend.utils.gitlab_client import GitLabClient
from backend.utils.run_logger import save_run_log

logger = logging.getLogger("ecoops.web")

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_DIST = os.path.join(_ROOT, "frontend", "dist")
MIN_ACCESS_KEY = 16
MAX_SESSIONS = 50
MAX_RUNNING = 3

app = Flask(__name__,
            template_folder=os.path.join(_ROOT, "templates", "web"),
            static_folder=os.path.join(_ROOT, "static"))
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

ALLOWED_ORIGINS = {o.strip() for o in os.getenv(
    "CORS_ORIGINS", "http://localhost:5173,http://localhost:5001").split(",")}

_slots = threading.BoundedSemaphore(MAX_RUNNING)


class Session:
    """Progress events of one run. Kept, so a dropped connection can catch up."""

    def __init__(self):
        self.events = []
        self.changed = threading.Condition()

    def emit(self, event, data):
        with self.changed:
            self.events.append((event, data))
            self.changed.notify_all()


# shortcut: progress lives in this process, use a shared store before adding workers
_sessions: "OrderedDict[str, Session]" = OrderedDict()
_sessions_lock = threading.Lock()


def new_session():
    session_id, session = secrets.token_urlsafe(24), Session()
    with _sessions_lock:
        _sessions[session_id] = session
        while len(_sessions) > MAX_SESSIONS:
            _sessions.popitem(last=False)
    return session_id, session


def access_error():
    """Return an error response unless the request carries the access key."""
    if len(config.ACCESS_KEY) < MIN_ACCESS_KEY:
        return jsonify({"error": "Live runs are turned off on this server. Try the sample."}), 403
    given = request.headers.get("X-Access-Key", "")
    if not hmac.compare_digest(given.encode(), config.ACCESS_KEY.encode()):
        return jsonify({"error": "The access key is missing or wrong."}), 401
    return None


@app.after_request
def add_headers(response):
    origin = request.headers.get("Origin", "")
    if origin in ALLOWED_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Access-Key"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Vary"] = "Origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_vite(path):
    """Serve the Vite React frontend or fall back to the 2D dashboard."""
    if path.startswith("api/"):
        return jsonify({"error": "Not found"}), 404
    if path and os.path.isfile(os.path.join(_DIST, path)):
        return send_from_directory(_DIST, path)
    if os.path.isfile(os.path.join(_DIST, "index.html")):
        return send_from_directory(_DIST, "index.html")
    return render_template("dashboard.html")


@app.route("/api/config")
def get_config():
    """Tell the page what it can offer. Never returns a key."""
    return jsonify({
        "project_id": str(config.GITLAB_PROJECT_ID or ""),
        "live_enabled": bool(len(config.ACCESS_KEY) >= MIN_ACCESS_KEY
                             and config.GITLAB_TOKEN and config.GEMINI_API_KEY),
    })


@app.route("/api/voice-token", methods=["POST"])
def voice_token():
    """Give the browser a single-use Gemini Live token instead of the API key."""
    if error := access_error():
        return error
    if not config.GEMINI_API_KEY:
        return jsonify({"error": "GEMINI_API_KEY is not set on the server."}), 503
    try:
        return jsonify({"token": GeminiClient(config.GEMINI_API_KEY).create_voice_token()})
    except Exception:
        logger.exception("Could not create a voice token")
        return jsonify({"error": "Voice is not available right now."}), 502


@app.route("/api/analyze", methods=["POST"])
def analyze():
    """Start an analysis in the background and return its session id."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Send a JSON object."}), 400

    if data.get("sample") is True:
        clients, dry_run = (SampleGitLab(), SampleGemini()), True
    else:
        if error := access_error():
            return error
        project_id = str(data.get("project_id") or config.GITLAB_PROJECT_ID or "")
        if not (project_id.isascii() and project_id.isdigit() and int(project_id) > 0):
            return jsonify({"error": "Enter a GitLab project ID, for example 80454464."}), 400
        if not (config.GITLAB_TOKEN and config.GEMINI_API_KEY):
            return jsonify({"error": "GITLAB_TOKEN and GEMINI_API_KEY must be set."}), 503
        clients = (GitLabClient(config.GITLAB_TOKEN, int(project_id), config.GITLAB_BASE_URL),
                   GeminiClient(config.GEMINI_API_KEY))
        dry_run = data.get("dry_run") is not False

    if not _slots.acquire(blocking=False):
        return jsonify({"error": "The server is busy. Try again in a minute."}), 429
    session_id, session = new_session()
    threading.Thread(target=_work, args=(session, clients, dry_run), daemon=True).start()
    return jsonify({"status": "started", "session_id": session_id})


def _work(session, clients, dry_run):
    sample = isinstance(clients[0], SampleGitLab)
    try:
        result = run(*clients, dry_run=dry_run, emit=session.emit)
        if not sample:
            try:
                save_run_log(result)
            except OSError:
                logger.exception("Could not save the run log")
        session.emit("complete", {**result, "sample": sample})
    except EcoopsError as e:
        session.emit("error", {"message": str(e)})
    except requests.HTTPError as e:
        logger.exception("GitLab request failed")
        code = e.response.status_code if e.response is not None else "an error"
        session.emit("error", {"message": f"GitLab answered with {code}. "
                               "Check the project ID and what the token may do."})
    except Exception:
        logger.exception("Analysis failed")
        session.emit("error", {"message": "The analysis failed. The server log has the details."})
    finally:
        _slots.release()


@app.route("/api/progress/<session_id>")
def progress(session_id):
    """Stream a run's events, starting after the last one the client saw."""
    with _sessions_lock:
        session = _sessions.get(session_id)
    if session is None:
        return jsonify({"error": "Unknown session"}), 404
    last = request.headers.get("Last-Event-ID") or request.args.get("after") or "-1"
    start = int(last) + 1 if last.lstrip("-").isdecimal() else 0

    def stream(index):
        while True:
            with session.changed:
                if len(session.events) <= index:
                    session.changed.wait(timeout=15)
                batch = session.events[index:]
            if not batch:
                yield ": keepalive\n\n"  # Cloud Run drops idle streams
            for event, data in batch:
                yield f"id: {index}\nevent: {event}\ndata: {json.dumps(data)}\n\n"
                index += 1
                if event in ("complete", "error"):
                    return

    return Response(stream(max(start, 0)), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001)
