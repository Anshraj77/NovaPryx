"""Keep approval snapshots immutable across draft revisions."""

import sqlalchemy as sa
from alembic import op

revision = "0005_draft_revisions"
down_revision = "0004_leads"
OLD_UNIQUE = "workflow_approvals_workspace_id_run_id_node_key_key"


def upgrade() -> None:
    op.add_column(
        "workflow_approvals",
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "workflow_approvals", sa.Column("edited_by", sa.Uuid(), sa.ForeignKey("users.id"))
    )
    op.create_unique_constraint(
        "uq_approval_revision",
        "workflow_approvals",
        ["workspace_id", "run_id", "node_key", "revision"],
    )
    op.drop_constraint(OLD_UNIQUE, "workflow_approvals", type_="unique")


def downgrade() -> None:
    op.create_unique_constraint(
        OLD_UNIQUE, "workflow_approvals", ["workspace_id", "run_id", "node_key"]
    )
    op.drop_constraint("uq_approval_revision", "workflow_approvals", type_="unique")
    op.drop_column("workflow_approvals", "edited_by")
    op.drop_column("workflow_approvals", "revision")
