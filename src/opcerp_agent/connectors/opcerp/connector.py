from __future__ import annotations

from typing import Any

import httpx

from opcerp_agent.connectors.normalize import OPCERP_STOCK_BY_QUERY, normalize_list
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
        # Passthrough mode: trust token presence; ERP enforces on each call.
        return Principal(
            connector_id=self.connector_id,
            subject=f"bearer:{token[:8]}",
            display_name="opcerp-user",
            roles=["staff"],
            scopes=["inventory:read", "sales:read"],
            authorization_header=authorization_header,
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
        if tool_id.startswith("nav."):
            path = (args or {}).get("path", "/admin")
            return ToolResult(ok=True, data={"path": path}, deep_links=[{"url": path}])
        route = TOOL_ROUTES.get(tool_id)
        if not route:
            raise SpiError(SpiErrorCode.UNSUPPORTED, f"unknown tool {tool_id}")
        method, path = route
        return self._request(principal, method, path)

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
        return [
            SemanticObject("销售订单", "vw_agent_sales_orders", sensitivity="medium"),
            SemanticObject("订单行", "vw_agent_sales_order_lines", sensitivity="medium"),
            SemanticObject("库存余额", "vw_agent_inventory_balances", sensitivity="medium"),
            SemanticObject("物料", "vw_agent_items", sensitivity="low"),
            SemanticObject("客户", "vw_agent_customers", sensitivity="high"),
        ]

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
