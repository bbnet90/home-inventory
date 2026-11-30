import io
import os
import sys
from types import SimpleNamespace

import pytest

import home_inventory.cli.main as cli_main
from home_inventory.cli import interactive
from home_inventory.core.services import InventoryService

if os.name != "nt":
    import termios
else:
    termios = None


class KeySequence:
    def __init__(self, keys):
        self.keys = iter(keys)

    def __call__(self):
        return next(self.keys)


def test_interactive_item_create_edit_and_confirmed_delete(tmp_path) -> None:
    service = InventoryService(tmp_path / "interactive.db")
    keys = KeySequence([
        "DOWN", "ENTER", "ESC", "UP", "ENTER",
        "A", "ENTER", "E", "ENTER", "ESC", "ESC",
        "ENTER", "D", "ESC", "Q",
    ])
    prompts = iter(["Lamp", "home", "desk", "2", "good", "Desk Lamp", "yes"])
    output = []

    app = interactive.InteractiveApp(service, keys, lambda _prompt: next(prompts), output.append)
    assert app.run() == 0

    assert service.list_items() == []
    assert any("Created item" in screen for screen in output)
    assert any("Updated item" in screen for screen in output)
    assert any("Deleted item" in screen for screen in output)


def test_interactive_validation_error_is_shown_without_exiting(tmp_path) -> None:
    service = InventoryService(tmp_path / "interactive.db")
    keys = KeySequence(["ENTER", "A", "ESC", "Q"])
    prompts = iter(["  ", "", "", "", ""])
    output = []

    assert interactive.InteractiveApp(
        service, keys, lambda _prompt: next(prompts), output.append
    ).run() == 0

    assert service.list_items() == []
    assert any("Notice: Item name is required." in screen for screen in output)


def test_interactive_notices_item_deleted_outside_app(tmp_path) -> None:
    service = InventoryService(tmp_path / "interactive.db")
    item = service.create_item("Lamp")
    original_list = service.list_items
    reads = 0

    def list_items():
        nonlocal reads
        reads += 1
        items = original_list()
        if reads == 2:
            service.delete_item(item.id)
        return items

    service.list_items = list_items
    keys = KeySequence(["ENTER", "DOWN", "ENTER", "ESC", "ESC", "Q"])
    output = []

    assert interactive.InteractiveApp(service, keys, output_fn=output.append).run() == 0
    assert any(f"Notice: Item #{item.id} was removed." in screen for screen in output)


def test_interactive_handles_eof_from_text_prompt(tmp_path) -> None:
    service = InventoryService(tmp_path / "interactive.db")

    def closed_input(_prompt):
        raise EOFError

    keys = KeySequence(["ENTER", "A"])
    app = interactive.InteractiveApp(service, keys, closed_input, lambda _screen: None)
    assert app.run() == 0
    assert service.list_items() == []


def test_argument_free_non_tty_invocation_keeps_help(capsys) -> None:
    def unexpected_service():
        raise AssertionError("non-TTY help must not build the service")

    assert cli_main.main([], service_factory=unexpected_service) == 0
    assert "usage: home-inventory" in capsys.readouterr().out


def test_argument_free_tty_invocation_starts_interactive_once(monkeypatch, tmp_path) -> None:
    class TTY:
        @staticmethod
        def isatty():
            return True

    service = InventoryService(tmp_path / "interactive.db")
    factories = []
    interactive_calls = []
    monkeypatch.setattr(cli_main.sys, "stdin", TTY())
    monkeypatch.setattr(cli_main.sys, "stdout", TTY())
    monkeypatch.setattr(interactive, "run_interactive", lambda active: interactive_calls.append(active) or 7)

    def factory():
        factories.append(True)
        return service

    assert cli_main.main([], service_factory=factory) == 7
    assert len(factories) == 1
    assert interactive_calls == [service]


def test_argument_free_invocation_requires_both_ttys(monkeypatch) -> None:
    class TTY:
        @staticmethod
        def isatty():
            return True

    output = io.StringIO()
    monkeypatch.setattr(cli_main.sys, "stdin", TTY())
    monkeypatch.setattr(cli_main.sys, "stdout", output)

    assert cli_main.main([]) == 0
    assert "usage: home-inventory" in output.getvalue()


@pytest.mark.skipif(os.name == "nt", reason="POSIX terminal mode")
def test_posix_keys_preserve_output_and_restore_terminal(monkeypatch) -> None:
    master, slave = os.openpty()
    stream = os.fdopen(os.dup(slave), "rb", buffering=0)
    monkeypatch.setattr(interactive.sys, "stdin", stream)
    fd = stream.fileno()
    original = termios.tcgetattr(fd)
    keys = iter([b"\x1b", b"[", b"A", b"\x1b", b"[", b"B"])

    def read_byte(_fd, _size):
        mode = termios.tcgetattr(fd)
        assert not mode[3] & termios.ICANON
        assert not mode[3] & termios.ECHO
        assert mode[1] & termios.OPOST
        return next(keys)

    monkeypatch.setattr(interactive.os, "read", read_byte)
    monkeypatch.setattr(interactive.select, "select", lambda fds, *_args: (fds, [], []))
    try:
        assert interactive.read_key() == "UP"
        assert interactive.read_key() == "DOWN"
        assert termios.tcgetattr(fd) == original
    finally:
        stream.close()
        os.close(master)
        os.close(slave)


@pytest.mark.skipif(os.name == "nt", reason="POSIX terminal mode")
def test_terminal_session_uses_cooked_prompts_and_restores_after_error(monkeypatch) -> None:
    master, slave = os.openpty()
    stream = os.fdopen(os.dup(slave), "rb", buffering=0)
    monkeypatch.setattr(interactive.sys, "stdin", stream)
    fd = stream.fileno()
    original = termios.tcgetattr(fd)

    try:
        with pytest.raises(RuntimeError, match="failure"), interactive._TerminalSession() as session:
            cbreak_mode = termios.tcgetattr(fd)
            assert not cbreak_mode[3] & termios.ICANON
            assert cbreak_mode[1] & termios.OPOST
            with session.cooked_input():
                assert termios.tcgetattr(fd)[3] & termios.ICANON
            assert termios.tcgetattr(fd) == cbreak_mode
            raise RuntimeError("failure")
        assert termios.tcgetattr(fd) == original
    finally:
        stream.close()
        os.close(master)
        os.close(slave)


@pytest.mark.skipif(os.name == "nt", reason="POSIX terminal mode")
@pytest.mark.parametrize("data,expected", [(b"", "EOF"), (OSError("read failed"), None)])
def test_posix_terminal_restores_on_eof_and_read_failure(monkeypatch, data, expected) -> None:
    master, slave = os.openpty()
    stream = os.fdopen(os.dup(slave), "rb", buffering=0)
    monkeypatch.setattr(interactive.sys, "stdin", stream)
    fd = stream.fileno()
    original = termios.tcgetattr(fd)

    def read_byte(_fd, _size):
        if isinstance(data, Exception):
            raise data
        return data

    monkeypatch.setattr(interactive.os, "read", read_byte)
    try:
        if expected is None:
            with pytest.raises(OSError, match="read failed"):
                interactive.read_key()
        else:
            assert interactive.read_key() == expected
        assert termios.tcgetattr(fd) == original
    finally:
        stream.close()
        os.close(master)
        os.close(slave)


def test_windows_arrow_keys_and_enter(monkeypatch) -> None:
    keys = iter(["\xe0", "H", "\r"])
    fake_msvcrt = SimpleNamespace(getwch=lambda: next(keys))
    monkeypatch.setattr(interactive.os, "name", "nt")
    monkeypatch.setitem(sys.modules, "msvcrt", fake_msvcrt)

    assert interactive.read_key() == "UP"
    assert interactive.read_key() == "ENTER"


def test_interactive_list_and_detail_renderers() -> None:
    listing = interactive.render_list_screen("Items", ["Lamp", "Chair"], 1)
    detail = interactive.render_detail_screen("Lamp", [("Quantity", "2")])

    assert "❯ Chair" in listing
    assert "Enter select" in listing
    assert "Quantity: 2" in detail


def test_interactive_redraw_clears_previous_screen(tmp_path) -> None:
    output = []
    app = interactive.InteractiveApp(
        InventoryService(tmp_path / "interactive.db"),
        KeySequence(["DOWN", "Q"]),
        output_fn=output.append,
    )

    assert app.run() == 0
    assert len(output) == 2
    assert all(screen.startswith("\033[2J\033[H") for screen in output)


def test_list_renderer_windows_long_lists_and_keeps_selection_visible() -> None:
    rows = [f"row {number}" for number in range(100)]

    screen = interactive.render_list_screen("Items", rows, 50, max_rows=10)

    assert "❯ row 50" in screen
    assert "more" in screen
    assert len(screen.splitlines()) <= 16
    top = interactive.render_list_screen("Items", rows, 0, max_rows=10)
    assert "❯ row 0" in top and "↓ " in top
    bottom = interactive.render_list_screen("Items", rows, 99, max_rows=10)
    assert "❯ row 99" in bottom and "↑ " in bottom


def test_update_missing_item_uses_typed_error_not_message_text(tmp_path, capsys, monkeypatch) -> None:
    from home_inventory.core.errors import ItemNotFoundError

    service = InventoryService(tmp_path / "cli.db")

    def fail(_item_id, **_fields):
        raise ItemNotFoundError(5)

    monkeypatch.setattr(service, "update_item", fail)
    assert cli_main.main(["update", "5", "--name", "x"], service_factory=lambda: service) == 1
    assert "Item #5 not found." in capsys.readouterr().out
