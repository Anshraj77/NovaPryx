from os import environ

import pytest
from fastapi.testclient import TestClient
from test_identity import ORIGIN, account, login, workspace

from novapryx.db import Settings, api_engine
from novapryx.main import build_app


def test_live_local_ollama() -> None:
    model = environ.get("NOVAPRYX_LIVE_OLLAMA_MODEL")
    if not model:
        pytest.skip("Set NOVAPRYX_LIVE_OLLAMA_MODEL to run the real provider check.")
    endpoint = Settings.load().ollama_origin
    assert endpoint is not None
    engine = api_engine()
    try:
        with TestClient(
            build_app(engine, Settings(ORIGIN, ollama_origin=endpoint)), base_url=ORIGIN
        ) as client:
            _, email = account(engine)
            auth = login(client, email)
            wid = workspace(client, auth)
            root = f"/api/v1/workspaces/{wid}"
            configured = client.put(
                f"{root}/providers/ollama", headers=auth, json={"enabled": True}
            )
            assert configured.status_code == 200, configured.text
            connected = client.post(f"{root}/providers/ollama/test", headers=auth)
            assert connected.json()["status"] == "Connected", connected.text
            reply = client.post(
                f"{root}/provider-tests/stream",
                headers=auth,
                json={
                    "provider": "ollama",
                    "model": model,
                    "prompt": "Reply with only the word READY.",
                },
            )
            assert reply.status_code == 200, reply.text
            assert "event: done" in reply.text and "event: delta" in reply.text, reply.text
            trace = client.get(f"{root}/provider-tests/traces").json()[0]
            assert trace["status"] == "completed" and trace["input_tokens"] > 0
            assert trace["output_tokens"] > 0 and trace["model_revision"]
            print(
                f"Ollama {model}: {trace['input_tokens']} input, {trace['output_tokens']} output, "
                f"{trace['latency_ms']} ms"
            )
    finally:
        engine.dispose()
