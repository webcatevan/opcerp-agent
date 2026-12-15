"""Declarative-ish helpers to normalize ERP payloads into logical tool schemas."""
from __future__ import annotations

from typing import Any


def dig(data: Any, path: str) -> Any:
    """Get nested value: 'items' or 'data.results'."""
    cur = data
    for part in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def map_item(raw: dict[str, Any], fields: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for logical, physical in fields.items():
        if "." in physical:
            out[logical] = dig(raw, physical)
        else:
            out[logical] = raw.get(physical)
    return out


def normalize_list(
    raw: Any,
    *,
    items_path: str,
    fields: dict[str, str],
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    nodes = dig(raw, items_path) if items_path else raw
    if nodes is None and isinstance(raw, list):
        nodes = raw
    if not isinstance(nodes, list):
        nodes = []
    items = [map_item(n, fields) for n in nodes if isinstance(n, dict)]
    payload = {"items": items, "row_count": len(items)}
    if extra:
        payload.update(extra)
    return payload


# Built-in maps for known ERPs (can later move to settings JSON)
OPCERP_STOCK_BY_QUERY = {
    "items_path": "items",
    "fields": {
        "sku": "sku",
        "name": "name",
        "on_hand": "on_hand_qty",
        "available": "available_qty",
        "unit": "unit",
        "item_id": "id",
    },
}
