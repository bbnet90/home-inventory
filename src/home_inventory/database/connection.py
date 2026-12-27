from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from home_inventory.config import settings
from home_inventory.database.text import fold_text


def create_private_file(target: Path) -> None:
    """Create a missing database file that only its owner can read.

    SQLite would otherwise use the process's default permissions. An existing
    file keeps the permissions it has.
    """
    try:
        os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
    except FileExistsError:
        pass


def get_connection(database_path: str | Path | None = None) -> sqlite3.Connection:
    """Return a SQLite connection to the local database file."""
    target = Path(database_path) if database_path is not None else settings.database_path
    target.parent.mkdir(parents=True, exist_ok=True)

    create_private_file(target)
    connection = sqlite3.connect(target)
    connection.row_factory = sqlite3.Row
    connection.create_function("fold_text", 1, fold_text, deterministic=True)
    return connection


@contextmanager
def connection_scope(database_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success, roll back on error, always close.

    ``with sqlite3.connect(...)`` only manages the transaction and leaves the
    connection open, so repositories use this wrapper instead.
    """
    connection = get_connection(database_path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
