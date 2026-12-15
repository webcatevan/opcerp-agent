# 数据：语义层与 Text2SQL 允许面

> 状态：已定稿  
> 修订：2026-12-15 — 补全 OPCERP 首发对象与执行约束

## 目标

为 Text2SQL 与指标口径提供 **语义层**：稳定 **语义名** ↔ 当前连接器下的物理表/视图；降低幻觉与错表，并支持多 ERP。

## 非目标

- 不要求各 ERP 物理 schema 一致  
- 不授权直连生产可写账号  

## 原则

1. Core / Prompt 使用 **语义名**；物理名由 **Connector.SemanticCatalog** 提供。  
2. 每连接器维护映射；只暴露只读视图或只读表。  
3. 每对象含：业务描述、主键、敏感级、行级权限提示、口径。  

## 语义对象（跨 ERP 逻辑名）

| 语义名 | 说明 | 敏感级 | 主键提示 |
| --- | --- | --- | --- |
| 销售订单 | 订单头 | 中 | order_id |
| 订单行 | 数量金额 | 中 | line_id |
| 库存余额 | 在手/可用 | 中 | item_id + location? |
| 物料 | SKU 主数据 | 低 | item_id / sku |
| 生产工单 | 状态与数量 | 中 | wo_id |
| 客户 | 客户主数据 | 高 | customer_id |
| 发货记录 | 出货/发货事实（若有） | 中 | shipment_id |

## OPCERP 物理映射（首发，落地前与 schema 校准）

> 实现前在 OPCERP 创建 `vw_agent_*` 只读视图（或等价物）；下列为 **目标映射**。若视图未建，连接器应 `unsupported` Text2SQL 并降级 API。

| 语义名 | 物理对象 | 口径要点 |
| --- | --- | --- |
| 销售订单 | `vw_agent_sales_orders` | 默认排除作废；金额字段注明含税/币种 |
| 订单行 | `vw_agent_sales_order_lines` | 关联 order_id |
| 库存余额 | `vw_agent_inventory_balances` | on_hand / available 分列 |
| 物料 | `vw_agent_items` | sku、名称、类型 |
| 生产工单 | `vw_agent_production_orders` | 状态枚举与 ERP 一致 |
| 客户 | `vw_agent_customers` | 默认脱敏联系人电话邮箱 |
| 发货记录 | `vw_agent_shipments` | 可选；无则 Text2SQL 勿引用 |

### 建议列（库存余额示例）

`item_id, sku, item_name, on_hand, available, reserved, location_code, updated_at`

## Text2SQL 执行约束

| 约束 | 要求 |
| --- | --- |
| 语句类型 | 仅 `SELECT`（可 `WITH`） |
| 多语句 | 禁止 |
| 表引用 | 必须落在白名单 |
| 行数 | 强制 `LIMIT`（默认 ≤ 500） |
| 超时 | 默认 ≤ 5s |
| 注释绕过 | 禁止 |

校验顺序：Core 静态检查 → 连接器二次检查 → 执行。

## 与 API 指标的关系

高频指标优先 **API 路径**（见 `connectors/opcerp.md`）；语义层为探索性 Text2SQL 与口径文档服务。

## 验收标准

- [ ] 白名单外表名执行被拒绝  
- [ ] 非 SELECT 被拒绝  
- [ ] 缺少 LIMIT 被改写或拒绝  
- [ ] 客户对象对无权限角色不可见或脱敏  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版占位 |
| 2026-12-15 | OPCERP 目标视图与口径、校验顺序 |
