"""Create versioned workflows, approval state, outbox and scoped checkpoints."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003_workflows"
down_revision = "0002_providers"
branch_labels = None
depends_on = None

TENANT_TABLES = (
    "workflow_runs",
    "workflow_jobs",
    "workflow_approvals",
    "workflow_outbox",
    "workflow_audit_events",
)
CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
WORKSPACE = "NULLIF(current_setting('novapryx.workspace_id', true), '')"


def upgrade() -> None:
    op.execute("""
      CREATE TABLE workflow_versions (
        name varchar(60) NOT NULL, version integer NOT NULL, definition jsonb NOT NULL,
        PRIMARY KEY (name, version)
      );
      CREATE TABLE workflow_runs (
        workspace_id uuid NOT NULL REFERENCES workspaces(id), id uuid NOT NULL,
        workflow varchar(60) NOT NULL, version integer NOT NULL,
        created_by uuid NOT NULL REFERENCES users(id), note text NOT NULL,
        status varchar(24) NOT NULL, created_at timestamptz NOT NULL, finished_at timestamptz,
        PRIMARY KEY (workspace_id, id),
        FOREIGN KEY (workflow, version) REFERENCES workflow_versions(name, version)
      );
      CREATE TABLE workflow_jobs (
        workspace_id uuid NOT NULL, run_id uuid NOT NULL,
        ready_at timestamptz NOT NULL, failures integer NOT NULL,
        PRIMARY KEY (workspace_id, run_id),
        FOREIGN KEY (workspace_id, run_id) REFERENCES workflow_runs(workspace_id, id)
      );
      CREATE INDEX ix_workflow_jobs_ready_at ON workflow_jobs(ready_at);
      CREATE TABLE workflow_approvals (
        workspace_id uuid NOT NULL, id uuid NOT NULL, run_id uuid NOT NULL,
        node_key varchar(64) NOT NULL, snapshot jsonb NOT NULL, digest varchar(64) NOT NULL,
        status varchar(16) NOT NULL, decided_by uuid REFERENCES users(id), decided_at timestamptz,
        PRIMARY KEY (workspace_id, id), UNIQUE (workspace_id, run_id, node_key),
        FOREIGN KEY (workspace_id, run_id) REFERENCES workflow_runs(workspace_id, id)
      );
      CREATE TABLE workflow_outbox (
        workspace_id uuid NOT NULL, id uuid NOT NULL, run_id uuid NOT NULL,
        approval_id uuid NOT NULL, action_key varchar(64) NOT NULL, snapshot jsonb NOT NULL,
        digest varchar(64) NOT NULL, status varchar(20) NOT NULL, created_at timestamptz NOT NULL,
        finished_at timestamptz, PRIMARY KEY (workspace_id, id),
        UNIQUE (workspace_id, run_id, action_key),
        FOREIGN KEY (workspace_id, run_id) REFERENCES workflow_runs(workspace_id, id),
        FOREIGN KEY (workspace_id, approval_id) REFERENCES workflow_approvals(workspace_id, id)
      );
      CREATE TABLE workflow_audit_events (
        workspace_id uuid NOT NULL, id uuid NOT NULL, run_id uuid NOT NULL,
        outbox_id uuid, actor_id uuid REFERENCES users(id), event varchar(48) NOT NULL,
        note text, created_at timestamptz NOT NULL,
        PRIMARY KEY (workspace_id, id), UNIQUE(workspace_id, outbox_id),
        FOREIGN KEY (workspace_id, run_id) REFERENCES workflow_runs(workspace_id, id),
        FOREIGN KEY (workspace_id, outbox_id) REFERENCES workflow_outbox(workspace_id, id)
      );
    """)
    op.execute("""
      CREATE TABLE checkpoint_migrations (v integer PRIMARY KEY);
      CREATE TABLE checkpoints (
        thread_id text NOT NULL, checkpoint_ns text NOT NULL DEFAULT '',
        checkpoint_id text NOT NULL, parent_checkpoint_id text, type text,
        checkpoint jsonb NOT NULL,
        metadata jsonb NOT NULL DEFAULT '{}', PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
      );
      CREATE TABLE checkpoint_blobs (
        thread_id text NOT NULL, checkpoint_ns text NOT NULL DEFAULT '', channel text NOT NULL,
        version text NOT NULL, type text NOT NULL, blob bytea,
        PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
      );
      CREATE TABLE checkpoint_writes (
        thread_id text NOT NULL, checkpoint_ns text NOT NULL DEFAULT '',
        checkpoint_id text NOT NULL,
        task_id text NOT NULL, idx integer NOT NULL, channel text NOT NULL, type text,
        blob bytea NOT NULL, task_path text NOT NULL DEFAULT '',
        PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
      );
      CREATE INDEX checkpoints_thread_id_idx ON checkpoints(thread_id);
      CREATE INDEX checkpoint_blobs_thread_id_idx ON checkpoint_blobs(thread_id);
      CREATE INDEX checkpoint_writes_thread_id_idx ON checkpoint_writes(thread_id);
      INSERT INTO checkpoint_migrations(v) SELECT generate_series(0, 9);
    """)
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        # Only routing metadata is visible to the scheduler's tightly scoped definer function.
        if table != "workflow_jobs":
            op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
          CREATE POLICY tenant_scope ON {table} TO novapryx_api
          USING (workspace_id = ({WORKSPACE})::uuid)
          WITH CHECK (workspace_id = ({WORKSPACE})::uuid)
        """)
    for table in CHECKPOINT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
          CREATE POLICY tenant_checkpoint ON {table} TO novapryx_api
          USING (split_part(thread_id, ':', 1) = {WORKSPACE})
          WITH CHECK (split_part(thread_id, ':', 1) = {WORKSPACE})
        """)
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO novapryx_api")
    op.execute("""
      GRANT SELECT ON workflow_versions TO novapryx_api;
      GRANT SELECT, INSERT ON workflow_runs, workflow_approvals, workflow_outbox,
        workflow_audit_events TO novapryx_api;
      GRANT UPDATE (status, finished_at) ON workflow_runs, workflow_outbox TO novapryx_api;
      GRANT UPDATE (status, decided_by, decided_at) ON workflow_approvals TO novapryx_api;
      GRANT SELECT, INSERT, UPDATE, DELETE ON workflow_jobs TO novapryx_api;
      CREATE FUNCTION novapryx_due_work()
        RETURNS TABLE(workspace_id uuid, run_id uuid)
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
      AS $$
        SELECT j.workspace_id, j.run_id FROM public.workflow_jobs j
        WHERE j.ready_at <= statement_timestamp() ORDER BY j.ready_at, j.run_id LIMIT 100
      $$;
      REVOKE ALL ON FUNCTION novapryx_due_work() FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION novapryx_due_work() TO novapryx_api;
    """)
    versions = sa.table(
        "workflow_versions",
        sa.column("name", sa.String()),
        sa.column("version", sa.Integer()),
        sa.column("definition", JSONB()),
    )
    op.bulk_insert(
        versions,
        [
            {
                "name": "workspace-note",
                "version": 1,
                "definition": {
                    "entry": "prepare",
                    "nodes": {
                        "prepare": "prepare_note",
                        "review": "review",
                        "publish": "enqueue_note",
                    },
                    "edges": [["prepare", "review"], ["publish", "__end__"]],
                    "branches": {"review": {"approved": "publish", "rejected": "__end__"}},
                },
            }
        ],
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION novapryx_due_work()")
    for table in (
        *CHECKPOINT_TABLES,
        "checkpoint_migrations",
        *reversed(TENANT_TABLES),
        "workflow_versions",
    ):
        op.drop_table(table)
