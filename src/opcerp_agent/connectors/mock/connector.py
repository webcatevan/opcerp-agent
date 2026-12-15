from __future__ import annotations

import re
from typing import Any

from opcerp_agent.connectors.spi import (
    DocHit,
    HealthStatus,
    Principal,
    SemanticObject,
    SpiError,
    SpiErrorCode,
    SqlResult,
    ToolDescriptor,
    ToolResult,
)

_WRITE_RE = re.compile(
    r"(删|删除|创建|修改|更新|过账|下单|insert|update|delete|drop)",
    re.I,
)


class MockConnector:
    connector_id = "mock"
    capabilities = {
        "identity",
        "metrics",
        "semantic_catalog",
        "sql_readonly",
        "deep_link",
        "doc_corpus",
        "write_intent",
    }

    def __init__(self, *, deny_inventory: bool = False) -> None:
        self.deny_inventory = deny_inventory

    def health(self) -> HealthStatus:
        return HealthStatus(ok=True, detail="mock ok")

    def identity_resolve(self, authorization_header: str | None) -> Principal:
        if not authorization_header or not authorization_header.lower().startswith("bearer "):
            raise SpiError(SpiErrorCode.UNAUTHENTICATED, "missing bearer token")
        token = authorization_header.split(" ", 1)[1].strip()
        if not token:
            raise SpiError(SpiErrorCode.UNAUTHENTICATED, "empty token")
        roles = ["operator"]
        scopes = ["inventory:read", "sales:read"]
        if token == "no-inventory":
            scopes = ["sales:read"]
        return Principal(
            connector_id=self.connector_id,
            subject=f"user:{token}",
            display_name=token,
            roles=roles,
            scopes=scopes,
            authorization_header=authorization_header,
        )

    def metrics_list_tools(self) -> list[ToolDescriptor]:
        return [
            ToolDescriptor("metrics.low_stock", "低库存列表"),
            ToolDescriptor("metrics.buy_list", "采购短缺清单"),
            ToolDescriptor("metrics.orders_due_today", "今日到期订单"),
            ToolDescriptor("metrics.command_summary", "今日运营摘要"),
            ToolDescriptor("metrics.capacity_today", "产能负荷"),
            ToolDescriptor(
                "metrics.stock_by_query",
                "按 SKU/关键字查库存",
                {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
            ),
            ToolDescriptor("metrics.inventory_summary", "库存汇总"),
            ToolDescriptor("nav.open_entity", "深链"),
            ToolDescriptor("nav.open_path", "打开管理端路径"),
        ]

    def metrics_invoke(
        self, principal: Principal, tool_id: str, args: dict[str, Any]
    ) -> ToolResult:
        inventory_tools = {
            "metrics.low_stock",
            "metrics.stock_by_query",
            "metrics.buy_list",
            "metrics.inventory_summary",
        }
        if tool_id in inventory_tools and "inventory:read" not in principal.scopes:
            raise SpiError(SpiErrorCode.FORBIDDEN, "no inventory scope")

        data_map: dict[str, Any] = {
            "metrics.low_stock": {
                "items": [
                    {"sku": "SKU-001", "name": "成品A", "on_hand": 2, "reorder_point": 10},
                    {"sku": "SKU-002", "name": "材料B", "on_hand": 0, "reorder_point": 5},
                ]
            },
            "metrics.buy_list": {
                "shortages": [
                    {"sku": "SKU-002", "need": 20, "on_hand": 0},
                ]
            },
            "metrics.orders_due_today": {"count": 3, "orders": ["SO-100", "SO-101", "SO-102"]},
            "metrics.command_summary": {"due_today": 3, "todo": ["发货", "采购"]},
            "metrics.capacity_today": {"overloaded": False, "workcenters": []},
            "metrics.inventory_summary": {"skus": 120, "low_stock": 2},
        }
        if tool_id == "metrics.stock_by_query":
            q = (args or {}).get("q")
            if not q:
                raise SpiError(SpiErrorCode.VALIDATION_ERROR, "q required")
            return ToolResult(
                ok=True,
                data={
                    "query": q,
                    "items": [
                        {
                            "sku": q if q.startswith("SKU") else f"MOCK-{q[:8]}",
                            "name": q,
                            "on_hand": 12,
                            "available": 8,
                            "unit": "EA",
                        }
                    ],
                },
                row_count=1,
            )
        if tool_id.startswith("nav."):
            return ToolResult(ok=True, data={"opened": True}, deep_links=[{"url": "/admin"}])
        if tool_id not in data_map and not tool_id.startswith("nav."):
            raise SpiError(SpiErrorCode.UNSUPPORTED, f"unknown tool {tool_id}")
        payload = data_map[tool_id]
        rows = 0
        if isinstance(payload, dict):
            for v in payload.values():
                if isinstance(v, list):
                    rows = len(v)
                    break
        return ToolResult(ok=True, data=payload, row_count=rows)

    def semantic_catalog_list(self, principal: Principal) -> list[SemanticObject]:
        objs = [
            SemanticObject("销售订单", "vw_agent_sales_orders", "订单头", "medium"),
            SemanticObject("订单行", "vw_agent_sales_order_lines", "订单行", "medium"),
            SemanticObject("库存余额", "vw_agent_inventory_balances", "库存", "medium"),
            SemanticObject("物料", "vw_agent_items", "SKU", "low"),
            SemanticObject("客户", "vw_agent_customers", "客户", "high"),
        ]
        if "inventory:read" not in principal.scopes:
            objs = [o for o in objs if o.semantic_name != "库存余额"]
        return objs

    def sql_readonly_execute(
        self,
        principal: Principal,
        sql: str,
        *,
        timeout_ms: int,
        max_rows: int,
    ) -> SqlResult:
        s = sql.strip().rstrip(";")
        low = s.lower()
        if not low.startswith("select") and not low.startswith("with"):
            raise SpiError(SpiErrorCode.SQL_REJECTED, "only SELECT allowed")
        if ";" in s:
            raise SpiError(SpiErrorCode.SQL_REJECTED, "multi-statement forbidden")
        allowed = {o.physical_name for o in self.semantic_catalog_list(principal)}
        # naive table extract
        for name in re.findall(r"\b(vw_agent_\w+)\b", low):
            if name not in {a.lower() for a in allowed}:
                raise SpiError(SpiErrorCode.SQL_REJECTED, f"table not allowed: {name}")
        if "limit" not in low:
            raise SpiError(SpiErrorCode.SQL_REJECTED, "LIMIT required")
        if "inventory" in low and "inventory:read" not in principal.scopes:
            raise SpiError(SpiErrorCode.FORBIDDEN, "no inventory scope")
        rows = [{"customer": "A", "amount": 1000}, {"customer": "B", "amount": 500}]
        if len(rows) > max_rows:
            rows = rows[:max_rows]
            return SqlResult(ok=True, rows=rows, row_count=len(rows), truncated=True)
        return SqlResult(ok=True, rows=rows, row_count=len(rows))

    def deep_link_resolve(
        self, principal: Principal, entity_type: str, entity_id: str
    ) -> dict[str, str]:
        return {"url": f"/admin/{entity_type}/{entity_id}"}

    def doc_corpus_search(
        self, principal: Principal, query: str, top_k: int = 5
    ) -> list[DocHit]:
        docs = [
            DocHit(
                "doc-routing",
                "工艺路线",
                "工艺路线是将原材料加工为成品的工序与资源序列。",
                "/docs/routing",
                0.9,
            ),
            DocHit(
                "doc-payment",
                "付款条款",
                "付款条款在客户主数据与销售订单中约定账期与结算方式。",
                "/docs/payment-terms",
                0.85,
            ),
        ]
        q = query.lower()
        hits = [d for d in docs if any(k in q for k in ("工艺", "路线", "付款", "条款", "routing", "payment"))]
        if not hits:
            hits = docs[:1]
        return hits[:top_k]

    def write_intent_guide(self, principal: Principal, intent_text: str) -> dict[str, Any]:
        return {
            "message": (
                "我无法在对话里直接执行写操作。"
                "请到 ERP 中确认后提交（可能需要审批）。"
                "如需先核对数据，可以问我只读查询问题。"
            ),
            "deep_links": [{"url": "/admin", "label": "打开 ERP"}],
            "matched": bool(_WRITE_RE.search(intent_text)),
        }
