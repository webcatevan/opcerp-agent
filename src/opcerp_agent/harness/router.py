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


_STOCK_STOP = re.compile(
    r"(库存|在手|可用|还有多少|多少|查一下|查询|看看|stock|inventory|的|是|吗|？|\?)",
    re.I,
)


def extract_stock_query(message: str) -> str | None:
    """从用户话里抽出库存检索关键字（SKU / 引号品名 / 去掉套话后的残余）。"""
    text = message.strip()
    m = re.search(r"[「\"“'](.+?)[」\"”']", text)
    if m and m.group(1).strip():
        return m.group(1).strip()
    m = re.search(r"(SKU[-\s]?\w+)", text, re.I)
    if m:
        return m.group(1).replace(" ", "")
    # 「IP5306 Type-C 5V 2A 库存」→ IP5306 Type-C 5V 2A
    cleaned = _STOCK_STOP.sub(" ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ，,。．")
    if len(cleaned) >= 2:
        return cleaned
    return None


def _stock_query_term(message: str) -> str | None:
    return extract_stock_query(message)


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
    if any(k in text for k in ("比例", "占比", "先找", "再列", "然后", "算个")):
        return RouteDecision(capability="data-query", path="plan", reason="multi-step")

    # 具体物料库存（排除「低库存」列表类，已在上方处理）
    if any(k in text for k in ("库存", "在手", "可用", "stock", "inventory")) and not any(
        k in text for k in ("低库存", "库存不足", "短缺")
    ):
        if (
            re.search(r"SKU[-\s]?\w+", text, re.I)
            or re.search(r"[「\"“'].+[」\"”']", text)
            or _stock_query_term(text)
        ):
            return RouteDecision(
                capability="data-query",
                path="api",
                api_tool_hint="metrics.stock_by_query",
                reason="stock by query",
            )

    if any(k in text for k in ("汇总", "按客户", "近 30", "近30", "销售额", "发货金额")):
        return RouteDecision(capability="data-query", path="text2sql", reason="explore")

    if any(k in text for k in ("重算", "阶梯价", "毛利")):
        return RouteDecision(capability="data-query", path="sandbox", reason="compute")

    return RouteDecision(capability="data-query", path="plan", reason="default plan")
