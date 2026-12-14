from contextlib import closing
from importlib.metadata import EntryPoint
from pathlib import Path
import sqlite3
import tomllib

from home_inventory.database.schema import ensure_schema
from home_inventory.panel import items


def test_missing_and_uninitialized_give_an_empty_list(tmp_path, monkeypatch):
    path = tmp_path / "absent" / "test.db"
    monkeypatch.setenv("HOME_INVENTORY_DB", str(path))
    assert items() == {"rows": []}
    assert not path.parent.exists()
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE unrelated(a)")
    assert items() == {"rows": []}


def test_depleted_first_then_latest_changes(tmp_path, monkeypatch):
    path = ensure_schema(tmp_path / "a#b?.db")
    monkeypatch.setenv("HOME_INVENTORY_DB", str(path))
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executemany(
            "INSERT INTO items(name,quantity,updated_at) VALUES (?,?,?)",
            [("kalem", 5, "2026-12-01 10:00:00"), ("makas", 0, "2026-11-01 10:00:00"),
             ("ip\nuzun", 2, "2026-12-10 10:00:00"), ("pil", 0, "2026-12-05 10:00:00")],
        )
    before = path.read_bytes()
    assert items() == {"rows": [
        {"text": "pil", "value": "tükendi"},
        {"text": "makas", "value": "tükendi"},
        {"text": "ip uzun", "value": "× 2"},
        {"text": "kalem", "value": "× 5"},
    ]}
    assert path.read_bytes() == before


def test_list_is_capped(tmp_path, monkeypatch):
    path = ensure_schema(tmp_path / "db")
    monkeypatch.setenv("HOME_INVENTORY_DB", str(path))
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executemany("INSERT INTO items(name) VALUES (?)", [(f"e{n}",) for n in range(80)])
    assert len(items()["rows"]) == 50


def test_entry_point():
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    group = "command_center.lists"
    spec = project["entry-points"][group]["inventory"]
    assert EntryPoint("inventory", spec, group).load() is items
