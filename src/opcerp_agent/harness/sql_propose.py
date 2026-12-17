"""Core sql.propose: LLM (OpenAI-compatible) with heuristic fallback."""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from opcerp_agent.config import Settings

logger = logging.getLogger(__name__)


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

    # 客户 + 报价 + 订单 多对象统计（须先于单表「订单」兜底）
    if (
        "客户" in goal
        and ("报价" in goal or "订单" in goal)
        and any(k in goal for k in ("统计", "汇总", "报表", "全部"))
    ):
        from opcerp_agent.harness.router import extract_customer_query

        named = extract_customer_query(goal)
        parts: list[str] = []
        if named:
            # 指定客户：只统计该客户的报价/订单（不计入全量客户数）
            lit = named.replace("'", "''")
            if "报价" in goal and "vw_agent_quotes" in tables:
                parts.append(
                    "SELECT '报价单' AS domain, COUNT(*)::bigint AS cnt "
                    f"FROM vw_agent_quotes WHERE customer_name ILIKE '%{lit}%'"
                )
            if "订单" in goal and "vw_agent_sales_orders" in tables:
                parts.append(
                    "SELECT '销售订单' AS domain, COUNT(*)::bigint AS cnt "
                    f"FROM vw_agent_sales_orders WHERE customer_name ILIKE '%{lit}%'"
                )
            if parts:
                sql = " UNION ALL ".join(parts) + f" LIMIT {limit}"
                return {
                    "sql": sql,
                    "rationale": f"heuristic: quote/order counts for customer {named}",
                    "needs_clarify": False,
                    "clarify_questions": [],
                    "source": "heuristic",
                }
        else:
            if "vw_agent_customers" in tables:
                parts.append(
                    "SELECT '客户' AS domain, COUNT(*)::bigint AS cnt FROM vw_agent_customers"
                )
            if "vw_agent_quotes" in tables:
                parts.append(
                    "SELECT '报价单' AS domain, COUNT(*)::bigint AS cnt FROM vw_agent_quotes"
                )
            if "vw_agent_sales_orders" in tables:
                parts.append(
                    "SELECT '销售订单' AS domain, COUNT(*)::bigint AS cnt FROM vw_agent_sales_orders"
                )
            if parts:
                sql = " UNION ALL ".join(parts) + f" LIMIT {limit}"
                return {
                    "sql": sql,
                    "rationale": "heuristic: multi-domain counts for customer/quote/order",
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


def _slim_catalog(goal: str, catalog: list[dict[str, Any]], *, max_items: int = 24) -> list[dict[str, str]]:
    """Shrink catalog for LLM: prefer goal-related objects, compact fields only."""
    keywords = []
    mapping = [
        (("客户",), ("客户",)),
        (("报价",), ("报价单", "报价行", "报价用料")),
        (("订单", "销售"), ("销售订单", "订单行", "订单事件")),
        (("发货",), ("发货记录",)),
        (("库存", "物料"), ("物料", "库存余额", "库位", "库存事务")),
        (("采购",), ("供应商", "采购订单", "采购订单行", "采购短缺")),
        (("发票", "财务", "收款"), ("发票", "发票行", "收款", "会计科目")),
        (("生产", "工单"), ("生产工单", "生产工序", "产能负荷")),
    ]
    for needles, names in mapping:
        if any(n in goal for n in needles):
            keywords.extend(names)
    slim: list[dict[str, str]] = []
    for c in catalog:
        name = str(c.get("semantic_name") or "")
        phys = str(c.get("physical_name") or "")
        if not phys:
            continue
        if keywords and name not in keywords and not any(k in name for k in keywords):
            continue
        slim.append(
            {
                "semantic_name": name,
                "physical_name": phys,
                "sensitivity": str(c.get("sensitivity") or ""),
            }
        )
    if not slim:
        slim = [
            {
                "semantic_name": str(c.get("semantic_name") or ""),
                "physical_name": str(c.get("physical_name") or ""),
                "sensitivity": str(c.get("sensitivity") or ""),
            }
            for c in catalog
            if c.get("physical_name")
        ]
    return slim[:max_items]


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
        has_endpoint = bool((self.settings.model_base_url or "").strip())
        has_key = bool((self.settings.model_api_key or "").strip())
        model = self._model_name()

        # 已知统计句式：先启发式（秒级），避免等模型 30–90s 把整轮 BFF 拖垮
        if not prior_error:
            quick = heuristic_propose(goal, catalog, max_limit=max_limit)
            if not quick.get("needs_clarify"):
                return quick

        # 有 Key/URL 但没填模型名：不要静默掉进启发式，直接说明原因
        if (has_endpoint or has_key) and not model:
            return _clarify(
                "已配置 API，但未填写模型名。请到 Agent 设置填写 sql_propose 或 planner"
                "（DeepSeek 示例：deepseek-v4-pro / deepseek-flash），保存后再试。"
            )

        if has_endpoint and has_key and model:
            try:
                out = self._propose_llm(
                    goal,
                    catalog,
                    prior_error=prior_error,
                    dialect=dialect,
                    max_limit=max_limit,
                    model=model,
                )
                if out:
                    out.setdefault("source", "llm")
                    return out
                return _clarify(
                    f"模型 {model} 返回无法解析为 SQL JSON，请重试或换一种问法。"
                )
            except httpx.TimeoutException:
                logger.warning("sql.propose LLM timeout model=%s", model)
                # 超时：先尝试启发式，避免整轮卡死
                fb = heuristic_propose(goal, catalog, max_limit=max_limit)
                if not fb.get("needs_clarify"):
                    fb["rationale"] = (
                        f"模型超时（>{getattr(self.settings, 'model_timeout_s', 90)}s），"
                        f"已用启发式 SQL。{fb.get('rationale') or ''}"
                    ).strip()
                    fb["source"] = "heuristic_after_timeout"
                    return fb
                return _clarify(
                    f"模型调用超时（{model}，>{getattr(self.settings, 'model_timeout_s', 90)}s）。"
                    "请稍后重试，或把问题拆成「客户数 / 报价数 / 订单数」分别查询。"
                )
            except httpx.HTTPStatusError as e:
                detail = (e.response.text or "")[:240]
                logger.warning("sql.propose LLM HTTP %s: %s", e.response.status_code, detail)
                return _clarify(
                    f"模型调用失败 HTTP {e.response.status_code}（{model}）：{detail}"
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("sql.propose LLM error: %s", e)
                return _clarify(f"模型调用失败：{str(e)[:200]}")

        # fallback：完全未配置模型时才用启发式
        if prior_error:
            return _clarify(f"SQL 执行失败（{prior_error}），请换一种问法或缩小范围。")
        return heuristic_propose(goal, catalog, max_limit=max_limit)

    def _model_name(self) -> str:
        # 必须用设置里的供应商模型 id；禁止默认 gpt-4o-mini（DeepSeek 等会 400）
        return (self.settings.model_sql or self.settings.model_planner or "").strip()

    def _chat_completions_url(self) -> str:
        base = (self.settings.model_base_url or "").rstrip("/")
        # DeepSeek / 部分网关只写到根域名时自动补 /v1
        if base.endswith("/v1"):
            return base + "/chat/completions"
        if "deepseek.com" in base and not base.endswith("/v1"):
            return base + "/v1/chat/completions"
        return base + "/chat/completions"

    def _propose_llm(
        self,
        goal: str,
        catalog: list[dict[str, Any]],
        *,
        prior_error: str | None,
        dialect: str,
        max_limit: int,
        model: str,
    ) -> dict[str, Any] | None:
        slim = _slim_catalog(goal, catalog)
        system = (
            "你是 ERP Text2SQL 生成器。只输出 JSON，不要 Markdown。"
            "规则：仅 SELECT 或 WITH…SELECT；单语句；表名必须来自 catalog 的 physical_name；"
            f"必须 LIMIT≤{max_limit}；禁止 DDL/DML。"
            "多对象统计可用 UNION ALL 分域 COUNT。"
            '格式：{"sql":"...","rationale":"...","needs_clarify":false,"clarify_questions":[]}'
        )
        user = {
            "goal": goal,
            "dialect": dialect,
            "max_limit": max_limit,
            "catalog": slim,
            "prior_error": prior_error,
        }
        url = self._chat_completions_url()
        headers = {
            "Authorization": f"Bearer {self.settings.model_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
            ],
        }
        timeout_s = float(getattr(self.settings, "model_timeout_s", 90.0) or 90.0)
        timeout = httpx.Timeout(timeout_s, connect=15.0)
        with httpx.Client(timeout=timeout) as client:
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
