from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from .config import resolve_database_path
from .database.readonly import open_readonly, InventoryReader


def list_items() -> dict:
    missing = {"rows": [{"text": "Envanter henüz oluşturulmadı.", "value": ""}, {"text": 'Başlamak için: home-inventory init-db', "value": ""}]}
    try:
        target = resolve_database_path()
        with closing(open_readonly(target)) as conn:
            conn.execute("BEGIN")
            reader = InventoryReader(conn)

            rows = []

            # Özet: toplam çeşit ve adet
            total_types, total_qty = reader.totals()
            rows.append({"text": f"{total_types} çeşit · {total_qty} adet", "value": ""})
            rows.append({"text": "─" * 44, "value": ""})

            # Tükenenler (quantity = 0)
            depleted_names, depleted_count = reader.depleted()
            if depleted_count:
                rows.append({"text": f"⚠ Tükenenler ({depleted_count})", "value": ""})
                for name in depleted_names[:10]:  # max 10
                    rows.append({"text": f"  {name}", "value": "0"})

            # Son eklenenler
            latest = reader.latest()
            if latest:
                rows.append({"text": "Son eklenenler", "value": ""})
                for name, qty in latest[:10]:  # max 10
                    rows.append({"text": f"  {name}", "value": f"×{qty}"})

            return {"rows": rows}
    except (FileNotFoundError, sqlite3.OperationalError):
        return missing