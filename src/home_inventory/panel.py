import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from .config import resolve_database_path
from .database.readonly import InventoryReader, open_readonly


def _short(name, width):
    name = " ".join(name.splitlines())
    return name if len(name) <= width else name[:width - 1] + "…"


def _lines(reader):
    count, units = reader.totals()
    if not count:
        return ["Henüz eşya yok.", 'Eklemek için: home-inventory add "Ad"']
    names, total = reader.depleted()
    depleted = "Tükenen yok"
    if names:
        suffix = f" (+{total - len(names)})" if total > len(names) else ""
        room = 44 - len("Tükenen: " + suffix) - 2 * (len(names) - 1)
        widths = [len(name) for name in names]
        while sum(widths) > room:
            index = widths.index(max(widths))
            widths[index] = min(widths[index] - 1, room)
        depleted = "Tükenen: " + ", ".join(_short(n, w) for n, w in zip(names, widths)) + suffix
    lines = [_short(f"{count} çeşit · {units} adet", 44), depleted, "Son eklenen:"]
    for name, quantity in reader.latest():
        suffix = f" × {quantity}"
        lines.append("• " + _short(name, 42 - len(suffix)) + suffix)
    return lines


LIST_LIMIT = 50


def items(database_path: str | Path | None = None) -> dict:
    """List provider (`command_center.lists`): depleted items first, then the latest changes.

    Read-only like the panel. A missing or uninitialized database gives an empty list.
    """
    rows = []
    try:
        target = database_path if database_path is not None else resolve_database_path()
        with closing(open_readonly(target)) as connection:
            connection.execute("BEGIN")
            found = InventoryReader(connection).listing(LIST_LIMIT)
    except FileNotFoundError:
        found = []
    except sqlite3.OperationalError as exc:
        if str(exc) != "no such table: items":
            raise
        found = []
    for name, quantity in found:
        rows.append({"text": " ".join(name.split()) or "?", "value": "tükendi" if quantity == 0 else f"× {quantity}"})
    return {"rows": rows}


def _open_command() -> list[str]:
    """Open the interactive mode with this interpreter, so no PATH entry is needed."""
    return [sys.executable, "-m", "home_inventory"] if sys.executable else []


def panel(database_path: str | Path | None = None) -> dict:
    missing = ["Envanter henüz oluşturulmadı.", "Başlamak için: home-inventory init-db"]
    try:
        target = database_path if database_path is not None else resolve_database_path()
        with closing(open_readonly(target)) as connection:
            connection.execute("BEGIN")
            lines = _lines(InventoryReader(connection))
    except FileNotFoundError:
        lines = missing
    except sqlite3.OperationalError as exc:
        if str(exc) != "no such table: items":
            raise
        lines = missing
    result = {"title": "Evdeki Eşyalar", "lines": lines}
    if command := _open_command():
        result["open"] = command
    return result
