"""Tests for how Gemini's answer is read."""

import json
from unittest.mock import patch

import pytest

from backend.services.gemini_client import GeminiClient, QuotaExhaustedError
from backend.services.optimizer import EcoopsError

JOBS = {"lint": {"script": ["flake8 src/"]}}


@pytest.fixture
def gemini():
    return GeminiClient("fake-key")


def test_quota_errors_are_named(gemini):
    with patch.object(gemini, "client") as client:
        client.models.generate_content.side_effect = Exception("429 RESOURCE_EXHAUSTED")
        with pytest.raises(QuotaExhaustedError):
            gemini._generate("prompt")


def test_other_errors_propagate(gemini):
    with patch.object(gemini, "client") as client:
        client.models.generate_content.side_effect = Exception("Invalid API key")
        with pytest.raises(Exception, match="Invalid API key") as error:
            gemini._generate("prompt")
        assert not isinstance(error.value, QuotaExhaustedError)


def test_only_known_jobs_are_returned(gemini):
    answer = {"jobs": [{"name": "lint", "paths": ["src/**/*"]}, {"name": "invented", "paths": ["x"]}]}
    with patch.object(gemini, "_generate", return_value=json.dumps(answer)) as generate:
        assert gemini.suggest_paths(JOBS, ["src/app.py"]) == {"lint": ["src/**/*"]}
    assert "flake8 src/" in generate.call_args[0][0] and "src/app.py" in generate.call_args[0][0]


@pytest.mark.parametrize("answer", ["", "not json", "[]", '{"jobs": [{"name": "lint"}]}', '{"jobs": null}'])
def test_unreadable_answers_give_a_clear_error(gemini, answer):
    with patch.object(gemini, "_generate", return_value=answer):
        with pytest.raises(EcoopsError):
            gemini.suggest_paths(JOBS, [])


def test_the_key_is_never_logged(caplog):
    GeminiClient("fake-key-value")
    assert "fake-key" not in caplog.text
