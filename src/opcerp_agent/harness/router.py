from __future__ import annotations

import re
from dataclasses import dataclass, field


_WRITE = re.compile(
    r"(删掉|删除|帮我删|创建订单|修改订单|过账|下单|insert\s+into|drop\s+table|delete\s+from)",
    re.I,
)


@dataclass
class RouteDecision:
    capability: str  # data-query | write-intent
    path: str  # api | text2sql | sandbox | rag | plan | clarify | reject_write
    api_tool_hint: str | None = None
    clarify_questions: list[dict] = field(default_factory=list)
    reason: str = ""


def route_message(message: str) -> RouteDecision:
    text = message.strip()
    low = text.lower()

    if _WRITE.search(text) or "所有表" in text or "全部表" in text or "database all" in low:
        if "所有表" in text or "全部表" in text or "随便查" in text:
            return RouteDecision(
                capability="data-query",
                path="reject_write",
                reason="unbounded exploration rejected",
            )
        return RouteDecision(capability="write-intent", path="reject_write", reason="write intent")

    if any(k in text for k in ("这个料", "该物料")) and not re.search(r"SKU[-\s]?\w+", text, re.I):
        return RouteDecision(
            capability="data-query",
            path="clarify",
            clarify_questions=[
                {"id": "sku", "prompt": "请提供物料编码（SKU）？", "suggestions": []}
            ],
            reason="missing sku",
        )

    if any(k in text for k in ("工艺路线", "什么是", "怎么规定", "付款条款", "制度")):
        return RouteDecision(capability="data-query", path="rag", reason="concept/policy")

    if "低库存" in text:
        return RouteDecision(
            capability="data-query", path="api", api_tool_hint="metrics.low_stock", reason="rule"
        )
    if "Buy List" in text or "buy list" in low or "缺什么" in text or "采购清单" in text:
        return RouteDecision(
            capability="data-query", path="api", api_tool_hint="metrics.buy_list", reason="rule"
        )
    if "到期" in text and "订单" in text:
        return RouteDecision(
            capability="data-query",
            path="api",
            api_tool_hint="metrics.orders_due_today",
            reason="rule",
        )
    if re.search(r"SKU[-\s]?\w+", text, re.I) and any(k in text for k in ("库存", "在手", "可用")):
        return RouteDecision(
            capability="data-query",
            path="api",
            api_tool_hint="metrics.stock_by_query",
            reason="sku stock",
        )

    if any(k in text for k in ("比例", "占比", "先找", "再列", "然后", "算个")):
        return RouteDecision(capability="data-query", path="plan", reason="multi-step")

    if any(k in text for k in ("汇总", "按客户", "近 30", "近30", "销售额", "发货金额")):
        return RouteDecision(capability="data-query", path="text2sql", reason="explore")

    if any(k in text for k in ("重算", "阶梯价", "毛利")):
        return RouteDecision(capability="data-query", path="sandbox", reason="compute")

    return RouteDecision(capability="data-query", path="plan", reason="default plan")
