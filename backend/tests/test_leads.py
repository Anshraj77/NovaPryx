import hmac
import json
from collections.abc import Iterator
from time import time
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_identity import ORIGIN, accept, account, invite, login, workspace

from novapryx.db import Settings, api_engine
from novapryx.main import build_app
from novapryx.models import Role
from novapryx.workflows.runtime import process


@pytest.fixture
def lead_engine() -> Iterator[Engine]:
    engine = api_engine()
    yield engine
    engine.dispose()


@pytest.mark.parametrize(
    ("mode", "status", "calls"),
    [
        ("send", "completed", 1),
        ("opt-out", "delivery_issue", 0),
        ("interrupted", "needs_review", 1),
    ],
)
def test_lead_delivery(
    lead_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    status: str,
    calls: int,
) -> None:
    monkeypatch.delenv("NOVAPRYX_LEAD_MODEL", raising=False)
    observed: list[dict[str, object]] = []

    def send(snapshot: dict[str, object]) -> str:
        observed.append(snapshot)
        if mode == "interrupted":
            raise TimeoutError("Fixture interrupts after handoff.")
        return "applied"

    monkeypatch.setattr("novapryx.workflows.runtime.smtp", send)
    monkeypatch.setattr("novapryx.workflows.runtime.slack", lambda _: "applied")
    app = build_app(lead_engine, Settings(ORIGIN))
    with TestClient(app, base_url=ORIGIN) as author, TestClient(app, base_url=ORIGIN) as reviewer:
        _, email = account(lead_engine)
        _, reviewer_email = account(lead_engine)
        auth = login(author, email)
        wid = workspace(author, auth)
        monkeypatch.setenv("NOVAPRYX_DELIVERY_WORKSPACE", wid)
        review_auth = accept(reviewer, invite(author, auth, wid, reviewer_email, Role.MANAGER))
        root = f"/api/v1/workspaces/{wid}"
        payload = {
            "name": "Test Lead",
            "email": "lead@example.org",
            "company": "Fixture",
            "consent": True,
            "budget": True,
            "fit": True,
        }
        accepted = author.post(f"{root}/leads", headers=auth, json=payload)
        assert accepted.status_code == 202, accepted.text
        lead = accepted.json()
        duplicate = author.post(
            f"{root}/leads/import",
            headers=auth,
            json={
                "data": "name,email,company\nDuplicate,LEAD@example.org,Fixture",
            },
        )
        assert duplicate.status_code == 202, duplicate.text
        assert duplicate.json()[0]["id"] == lead["id"]
        run, tenant = UUID(lead["run_id"]), UUID(wid)
        process(lead_engine, tenant, run)
        detail_url = f"{root}/workflow-runs/{run}"
        pending = reviewer.get(detail_url).json()
        assert pending["run"]["status"] == "waiting_approval"
        assert author.get(f"{root}/leads").json()[0]["score"] == 65
        approval = pending["approval"]
        assert approval["snapshot"]["recipient"] == payload["email"]
        decision = reviewer.post(
            f"{root}/workflow-approvals/{approval['id']}/decision",
            headers=review_auth,
            json={"decision": "approved", "digest": approval["digest"]},
        )
        assert decision.status_code == 200, decision.text
        if mode == "opt-out":
            assert (
                author.post(f"{root}/leads/{lead['id']}/opt-out", headers=auth).status_code == 200
            )
        if mode == "interrupted":
            with pytest.raises(TimeoutError):
                process(lead_engine, tenant, run)
        process(lead_engine, tenant, run)
        process(lead_engine, tenant, run)
        final = reviewer.get(detail_url).json()
        assert final["run"]["status"] == status
        assert len(observed) == calls
        if observed:
            assert observed[0] == approval["snapshot"]
        if mode == "interrupted":
            reviewed = reviewer.post(
                f"{root}/lead-deliveries/{run}/email/reconcile",
                headers=review_auth,
                json={
                    "outcome": "applied",
                    "evidence": "Fixture SMTP acceptance record.",
                },
            )
            assert reviewed.status_code == 204, reviewed.text
            assert reviewer.get(detail_url).json()["run"]["status"] == "completed"
            assert len(observed) == 1


def test_signed_webhook(lead_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    app = build_app(lead_engine, Settings(ORIGIN))
    with TestClient(app, base_url=ORIGIN) as author:
        actor, email = account(lead_engine)
        auth = login(author, email)
        wid = workspace(author, auth)
        monkeypatch.setenv("NOVAPRYX_LEAD_WEBHOOK_WORKSPACE", wid)
        monkeypatch.setenv("NOVAPRYX_LEAD_WEBHOOK_OWNER", str(actor))
        monkeypatch.setenv("NOVAPRYX_LEAD_WEBHOOK_SECRET", "test webhook signing fixture")
        payload = json.dumps(
            {"name": "Inbound", "company": "Fixture", "email": "inbound@example.org"}
        )
        timestamp = int(time())
        path = f"/api/v1/workspaces/{wid}/leads/webhook"
        invalid = author.post(
            path, json={"payload": payload, "timestamp": timestamp, "signature": "0" * 64}
        )
        assert invalid.status_code == 401
        signature = hmac.digest(
            b"test webhook signing fixture", f"{wid}.{timestamp}.{payload}".encode(), "sha256"
        ).hex()
        envelope = {"payload": payload, "timestamp": timestamp, "signature": signature}
        first = author.post(path, json=envelope)
        replay = author.post(path, json=envelope)
        assert first.status_code == replay.status_code == 202
        assert first.json()["run_id"] == replay.json()["run_id"]
