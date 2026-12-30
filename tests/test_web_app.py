"""Tests for access control and the progress stream."""

import json

import pytest

from backend import config, web_app

KEY = "k" * 32
SECRETS = {"GITLAB_TOKEN": "gitlab-secret-value", "GEMINI_API_KEY": "gemini-secret-value"}


@pytest.fixture
def client(monkeypatch):
    for name, value in SECRETS.items():
        monkeypatch.setattr(config, name, value)
    monkeypatch.setattr(config, "ACCESS_KEY", KEY)
    web_app._sessions.clear()
    return web_app.app.test_client()


def events(client, session_id, **kwargs):
    text = client.get(f"/api/progress/{session_id}", **kwargs).get_data(as_text=True)
    blocks = [dict(line.split(": ", 1) for line in b.splitlines())
              for b in text.strip().split("\n\n") if b.startswith("id")]
    return [(b["event"], json.loads(b["data"])) for b in blocks]


def test_no_endpoint_returns_a_key(client):
    assert client.get("/api/gemini-key").status_code == 404
    body = client.get("/api/config").get_data(as_text=True)
    assert not any(value in body for value in (*SECRETS.values(), KEY))


@pytest.mark.parametrize("path", ["/api/analyze", "/api/voice-token"])
@pytest.mark.parametrize("headers", [{}, {"X-Access-Key": "wrong"}, {"X-Access-Key": "é"}])
def test_live_endpoints_need_the_access_key(client, monkeypatch, path, headers):
    monkeypatch.setattr(web_app, "GitLabClient", None)
    monkeypatch.setattr(web_app, "GeminiClient", None)
    assert client.post(path, json={"project_id": "1"}, headers=headers).status_code == 401


@pytest.mark.parametrize("weak", ["", "short"])
def test_live_runs_are_off_without_a_strong_key(client, monkeypatch, weak):
    monkeypatch.setattr(config, "ACCESS_KEY", weak)
    response = client.post("/api/analyze", json={"project_id": "1"}, headers={"X-Access-Key": weak})
    assert response.status_code == 403
    assert client.get("/api/config").json["live_enabled"] is False


@pytest.mark.parametrize("project_id", ["abc", "-1", "0", "1/../2", "²", {"a": 1}])
def test_bad_project_ids_are_refused(client, monkeypatch, project_id):
    monkeypatch.setattr(config, "GITLAB_PROJECT_ID", 0)
    response = client.post("/api/analyze", json={"project_id": project_id},
                           headers={"X-Access-Key": KEY})
    assert response.status_code == 400


def test_bad_bodies_are_refused(client):
    assert client.post("/api/analyze", data="x").status_code == 400
    assert client.post("/api/analyze", json=[1]).status_code == 400


def test_sample_runs_without_a_key_and_is_labelled(client):
    # dry_run is ignored: the sample can never write anything
    started = client.post("/api/analyze", json={"sample": True, "dry_run": False})
    seen = events(client, started.json["session_id"])
    name, result = seen[-1]
    assert name == "complete" and result["sample"] is True and result["dry_run"] is True
    assert "not real data" in result["project"]


def test_a_dropped_connection_catches_up(client):
    session_id = client.post("/api/analyze", json={"sample": True}).json["session_id"]
    everything = events(client, session_id)
    assert events(client, session_id) == everything
    assert events(client, session_id, headers={"Last-Event-ID": "4"}) == everything[5:]
    assert events(client, session_id + "?after=4") == everything[5:]


def test_unknown_sessions_are_refused(client):
    assert client.get("/api/progress/default").status_code == 404


def test_internal_errors_are_not_shown(client, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("internal gemini-secret-value")
    monkeypatch.setattr(web_app, "run", broken)
    session_id = client.post("/api/analyze", json={"sample": True}).json["session_id"]
    name, data = events(client, session_id)[-1]
    assert name == "error" and "secret" not in data["message"]


def test_too_many_runs_at_once_are_refused(client, monkeypatch):
    class Full:
        def acquire(self, blocking):
            return False
    monkeypatch.setattr(web_app, "_slots", Full())
    assert client.post("/api/analyze", json={"sample": True}).status_code == 429


@pytest.mark.parametrize("origin,allowed", [
    ("http://localhost:5173", True), ("http://localhost:5173.evil.com", False), ("null", False)])
def test_cors_needs_an_exact_match(client, origin, allowed):
    headers = client.get("/api/config", headers={"Origin": origin}).headers
    assert (headers.get("Access-Control-Allow-Origin") == origin) is allowed


def test_files_outside_the_build_are_not_served(client):
    for path in ("/../backend/config.py", "/../../backend/config.py",
                 "/..%2f..%2fbackend/config.py", "/%2e%2e/%2e%2e/backend/config.py"):
        assert "os.getenv" not in client.get(path).get_data(as_text=True)


def test_voice_token_is_short_lived_and_hides_the_key(client, monkeypatch):
    class Gemini:
        def __init__(self, key):
            pass

        def create_voice_token(self):
            return "auth_tokens/once"
    monkeypatch.setattr(web_app, "GeminiClient", Gemini)
    response = client.post("/api/voice-token", headers={"X-Access-Key": KEY})
    assert response.json == {"token": "auth_tokens/once"}
