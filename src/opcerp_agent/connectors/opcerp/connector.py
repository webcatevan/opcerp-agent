from __future__ import annotations

from typing import Any

import httpx

from opcerp_agent.connectors.normalize import OPCERP_STOCK_BY_QUERY, normalize_list
from opcerp_agent.connectors.scopes import (
    filter_catalog_by_scopes,
    require_tool_scope,
    scopes_for_opcerp_account_type,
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

TOOL_ROUTES: dict[str, tuple[str, str]] = {
    "metrics.low_stock": ("GET", "/api/v1/items/low-stock"),
    "metrics.buy_list": ("GET", "/api/v1/buy-list"),
    "metrics.capacity_today": ("GET", "/api/v1/scheduling/capacity/load-balance"),
    "metrics.command_summary": ("GET", "/api/v1/command-center/summary"),
    "metrics.inventory_summary": ("GET", "/api/v1/items/stats"),
    "metrics.orders_due_today": ("GET", "/api/v1/command-center/summary"),
}


def _extract_order_list(data: Any) -> list[Any]:
    if data is None:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("items", "orders", "data", "results", "rows"):
            if isinstance(data.get(key), list):
                return data[key]
    return []


def _normalize_order_row(it: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": it.get("id"),
        "order_number": it.get("order_number") or it.get("number") or it.get("id"),
        "customer_name": it.get("customer_name") or it.get("company_name") or "",
        "status": it.get("status"),
        "total": it.get("total") or it.get("grand_total") or it.get("amount"),
        "order_date": it.get("order_date") or it.get("created_at"),
    }


def _normalize_quote_row(it: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": it.get("id"),
        "quote_number": it.get("quote_number") or it.get("number") or it.get("id"),
        "product_name": it.get("product_name") or "",
        "customer_name": it.get("customer_name") or "",
        "status": it.get("status"),
        "total_price": it.get("total_price") or it.get("total") or it.get("amount"),
        "created_at": it.get("created_at"),
    }


class OpcerpConnector:
    connector_id = "opcerp"
    capabilities = {
        "identity",
        "metrics",
        "semantic_catalog",
        "sql_readonly",
        "deep_link",
        "doc_corpus",
        "write_intent",
    }

    def __init__(self, base_url: str, *, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._sql_enabled = False  # views/DSN optional; enable when configured

    def health(self) -> HealthStatus:
        try:
            r = httpx.get(f"{self.base_url}/api/v1/health", timeout=5.0)
            if r.status_code >= 500:
                return HealthStatus(ok=False, detail=f"status {r.status_code}")
            return HealthStatus(ok=True, detail="reachable")
        except Exception as e:  # noqa: BLE001
            # soft-ok for local boot without ERP; readyz can still pass with detail
            return HealthStatus(ok=True, detail=f"probe skipped/failed: {e}")

    def identity_resolve(self, authorization_header: str | None) -> Principal:
        if not authorization_header or not authorization_header.lower().startswith("bearer "):
            raise SpiError(SpiErrorCode.UNAUTHENTICATED, "missing bearer token")
        token = authorization_header.split(" ", 1)[1].strip()
        if not token:
            raise SpiError(SpiErrorCode.UNAUTHENTICATED, "empty token")
        # Resolve via OPCERP /me — scopes from account_type (spec/security/principal-scopes.md)
        try:
            r = httpx.get(
                f"{self.base_url}/api/v1/auth/me",
                headers={"Authorization": authorization_header, "Accept": "application/json"},
                timeout=self.timeout,
            )
        except httpx.TimeoutException as e:
            raise SpiError(SpiErrorCode.UPSTREAM_TIMEOUT, str(e)) from e
        except httpx.HTTPError as e:
            raise SpiError(SpiErrorCode.UPSTREAM_UNAVAILABLE, str(e)) from e
        if r.status_code in (401, 403):
            raise SpiError(SpiErrorCode.UNAUTHENTICATED, r.text[:200])
        if r.status_code >= 400:
            raise SpiError(SpiErrorCode.UNAUTHENTICATED, f"identity failed: {r.status_code}")
        try:
            profile = r.json()
        except Exception as e:  # noqa: BLE001
            raise SpiError(SpiErrorCode.UNAUTHENTICATED, "invalid /me payload") from e
        account_type = str(profile.get("account_type") or "")
        roles, scopes = scopes_for_opcerp_account_type(account_type)
        uid = profile.get("id")
        email = profile.get("email") or ""
        name = " ".join(
            x for x in [profile.get("first_name") or "", profile.get("last_name") or ""] if x
        ).strip() or email or f"user:{uid}"
        return Principal(
            connector_id=self.connector_id,
            subject=f"opcerp:user:{uid}" if uid is not None else f"bearer:{token[:8]}",
            display_name=name,
            roles=roles,
            scopes=scopes,
            authorization_header=authorization_header,
            claims={"account_type": account_type, "email": email},
        )

    def metrics_list_tools(self) -> list[ToolDescriptor]:
        tools = [
            ToolDescriptor(tid, tid) for tid in TOOL_ROUTES
        ]
        tools.append(
            ToolDescriptor(
                "metrics.stock_by_query",
                "按关键字/SKU 查库存",
                {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
            )
        )
        tools.append(
            ToolDescriptor(
                "metrics.orders_by_customer",
                "按客户名查订单列表",
                {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
            )
        )
        tools.append(
            ToolDescriptor(
                "metrics.quotes_by_query",
                "按关键字查报价",
                {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
            )
        )
        tools.append(ToolDescriptor("nav.open_path", "打开管理端"))
        tools.append(ToolDescriptor("nav.open_entity", "实体深链"))
        return tools

    def _headers(self, principal: Principal) -> dict[str, str]:
        h = {"Accept": "application/json"}
        if principal.authorization_header:
            h["Authorization"] = principal.authorization_header
        return h

    def metrics_invoke(
        self, principal: Principal, tool_id: str, args: dict[str, Any]
    ) -> ToolResult:
        missing = require_tool_scope(principal.scopes, tool_id)
        if missing:
            raise SpiError(SpiErrorCode.FORBIDDEN, f"missing scope: {missing}")
        if tool_id == "metrics.stock_by_query":
            q = (args or {}).get("q")
            if not q:
                raise SpiError(SpiErrorCode.VALIDATION_ERROR, "q required")
            raw = self._request(principal, "GET", "/api/v1/items", params={"search": q})
            # 归一化为跨 ERP 逻辑 Schema（见 spec/data/tool-result-schemas.md）
            logical = normalize_list(
                raw.data,
                items_path=OPCERP_STOCK_BY_QUERY["items_path"],
                fields=OPCERP_STOCK_BY_QUERY["fields"],
                extra={"query": q},
            )
            return ToolResult(
                ok=raw.ok,
                data=logical,
                row_count=len(logical.get("items") or []),
                deep_links=raw.deep_links,
                error_code=raw.error_code,
                message=raw.message,
            )
        if tool_id == "metrics.orders_by_customer":
            q = (args or {}).get("q")
            if not q:
                raise SpiError(SpiErrorCode.VALIDATION_ERROR, "q required")
            matched = self._orders_by_customer(principal, str(q))
            from urllib.parse import quote

            return ToolResult(
                ok=True,
                data={"query": q, "items": matched},
                row_count=len(matched),
                deep_links=[
                    {
                        "url": f"/admin/orders?search={quote(str(q))}",
                        "label": "查看订单",
                    }
                ],
            )
        if tool_id == "metrics.quotes_by_query":
            q = (args or {}).get("q")
            if not q:
                raise SpiError(SpiErrorCode.VALIDATION_ERROR, "q required")
            raw = self._request(
                principal, "GET", "/api/v1/quotes/", params={"search": q, "limit": 50}
            )
            items = [
                _normalize_quote_row(it)
                for it in _extract_order_list(raw.data)
                if isinstance(it, dict)
            ]
            return ToolResult(
                ok=True,
                data={"query": q, "items": items},
                row_count=len(items),
                deep_links=[{"url": "/admin/quotes", "label": "查看报价"}],
            )
        if tool_id.startswith("nav."):
            path = (args or {}).get("path", "/admin")
            return ToolResult(ok=True, data={"path": path}, deep_links=[{"url": path}])
        route = TOOL_ROUTES.get(tool_id)
        if not route:
            raise SpiError(SpiErrorCode.UNSUPPORTED, f"unknown tool {tool_id}")
        method, path = route
        return self._request(principal, method, path)

    def _orders_by_customer(self, principal: Principal, q: str) -> list[dict[str, Any]]:
        """Match sales orders by customer name/email/id; optionally resolve via admin search."""
        q_low = str(q).lower().strip()
        q_norm = "".join(q_low.split())
        customer_ids: set[Any] = set()
        # Best-effort customer resolve (admin); ignore 403/404
        for path, params in (
            ("/api/v1/admin/customers/search", {"q": q, "limit": 20}),
            ("/api/v1/admin/customers/", {"search": q, "limit": 50}),
        ):
            try:
                hint = self._request(principal, "GET", path, params=params)
            except SpiError:
                continue
            for row in _extract_order_list(hint.data):
                if isinstance(row, dict) and row.get("id") is not None:
                    customer_ids.add(row.get("id"))

        raw = self._request(
            principal, "GET", "/api/v1/sales-orders", params={"limit": 100}
        )
        items = _extract_order_list(raw.data)
        matched: list[dict[str, Any]] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            blob = " ".join(
                str(it.get(k) or "")
                for k in (
                    "customer_name",
                    "customer_email",
                    "company_name",
                    "customer_number",
                    "order_number",
                )
            ).lower()
            blob_norm = "".join(blob.split())
            cid = it.get("customer_id")
            if q_norm in blob_norm or q_low in blob or (cid is not None and cid in customer_ids):
                matched.append(_normalize_order_row(it))
        return matched

    def _request(
        self,
        principal: Principal,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
    ) -> ToolResult:
        url = f"{self.base_url}{path}"
        try:
            r = httpx.request(
                method,
                url,
                headers=self._headers(principal),
                params=params,
                timeout=self.timeout,
            )
        except httpx.TimeoutException as e:
            raise SpiError(SpiErrorCode.UPSTREAM_TIMEOUT, str(e)) from e
        except httpx.HTTPError as e:
            raise SpiError(SpiErrorCode.UPSTREAM_UNAVAILABLE, str(e)) from e
        if r.status_code in (401, 403):
            raise SpiError(
                SpiErrorCode.FORBIDDEN if r.status_code == 403 else SpiErrorCode.UNAUTHENTICATED,
                r.text[:200],
            )
        if r.status_code == 404:
            raise SpiError(SpiErrorCode.UNSUPPORTED, f"endpoint missing: {path}")
        if r.status_code >= 400:
            raise SpiError(SpiErrorCode.INTERNAL, r.text[:200])
        data: Any
        try:
            data = r.json()
        except Exception:  # noqa: BLE001
            data = {"raw": r.text[:500]}
        row_count = len(data) if isinstance(data, list) else 1
        return ToolResult(ok=True, data=data, row_count=row_count)

    def semantic_catalog_list(self, principal: Principal) -> list[SemanticObject]:
        # 目标视图全集见 spec/connectors/opcerp.md；库未建视图时 Text2SQL 仍 unsupported
        objs = [
            # P0
            SemanticObject("客户", "vw_agent_customers", sensitivity="high"),
            SemanticObject("报价单", "vw_agent_quotes", sensitivity="medium"),
            SemanticObject("报价行", "vw_agent_quote_lines", sensitivity="medium"),
            SemanticObject("销售订单", "vw_agent_sales_orders", sensitivity="medium"),
            SemanticObject("订单行", "vw_agent_sales_order_lines", sensitivity="medium"),
            SemanticObject("发货记录", "vw_agent_shipments", sensitivity="medium"),
            SemanticObject("物料", "vw_agent_items", sensitivity="low"),
            SemanticObject("库存余额", "vw_agent_inventory_balances", sensitivity="medium"),
            SemanticObject("库位", "vw_agent_locations", sensitivity="low"),
            SemanticObject("采购短缺", "vw_agent_buy_list", sensitivity="medium"),
            SemanticObject("生产工单", "vw_agent_production_orders", sensitivity="medium"),
            SemanticObject("产能负荷", "vw_agent_capacity_load", sensitivity="medium"),
            SemanticObject("运营日报", "vw_agent_command_daily", sensitivity="medium"),
            # P1
            SemanticObject("报价用料", "vw_agent_quote_materials", sensitivity="medium"),
            SemanticObject("订单事件", "vw_agent_order_events", sensitivity="medium"),
            SemanticObject("运营通知", "vw_agent_notifications", sensitivity="medium"),
            SemanticObject("价格等级", "vw_agent_price_levels", sensitivity="medium"),
            SemanticObject("产品目录", "vw_agent_catalogs", sensitivity="medium"),
            SemanticObject("目录产品", "vw_agent_catalog_products", sensitivity="medium"),
            SemanticObject("供应商", "vw_agent_vendors", sensitivity="medium"),
            SemanticObject("供应商货号", "vw_agent_vendor_items", sensitivity="medium"),
            SemanticObject("采购订单", "vw_agent_purchase_orders", sensitivity="medium"),
            SemanticObject("采购订单行", "vw_agent_purchase_order_lines", sensitivity="medium"),
            SemanticObject("采购事件", "vw_agent_purchasing_events", sensitivity="medium"),
            SemanticObject("MRP 运行", "vw_agent_mrp_runs", sensitivity="medium"),
            SemanticObject("MRP 计划单", "vw_agent_planned_orders", sensitivity="medium"),
            SemanticObject("BOM", "vw_agent_boms", sensitivity="medium"),
            SemanticObject("BOM 行", "vw_agent_bom_lines", sensitivity="medium"),
            SemanticObject("物料分类", "vw_agent_item_categories", sensitivity="low"),
            SemanticObject("物料来源", "vw_agent_product_sources", sensitivity="low"),
            SemanticObject("计量单位", "vw_agent_uom", sensitivity="low"),
            SemanticObject("库存事务", "vw_agent_inventory_txns", sensitivity="medium"),
            SemanticObject("材料类型", "vw_agent_material_types", sensitivity="low"),
            SemanticObject("材料库存", "vw_agent_material_inventory", sensitivity="medium"),
            SemanticObject("材料卷盘", "vw_agent_material_spools", sensitivity="medium"),
            # P2
            SemanticObject("生产工序", "vw_agent_wo_operations", sensitivity="medium"),
            SemanticObject("工单物料", "vw_agent_wo_materials", sensitivity="medium"),
            SemanticObject("工作中心", "vw_agent_work_centers", sensitivity="low"),
            SemanticObject("工艺路线", "vw_agent_routings", sensitivity="low"),
            SemanticObject("工艺工序", "vw_agent_routing_operations", sensitivity="low"),
            SemanticObject("工序类型", "vw_agent_operation_types", sensitivity="low"),
            SemanticObject("资源", "vw_agent_resources", sensitivity="low"),
            SemanticObject("打印机", "vw_agent_printers", sensitivity="low"),
            SemanticObject("打印任务", "vw_agent_print_jobs", sensitivity="medium"),
            SemanticObject("设备台账", "vw_agent_equipment", sensitivity="low"),
            SemanticObject("维护记录", "vw_agent_maintenance_logs", sensitivity="medium"),
            SemanticObject("维护窗口", "vw_agent_maintenance_windows", sensitivity="medium"),
            SemanticObject("质检单", "vw_agent_qc_inspections", sensitivity="medium"),
            SemanticObject("质量计划", "vw_agent_quality_plans", sensitivity="low"),
            SemanticObject("序列号", "vw_agent_serial_numbers", sensitivity="medium"),
            SemanticObject("物料批次", "vw_agent_material_lots", sensitivity="medium"),
            SemanticObject("批次消耗", "vw_agent_lot_consumptions", sensitivity="medium"),
            SemanticObject("报废记录", "vw_agent_scrap_records", sensitivity="medium"),
            SemanticObject("报废原因", "vw_agent_scrap_reasons", sensitivity="low"),
            SemanticObject("短交关闭", "vw_agent_close_short", sensitivity="medium"),
            SemanticObject("发票", "vw_agent_invoices", sensitivity="high"),
            SemanticObject("发票行", "vw_agent_invoice_lines", sensitivity="high"),
            SemanticObject("收款", "vw_agent_payments", sensitivity="high"),
            SemanticObject("会计科目", "vw_agent_gl_accounts", sensitivity="high"),
            SemanticObject("会计期间", "vw_agent_gl_periods", sensitivity="high"),
            SemanticObject("会计凭证", "vw_agent_gl_journals", sensitivity="high"),
            SemanticObject("会计分录", "vw_agent_gl_journal_lines", sensitivity="high"),
            SemanticObject("税率", "vw_agent_tax_rates", sensitivity="medium"),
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
        if not self._sql_enabled:
            raise SpiError(SpiErrorCode.UNSUPPORTED, "OPCERP SQL views/DSN not configured")
        raise SpiError(SpiErrorCode.UNSUPPORTED, "SQL execution not wired")

    def deep_link_resolve(
        self, principal: Principal, entity_type: str, entity_id: str
    ) -> dict[str, str]:
        mapping = {
            "buy_list": "/admin/purchasing?tab=buy-list",
            "capacity": "/admin/production?view=capacity",
            "production": "/admin/production",
            "item": f"/admin/items?sku={entity_id}",
            "sales_order": f"/admin/orders/{entity_id}" if entity_id else "/admin/orders",
            "order": f"/admin/orders/{entity_id}" if entity_id else "/admin/orders",
            "orders": "/admin/orders",
        }
        return {"url": mapping.get(entity_type, f"/admin/{entity_type}/{entity_id}")}

    def doc_corpus_search(
        self, principal: Principal, query: str, top_k: int = 5
    ) -> list[DocHit]:
        # Placeholder corpus until RAG index is wired
        return [
            DocHit(
                "opcerp-docs",
                "OPCERP 文档",
                f"关于「{query}」请参阅 OPCERP 运营手册与系统帮助。",
                f"{self.base_url}/docs",
                0.5,
            )
        ][:top_k]

    def write_intent_guide(self, principal: Principal, intent_text: str) -> dict[str, Any]:
        return {
            "message": (
                "我无法在对话里直接执行写操作。"
                "请到 OPCERP 中确认后提交（可能需要审批）。"
            ),
            "deep_links": [{"url": "/admin", "label": "打开 OPCERP"}],
        }
