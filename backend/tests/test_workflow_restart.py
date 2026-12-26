import subprocess
from os import environ
from pathlib import Path
from re import fullmatch
from time import monotonic, sleep

import httpx2
import pytest
from test_identity import PASSWORD, account

from novapryx.db import api_engine


def test_worker_restart() -> None:
    project = environ.get("NOVAPRYX_WORKFLOW_RESTART_PROJECT")
    if not project:
        pytest.skip("Requires an isolated Compose project with a live worker.")
    assert fullmatch(r"novapryx-phase3-check(?:-[0-9a-f]{8})?", project), (
        "Use a disposable worker restart project."
    )
    origin = f"http://localhost:{environ.get('NOVAPRYX_WEB_PORT', '3200')}"
    compose = ["docker", "compose", "-p", project]
    checkout = Path(__file__).resolve().parents[2]

    def docker(*args: str) -> None:
        subprocess.run([*compose, *args], cwd=checkout, check=True, timeout=45)

    def sign_in(client: httpx2.Client, path: str, payload: dict[str, str]) -> dict[str, str]:
        csrf = client.get("/api/v1/auth/csrf").json()["csrf_token"]
        response = client.post(path, headers={"Origin": origin, "X-CSRF-Token": csrf}, json=payload)
        assert response.status_code == 200, response.text
        return {"Origin": origin, "X-CSRF-Token": response.json()["csrf_token"]}

    def wait_for(client: httpx2.Client, path: str, target: str) -> dict:
        until = monotonic() + 45
        latest = {}
        while monotonic() < until:
            response = client.get(path)
            assert response.status_code == 200, response.text
            latest = response.json()
            if latest["run"]["status"] == target:
                return latest
            assert latest["run"]["status"] != "failed", latest
            sleep(0.4)
        pytest.fail(f"Expected {target}, last run state {latest}")

    engine = api_engine()
    try:
        _, admin_email = account(engine)
        _, reviewer_email = account(engine)
        with httpx2.Client(base_url=origin) as admin, httpx2.Client(base_url=origin) as reviewer:
            auth = sign_in(
                admin, "/api/v1/auth/login", {"email": admin_email, "password": PASSWORD}
            )
            workspace = admin.post(
                "/api/v1/workspaces", headers=auth, json={"name": "Restart verification fixture"}
            )
            assert workspace.status_code == 201, workspace.text
            workspace_id = workspace.json()["id"]
            root = f"/api/v1/workspaces/{workspace_id}"
            invitation = admin.post(
                f"{root}/invitations",
                headers=auth,
                json={"email": reviewer_email, "role": "Manager"},
            )
            assert invitation.status_code == 201, invitation.text
            reviewer_auth = sign_in(
                reviewer,
                "/api/v1/auth/accept-invitation",
                {"token": invitation.json()["token"], "password": PASSWORD},
            )
            run = admin.post(
                f"{root}/workflow-runs",
                headers=auth,
                json={"note": "Publish exactly once after the worker restarts."},
            )
            assert run.status_code == 202, run.text
            run_id = run.json()["id"]
            path = f"{root}/workflow-runs/{run_id}"
            pending = wait_for(reviewer, path, "waiting_approval")
            approval = pending["approval"]
            docker("stop", "worker")
            try:
                verdict = reviewer.post(
                    f"{root}/workflow-approvals/{approval['id']}/decision",
                    headers=reviewer_auth,
                    json={"decision": "approved", "digest": approval["digest"]},
                )
                assert verdict.status_code == 200, verdict.text
                queued = reviewer.get(path).json()
                assert queued["run"]["status"] == "queued"
            finally:
                docker("start", "worker")
            resumed = wait_for(reviewer, path, "completed")
            events = [
                row for row in resumed["events"] if row["event"] == "workspace_note_published"
            ]
            assert len(events) == 1
            assert events[0]["note"] == "Publish exactly once after the worker restarts."
            print("Celery worker stopped and restarted; the paused run published one audit note.")
    finally:
        engine.dispose()
