from functools import lru_cache
from logging import getLogger
from os import environ
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from celery import Celery
from sqlalchemy import text

from novapryx.db import api_engine, transaction
from novapryx.workflows.runtime import process, record_failure

logger = getLogger(__name__)
engine = lru_cache(maxsize=1)(api_engine)
broker_url = environ.get("NOVAPRYX_BROKER", "redis://redis:6379/0")
if environ.get("NOVAPRYX_REQUIRE_REDIS_TLS") == "1":
    broker = urlsplit(broker_url)
    tls = parse_qs(broker.query, keep_blank_values=True)
    if (
        broker.scheme != "rediss"
        or not broker.hostname
        or tls.get("ssl_cert_reqs") != ["required"]
        or tls.get("ssl_check_hostname", ["true"]) != ["true"]
    ):
        raise ValueError("Hosted Redis requires rediss and ssl_cert_reqs=required.")
celery_app = Celery("novapryx", broker=broker_url)
sweep_interval = max(1, int(environ.get("NOVAPRYX_SWEEP_INTERVAL", "2")))
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    worker_cancel_long_running_tasks_on_connection_loss=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={
        "polling_interval": max(1, int(environ.get("NOVAPRYX_BROKER_POLL_INTERVAL", "1"))),
    },
    beat_schedule={
        "recover-due-workflows": {
            "task": "novapryx.workflows.sweep",
            "schedule": sweep_interval,
            "options": {"expires": max(10, sweep_interval)},
        },
    },
)


def process_task(workspace: str, run: str) -> None:
    workspace_id, run_id = UUID(workspace), UUID(run)
    try:
        process(engine(), workspace_id, run_id)
    except Exception:
        logger.exception("Workflow worker failed for run %s", run_id)
        record_failure(engine(), workspace_id, run_id)


def sweep() -> None:
    with transaction(engine()) as db:
        rows = db.execute(text("SELECT workspace_id, run_id FROM novapryx_due_work()")).all()
    for row in rows:
        celery_app.send_task(
            "novapryx.workflows.process",
            args=(str(row.workspace_id), str(row.run_id)),
            expires=15,
        )


run_task = celery_app.task(name="novapryx.workflows.process", soft_time_limit=45, time_limit=60)(
    process_task
)
sweep_task = celery_app.task(name="novapryx.workflows.sweep")(sweep)
