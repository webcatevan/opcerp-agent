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


def extract_customer_query(message: str) -> str | None:
    """抽出客户名：客户aaa的订单 / 客户「某某」报价和订单统计。"""
    text = message.strip()
    m = re.search(r"[「\"“'](.+?)[」\"”']", text)
    if m and m.group(1).strip() and ("客户" in text or "订单" in text or "报价" in text):
        return m.group(1).strip()
    m = re.search(
        r"客户\s*([A-Za-z0-9_\-\u4e00-\u9fff]+?)(?:的|之)?(?:订单|销售单|报价|统计|汇总|SO\b)",
        text,
        re.I,
    )
    if m and m.group(1).strip():
        return m.group(1).strip()
    m = re.search(
        r"(?:订单|销售单|报价).{0,8}客户\s*([A-Za-z0-9_\-\u4e00-\u9fff]+)",
        text,
        re.I,
    )
    if m and m.group(1).strip():
        return m.group(1).strip()
    return None


def extract_quote_query(message: str) -> str | None:
    """抽出报价检索词：查看 镂空家庭灯 的报价 / 「xxx」报价。"""
    text = message.strip()
    m = re.search(r"[「\"“'](.+?)[」\"”']", text)
    if m and m.group(1).strip() and ("报价" in text or "quote" in text.lower()):
        return m.group(1).strip()
    m = re.search(
        r"(?:查看|查一下|查询|看看)?\s*(.+?)\s*的\s*报价",
        text,
        re.I,
    )
    if m and m.group(1).strip():
        q = m.group(1).strip()
        q = re.sub(r"^(查看|查一下|查询|看看)\s*", "", q).strip()
        if len(q) >= 1:
            return q
    m = re.search(r"(?:报价单?|quote)\s*[：:]\s*(.+)$", text, re.I)
    if m and m.group(1).strip():
        return m.group(1).strip()
    return None


def extract_shipment_query(message: str) -> str | None:
    """抽出发货检索词：查看 镂空家庭灯 的发货信息 / 「xxx」物流。"""
    text = message.strip()
    ship_hint = any(
        k in text for k in ("发货", "出货", "物流", "运单", "快递", "tracking", "shipment", "shipping")
    )
    m = re.search(r"[「\"“'](.+?)[」\"”']", text)
    if m and m.group(1).strip() and ship_hint:
        return m.group(1).strip()
    m = re.search(
        r"(?:查看|查一下|查询|看看)?\s*(.+?)\s*的\s*(?:发货|出货|物流|运单|快递)(?:信息|情况|状态|详情)?",
        text,
        re.I,
    )
    if m and m.group(1).strip():
        q = m.group(1).strip()
        q = re.sub(r"^(查看|查一下|查询|看看)\s*", "", q).strip()
        if len(q) >= 1:
            return q
    m = re.search(
        r"(?:发货|出货|物流|运单|tracking|shipment)\s*[：:]\s*(.+)$",
        text,
        re.I,
    )
    if m and m.group(1).strip():
        return m.group(1).strip()
    # 订单号直查发货
    m = re.search(r"\b(SO[-_]?\d+)\b", text, re.I)
    if m and ship_hint:
        return m.group(1)
    return None


def _is_report_or_stats(text: str) -> bool:
    """汇总/报表/多对象统计 → Text2SQL，勿当成单条报价/发货检索。"""
    return any(
        k in text
        for k in (
            "统计",
            "统计表",
            "汇总",
            "报表",
            "看板",
            "分析",
            "占比",
            "销售额",
            "发货金额",
            "按客户",
            "近 30",
            "近30",
            "全部的",
            "生成一份",
            "出一份",
        )
    )


def _looks_like_quote_lookup(text: str) -> bool:
    """「查看 xxx 的报价」类单条检索，而非「客户/报价/订单统计」。"""
    if _is_report_or_stats(text):
        return False
    # 多业务对象并列 → 报表意图
    domains = sum(
        1
        for k in ("客户", "报价", "订单", "发货", "库存", "发票", "采购")
        if k in text
    )
    if domains >= 2:
        return False
    return "报价" in text or "quote" in text.lower()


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

    # 全局「客户+报价+订单」计数：仅无具体客户名时走 domain_stats
    # 「客户王小小的报价和订单统计」→ 下方 Text2SQL（按客户过滤）
    named_customer = extract_customer_query(text)
    if (
        not named_customer
        and "客户" in text
        and "报价" in text
        and "订单" in text
        and any(k in text for k in ("统计", "汇总", "报表", "全部", "生成一份", "出一份"))
    ):
        return RouteDecision(
            capability="data-query",
            path="api",
            api_tool_hint="metrics.domain_stats",
            reason="domain stats api",
        )

    # 指定客户的报价/订单统计 → Text2SQL（ERP 只读 SQL API）
    if named_customer and _is_report_or_stats(text) and (
        "报价" in text or "订单" in text
    ):
        return RouteDecision(
            capability="data-query",
            path="text2sql",
            reason="customer report/stats",
        )

    # 其它报表 / 多对象统计：Text2SQL（可走已配置大模型 sql.propose）
    if _is_report_or_stats(text):
        return RouteDecision(capability="data-query", path="text2sql", reason="report/stats")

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
    # 报价单条检索（排除统计/多对象报表）
    if _looks_like_quote_lookup(text):
        q = extract_quote_query(text)
        if q:
            return RouteDecision(
                capability="data-query",
                path="api",
                api_tool_hint="metrics.quotes_by_query",
                reason="quotes by query",
            )
        return RouteDecision(
            capability="data-query",
            path="clarify",
            clarify_questions=[
                {
                    "id": "quote_q",
                    "prompt": "请提供报价单号、产品名或客户名？",
                    "suggestions": [],
                }
            ],
            reason="missing quote query",
        )
    # 发货 / 物流（语义层有「发货记录」，高频走 API）
    if any(
        k in text
        for k in ("发货", "出货", "物流", "运单", "快递", "tracking", "shipment", "shipping")
    ) and not _is_report_or_stats(text):
        q = extract_shipment_query(text)
        if q:
            return RouteDecision(
                capability="data-query",
                path="api",
                api_tool_hint="metrics.shipments_by_query",
                reason="shipments by query",
            )
        return RouteDecision(
            capability="data-query",
            path="clarify",
            clarify_questions=[
                {
                    "id": "shipment_q",
                    "prompt": "请提供产品名、订单号或客户名以查询发货信息？",
                    "suggestions": [],
                }
            ],
            reason="missing shipment query",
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

    # 某客户的订单列表（优先 API，避免 plan 只吐 schema）
    if (
        ("订单" in text or "销售单" in text)
        and ("客户" in text or extract_customer_query(text))
        and not _is_report_or_stats(text)
    ):
        q = extract_customer_query(text)
        if q:
            return RouteDecision(
                capability="data-query",
                path="api",
                api_tool_hint="metrics.orders_by_customer",
                reason="orders by customer",
            )
        return RouteDecision(
            capability="data-query",
            path="clarify",
            clarify_questions=[
                {"id": "customer", "prompt": "请提供客户名称或客户编码？", "suggestions": []}
            ],
            reason="missing customer",
        )

    if any(k in text for k in ("重算", "阶梯价", "毛利")):
        return RouteDecision(capability="data-query", path="sandbox", reason="compute")

    return RouteDecision(capability="data-query", path="plan", reason="default plan")
