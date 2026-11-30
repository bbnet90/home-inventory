from __future__ import annotations


class ItemNotFoundError(ValueError):
    """Raised when an item ID does not exist (also a ValueError for older callers)."""

    def __init__(self, item_id: int) -> None:
        super().__init__(f"Item #{item_id} not found.")
        self.item_id = item_id
