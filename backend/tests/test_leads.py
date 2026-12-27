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
        ("disabled", "delivery_issue", 0),
        ("deployment-disabled", "delivery_issue", 0),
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
    monkeypatch.setenv("NOVAPRYX_DISABLE_DELIVERY", "1" if mode == "deployment-disabled" else "0")
    observed: list[dict[str, object]] = []

    def send(snapshot: dict[str, object]) -> str:
        observed.append(snapshot)
        if mode == "interrupted":
            raise TimeoutError("Fixture interrupts after handoff.")
        return "applied"

    monkeypatch.setattr("novapryx.workflows.runtime.smtp", send)
    notifications = []

    def notify(snapshot):
        notifications.append(snapshot)
        return "applied"

    monkeypatch.setattr("novapryx.workflows.runtime.slack", notify)
    app = build_app(lead_engine, Settings(ORIGIN))
    with TestClient(app, base_url=ORIGIN) as author, TestClient(app, base_url=ORIGIN) as reviewer:
        _, email = account(lead_engine)
        reviewer_id, reviewer_email = account(lead_engine)
        auth = login(author, email)
        wid = workspace(author, auth)
        monkeypatch.setenv("NOVAPRYX_DELIVERY_WORKSPACE", wid)
        review_auth = accept(reviewer, invite(author, auth, wid, reviewer_email, Role.MANAGER))
        root = f"/api/v1/workspaces/{wid}"
        assigned = reviewer.put(
            f"{root}/lead-settings/assignment",
            headers=review_auth,
            json={"owner_id": str(reviewer_id)},
        )
        assert assigned.status_code == 204, assigned.text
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
        assert lead["owner_id"] == str(reviewer_id)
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
        assert not notifications and not observed
        assert author.get(f"{root}/leads").json()[0]["score"] == 65
        filters = {"q": "fixture", "band": "warm", "owner": str(reviewer_id), "consent": "true"}
        records = reviewer.get(f"{root}/lead-records", params=filters)
        assert records.status_code == 200, records.text
        assert records.json()["records"][0]["status"] == "waiting_approval"
        assert records.json()["total"] == 1
        assert (
            reviewer.get(f"{root}/lead-records", params={**filters, "page": 2}).json()["records"]
            == []
        )
        assert reviewer.get(f"{root}/lead-records", params={"q": "%"}).json()["total"] == 0
        export = reviewer.get(f"{root}/lead-records/export", params=filters)
        assert export.status_code == 200 and "Test Lead,lead@example.org,Fixture,65" in export.text
        monitor = reviewer.get(f"{root}/workflow-monitor").json()
        assert monitor["totals"] == {"waiting_approval": 1}
        assert any(event["run_id"] == str(run) for event in monitor["events"])
        approval = pending["approval"]
        assert approval["snapshot"]["recipient"] == payload["email"]
        if mode == "send":
            # An editor cannot approve the revision they wrote. A second edit by the author
            # permits the original reviewer to approve that new, immutable snapshot.
            route = f"{root}/lead-drafts/{run}/revisions"
            first = reviewer.post(
                route,
                headers=review_auth,
                json={
                    "approval_id": approval["id"],
                    "subject": "Revised subject",
                    "body": "Revision two.",
                },
            )
            assert first.status_code == 201, first.text
            changed = first.json()
            denied = reviewer.post(
                f"{root}/workflow-approvals/{changed['id']}/decision",
                headers=review_auth,
                json={"decision": "approved", "digest": changed["digest"]},
            )
            assert denied.status_code == 403
            stale = reviewer.post(
                f"{root}/workflow-approvals/{approval['id']}/decision",
                headers=review_auth,
                json={"decision": "approved", "digest": approval["digest"]},
            )
            assert stale.status_code == 409
            second = author.post(
                route,
                headers=auth,
                json={
                    "approval_id": changed["id"],
                    "subject": "Final subject",
                    "body": "Revision three.",
                },
            )
            assert second.status_code == 201, second.text
            approval = second.json()
            assert approval["revision"] == 3
        decision = reviewer.post(
            f"{root}/workflow-approvals/{approval['id']}/decision",
            headers=review_auth,
            json={"decision": "approved", "digest": approval["digest"]},
        )
        assert decision.status_code == 200, decision.text
        if mode == "deployment-disabled":
            settings = reviewer.get(f"{root}/lead-settings").json()
            assert settings["slack_enabled"] and settings["email_enabled"]
            assert not settings["delivery_authorized"]
        if mode == "opt-out":
            assert (
                author.post(f"{root}/leads/{lead['id']}/opt-out", headers=auth).status_code == 200
            )
        if mode == "disabled":
            controls = f"{root}/lead-settings/integrations"
            flags = {"email_enabled": False, "slack_enabled": True}
            assert reviewer.put(controls, headers=review_auth, json=flags).status_code == 403
            assert author.put(controls, headers=auth, json=flags).status_code == 204
            assert not reviewer.get(f"{root}/lead-settings").json()["email_enabled"]
        if mode == "interrupted":
            with pytest.raises(TimeoutError):
                process(lead_engine, tenant, run)
        process(lead_engine, tenant, run)
        process(lead_engine, tenant, run)
        final = reviewer.get(detail_url).json()
        assert final["run"]["status"] == status
        assert len(observed) == calls
        assert len(notifications) == (0 if mode in {"opt-out", "deployment-disabled"} else 1)
        if observed:
            assert observed[0] == approval["snapshot"]
        funnel = reviewer.get(f"{root}/lead-funnel").json()
        assert funnel == {
            "received": 1,
            "scored": 1,
            "approved": 1,
            "accepted": int(mode == "send"),
        }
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
