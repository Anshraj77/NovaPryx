import asyncio
import json
from uuid import UUID, uuid4

import httpx2
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from test_identity import ORIGIN, accept, account, invite, login, workspace

from novapryx.db import Settings, api_engine, set_workspace, transaction
from novapryx.main import build_app
from novapryx.models import ProviderAttempt, ProviderCredential
from novapryx.providers import service
from novapryx.providers.adapters import OpenAIProvider, structured
from novapryx.providers.contracts import ChatRequest, Message


def test_workspace_provider_config_credentials_and_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    test_key = "credential-fixture-" + uuid4().hex

    def upstream(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        calls.append(path)
        if path.endswith("/chat/completions"):
            assert request.headers["authorization"] == f"Bearer {test_key}"
            return httpx2.Response(503)
        if path == "/api/tags":
            return httpx2.Response(
                200,
                json={
                    "models": [
                        {"name": "local-model", "digest": "fixture-digest"},
                        {"name": "example:cloud", "remote_model": "cloud"},
                    ]
                },
            )
        if path == "/api/show":
            return httpx2.Response(200, json={"capabilities": ["completion", "tools"]})
        if path == "/api/chat":
            return httpx2.Response(
                200,
                text="\n".join(
                    map(
                        json.dumps,
                        [
                            {"message": {"content": "Hello"}, "done": False},
                            {
                                "done": True,
                                "done_reason": "stop",
                                "eval_count": 2,
                                "prompt_eval_count": 4,
                            },
                        ],
                    )
                ),
            )
        pytest.fail(f"Unexpected provider request {path}")

    def transport(origin: str, secret: str | None) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            base_url=origin,
            transport=httpx2.MockTransport(upstream),
            headers={"Authorization": f"Bearer {secret}"} if secret else {},
        )

    monkeypatch.setattr(service, "transport", transport)
    engine = api_engine()
    try:
        settings = Settings(
            ORIGIN,
            ollama_origin="http://127.0.0.1:11434",
            credential_key=Fernet.generate_key().decode(),
        )
        app = build_app(engine, settings)
        with TestClient(app, base_url=ORIGIN) as admin, TestClient(app, base_url=ORIGIN) as viewer:
            _, email = account(engine)
            _, viewer_email = account(engine)
            auth = login(admin, email)
            wid = workspace(admin, auth)
            root = f"/api/v1/workspaces/{wid}"
            assert admin.get(f"{root}/providers/openai").json()["status"] == "Not configured"
            from novapryx.models import Role

            viewer_auth = accept(viewer, invite(admin, auth, wid, viewer_email, Role.VIEWER))
            assert (
                viewer.put(
                    f"{root}/providers/openai",
                    headers=viewer_auth,
                    json={"enabled": True, "api_key": test_key},
                ).status_code
                == 403
            )
            hosted = admin.put(
                f"{root}/providers/openai",
                headers=auth,
                json={"enabled": True, "api_key": test_key},
            )
            assert hosted.status_code == 200, hosted.text
            assert hosted.json()["has_credential"] and test_key not in hosted.text
            local = admin.put(f"{root}/providers/ollama", headers=auth, json={"enabled": True})
            assert local.status_code == 200, local.text
            available = admin.get(f"{root}/providers/ollama/models")
            assert available.status_code == 200, available.text
            assert [entry["id"] for entry in available.json()] == ["local-model"]
            result = admin.post(
                f"{root}/provider-tests/stream",
                headers=auth,
                json={
                    "provider": "openai",
                    "model": "gpt-4.1-mini",
                    "prompt": "fixture-private-text",
                    "fallback": {"provider": "ollama", "model": "local-model"},
                },
            )
            assert result.status_code == 200, result.text
            assert "event: fallback" in result.text and "event: done" in result.text
            assert "Hello" in result.text
            trace = viewer.get(f"{root}/provider-tests/traces")
            assert "fixture-private-text" not in trace.text and test_key not in trace.text
            assert [(item["provider"], item["status"]) for item in trace.json()] == [
                ("ollama", "completed"),
                ("openai", "failed"),
            ]
            assert trace.json()[0]["input_tokens"] == 4
            assert trace.json()[0]["model_revision"] == "fixture-digest"
            assert trace.json()[0]["estimated_cost_usd"] is None
            with transaction(engine) as db:
                assert db.scalars(select(ProviderAttempt)).all() == []
                set_workspace(db, UUID(wid))
                stored = db.get(ProviderCredential, (UUID(wid), "openai"))
                assert stored is not None and test_key.encode() not in stored.ciphertext
            assert calls.count("/v1/chat/completions") == calls.count("/api/chat") == 1
    finally:
        engine.dispose()


def test_openai_structured_contract() -> None:
    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")
        answer: str

    def upstream(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        assert payload["response_format"]["json_schema"]["strict"] is True
        return httpx2.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"answer":"grounded"}'}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2},
            },
        )

    async def check() -> None:
        async with httpx2.AsyncClient(
            base_url="https://api.openai.com/v1/", transport=httpx2.MockTransport(upstream)
        ) as client:
            result, usage = await structured(
                OpenAIProvider(client),
                ChatRequest(
                    model="gpt-4.1-mini", messages=[Message(role="user", content="fixture")]
                ),
                Output,
            )
            assert result.answer == "grounded" and usage.input_tokens == 3

    asyncio.run(check())


def test_arbitrary_ollama_origin_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOVAPRYX_OLLAMA_ORIGIN", "https://example.org")
    with pytest.raises(ValueError, match="approved local endpoint"):
        Settings.load()
