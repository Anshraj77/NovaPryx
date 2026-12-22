"""Store versioned providers, encrypted credentials and redacted attempts."""

import sqlalchemy as sa
from alembic import op

revision = "0002_providers"
down_revision = "0001_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "provider_versions",
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("provider", sa.String(12), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("input_usd_per_million", sa.Numeric(12, 6)),
        sa.Column("output_usd_per_million", sa.Numeric(12, 6)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "provider_credentials",
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("provider", sa.String(12), primary_key=True),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
    )
    op.create_table(
        "provider_attempts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(12), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(180), nullable=False),
        sa.Column("model_revision", sa.String(128)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(32)),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_token_ms", sa.Integer()),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("estimated_cost_usd", sa.Numeric(16, 9)),
        sa.ForeignKeyConstraint(
            ("workspace_id", "provider", "config_version"),
            (
                "provider_versions.workspace_id",
                "provider_versions.provider",
                "provider_versions.version",
            ),
        ),
    )
    op.create_index("ix_provider_attempts_workspace_id", "provider_attempts", ["workspace_id"])
    for table in ("provider_versions", "provider_credentials", "provider_attempts"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY provider_workspace ON {table} TO novapryx_api
            USING (workspace_id = NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid)
            WITH CHECK (
                workspace_id = NULLIF(current_setting('novapryx.workspace_id', true), '')::uuid
            )
        """)
    op.execute("GRANT SELECT, INSERT ON provider_versions, provider_attempts TO novapryx_api")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON provider_credentials TO novapryx_api")
    op.execute("""
        GRANT UPDATE (model_revision, status, error_code, first_token_ms, latency_ms,
                      input_tokens, output_tokens, estimated_cost_usd)
        ON provider_attempts TO novapryx_api
    """)


def downgrade() -> None:
    for table in ("provider_attempts", "provider_credentials", "provider_versions"):
        op.drop_table(table)
