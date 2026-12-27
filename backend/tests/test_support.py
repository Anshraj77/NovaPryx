from fastapi.testclient import TestClient
from pytest import MonkeyPatch, raises
from sqlalchemy.engine import Engine
from test_identity import ORIGIN, accept, account, invite, login, workspace
from test_identity import engine as engine

from novapryx.db import Settings
from novapryx.main import build_app
from novapryx.models import Role
from novapryx.providers.contracts import Usage
from novapryx.providers.service import Connection
from novapryx.support import Playbook, Selection


def test_hosted_ollama_requires_authentication(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("NOVAPRYX_OLLAMA_ORIGIN", "https://test-model.onrender.com")
    monkeypatch.delenv("NOVAPRYX_HOSTED_OLLAMA_TOKEN", raising=False)
    with raises(ValueError, match="authenticated Render origin"):
        Settings.load()
    monkeypatch.setenv("NOVAPRYX_HOSTED_OLLAMA_TOKEN", "x" * 32)
    assert Settings.load().ollama_token == "x" * 32
    monkeypatch.setenv("NOVAPRYX_OLLAMA_ORIGIN", "https://other.example.org")
    with raises(ValueError, match="authenticated Render origin"):
        Settings.load()


def test_workspace_support_cases(engine: Engine) -> None:
    with (
        TestClient(build_app(engine, Settings(ORIGIN)), base_url=ORIGIN) as admin,
        TestClient(build_app(engine, Settings(ORIGIN)), base_url=ORIGIN) as outsider,
    ):
        _, email = account(engine)
        auth = login(admin, email)
        tenant = workspace(admin, auth)
        root = f"/api/v1/workspaces/{tenant}/support"
        assert admin.post(f"{root}/samples", headers=auth).json() == {"added": 100}
        assert admin.post(f"{root}/samples", headers=auth).json() == {"added": 0}
        examples = admin.get(f"{root}/cases").json()
        assert len(examples) == 100 and all(row["source"] == "sample" for row in examples)
        assert {row["status"] for row in examples} == {"guidance_ready", "needs_review", "resolved"}
        uploaded = admin.post(
            f"{root}/cases",
            headers=auth,
            json={
                "title": "Help with CSV",
                "details": "Which headings should the imported file use?",
            },
        )
        assert uploaded.status_code == 201
        assert uploaded.json()["status"] == "guidance_ready"
        assert uploaded.json()["source"] == "live"
        risky = admin.post(
            f"{root}/cases",
            headers=auth,
            json={
                "title": "Unexpected refund on CSV import",
                "details": "Please verify the payment first.",
            },
        ).json()
        assert risky["status"] == "needs_review" and risky["guidance"] is None
        decision = {"resolution": "The reviewer confirmed the finance handoff."}
        path = f"{root}/cases/{risky['id']}/resolve"
        assert admin.post(path, headers=auth, json=decision).status_code == 403
        _, reviewer = account(engine)
        review_auth = login(outsider, reviewer)
        assert outsider.get(f"{root}/cases", headers=review_auth).status_code == 404
        review_auth = accept(outsider, invite(admin, auth, tenant, reviewer, Role.MANAGER))
        resolved = outsider.post(path, headers=review_auth, json=decision)
        assert resolved.status_code == 200 and resolved.json()["status"] == "resolved"
        assert outsider.post(path, headers=review_auth, json=decision).status_code == 409


def test_ai_guidance_requires_grounded_playbook(engine: Engine, monkeypatch: MonkeyPatch) -> None:
    async def classify(
        config: Connection, model: str, description: str, playbook: Playbook
    ) -> tuple[Selection, Usage]:
        return Selection(related=playbook == "csv"), Usage(output_tokens=12)

    monkeypatch.setattr("novapryx.support.classify", classify)
    with TestClient(
        build_app(engine, Settings(ORIGIN, ollama_origin="http://127.0.0.1:11434")),
        base_url=ORIGIN,
    ) as admin:
        _, email = account(engine)
        auth = login(admin, email)
        tenant = workspace(admin, auth)
        root = f"/api/v1/workspaces/{tenant}"
        config = admin.put(f"{root}/providers/ollama", headers=auth, json={"enabled": True})
        assert config.status_code == 200
        path = f"{root}/support/cases"
        payload = {
            "title": "Template question",
            "assistant": {
                "provider": "ollama",
                "model": "smollm2:135m-instruct-q4_0",
            },
        }
        accepted = admin.post(
            path,
            headers=auth,
            json={
                **payload,
                "details": "Which column names belong in the first row of the file?",
            },
        ).json()
        assert accepted["status"] == "guidance_ready" and accepted["method"] == "ollama"
        declined = admin.post(
            path,
            headers=auth,
            json={
                **payload,
                "details": "Please handle this unusual customer request.",
            },
        ).json()
        assert declined["status"] == "needs_review" and declined["guidance"] is None
