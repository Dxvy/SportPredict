"""Tests for AI insight error classification and HTTP error masking."""

from __future__ import annotations

from types import SimpleNamespace

import anthropic
import httpx
import pytest
from fastapi.testclient import TestClient

import main
import services.ai_insight as ai_insight
from services.ai_insight import AIInsightError
from services.auth import require_user

_REQ = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
_SECRET_MESSAGE = "raw upstream detail that must stay server-side"


def _status_error(cls, status, err_type, message=_SECRET_MESSAGE):
    body = {"type": "error", "error": {"type": err_type, "message": message}}
    response = httpx.Response(status, request=_REQ, json=body)
    return cls(message, response=response, body=body)


class _FakeMessages:
    def __init__(self, exc=None, content=None):
        self.exc, self.content = exc, content

    async def create(self, **_kwargs):
        if self.exc:
            raise self.exc
        return SimpleNamespace(content=self.content, stop_reason="end_turn")


def _install(monkeypatch, exc=None, content=None):
    monkeypatch.setattr(
        ai_insight, "_client", SimpleNamespace(messages=_FakeMessages(exc, content)),
    )


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (_status_error(anthropic.AuthenticationError, 401, "authentication_error"), "auth"),
        (_status_error(anthropic.PermissionDeniedError, 403, "permission_error"), "auth"),
        (_status_error(anthropic.NotFoundError, 404, "not_found_error"), "model_not_found"),
        (_status_error(anthropic.RateLimitError, 429, "rate_limit_error"), "rate_limit"),
        (_status_error(anthropic.APIStatusError, 402, "billing_error"), "billing"),
        (
            _status_error(
                anthropic.BadRequestError, 400, "invalid_request_error",
                "Your credit balance is too low to access the Anthropic API.",
            ),
            "billing",
        ),
        (_status_error(anthropic.InternalServerError, 500, "api_error"), "upstream"),
        (anthropic.APIConnectionError(request=_REQ), "upstream"),
    ],
)
async def test_error_codes(monkeypatch, exc, code):
    _install(monkeypatch, exc=exc)
    with pytest.raises(AIInsightError) as info:
        await ai_insight._complete("hi", 50)
    assert info.value.code == code


async def test_not_configured(monkeypatch):
    monkeypatch.setattr(ai_insight, "_client", None)
    with pytest.raises(AIInsightError) as info:
        await ai_insight._complete("hi", 50)
    assert info.value.code == "not_configured"


async def test_text_blocks_are_joined_and_non_text_ignored(monkeypatch):
    content = [
        SimpleNamespace(type="thinking", thinking=""),
        SimpleNamespace(type="text", text=" Hello "),
        SimpleNamespace(type="text", text="world. "),
    ]
    _install(monkeypatch, content=content)
    assert await ai_insight._complete("hi", 50) == "Hello world."


async def test_empty_response_is_an_error(monkeypatch):
    _install(monkeypatch, content=[])
    with pytest.raises(AIInsightError) as info:
        await ai_insight._complete("hi", 50)
    assert info.value.code == "upstream"


_MATCH_PAYLOAD = {
    "home_team": "A", "away_team": "B", "league": "PL",
    "home_prob": 50, "draw_prob": 25, "away_prob": 25,
    "prediction": "HOME", "confidence": 50,
}
_LOTTERY_PAYLOAD = {"lottery": "loto", "numbers": [1, 2, 3, 4, 5], "bonus": [6], "strategy": "balanced"}


@pytest.mark.parametrize(
    ("path", "payload"),
    [("/api/sports/insight", _MATCH_PAYLOAD), ("/api/lottery/insight", _LOTTERY_PAYLOAD)],
)
def test_http_error_returns_code_only(monkeypatch, path, payload):
    _install(monkeypatch, exc=_status_error(anthropic.AuthenticationError, 401, "authentication_error"))
    main.app.dependency_overrides[require_user] = lambda: {"sub": "user"}
    try:
        res = TestClient(main.app).post(path, json=payload)
    finally:
        main.app.dependency_overrides.pop(require_user, None)
    assert res.status_code == 502
    assert res.json() == {"detail": "auth"}
    assert _SECRET_MESSAGE not in res.text
