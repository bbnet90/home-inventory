from __future__ import annotations

import os
import select
import shutil
import sqlite3
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any, Self

from home_inventory.core.models import Item
from home_inventory.core.services import InventoryService
from home_inventory.panel import panel

KeyReader = Callable[[], str]
TextInput = Callable[[str], str]
Output = Callable[[str], None]
_ACTIVE_TERMINAL: _TerminalSession | None = None


class _TerminalSession:
    def __init__(self) -> None:
        self.fd: int | None = None
        self._termios: Any = None
        self._original: Any = None
        self._cbreak: Any = None

    def __enter__(self) -> Self:
        global _ACTIVE_TERMINAL
        if os.name == "nt":
            return self
        import termios
        import tty

        if _ACTIVE_TERMINAL is not None:
            raise RuntimeError("A terminal session is already active.")
        self.fd = sys.stdin.fileno()
        self._termios = termios
        self._original = termios.tcgetattr(self.fd)
        try:
            tty.setcbreak(self.fd)
            self._cbreak = termios.tcgetattr(self.fd)
        except BaseException:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self._original)
            raise
        _ACTIVE_TERMINAL = self
        return self

    def __exit__(self, _exc_type, _exc, _traceback) -> None:
        global _ACTIVE_TERMINAL
        try:
            if self.fd is not None and self._termios is not None:
                self._termios.tcsetattr(self.fd, self._termios.TCSADRAIN, self._original)
        finally:
            if _ACTIVE_TERMINAL is self:
                _ACTIVE_TERMINAL = None

    @contextmanager
    def cooked_input(self) -> Iterator[None]:
        if self.fd is None or self._termios is None or self._original is None or self._cbreak is None:
            yield
            return
        termios = self._termios
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self._original)
        try:
            yield
        finally:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self._cbreak)


@contextmanager
def _terminal_session() -> Iterator[None]:
    with _TerminalSession():
        yield


def _read_posix_key() -> str:
    session = _ACTIVE_TERMINAL
    if session is not None and session.fd is not None and session.fd == sys.stdin.fileno():
        return _read_posix_key_from_fd(session.fd)

    import termios
    import tty

    fd = sys.stdin.fileno()
    previous = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        return _read_posix_key_from_fd(fd)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, previous)


def _read_posix_key_from_fd(fd: int) -> str:
    first = os.read(fd, 1)
    if not first:
        return "EOF"
    if first != b"\x1b":
        return _key_name(first)

    if not select.select([fd], [], [], 0.05)[0]:
        return "ESC"
    second = os.read(fd, 1)
    if second != b"[":
        return "ESC"
    if not select.select([fd], [], [], 0.05)[0]:
        return "ESC"
    third = os.read(fd, 1)
    return {"A": "UP", "B": "DOWN", "C": "RIGHT", "D": "LEFT"}.get(
        third.decode("ascii", errors="ignore"), "OTHER"
    )


def _read_windows_key() -> str:
    import msvcrt

    getwch = msvcrt.getwch  # type: ignore[attr-defined]
    first = getwch()
    if first in ("\x00", "\xe0"):
        return {
            "H": "UP",
            "P": "DOWN",
            "K": "LEFT",
            "M": "RIGHT",
        }.get(getwch(), "OTHER")
    if first == "\x1b":
        return "ESC"
    if first in ("\r", "\n"):
        return "ENTER"
    if first == "\x04":
        return "EOF"
    return first.upper()


def _key_name(value: bytes) -> str:
    if value in (b"\r", b"\n"):
        return "ENTER"
    if value == b"\x04":
        return "EOF"
    try:
        return value.decode("utf-8").upper()
    except UnicodeDecodeError:
        return "OTHER"


def read_key() -> str:
    """Read one key without requiring a third-party terminal package."""
    if os.name == "nt":
        return _read_windows_key()
    return _read_posix_key()


def render_list_screen(
    title: str,
    rows: Sequence[str],
    selected_index: int,
    footer: str = "↑/↓ move  Enter select  Esc back  q quit",
    max_rows: int | None = None,
) -> str:
    """Render a list, showing only the rows that fit the terminal around the selection."""
    heading = f"\033[1m{title}\033[0m"
    if max_rows is None:
        max_rows = max(3, shutil.get_terminal_size((80, 24)).lines - 6)
    start, end = 0, len(rows)
    if len(rows) > max_rows:
        visible = max(1, max_rows - 2)
        start = min(max(selected_index - visible // 2, 0), len(rows) - visible)
        end = start + visible
    lines = [heading, "─" * max(1, len(title))]
    if len(rows) > max_rows:
        lines.append(f"  ↑ {start} more" if start else "")
    lines.extend(
        f"{'❯' if index == selected_index else ' '} {rows[index]}" for index in range(start, end)
    )
    if end < len(rows):
        lines.append(f"  ↓ {len(rows) - end} more")
    lines.extend(["", footer])
    return "\n".join(lines)


def render_detail_screen(
    title: str,
    fields: Sequence[tuple[str, str]],
    footer: str = "e edit  d delete  Esc back  q quit",
) -> str:
    heading = f"\033[1m{title}\033[0m"
    lines = [heading, "─" * max(1, len(title))]
    lines.extend(f"{label}: {value}" if value else label for label, value in fields)
    lines.extend(("", footer))
    return "\n".join(lines)


class InteractiveApp:
    def __init__(
        self,
        service: InventoryService,
        read_key_fn: KeyReader = read_key,
        input_fn: TextInput = input,
        output_fn: Output = print,
        summary_fn: Callable[[str], dict] | None = None,
    ) -> None:
        self.service = service
        self.read_key = read_key_fn
        self.input = input_fn
        self.output = output_fn
        self.summary = summary_fn or panel
        self.notice: str | None = None
        self._eof = False

    def run(self) -> int:
        selected = 0
        choices = ["Items", "Inventory summary", "Quit"]
        while True:
            self._show(self._with_notice(render_list_screen("Home Inventory", choices, selected)))
            key = self.read_key()
            self.notice = None
            if key in ("EOF", "Q"):
                return 0
            if key == "UP":
                selected = (selected - 1) % len(choices)
            elif key == "DOWN":
                selected = (selected + 1) % len(choices)
            elif key == "ESC":
                return 0
            elif key == "ENTER":
                self.notice = None
                if selected == 0:
                    result = self._items()
                    if result:
                        return 0
                elif selected == 1:
                    result = self._summary()
                    if result:
                        return 0
                else:
                    return 0

    def _items(self) -> bool:
        selected_id: int | None = None
        selected_index = 0
        query: str | None = None
        while True:
            if self._eof:
                return True
            try:
                items = self.service.search_items(query) if query else self.service.list_items()
            except (ValueError, sqlite3.Error) as exc:
                self.notice = str(exc)
                items = []

            if selected_id is not None:
                selected_index = next(
                    (i for i, item in enumerate(items) if item.id == selected_id),
                    min(selected_index, max(0, len(items) - 1)),
                )
                if not any(item.id == selected_id for item in items):
                    if self.notice is None:
                        self.notice = f"Item #{selected_id} was removed."
                    selected_id = items[selected_index].id if items else None
            selected_index = min(selected_index, max(0, len(items) - 1))
            rows = [
                f"#{item.id} {item.name} | {item.category or '-'} | "
                f"{item.location or '-'} | qty {item.quantity} | {item.condition}"
                for item in items
            ]
            footer = "↑/↓ move  Enter details  a add  / search  Esc back  q quit"
            self._show(self._with_notice(render_list_screen("Items", rows or ["(no items)"], selected_index, footer)))
            key = self.read_key()
            self.notice = None
            if key in ("EOF", "Q"):
                return True
            if key == "UP" and items:
                selected_index = (selected_index - 1) % len(items)
                selected_id = items[selected_index].id
            elif key == "DOWN" and items:
                selected_index = (selected_index + 1) % len(items)
                selected_id = items[selected_index].id
            elif key == "ESC":
                return False
            elif key == "A":
                self._create_item()
                selected_id = None
            elif key == "/":
                entered_query = self._prompt("Search items (blank for all): ")
                if entered_query is None:
                    return True
                query = entered_query.strip() or None
                selected_id = None
                selected_index = 0
            elif key == "ENTER" and items:
                selected_id = items[selected_index].id
                if selected_id is not None and self._item_detail(selected_id):
                    return True

    def _item_detail(self, item_id: int) -> bool:
        while True:
            try:
                item = self.service.get_item(item_id)
            except (ValueError, sqlite3.Error) as exc:
                self.notice = str(exc)
                return False
            if item is None:
                self.notice = f"Item #{item_id} was removed."
                return False

            self._show(self._with_notice(render_detail_screen(f"Item #{item.id}", self._item_fields(item))))
            key = self.read_key()
            self.notice = None
            if key in ("EOF", "Q"):
                return True
            if key == "ESC":
                return False
            if key == "E":
                if self._edit_item(item):
                    return True
            elif key == "D":
                confirmation = self._prompt(f"Delete {item.name}? [y/N]: ")
                if confirmation is None:
                    return True
                if confirmation.strip().casefold() in ("y", "yes"):
                    try:
                        if self.service.delete_item(item_id):
                            self.notice = f"Deleted item #{item_id}."
                            return False
                        self.notice = f"Item #{item_id} was already removed."
                        return False
                    except (ValueError, sqlite3.Error) as exc:
                        self.notice = str(exc)

    def _create_item(self) -> None:
        try:
            name = self._prompt("Name: ")
            if name is None:
                return
            category = self._prompt("Category (optional): ")
            if category is None:
                return
            location = self._prompt("Location (optional): ")
            if location is None:
                return
            quantity_raw = self._prompt("Quantity [1]: ")
            if quantity_raw is None:
                return
            condition = self._prompt("Condition [new]: ")
            if condition is None:
                return
            quantity_text = quantity_raw.strip()
            item = self.service.create_item(
                name,
                category=category,
                location=location,
                quantity=int(quantity_text) if quantity_text else 1,
                condition=condition or "new",
            )
        except (ValueError, sqlite3.Error) as exc:
            self.notice = str(exc)
            return
        self.notice = f"Created item #{item.id}."

    def _edit_item(self, item: Item) -> bool:
        fields = ["Name", "Category", "Location", "Quantity", "Condition"]
        values = [getattr(item, field.lower()) for field in fields]
        selected = 0
        while True:
            rows = [
                f"{field}: {values[index] if values[index] not in (None, '') else '-'}"
                for index, field in enumerate(fields)
            ]
            self._show(self._with_notice(render_list_screen(
                "Edit item", rows, selected, "↑/↓ move  Enter edit field  Esc back  q quit"
            )))
            key = self.read_key()
            self.notice = None
            if key in ("EOF", "Q"):
                return True
            if key == "ESC":
                return False
            if key == "UP":
                selected = (selected - 1) % len(fields)
            elif key == "DOWN":
                selected = (selected + 1) % len(fields)
            elif key == "ENTER":
                field = fields[selected].lower()
                previous = values[selected]
                prompt = f"{fields[selected]} [{previous or '-'}]: "
                try:
                    value: object = self._prompt(prompt)
                    if value is None:
                        return True
                    if field in ("name", "quantity", "condition") and value == "":
                        continue
                    if field == "quantity":
                        value = int(str(value).strip())
                    if item.id is None:
                        raise ValueError("Cannot update an item without an ID.")
                    updated = self.service.update_item(item.id, **{field: value})
                    values[selected] = getattr(updated, field)
                    self.notice = f"Updated item #{item.id}."
                except (ValueError, sqlite3.Error) as exc:
                    self.notice = str(exc)
                    return False

    def _summary(self) -> bool:
        while True:
            try:
                data = self.summary(str(self.service.database_path))
                content = render_detail_screen(
                    str(data["title"]),
                    [(line, "") for line in data["lines"]],
                    "Esc back  q quit",
                )
            except (ValueError, sqlite3.Error, KeyError) as exc:
                self.notice = str(exc)
                content = render_detail_screen("Inventory summary", [("Notice", str(exc))], "Esc back  q quit")
            self._show(self._with_notice(content))
            key = self.read_key()
            self.notice = None
            if key in ("EOF", "Q"):
                return True
            if key == "ESC":
                return False

    def _with_notice(self, content: str) -> str:
        if self.notice is None:
            return content
        return f"{content}\n\nNotice: {self.notice}"

    def _show(self, content: str) -> None:
        self.output(f"\033[2J\033[H{content}")

    def _prompt(self, message: str) -> str | None:
        try:
            session = _ACTIVE_TERMINAL
            if session is None:
                return self.input(message)
            with session.cooked_input():
                return self.input(message)
        except EOFError:
            self._eof = True
            self.notice = "Input closed."
            return None

    @staticmethod
    def _item_fields(item: Item) -> list[tuple[str, str]]:
        return [
            ("Name", item.name),
            ("Category", item.category or "-"),
            ("Location", item.location or "-"),
            ("Quantity", str(item.quantity)),
            ("Condition", item.condition),
            ("Created", item.created_at or "-"),
            ("Updated", item.updated_at or "-"),
        ]


def run_interactive(service: InventoryService) -> int:
    app = InteractiveApp(service)
    if os.name == "nt":
        return app.run()
    with _terminal_session():
        return app.run()
