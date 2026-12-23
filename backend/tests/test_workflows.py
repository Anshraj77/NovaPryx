from collections.abc import Iterator
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from test_identity import ORIGIN, accept, account, invite, login, workspace

from novapryx.db import Settings, api_engine, set_workspace, transaction
from novapryx.main import build_app
from novapryx.models import Role, WorkflowAuditEvent, WorkflowOutbox
from novapryx.workflows.runtime import process


@pytest.fixture
def workflow_engine() -> Iterator[Engine]:
    engine = api_engine()
    yield engine
    engine.dispose()


@pytest.mark.parametrize("decision,terminal", [("approved", "completed"), ("rejected", "rejected")])
def test_workflow_persists_approval_and_replays_safely(
    workflow_engine: Engine,
    decision: str,
    terminal: str,
) -> None:
    engine = workflow_engine
    app = build_app(engine, Settings(ORIGIN))
    with (
        TestClient(app, base_url=ORIGIN) as submitter,
        TestClient(app, base_url=ORIGIN) as reviewer,
        TestClient(app, base_url=ORIGIN) as outsider,
    ):
        _, submitter_email = account(engine)
        _, reviewer_email = account(engine)
        _, outsider_email = account(engine)
        submit_auth = login(submitter, submitter_email)
        login(outsider, outsider_email)
        wid = workspace(submitter, submit_auth)
        reviewer_auth = accept(
            reviewer, invite(submitter, submit_auth, wid, reviewer_email, Role.MANAGER)
        )
        root = f"/api/v1/workspaces/{wid}"
        note = "A workspace note approved in a real PostgreSQL workflow fixture."
        queued = submitter.post(f"{root}/workflow-runs", headers=submit_auth, json={"note": note})
        assert queued.status_code == 202, queued.text
        run_id = queued.json()["id"]
        path = f"{root}/workflow-runs/{run_id}"
        assert outsider.get(path).status_code == 404
        process(engine, UUID(wid), UUID(run_id))
        stopped = reviewer.get(path).json()
        assert stopped["run"]["status"] == "waiting_approval"
        assert stopped["approval"]["snapshot"]["note"] == note
        with transaction(engine) as db:
            assert db.scalar(text("SELECT count(*) FROM checkpoints")) == 0
            set_workspace(db, UUID(wid))
            assert db.scalar(text("SELECT count(*) FROM checkpoints")) > 0
            assert db.scalar(text("SELECT count(*) FROM checkpoint_writes")) > 0
            assert db.scalar(select(WorkflowOutbox)) is None
        request = {"decision": decision, "digest": stopped["approval"]["digest"]}
        verdict = f"{root}/workflow-approvals/{stopped['approval']['id']}/decision"
        assert submitter.post(verdict, headers=submit_auth, json=request).status_code == 403
        mismatched = reviewer.post(
            verdict, headers=reviewer_auth, json={**request, "digest": "0" * 64}
        )
        assert mismatched.status_code == 409
        accepted = reviewer.post(verdict, headers=reviewer_auth, json=request)
        assert accepted.status_code == 200, accepted.text
        process(engine, UUID(wid), UUID(run_id))
        process(engine, UUID(wid), UUID(run_id))
        assert reviewer.post(verdict, headers=reviewer_auth, json=request).status_code == 200
        final = reviewer.get(path).json()
        assert final["run"]["status"] == terminal
        assert final["approval"]["status"] == decision
        with transaction(engine) as db:
            set_workspace(db, UUID(wid))
            outbox = list(db.scalars(select(WorkflowOutbox)))
            published = list(
                db.scalars(
                    select(WorkflowAuditEvent).where(
                        WorkflowAuditEvent.event == "workspace_note_published",
                    )
                )
            )
            assert len(outbox) == len(published) == int(decision == "approved")
            if published:
                assert published[0].note == note and outbox[0].status == "applied"
