"""Alembic environment. The engine is supplied by fxlab.infra.storage.migrate."""

from __future__ import annotations

from alembic import context
from sqlalchemy import Engine

from fxlab.infra.storage import tables  # noqa: F401 - registers the tables on metadata
from fxlab.infra.storage.db import metadata

config = context.config


def run_migrations_online() -> None:
    engine = config.attributes.get("engine")
    if not isinstance(engine, Engine):
        raise RuntimeError(
            "Run migrations through fxlab.infra.storage.migrate, which supplies the engine."
        )
    with engine.begin() as connection:
        context.configure(
            connection=connection,
            target_metadata=metadata,
            render_as_batch=True,  # SQLite cannot ALTER most constraints in place
            compare_type=True,
        )
        context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("Offline (SQL script) migrations are not supported.")
run_migrations_online()
