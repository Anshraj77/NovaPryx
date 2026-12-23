"""Add tenant-scoped leads and publish the lead workflow."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004_leads"
down_revision = "0003_workflows"


def upgrade() -> None:
    op.execute("""
      CREATE TABLE leads (
        workspace_id uuid NOT NULL, id uuid NOT NULL, run_id uuid NOT NULL,
        email varchar(254) NOT NULL, name varchar(120) NOT NULL, company varchar(120) NOT NULL,
        source varchar(20) NOT NULL, owner_id uuid NOT NULL REFERENCES users(id),
        consent boolean NOT NULL, evidence jsonb NOT NULL, score integer,
        created_at timestamptz NOT NULL, PRIMARY KEY (workspace_id, id),
        UNIQUE (workspace_id, email), UNIQUE (workspace_id, run_id),
        FOREIGN KEY (workspace_id, run_id) REFERENCES workflow_runs(workspace_id, id)
      );
      ALTER TABLE leads ENABLE ROW LEVEL SECURITY;
      ALTER TABLE leads FORCE ROW LEVEL SECURITY;
      CREATE POLICY tenant_scope ON leads TO novapryx_api
        USING (workspace_id = NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid)
        WITH CHECK (
          workspace_id = NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid
        );
      GRANT SELECT, INSERT ON leads TO novapryx_api;
      GRANT UPDATE (consent, score) ON leads TO novapryx_api;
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
                "name": "lead-qualification",
                "version": 1,
                "definition": {
                    "entry": "prepare",
                    "nodes": {
                        "prepare": "prepare_lead",
                        "review": "review",
                        "send": "enqueue_lead",
                    },
                    "edges": [["prepare", "review"], ["send", "__end__"]],
                    "branches": {"review": {"approved": "send", "rejected": "__end__"}},
                },
            }
        ],
    )


def downgrade() -> None:
    op.execute("DELETE FROM workflow_versions WHERE name = 'lead-qualification' AND version = 1")
    op.drop_table("leads")
