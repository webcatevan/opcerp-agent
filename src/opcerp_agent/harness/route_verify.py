"""Workflow step: rule router decision → LLM verify / override."""
from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from opcerp_agent.config import Settings
from opcerp_agent.harness.llm_http import (
    chat_completion,
    llm_ready,
    parse_json_object,
    resolve_chat_model,
)
from opcerp_agent.harness.router import RouteDecision

logger = logging.getLogger(__name__)

ALLOWED_PATHS = frozenset({"api", "text2sql", "sandbox", "rag", "plan", "clarify"})
# 写意图 / 拒绝探索：规则优先，不做 LLM 推翻（防写放大）
SKIP_VERIFY_PATHS = frozenset({"reject_write", "write_intent"})


def verify_route_decision(
    settings: Settings,
    message: str,
    decision: RouteDecision,
    *,
    allowed_tools: list[str] | None = None,
) -> tuple[RouteDecision, dict[str, Any]]:
    """
    规则路径建议 → 大模型校验。
    返回 (最终决策, 校验元数据)。未配置模型或跳过时保持原决策。
    """
    meta: dict[str, Any] = {
        "enabled": bool(getattr(settings, "route_llm_verify", True)),
        "skipped": False,
        "confirmed": None,
        "overridden": False,
        "rule_path": decision.path,
        "rule_tool": decision.api_tool_hint,
        "rule_reason": decision.reason,
        "final_path": decision.path,
        "final_tool": decision.api_tool_hint,
        "llm_reason": "",
        "error": None,
    }

    if not meta["enabled"]:
        meta["skipped"] = True
        meta["llm_reason"] = "route_llm_verify=false"
        return decision, meta

    if decision.path in SKIP_VERIFY_PATHS:
        meta["skipped"] = True
        meta["llm_reason"] = f"skip verify for {decision.path}"
        return decision, meta

    # route_llm_verify=true 时：规则结果一律交大模型确认/纠正，不因「高置信」跳过。
    # 唯一例外：上面对写意图路径的硬跳过（防写放大）。

    if not llm_ready(settings):
        meta["skipped"] = True
        meta["llm_reason"] = "llm not configured"
        return decision, meta

    model = resolve_chat_model(settings, prefer="router")
    tools = sorted(
        t
        for t in (allowed_tools or [])
        if isinstance(t, str) and t.startswith("metrics.")
    )[:40]

    system = (
        "你是 ERP Agent 路由校验器。规则引擎已给出 path 建议；你判断是否正确。"
        "只输出 JSON，不要 Markdown。"
        "可选 path: api|text2sql|sandbox|rag|plan|clarify。"
        "规则：单条库存/报价/发货/客户订单检索 → api；"
        "客户+报价+订单数量统计 → api metrics.domain_stats；"
        "其它跨对象统计/汇总/报表 → text2sql；"
        "制度概念 → rag；多步复合 → plan；缺关键槽位 → clarify。"
        "api_tool_hint 必须来自 allowed_tools 或为 null。"
        '格式：{"confirm":true|false,"path":"...","api_tool_hint":null|'
        '"metrics.xxx","reason":"...","clarify_questions":[]}'
    )
    user = json.dumps(
        {
            "user_message": message,
            "rule_decision": {
                "path": decision.path,
                "api_tool_hint": decision.api_tool_hint,
                "reason": decision.reason,
                "clarify_questions": decision.clarify_questions,
            },
            "allowed_tools": tools,
        },
        ensure_ascii=False,
    )

    try:
        content = chat_completion(
            settings, model=model, system=system, user=user, temperature=0.0, timeout=20.0
        )
        data = parse_json_object(content)
        if not data:
            meta["error"] = "llm response not json"
            meta["llm_reason"] = "模型返回无法解析，沿用规则"
            return decision, meta
    except httpx.HTTPStatusError as e:
        detail = (e.response.text or "")[:180]
        meta["error"] = f"HTTP {e.response.status_code}: {detail}"
        meta["llm_reason"] = "模型校验失败，沿用规则"
        logger.warning("route verify HTTP error: %s", meta["error"])
        return decision, meta
    except Exception as e:  # noqa: BLE001
        meta["error"] = str(e)[:200]
        meta["llm_reason"] = "模型校验失败，沿用规则"
        logger.warning("route verify error: %s", e)
        return decision, meta

    confirm = bool(data.get("confirm", True))
    meta["llm_reason"] = str(data.get("reason") or "")[:300]
    meta["confirmed"] = confirm

    if confirm:
        meta["final_path"] = decision.path
        meta["final_tool"] = decision.api_tool_hint
        return decision, meta

    # override
    new_path = str(data.get("path") or "").strip()
    if new_path not in ALLOWED_PATHS:
        meta["error"] = f"invalid override path: {new_path}"
        meta["llm_reason"] = (meta["llm_reason"] + "；非法 path，沿用规则").strip("；")
        return decision, meta

    hint = data.get("api_tool_hint")
    if hint is not None:
        hint = str(hint).strip() or None
    if new_path == "api" and hint and tools and hint not in tools:
        # 未知工具：保留 path=api 但清空 hint，或回退规则
        meta["error"] = f"tool not allowed: {hint}"
        hint = None

    questions = data.get("clarify_questions") or []
    if not isinstance(questions, list):
        questions = []

    overridden = RouteDecision(
        capability="data-query",
        path=new_path,
        api_tool_hint=hint if new_path == "api" else None,
        clarify_questions=questions if new_path == "clarify" else [],
        reason=f"llm_override:{meta['llm_reason'] or new_path}",
    )
    meta["overridden"] = True
    meta["final_path"] = overridden.path
    meta["final_tool"] = overridden.api_tool_hint
    return overridden, meta
