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


def _shipping_address(it: dict[str, Any]) -> str:
    parts = [
        it.get("shipping_address_line1"),
        it.get("shipping_address_line2"),
        it.get("shipping_city"),
        it.get("shipping_state"),
        it.get("shipping_zip"),
        it.get("shipping_country"),
    ]
    return ", ".join(str(p).strip() for p in parts if p not in (None, ""))


def _normalize_shipment_row(it: dict[str, Any]) -> dict[str, Any]:
    addr = _shipping_address(it)
    return {
        "id": it.get("id"),
        "order_number": it.get("order_number") or it.get("number") or it.get("id"),
        "product_name": it.get("product_name") or "",
        "customer_name": it.get("customer_name") or it.get("company_name") or "",
        "status": it.get("status"),
        "fulfillment_status": it.get("fulfillment_status"),
        "tracking_number": it.get("tracking_number") or "",
        "shipped_at": it.get("shipped_at"),
        "shipping_city": it.get("shipping_city") or "",
        "shipping_address": addr,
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
        # SQL via ERP POST /api/v1/agent/sql/readonly（无需 Agent 持 DSN）
        self._sql_enabled = True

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
        tools.append(
            ToolDescriptor(
                "metrics.shipments_by_query",
                "按产品/订单/客户查发货信息",
                {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
            )
        )
        tools.append(
            ToolDescriptor(
                "metrics.domain_stats",
                "客户/报价/订单数量统计（API，无需 SQL 视图）",
                {"type": "object", "properties": {}},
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
        if tool_id == "metrics.shipments_by_query":
            q = (args or {}).get("q")
            if not q:
                raise SpiError(SpiErrorCode.VALIDATION_ERROR, "q required")
            matched = self._shipments_by_query(principal, str(q))
            from urllib.parse import quote

            return ToolResult(
                ok=True,
                data={"query": q, "items": matched},
                row_count=len(matched),
                deep_links=[
                    {"url": "/admin/shipping", "label": "查看发货"},
                    {
                        "url": f"/admin/orders?search={quote(str(q))}",
                        "label": "相关订单",
                    },
                ],
            )
        if tool_id == "metrics.domain_stats":
            return self._domain_stats(principal)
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

    def _shipments_by_query(self, principal: Principal, q: str) -> list[dict[str, Any]]:
        """Match orders' shipping fields by product / order number / customer / tracking."""
        q_low = str(q).lower().strip()
        q_norm = "".join(q_low.split())
        raw = self._request(
            principal, "GET", "/api/v1/sales-orders", params={"limit": 100}
        )
        matched: list[dict[str, Any]] = []
        for it in _extract_order_list(raw.data):
            if not isinstance(it, dict):
                continue
            blob = " ".join(
                str(it.get(k) or "")
                for k in (
                    "product_name",
                    "order_number",
                    "customer_name",
                    "company_name",
                    "tracking_number",
                    "shipping_city",
                )
            ).lower()
            blob_norm = "".join(blob.split())
            if q_norm in blob_norm or q_low in blob:
                matched.append(_normalize_shipment_row(it))
        return matched

    def _count_paginated(
        self,
        principal: Principal,
        path: str,
        *,
        limit: int = 100,
        max_pages: int = 50,
        params: dict[str, Any] | None = None,
    ) -> int:
        """Count list endpoint items by paging (when API has no total)."""
        total = 0
        skip = 0
        base = dict(params or {})
        for _ in range(max_pages):
            page_params = {**base, "limit": limit, "skip": skip}
            raw = self._request(principal, "GET", path, params=page_params)
            # list APIs may return bare list or {items: [...]}
            data = raw.data
            if isinstance(data, list):
                rows = data
            else:
                rows = _extract_order_list(data)
            n = len(rows)
            total += n
            if n < limit:
                break
            skip += limit
        return total

    def _domain_stats(self, principal: Principal) -> ToolResult:
        """客户 / 报价 / 订单数量 — 走 HTTP，不依赖 SQL 视图。"""
        items: list[dict[str, Any]] = []

        # 客户（admin）；无权限则标注
        try:
            cust = self._count_paginated(
                principal, "/api/v1/admin/customers/", limit=200
            )
            items.append({"domain": "客户", "cnt": cust})
        except SpiError as e:
            items.append(
                {
                    "domain": "客户",
                    "cnt": "—",
                    "status": f"不可用（{e.code.value}）",
                }
            )

        # 报价 stats（有 total，无需分页）
        try:
            qstats = self._request(principal, "GET", "/api/v1/quotes/stats")
            data = qstats.data if isinstance(qstats.data, dict) else {}
            items.append(
                {
                    "domain": "报价单",
                    "cnt": int(data.get("total") or 0),
                    "pending": data.get("pending"),
                    "approved": data.get("approved"),
                    "converted": data.get("converted"),
                }
            )
        except SpiError as e:
            items.append(
                {"domain": "报价单", "cnt": "—", "status": f"不可用（{e.code.value}）"}
            )

        # 销售订单（list 上限 100）
        try:
            orders = self._count_paginated(
                principal, "/api/v1/sales-orders", limit=100
            )
            items.append({"domain": "销售订单", "cnt": orders})
        except SpiError as e:
            items.append(
                {
                    "domain": "销售订单",
                    "cnt": "—",
                    "status": f"不可用（{e.code.value}）",
                }
            )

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
        # 仅注册 ERP 已落地的 vw_agent_*（migration 115）；完整目标见 spec/connectors/opcerp.md
        objs = [
            SemanticObject("客户", "vw_agent_customers", sensitivity="high"),
            SemanticObject("报价单", "vw_agent_quotes", sensitivity="medium"),
            SemanticObject("报价行", "vw_agent_quote_lines", sensitivity="medium"),
            SemanticObject("销售订单", "vw_agent_sales_orders", sensitivity="medium"),
            SemanticObject("订单行", "vw_agent_sales_order_lines", sensitivity="medium"),
            SemanticObject("发货记录", "vw_agent_shipments", sensitivity="medium"),
            SemanticObject("物料", "vw_agent_items", sensitivity="low"),
            SemanticObject("库存余额", "vw_agent_inventory_balances", sensitivity="medium"),
            SemanticObject("库位", "vw_agent_locations", sensitivity="low"),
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
        url = f"{self.base_url}/api/v1/agent/sql/readonly"
        try:
            r = httpx.post(
                url,
                headers=self._headers(principal),
                json={
                    "sql": sql,
                    "max_rows": max_rows,
                    "timeout_ms": timeout_ms,
                },
                timeout=max(self.timeout, (timeout_ms / 1000.0) + 5.0),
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
            raise SpiError(
                SpiErrorCode.UNSUPPORTED,
                "OPCERP agent SQL API missing (upgrade ERP / run migration 115)",
            )
        if r.status_code >= 400:
            raise SpiError(SpiErrorCode.INTERNAL, r.text[:300])
        try:
            data = r.json()
        except Exception as e:  # noqa: BLE001
            raise SpiError(SpiErrorCode.INTERNAL, f"invalid sql api response: {e}") from e
        if not isinstance(data, dict):
            raise SpiError(SpiErrorCode.INTERNAL, "invalid sql api payload")
        if not data.get("ok", False):
            raise SpiError(
                SpiErrorCode.SQL_REJECTED,
                str(data.get("error") or "sql rejected by ERP"),
            )
        rows = data.get("rows") or []
        if not isinstance(rows, list):
            rows = []
        return SqlResult(
            ok=True,
            rows=rows,
            row_count=int(data.get("row_count") or len(rows)),
            truncated=bool(data.get("truncated")),
        )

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
