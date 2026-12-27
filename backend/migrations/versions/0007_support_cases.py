"""Add workspace support cases and recorded resolutions."""

from alembic import op

revision = "0007_support_cases"
down_revision = "0006_lead_settings"


def upgrade() -> None:
    op.execute("""
      CREATE TABLE support_cases (
        workspace_id uuid NOT NULL REFERENCES workspaces(id), id uuid NOT NULL,
        created_by uuid NOT NULL REFERENCES users(id), title varchar(140) NOT NULL,
        details text NOT NULL, source varchar(12) NOT NULL, status varchar(24) NOT NULL,
        method varchar(16) NOT NULL, guidance text, playbook varchar(40), review_reason text,
        resolution text, resolved_by uuid REFERENCES users(id),
        created_at timestamptz NOT NULL, resolved_at timestamptz,
        PRIMARY KEY (workspace_id, id)
      );
      CREATE INDEX ix_support_cases_workspace_created ON support_cases (workspace_id, created_at);
      ALTER TABLE support_cases ENABLE ROW LEVEL SECURITY;
      ALTER TABLE support_cases FORCE ROW LEVEL SECURITY;
      CREATE POLICY tenant_scope ON support_cases TO novapryx_api
        USING (workspace_id = NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid)
        WITH CHECK (
          workspace_id = NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid
        );
      GRANT SELECT, INSERT ON support_cases TO novapryx_api;
      GRANT UPDATE (status, resolution, resolved_by, resolved_at) ON support_cases TO novapryx_api;
    """)


def downgrade() -> None:
    op.drop_table("support_cases")
