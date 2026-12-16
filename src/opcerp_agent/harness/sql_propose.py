"""Core sql.propose: LLM (OpenAI-compatible) with heuristic fallback."""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from opcerp_agent.config import Settings


def _catalog_physical(catalog: list[dict[str, Any]]) -> set[str]:
    return {str(c.get("physical_name") or "") for c in catalog if c.get("physical_name")}


def heuristic_propose(
    goal: str,
    catalog: list[dict[str, Any]],
    *,
    max_limit: int = 500,
) -> dict[str, Any]:
    """Safe pattern-based SQL when no LLM; never invent unrelated business answers."""
    tables = _catalog_physical(catalog)
    low = goal.lower()
    limit = min(100, max_limit)

    def has(*names: str) -> bool:
        return any(n in tables for n in names)

    # 近 N 天按客户汇总（订单）
    if any(k in goal for k in ("按客户", "客户汇总", "销售额", "发货金额")) and has(
        "vw_agent_sales_orders", "vw_agent_shipments"
    ):
        table = (
            "vw_agent_shipments"
            if "发货" in goal and "vw_agent_shipments" in tables
            else "vw_agent_sales_orders"
        )
        if table not in tables:
            return _clarify("当前语义层没有可用于按客户汇总的订单/发货视图。")
        sql = (
            f"SELECT customer, SUM(amount) AS amount FROM {table} "
            f"WHERE order_date >= CURRENT_DATE - INTERVAL '30 days' "
            f"GROUP BY customer ORDER BY amount DESC LIMIT {limit}"
        )
        return {
            "sql": sql,
            "rationale": "heuristic: aggregate by customer last 30 days",
            "needs_clarify": False,
            "clarify_questions": [],
            "source": "heuristic",
        }

    if any(k in goal for k in ("库存", "在手", "可用")) and "vw_agent_inventory_balances" in tables:
        sql = (
            "SELECT sku, item_name, on_hand, available FROM vw_agent_inventory_balances "
            f"ORDER BY on_hand ASC LIMIT {limit}"
        )
        return {
            "sql": sql,
            "rationale": "heuristic: inventory balances",
            "needs_clarify": False,
            "clarify_questions": [],
            "source": "heuristic",
        }

    if "订单" in goal and "vw_agent_sales_orders" in tables:
        sql = (
            "SELECT customer, amount, status FROM vw_agent_sales_orders "
            f"ORDER BY order_date DESC LIMIT {limit}"
        )
        return {
            "sql": sql,
            "rationale": "heuristic: recent sales orders",
            "needs_clarify": False,
            "clarify_questions": [],
            "source": "heuristic",
        }

    return _clarify(
        "无法在无模型或无匹配规则时安全生成 SQL，请说明要查的对象、时间范围与汇总维度。"
    )


def _clarify(prompt: str) -> dict[str, Any]:
    return {
        "sql": "",
        "rationale": prompt,
        "needs_clarify": True,
        "clarify_questions": [{"id": "sql_goal", "prompt": prompt, "suggestions": []}],
        "source": "heuristic",
    }


def _parse_llm_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    if not isinstance(data, dict):
        return None
    return data


class SqlProposeService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def propose(
        self,
        goal: str,
        catalog: list[dict[str, Any]],
        *,
        prior_error: str | None = None,
        dialect: str = "postgresql",
        max_limit: int | None = None,
    ) -> dict[str, Any]:
        max_limit = max_limit or self.settings.sql_default_limit
        if self._llm_configured():
            try:
                out = self._propose_llm(
                    goal, catalog, prior_error=prior_error, dialect=dialect, max_limit=max_limit
                )
                if out:
                    out.setdefault("source", "llm")
                    return out
            except Exception:  # noqa: BLE001
                pass
        # fallback
        if prior_error:
            return _clarify(f"SQL 执行失败（{prior_error}），请换一种问法或缩小范围。")
        return heuristic_propose(goal, catalog, max_limit=max_limit)

    def _llm_configured(self) -> bool:
        return bool(self.settings.model_base_url and self.settings.model_api_key)

    def _model_name(self) -> str:
        return self.settings.model_sql or self.settings.model_planner or "gpt-4o-mini"

    def _propose_llm(
        self,
        goal: str,
        catalog: list[dict[str, Any]],
        *,
        prior_error: str | None,
        dialect: str,
        max_limit: int,
    ) -> dict[str, Any] | None:
        catalog_txt = json.dumps(catalog, ensure_ascii=False, indent=2)[:6000]
        system = (
            "你是 ERP Text2SQL 生成器。只输出 JSON，不要 Markdown。"
            "规则：仅 SELECT 或 WITH…SELECT；单语句；表名必须来自 catalog 的 physical_name；"
            f"必须 LIMIT≤{max_limit}；禁止 DDL/DML。"
            '格式：{"sql":"...","rationale":"...","needs_clarify":false,"clarify_questions":[]}'
        )
        user = {
            "goal": goal,
            "dialect": dialect,
            "max_limit": max_limit,
            "catalog": catalog,
            "prior_error": prior_error,
            "catalog_preview": catalog_txt,
        }
        url = self.settings.model_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.model_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self._model_name(),
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
            ],
        }
        with httpx.Client(timeout=30.0) as client:
            r = client.post(url, headers=headers, json=payload)
            r.raise_for_status()
            body = r.json()
        content = (
            ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        )
        data = _parse_llm_json(content)
        if not data:
            return None
        return {
            "sql": data.get("sql") or "",
            "rationale": data.get("rationale") or "",
            "needs_clarify": bool(data.get("needs_clarify")),
            "clarify_questions": data.get("clarify_questions") or [],
            "source": "llm",
        }
