# Home Inventory

Home Inventory is a local-first Python CLI for tracking household items and inventory data without any cloud or remote service dependency.

## Current state

The CLI supports setup, CRUD operations on items, search, and a keyboard-driven interactive mode. Data is stored only in a local SQLite database.

## Target architecture

- Python CLI application
- Local-first storage
- SQLite database only
- No internet, cloud, Firebase, auth, or remote server
- Layered design: CLI -> Core/Service -> SQLite
- User data kept outside source control under the local project `data/` directory
- Future-friendly boundaries that can be reused in a broader personal management system

## Repository structure

```text
home-inventory/
├── src/
│   └── home_inventory/
│       ├── __init__.py
│       ├── __main__.py
│       ├── config.py
│       ├── panel.py
│       ├── cli/
│       │   ├── __init__.py
│       │   ├── main.py
│       │   └── interactive.py
│       ├── core/
│       │   ├── __init__.py
│       │   └── services.py
│       └── database/
│           └── ...
├── tests/
├── data/
│   └── .gitkeep
├── .github/
├── .gitignore
├── pyproject.toml
└── README.md
```

## Local database location

The SQLite file is always local and is ignored by Git. The location is chosen in this order:

1. `$HOME_INVENTORY_DB`, if set (full path to the `.db` file).
2. `<repo>/data/home_inventory.db` when running from a source checkout (for example `pip install -e .`).
3. `~/.local/share/home-inventory/home_inventory.db` (or `$XDG_DATA_HOME/home-inventory/`) for a regular `pip install .`, so data is never written next to `site-packages`.

Run `home-inventory status` to see which path is in use.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e .[dev]
python -m home_inventory.cli.main status
```

## CLI usage

```bash
home-inventory status
home-inventory init-db
home-inventory add "USB-C Cable" --category electronics --location "desk/drawer-1" --quantity 3 --condition new
home-inventory find "USB-C"
home-inventory list
home-inventory show 1
home-inventory update 1 --quantity 5 --location "desk/drawer-2"
home-inventory remove 1
```

Run `home-inventory` without arguments in a terminal to open the interactive
mode. It includes the item list, item details and CRUD actions, plus the
read-only inventory summary. Categories and locations are item fields; they
are not separate sections. Use ↑/↓ to move, Enter to open or choose, Esc to
go back, and `q` to quit. In the item list, `a` adds an item and `/` searches;
in an item detail, `e` edits a field and `d` deletes after confirmation.
Interactive mode starts only when both stdin and stdout are terminals. With
redirected input/output, an argument-free invocation keeps printing CLI help,
and existing subcommands keep their normal behavior.

Notes on behaviour:

- `find` matches names case-insensitively and is Turkish-aware: `istanbul`, `ISTANBUL` and `İstanbul` all match each other (the dotted/dotless i family is treated as `i`). Diacritics are kept, so `sem` does not match `Şemsiye`.
- `%` and `_` in a search term are matched literally, not as wildcards.
- `update` cleans values like `add` does: text is trimmed, a blank `--condition` becomes `new`, and a blank `--category ""` or `--location ""` clears that field.
- Give the item name either positionally or with `--name`, not both (unless they are identical).

## Architecture

The project remains intentionally small and layered:

```text
CLI
 ↓
Service
 ↓
Repository
 ↓
SQLite
```

The CLI only parses arguments and prints output. The service layer validates core rules and coordinates repository actions. The repository is the only layer that executes SQLite queries.

## Testing

```bash
pip install -e .[dev]
python -m pytest -q
```

## Notes

- This project is intentionally small and explicit.
- Business logic stays out of CLI code.
- SQLite access stays behind a database boundary.
- Users and real data are not committed to source control.

## command-center panel

The inventory panel is registered as the `inventory` entry point in the
`command_center.panels` group. It shows the item and unit counts, depleted
items, and the three newest additions.

- It resolves `HOME_INVENTORY_DB` on each call.
- It opens an existing database read-only. It never creates directories, files, or tables.
- If no database exists yet, it shows a setup hint (`home-inventory init-db`).

The same `inventory` module also registers a list in the `command_center.lists`
group (`home_inventory.panel:items`): depleted items first, then the most
recently changed ones, with the quantity on the right (at most 50). It is
read-only in the same way and is empty when no database exists yet.

Pressing Enter on the panel opens the interactive mode with the same Python
interpreter that runs command-center (`python -m home_inventory`), so no PATH
entry is needed. Unlike the panel, the interactive mode and the CLI commands
may create the database when used.
