from __future__ import annotations

import re
from typing import Any

from opcerp_agent.connectors.scopes import (
    ALL_BUSINESS,
    CUSTOMERS_READ,
    DOCS_READ,
    INVENTORY_READ,
    PRODUCTION_READ,
    PURCHASING_READ,
    QUALITY_READ,
    SALES_READ,
    filter_catalog_by_scopes,
    require_tool_scope,
)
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
        scopes = [
            INVENTORY_READ,
            SALES_READ,
            PURCHASING_READ,
            PRODUCTION_READ,
            QUALITY_READ,
            DOCS_READ,
        ]
        if token == "no-inventory":
            scopes = [
                SALES_READ,
                PURCHASING_READ,
                PRODUCTION_READ,
                QUALITY_READ,
                DOCS_READ,
            ]
            roles = ["operator"]
        elif token == "admin":
            roles = ["admin"]
            scopes = list(ALL_BUSINESS)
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
            ToolDescriptor(
                "metrics.orders_by_customer",
                "按客户名查订单列表",
                {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
            ),
            ToolDescriptor(
                "metrics.quotes_by_query",
                "按关键字查报价",
                {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
            ),
            ToolDescriptor(
                "metrics.shipments_by_query",
                "按产品/订单查发货",
                {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
            ),
            ToolDescriptor(
                "metrics.domain_stats",
                "客户/报价/订单数量统计",
                {"type": "object", "properties": {}},
            ),
            ToolDescriptor("metrics.inventory_summary", "库存汇总"),
            ToolDescriptor("nav.open_entity", "深链"),
            ToolDescriptor("nav.open_path", "打开管理端路径"),
        ]

    def metrics_invoke(
        self, principal: Principal, tool_id: str, args: dict[str, Any]
    ) -> ToolResult:
        missing = require_tool_scope(principal.scopes, tool_id)
        if missing:
            raise SpiError(SpiErrorCode.FORBIDDEN, f"missing scope: {missing}")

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
        if tool_id == "metrics.orders_by_customer":
            q = (args or {}).get("q")
            if not q:
                raise SpiError(SpiErrorCode.VALIDATION_ERROR, "q required")
            items = [
                {
                    "id": 101,
                    "order_number": "SO-1001",
                    "customer_name": q,
                    "status": "confirmed",
                    "total": 1280.0,
                    "order_date": "2026-12-01",
                },
                {
                    "id": 102,
                    "order_number": "SO-1002",
                    "customer_name": q,
                    "status": "draft",
                    "total": 560.0,
                    "order_date": "2026-12-10",
                },
            ]
            return ToolResult(
                ok=True,
                data={"query": q, "items": items},
                row_count=len(items),
                deep_links=[
                    {"url": f"/admin/orders?search={q}", "label": "查看订单"},
                ],
            )
        if tool_id == "metrics.quotes_by_query":
            q = (args or {}).get("q")
            if not q:
                raise SpiError(SpiErrorCode.VALIDATION_ERROR, "q required")
            items = [
                {
                    "id": 11,
                    "quote_number": "Q-1001",
                    "product_name": q,
                    "customer_name": "演示客户",
                    "status": "draft",
                    "total_price": 998.0,
                }
            ]
            return ToolResult(
                ok=True,
                data={"query": q, "items": items},
                row_count=len(items),
                deep_links=[{"url": "/admin/quotes", "label": "查看报价"}],
            )
        if tool_id == "metrics.shipments_by_query":
            q = (args or {}).get("q")
            if not q:
                raise SpiError(SpiErrorCode.VALIDATION_ERROR, "q required")
            items = [
                {
                    "id": 201,
                    "order_number": "SO-2001",
                    "product_name": q,
                    "customer_name": "演示客户",
                    "status": "shipped",
                    "fulfillment_status": "shipped",
                    "tracking_number": "SF1234567890",
                    "shipped_at": "2026-12-15",
                    "shipping_city": "上海",
                    "shipping_address": "上海市浦东新区演示路 1 号",
                }
            ]
            return ToolResult(
                ok=True,
                data={"query": q, "items": items},
                row_count=len(items),
                deep_links=[
                    {"url": "/admin/shipping", "label": "查看发货"},
                    {"url": f"/admin/orders?search={q}", "label": "相关订单"},
                ],
            )
        if tool_id == "metrics.domain_stats":
            items = [
                {"domain": "客户", "cnt": 12},
                {
                    "domain": "报价单",
                    "cnt": 34,
                    "pending": 5,
                    "approved": 10,
                    "converted": 8,
                },
                {"domain": "销售订单", "cnt": 21},
            ]
            return ToolResult(
                ok=True,
                data={"query": "客户/报价/订单统计", "items": items},
                row_count=len(items),
                deep_links=[
                    {"url": "/admin/customers", "label": "客户"},
                    {"url": "/admin/quotes", "label": "报价"},
                    {"url": "/admin/orders", "label": "订单"},
                ],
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
        # 覆盖各 scope 域的代表性对象（完整映射见 spec/connectors/opcerp.md）
        objs = [
            SemanticObject("客户", "vw_agent_customers", "客户", "high"),
            SemanticObject("报价单", "vw_agent_quotes", "报价头", "medium"),
            SemanticObject("销售订单", "vw_agent_sales_orders", "订单头", "medium"),
            SemanticObject("订单行", "vw_agent_sales_order_lines", "订单行", "medium"),
            SemanticObject("发货记录", "vw_agent_shipments", "发货", "medium"),
            SemanticObject("运营通知", "vw_agent_notifications", "通知", "medium"),
            SemanticObject("库存余额", "vw_agent_inventory_balances", "库存", "medium"),
            SemanticObject("物料", "vw_agent_items", "SKU", "low"),
            SemanticObject("BOM", "vw_agent_boms", "BOM", "medium"),
            SemanticObject("采购短缺", "vw_agent_buy_list", "Buy List", "medium"),
            SemanticObject("供应商", "vw_agent_vendors", "供应商", "medium"),
            SemanticObject("采购订单", "vw_agent_purchase_orders", "PO", "medium"),
            SemanticObject("MRP 计划单", "vw_agent_planned_orders", "计划单", "medium"),
            SemanticObject("生产工单", "vw_agent_production_orders", "工单", "medium"),
            SemanticObject("工作中心", "vw_agent_work_centers", "工作中心", "low"),
            SemanticObject("打印机", "vw_agent_printers", "打印机", "low"),
            SemanticObject("质检单", "vw_agent_qc_inspections", "质检", "medium"),
            SemanticObject("序列号", "vw_agent_serial_numbers", "序列号", "medium"),
            SemanticObject("发票", "vw_agent_invoices", "发票", "high"),
            SemanticObject("收款", "vw_agent_payments", "收款", "high"),
            SemanticObject("会计科目", "vw_agent_gl_accounts", "科目", "high"),
        ]
        return filter_catalog_by_scopes(objs, principal.scopes)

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
