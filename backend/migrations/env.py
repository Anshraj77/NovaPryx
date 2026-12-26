from alembic import context
from sqlalchemy import create_engine, pool

from novapryx.db import database_url
from novapryx.models import Base

CHECKPOINT_TABLES = {
    "checkpoint_migrations",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
}

if context.is_offline_mode():
    context.configure(dialect_name="postgresql", target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database_url("migrator"), poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            include_name=lambda name, type_, _: type_ != "table" or name not in CHECKPOINT_TABLES,
        )
        with context.begin_transaction():
            context.run_migrations()
