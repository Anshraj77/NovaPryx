"""Add workspace lead assignment and delivery controls."""

from alembic import op

revision = "0006_lead_settings"
down_revision = "0005_draft_revisions"


def upgrade() -> None:
    op.execute("""
      CREATE TABLE lead_settings (
        workspace_id uuid PRIMARY KEY REFERENCES workspaces(id),
        owner_id uuid REFERENCES users(id),
        slack_enabled boolean NOT NULL,
        email_enabled boolean NOT NULL
      );
      ALTER TABLE lead_settings ENABLE ROW LEVEL SECURITY;
      ALTER TABLE lead_settings FORCE ROW LEVEL SECURITY;
      CREATE POLICY tenant_scope ON lead_settings TO novapryx_api
        USING (workspace_id = NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid)
        WITH CHECK (
          workspace_id = NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid
        );
      GRANT SELECT, INSERT ON lead_settings TO novapryx_api;
      GRANT UPDATE (owner_id, slack_enabled, email_enabled) ON lead_settings TO novapryx_api;
    """)


def downgrade() -> None:
    op.drop_table("lead_settings")
