"""Create workspace identity and row-level isolation."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_identity"
down_revision = None
branch_labels = None
depends_on = None

ROLE = postgresql.ENUM(
    "ADMIN", "MANAGER", "OPERATOR", "VIEWER", name="workspace_role", create_type=False
)
WORKSPACE = "NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid"
USER = "NULLIF(current_setting('novapryx.user_id', true), '')::uuid"
INVITATION = "NULLIF(current_setting('novapryx.invitation', true), '')"


def upgrade() -> None:
    op.execute("CREATE TYPE workspace_role AS ENUM ('ADMIN', 'MANAGER', 'OPERATOR', 'VIEWER')")
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
    )
    op.create_table(
        "sessions",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
    )
    op.create_table(
        "memberships",
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("role", ROLE, nullable=False),
    )
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])
    op.create_table(
        "invitations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("role", ROLE, nullable=False),
        sa.Column("digest", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_invitations_workspace_id", "invitations", ["workspace_id"])
    op.create_table(
        "auth_rate_buckets",
        sa.Column("key", sa.String(80), primary_key=True),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
    )
    op.create_index("ix_auth_rate_buckets_window_start", "auth_rate_buckets", ["window_start"])

    for table in ("workspaces", "memberships", "invitations"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY workspace_read ON workspaces FOR SELECT TO novapryx_api USING (
            id = {WORKSPACE} OR ({WORKSPACE} IS NULL AND EXISTS (
                SELECT 1 FROM memberships m WHERE m.workspace_id = id AND m.user_id = {USER}
            ))
        )
    """)
    op.execute(f"""
        CREATE POLICY workspace_insert ON workspaces FOR INSERT TO novapryx_api
        WITH CHECK (id = {WORKSPACE} AND {USER} IS NOT NULL)
    """)
    op.execute(f"""
        CREATE POLICY workspace_lock ON workspaces FOR UPDATE TO novapryx_api
        USING (id = {WORKSPACE}) WITH CHECK (id = {WORKSPACE})
    """)
    op.execute(f"""
        CREATE POLICY membership_read ON memberships FOR SELECT TO novapryx_api
        USING (workspace_id = {WORKSPACE} OR ({WORKSPACE} IS NULL AND user_id = {USER}))
    """)
    op.execute(f"""
        CREATE POLICY membership_write ON memberships FOR ALL TO novapryx_api
        USING (workspace_id = {WORKSPACE}) WITH CHECK (workspace_id = {WORKSPACE})
    """)
    op.execute(f"""
        CREATE POLICY invitation_lookup ON invitations FOR SELECT TO novapryx_api
        USING ({WORKSPACE} IS NULL AND digest = {INVITATION})
    """)
    op.execute(f"""
        CREATE POLICY invitation_workspace ON invitations FOR ALL TO novapryx_api
        USING (workspace_id = {WORKSPACE}) WITH CHECK (workspace_id = {WORKSPACE})
    """)
    op.execute("GRANT SELECT, INSERT ON users TO novapryx_api")
    op.execute("GRANT UPDATE (password_hash) ON users TO novapryx_api")
    op.execute("GRANT SELECT, INSERT, DELETE ON sessions TO novapryx_api")
    op.execute("GRANT SELECT, INSERT ON workspaces TO novapryx_api")
    op.execute("GRANT UPDATE (name) ON workspaces TO novapryx_api")
    op.execute("GRANT SELECT, INSERT, DELETE ON memberships TO novapryx_api")
    op.execute("GRANT UPDATE (role) ON memberships TO novapryx_api")
    op.execute("GRANT SELECT, INSERT ON invitations TO novapryx_api")
    op.execute("GRANT UPDATE (used_at) ON invitations TO novapryx_api")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON auth_rate_buckets TO novapryx_api")


def downgrade() -> None:
    for table in (
        "auth_rate_buckets",
        "invitations",
        "memberships",
        "workspaces",
        "sessions",
        "users",
    ):
        op.drop_table(table)
    op.execute("DROP TYPE workspace_role")
