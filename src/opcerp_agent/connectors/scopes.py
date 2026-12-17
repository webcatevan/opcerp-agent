"""Logical Principal scopes and tool/catalog requirements (cross-ERP)."""
from __future__ import annotations

# Scope codes — keep in sync with spec/security/principal-scopes.md
INVENTORY_READ = "inventory:read"
SALES_READ = "sales:read"
PURCHASING_READ = "purchasing:read"
PRODUCTION_READ = "production:read"
CUSTOMERS_READ = "customers:read"
FINANCE_READ = "finance:read"
QUALITY_READ = "quality:read"
DOCS_READ = "docs:read"

ALL_BUSINESS = [
    INVENTORY_READ,
    SALES_READ,
    PURCHASING_READ,
    PRODUCTION_READ,
    CUSTOMERS_READ,
    FINANCE_READ,
    QUALITY_READ,
    DOCS_READ,
]

TOOL_REQUIRED_SCOPE: dict[str, str] = {
    "metrics.stock_by_query": INVENTORY_READ,
    "metrics.low_stock": INVENTORY_READ,
    "metrics.inventory_summary": INVENTORY_READ,
    "metrics.buy_list": PURCHASING_READ,
    "metrics.orders_due_today": SALES_READ,
    "metrics.orders_by_customer": SALES_READ,
    "metrics.quotes_by_query": SALES_READ,
    "metrics.shipments_by_query": SALES_READ,
    "metrics.domain_stats": SALES_READ,  # 客户数需 customers；连接器内按 scope 降级
    "metrics.command_summary": SALES_READ,
    "metrics.capacity_today": PRODUCTION_READ,
}

# semantic_name → required scope (None = any authenticated)
# Keep in sync with spec/data/semantic-layer.md + connectors/opcerp.md
CATALOG_REQUIRED_SCOPE: dict[str, str | None] = {
    # 销售
    "客户": CUSTOMERS_READ,
    "报价单": SALES_READ,
    "报价行": SALES_READ,
    "报价用料": SALES_READ,
    "销售订单": SALES_READ,
    "订单行": SALES_READ,
    "订单事件": SALES_READ,
    "发货记录": SALES_READ,
    "运营通知": SALES_READ,
    "客户消息": SALES_READ,  # 旧名兼容
    "价格等级": SALES_READ,
    "产品目录": SALES_READ,
    "目录产品": SALES_READ,
    "运营日报": SALES_READ,
    # 库存
    "物料": INVENTORY_READ,
    "物料分类": INVENTORY_READ,
    "物料来源": INVENTORY_READ,
    "库存余额": INVENTORY_READ,
    "库位": INVENTORY_READ,
    "库存事务": INVENTORY_READ,
    "BOM": INVENTORY_READ,
    "BOM 行": INVENTORY_READ,
    "材料类型": INVENTORY_READ,
    "材料库存": INVENTORY_READ,
    "材料卷盘": INVENTORY_READ,
    "计量单位": INVENTORY_READ,
    # 采购
    "供应商": PURCHASING_READ,
    "供应商货号": PURCHASING_READ,
    "采购订单": PURCHASING_READ,
    "采购订单行": PURCHASING_READ,
    "采购事件": PURCHASING_READ,
    "采购短缺": PURCHASING_READ,
    "MRP 运行": PURCHASING_READ,
    "MRP 计划单": PURCHASING_READ,
    # 生产
    "生产工单": PRODUCTION_READ,
    "生产工序": PRODUCTION_READ,
    "工单物料": PRODUCTION_READ,
    "工作中心": PRODUCTION_READ,
    "工艺路线": PRODUCTION_READ,
    "工艺工序": PRODUCTION_READ,
    "工序类型": PRODUCTION_READ,
    "资源": PRODUCTION_READ,
    "打印机": PRODUCTION_READ,
    "打印任务": PRODUCTION_READ,
    "设备台账": PRODUCTION_READ,
    "维护记录": PRODUCTION_READ,
    "维护窗口": PRODUCTION_READ,
    "产能负荷": PRODUCTION_READ,
    # 质量
    "质检单": QUALITY_READ,
    "质量计划": QUALITY_READ,
    "序列号": QUALITY_READ,
    "物料批次": QUALITY_READ,
    "批次消耗": QUALITY_READ,
    "报废记录": QUALITY_READ,
    "报废原因": QUALITY_READ,
    "短交关闭": QUALITY_READ,
    # 财务
    "发票": FINANCE_READ,
    "发票行": FINANCE_READ,
    "收款": FINANCE_READ,
    "会计科目": FINANCE_READ,
    "会计期间": FINANCE_READ,
    "会计凭证": FINANCE_READ,
    "会计分录": FINANCE_READ,
    "税率": FINANCE_READ,
}


def scopes_for_opcerp_account_type(account_type: str) -> tuple[list[str], list[str]]:
    """Return (roles, scopes) for OPCERP account_type."""
    t = (account_type or "").lower().strip()
    if t == "admin":
        return ["admin"], list(ALL_BUSINESS)
    if t == "operator":
        return ["operator"], [
            INVENTORY_READ,
            SALES_READ,
            PURCHASING_READ,
            PRODUCTION_READ,
            QUALITY_READ,
            DOCS_READ,
        ]
    if t == "customer":
        return ["customer"], [SALES_READ, DOCS_READ]
    return ["staff"], [DOCS_READ]


def require_tool_scope(scopes: list[str], tool_id: str) -> str | None:
    """Return missing scope name, or None if allowed."""
    need = TOOL_REQUIRED_SCOPE.get(tool_id)
    if need and need not in scopes:
        return need
    return None


def filter_catalog_by_scopes(objects: list, scopes: list[str]) -> list:
    out = []
    for o in objects:
        name = getattr(o, "semantic_name", None) or (
            o.get("semantic_name") if isinstance(o, dict) else None
        )
        need = CATALOG_REQUIRED_SCOPE.get(name) if name else None
        if need is None or need in scopes:
            out.append(o)
    return out
