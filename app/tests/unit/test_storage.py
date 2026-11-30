from __future__ import annotations

from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import text

from fxlab.infra.storage.db import create_sqlite_engine
from fxlab.infra.storage.migrate import (
    MIGRATIONS_DIR,
    current_revision,
    head_revision,
    upgrade_to_head,
)


def test_sqlite_pragmas(tmp_path: Path) -> None:
    engine = create_sqlite_engine(tmp_path / "sub" / "fxlab.db")
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
    engine.dispose()


def test_upgrade_to_head_is_idempotent(tmp_path: Path) -> None:
    engine = create_sqlite_engine(tmp_path / "fxlab.db")
    assert current_revision(engine) is None
    upgrade_to_head(engine)
    upgrade_to_head(engine)
    assert current_revision(engine) == head_revision()
    engine.dispose()


def test_single_migration_head() -> None:
    heads = ScriptDirectory(str(MIGRATIONS_DIR)).get_heads()
    assert len(heads) == 1
