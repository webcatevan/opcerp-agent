"""Unified plain-text formatting for logical tool results (no per-tool branches)."""
from __future__ import annotations

from typing import Any


# 逻辑字段 → 展示标签（未列出的字段用原 key）
FIELD_LABELS: dict[str, str] = {
    "sku": "SKU",
    "name": "名称",
    "item_name": "名称",
    "product_name": "产品",
    "customer_name": "客户",
    "customer_email": "邮箱",
    "order_number": "订单",
    "quote_number": "报价单",
    "status": "状态",
    "fulfillment_status": "履约状态",
    "tracking_number": "运单号",
    "shipped_at": "发货时间",
    "shipping_city": "收货城市",
    "shipping_address": "收货地址",
    "on_hand": "在手",
    "available": "可用",
    "unit": "单位",
    "total": "金额",
    "total_price": "金额",
    "amount": "金额",
    "order_date": "日期",
    "created_at": "日期",
    "quantity": "数量",
    "reorder_point": "再订货点",
    "need": "需求",
    "count": "数量",
    "domain": "对象",
    "cnt": "数量",
    "pending": "待审",
    "approved": "已批",
    "converted": "已转单",
}

# 列表项标题优先键（有则单独作标题行，其余作字段）
TITLE_KEYS = (
    "name",
    "item_name",
    "product_name",
    "order_number",
    "quote_number",
    "domain",
    "sku",
    "title",
    "id",
)

# 不展示的内部键
SKIP_KEYS = frozenset(
    {
        "id",
        "item_id",
        "customer_id",
        "product_id",
        "query",
        "row_count",
        "deep_links",
        "raw",
    }
)

LIST_KEYS = ("items", "rows", "results", "data", "orders", "shortages")


def format_tool_answer(
    tool: str,
    args: dict[str, Any] | None,
    data: Any,
    *,
    goal: str | None = None,
    max_items: int = 30,
) -> str:
    """
    统一渲染逻辑 ToolResult.data。
    约定优先形状：{ query?, items:[{...}] }；也兼容 list / 标量 dict / SQL rows。
    """
    args = args or {}
    q = (
        args.get("q")
        or (data.get("query") if isinstance(data, dict) else None)
        or goal
        or ""
    )
    q = str(q).strip()

    items = coerce_records(data)
    if items is not None:
        if not items:
            return f"未找到与「{q}」相关的结果。" if q else "未找到相关结果。"
        title = _list_title(tool, q, len(items))
        blocks = [title, ""]
        for i, row in enumerate(items[:max_items]):
            if not isinstance(row, dict):
                if i:
                    blocks.append("────────")
                blocks.append(str(row))
                continue
            if i:
                blocks.append("────────")
            blocks.extend(_format_record(row))
        if len(items) > max_items:
            blocks.append("")
            blocks.append(f"…另有 {len(items) - max_items} 条未展示")
        return "\n".join(blocks)

    if isinstance(data, dict) and data:
        # 标量摘要（如 command_summary / low_stock 空壳）
        lines = []
        if q:
            lines.append(f"查询「{q}」")
            lines.append("")
        lines.extend(_format_record(data, include_nested=False))
        if len(lines) <= (2 if q else 0):
            return f"查询完成，无明细数据。"
        return "\n".join(lines)

    if data is None or data == "":
        return f"未找到与「{q}」相关的结果。" if q else "未找到相关结果。"
    return str(data)


def coerce_records(data: Any) -> list[Any] | None:
    """若 data 表示记录列表则返回 list，否则 None（走标量路径）。"""
    if data is None:
        return None
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in LIST_KEYS:
            val = data.get(key)
            if isinstance(val, list):
                return val
        # 单条业务行
        if any(k in data for k in TITLE_KEYS) and not any(
            isinstance(data.get(k), (dict, list)) for k in data if k not in SKIP_KEYS
        ):
            # 若几乎都是标量且有标题字段，当作单条列表
            scalars = [
                k
                for k, v in data.items()
                if k not in SKIP_KEYS and not isinstance(v, (dict, list))
            ]
            if len(scalars) >= 2:
                return [data]
    return None


def _list_title(tool: str, q: str, n: int) -> str:
    if tool == "metrics.domain_stats":
        return "客户 / 报价 / 订单统计"
    short = tool.split(".")[-1] if tool else "结果"
    if q:
        return f"查询「{q}」，共 {n} 条"
    return f"{short}，共 {n} 条"


def _format_record(row: dict[str, Any], *, include_nested: bool = True) -> list[str]:
    lines: list[str] = []
    title = None
    for k in TITLE_KEYS:
        if k in row and row[k] is not None and str(row[k]).strip() != "":
            # id 仅当没有更好标题时使用
            if k == "id" and any(
                row.get(x) not in (None, "") for x in TITLE_KEYS if x != "id"
            ):
                continue
            title = str(row[k])
            title_key = k
            break
    else:
        title_key = None

    if title:
        lines.append(title)

    unit_suffix = ""
    if row.get("unit") not in (None, ""):
        unit_suffix = f" {_format_unit(row.get('unit'))}"

    for k, v in row.items():
        if k in SKIP_KEYS or k == title_key:
            continue
        if k == "unit":
            # 单位并入数量行，不单独展示
            continue
        if v is None or v == "":
            continue
        if isinstance(v, (dict, list)):
            if not include_nested:
                continue
            continue
        label = FIELD_LABELS.get(k, k)
        rendered = _format_value(k, v)
        if k in ("on_hand", "available", "quantity", "need") and unit_suffix:
            rendered = f"{rendered}{unit_suffix}".rstrip()
        lines.append(f"{label}    {rendered}")
    return lines or ["—"]


def _format_unit(unit: Any) -> str:
    u = str(unit).strip()
    mapping = {
        "EA": "件",
        "ea": "件",
        "PCS": "件",
        "pcs": "件",
        "PC": "件",
        "pc": "件",
        "KG": "千克",
        "kg": "千克",
        "G": "克",
        "g": "克",
        "SET": "套",
        "set": "套",
    }
    return mapping.get(u, u)


def _format_value(key: str, value: Any) -> str:
    if key in ("on_hand", "available", "quantity", "need", "count", "reorder_point"):
        try:
            n = float(value)
            if n.is_integer():
                return str(int(n))
            return str(n)
        except (TypeError, ValueError):
            return str(value)
    if key == "unit":
        return _format_unit(value)
    return str(value)
