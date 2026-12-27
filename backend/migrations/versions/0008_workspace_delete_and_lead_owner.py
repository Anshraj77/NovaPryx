"""Allow workspace deletion and lead owner updates for novapryx_api."""

from alembic import op

revision = "0008_workspace_delete_and_lead_owner"
down_revision = "0007_support_cases"
branch_labels = None
depends_on = None

WORKSPACE = "NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid"


def upgrade() -> None:
    op.execute(f"""
      CREATE POLICY workspace_delete ON workspaces FOR DELETE TO novapryx_api
      USING (id = {WORKSPACE});
    """)
    op.execute("""
      GRANT DELETE ON workspaces, invitations, support_cases,
        provider_versions, provider_attempts,
        workflow_runs, workflow_approvals, workflow_outbox, workflow_audit_events,
        leads, lead_settings TO novapryx_api;
      GRANT UPDATE (owner_id) ON leads TO novapryx_api;
    """)


def downgrade() -> None:
    op.execute("""
      REVOKE UPDATE (owner_id) ON leads FROM novapryx_api;
      REVOKE DELETE ON workspaces, invitations, support_cases,
        provider_versions, provider_attempts,
        workflow_runs, workflow_approvals, workflow_outbox, workflow_audit_events,
        leads, lead_settings FROM novapryx_api;
      DROP POLICY IF EXISTS workspace_delete ON workspaces;
    """)
