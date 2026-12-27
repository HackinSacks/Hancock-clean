"""Route, auth, rate-limit, and webhook-signature tests with a stubbed LLM backend."""

from __future__ import annotations

import hashlib
import hmac

import pytest
from fastapi.testclient import TestClient

from hancock.api.app import create_app
from hancock.api.auth import RateLimiter
from hancock.config import get_settings


class StubBackend:
    name = "stub"

    def __init__(self) -> None:
        self.calls: list[list[dict[str, str]]] = []

    async def chat(self, messages, *, model=None, temperature=0.2, max_tokens=2048) -> str:
        self.calls.append(list(messages))
        return "stub-response"

    async def health(self):
        return {"backend": self.name, "ok": True}


@pytest.fixture()
def stub_backend(monkeypatch):
    stub = StubBackend()
    monkeypatch.setattr("hancock.api.routes.get_backend", lambda *a, **k: stub)
    return stub


@pytest.fixture()
def make_client(monkeypatch):
    def _make(**env: str) -> TestClient:
        for key in (
            "HANCOCK_API_KEY",
            "HANCOCK_WEBHOOK_SECRET",
            "HANCOCK_SLACK_WEBHOOK",
            "HANCOCK_TEAMS_WEBHOOK",
            "HANCOCK_RATE_LIMIT",
        ):
            monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()
        return TestClient(create_app(), raise_server_exceptions=False)

    yield _make
    get_settings.cache_clear()


def test_ask_uses_requested_mode(make_client, stub_backend):
    r = make_client().post("/v1/ask", json={"question": "what is PICERL?", "mode": "SOC"})
    assert r.status_code == 200
    assert r.json() == {"mode": "soc", "response": "stub-response"}
    assert stub_backend.calls[0][0]["role"] == "system"
    assert stub_backend.calls[0][1] == {"role": "user", "content": "what is PICERL?"}


def test_ask_unknown_mode_falls_back_to_auto(make_client, stub_backend):
    r = make_client().post("/v1/ask", json={"question": "hi", "mode": "does-not-exist"})
    assert r.status_code == 200
    assert r.json()["mode"] == "auto"


def test_chat_requires_message_or_messages(make_client, stub_backend):
    r = make_client().post("/v1/chat", json={})
    assert r.status_code == 400


def test_chat_with_messages_prepends_system_prompt(make_client, stub_backend):
    r = make_client().post(
        "/v1/chat",
        json={"messages": [{"role": "user", "content": "hello"}], "mode": "sigma"},
    )
    assert r.status_code == 200
    assert r.json()["mode"] == "sigma"
    assert stub_backend.calls[0][0]["role"] == "system"


def test_chat_keeps_existing_system_message(make_client, stub_backend):
    msgs = [{"role": "system", "content": "custom"}, {"role": "user", "content": "hello"}]
    r = make_client().post("/v1/chat", json={"messages": msgs})
    assert r.status_code == 200
    assert stub_backend.calls[0] == msgs


@pytest.mark.parametrize(
    ("path", "payload", "mode"),
    [
        ("/v1/triage", {"alert": "suspicious login"}, "soc"),
        ("/v1/hunt", {"hypothesis": "lateral movement"}, "soc"),
        ("/v1/respond", {"incident": "ransomware on file server"}, "soc"),
        ("/v1/code", {"prompt": "parse auth logs"}, "code"),
        ("/v1/ciso", {"question": "top risks?"}, "ciso"),
        ("/v1/sigma", {"description": "encoded powershell"}, "sigma"),
        ("/v1/yara", {"description": "suspicious loader"}, "yara"),
        ("/v1/ioc", {"indicator": "example.com"}, "ioc"),
    ],
)
def test_specialist_endpoints(make_client, stub_backend, path, payload, mode):
    r = make_client().post(path, json=payload)
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == mode
    assert body["response"] == "stub-response"


def test_backend_failure_returns_502(make_client, monkeypatch):
    class FailingBackend(StubBackend):
        async def chat(self, *a, **k):
            raise RuntimeError("backend down")

    monkeypatch.setattr("hancock.api.routes.get_backend", lambda *a, **k: FailingBackend())
    r = make_client().post("/v1/ask", json={"question": "hi"})
    assert r.status_code == 502


def test_wrong_api_key_rejected(make_client, stub_backend):
    client = make_client(HANCOCK_API_KEY="secret-test-key")
    assert client.post("/v1/ask", json={"question": "hi"}).status_code == 401
    for header in ("Bearer wrong-key", "Basic secret-test-key"):
        r = client.post("/v1/ask", json={"question": "hi"}, headers={"Authorization": header})
        assert r.status_code == 401
    r = client.post(
        "/v1/ask",
        json={"question": "hi"},
        headers={"Authorization": "Bearer secret-test-key"},
    )
    assert r.status_code == 200


def test_rate_limit_returns_429(make_client, stub_backend):
    from hancock.api import auth

    auth.rate_limiter._hits.clear()
    client = make_client(HANCOCK_RATE_LIMIT="2")
    codes = [client.post("/v1/ask", json={"question": "hi"}).status_code for _ in range(3)]
    auth.rate_limiter._hits.clear()
    assert codes == [200, 200, 429]


def test_rate_limiter_window_expires():
    limiter = RateLimiter()
    limiter.check("a", 1, window_s=0.0)
    limiter.check("a", 1, window_s=0.0)  # previous hit already outside the window


def _sign(secret: str, raw: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def test_webhook_without_secret_triages(make_client, stub_backend):
    r = make_client().post("/v1/webhook", json={"alert": "alert text", "source": "siem"})
    assert r.status_code == 200
    assert r.json()["response"] == "stub-response"


def test_webhook_valid_signature_accepted(make_client, stub_backend):
    client = make_client(HANCOCK_WEBHOOK_SECRET="hook-secret")
    raw = b'{"alert":"alert text"}'
    r = client.post(
        "/v1/webhook",
        content=raw,
        headers={"Content-Type": "application/json", "X-Hancock-Signature": _sign("hook-secret", raw)},
    )
    assert r.status_code == 200


@pytest.mark.parametrize("sig", ["", "bad", "sha256=" + "0" * 64])
def test_webhook_bad_signature_rejected(make_client, stub_backend, sig):
    client = make_client(HANCOCK_WEBHOOK_SECRET="hook-secret")
    headers = {"Content-Type": "application/json"}
    if sig:
        headers["X-Hancock-Signature"] = sig
    r = client.post("/v1/webhook", content=b'{"alert":"x"}', headers=headers)
    assert r.status_code == 401


def test_webhook_non_ascii_signature_rejected_not_500(make_client, stub_backend):
    client = make_client(HANCOCK_WEBHOOK_SECRET="hook-secret")
    r = client.post(
        "/v1/webhook",
        content=b'{"alert":"x"}',
        headers=[(b"content-type", b"application/json"), (b"x-hancock-signature", b"\xe9abc")],
    )
    assert r.status_code == 401
