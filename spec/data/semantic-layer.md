# 数据：语义层与 Text2SQL 允许面

> 状态：已定稿  
> 修订：2026-12-17 — 链到语义报表平台服务规格

## 目标

为 Text2SQL 与指标口径提供 **跨 ERP 语义名**；物理表/视图由 **当前连接器** 的 SemanticCatalog 提供。  
语义对象覆盖制造/进销存 ERP 常见能力域（以 OPCERP Core 功能面为校准样本，名称保持中性以便其它连接器复用）。

## 非目标

- 不要求各 ERP 物理 schema 一致  
- **不在本文维护某家 ERP 的 `vw_*` / 真表名**（放 `connectors/<erp_id>.md`）  
- 不授权直连生产可写账号  
- 不把配置类/审计类/集成密钥全量表暴露给 Text2SQL（默认仅只读业务事实）  
- 不要求每个连接器实现上表全集（可子集；未支持的对象勿进该连接器 Catalog）

## 原则

1. Core / Prompt 使用 **语义名**；物理名由 **Connector.SemanticCatalog** 提供。  
2. **每连接器一份物理映射**（规格 + `semantic_catalog_list`）；只暴露只读视图或只读表。  
3. 每对象含：业务描述、主键、敏感级、建议 scopes、口径。  
4. 某连接器不支持的语义对象：不要进该连接器 Catalog，勿假装全局都有。  
5. 高频固定问法优先 **API 逻辑工具**；语义层服务探索性 Text2SQL。  
6. 明细测量/附件/照片等附属表默认不入语义层；需要时由连接器升格为对象或留在「默认不进 Catalog」。

## 能力域 → 语义对象

### 销售 / 履约 / CRM

| 语义名 | 说明 | 敏感级 | 主键提示 | 建议 scope |
| --- | --- | --- | --- | --- |
| 客户 | B2B/门户客户主数据 | 高 | customer_id | `customers:read` |
| 报价单 | 报价头 | 中 | quote_id | `sales:read` |
| 报价行 | 报价明细 | 中 | quote_line_id | `sales:read` |
| 报价用料 | 报价关联材料/用量（若有） | 中 | quote_material_id | `sales:read` |
| 销售订单 | 订单头 | 中 | order_id | `sales:read` |
| 订单行 | 数量金额/履约 | 中 | line_id | `sales:read` |
| 订单事件 | 订单活动时间线 | 中 | event_id | `sales:read` |
| 发货记录 | 出货/物流事实 | 中 | shipment_id | `sales:read` |
| 运营通知 | 站内消息/运营通知 | 中 | notification_id | `sales:read` |
| 价格等级 | 客户价目层级 | 中 | price_level_id | `sales:read` |
| 产品目录 | B2B 可见目录（头） | 中 | catalog_id | `sales:read` |
| 目录产品 | 目录内 SKU | 中 | catalog_product_id | `sales:read` |
| 运营日报 | 指挥中心/运营摘要（多来自 API，视图可选） | 中 | report_date | `sales:read` |

### 资金 / 财务

| 语义名 | 说明 | 敏感级 | 主键提示 | 建议 scope |
| --- | --- | --- | --- | --- |
| 发票 | 销售/采购发票头 | 高 | invoice_id | `finance:read` |
| 发票行 | 发票明细 | 高 | invoice_line_id | `finance:read` |
| 收款 | 收付款记录 | 高 | payment_id | `finance:read` |
| 会计科目 | GL 科目 | 高 | account_id | `finance:read` |
| 会计期间 | 会计期间/开关账 | 高 | period_id | `finance:read` |
| 会计凭证 | 凭证头 | 高 | journal_id | `finance:read` |
| 会计分录 | 凭证行 | 高 | journal_line_id | `finance:read` |
| 税率 | 税率主数据 | 中 | tax_rate_id | `finance:read` |

### 库存 / 物料 / 工程

| 语义名 | 说明 | 敏感级 | 主键提示 | 建议 scope |
| --- | --- | --- | --- | --- |
| 物料 | SKU/品名主数据（成品/半成品/原材料统一项） | 低 | item_id / sku | `inventory:read` |
| 物料分类 | 品类 | 低 | category_id | `inventory:read` |
| 物料来源 | 采购链接/外部货源 | 低 | source_id | `inventory:read` |
| 计量单位 | UoM | 低 | uom_id | `inventory:read` |
| 库存余额 | 在手/可用/预留（分配） | 中 | item_id + location? | `inventory:read` |
| 库位 | 仓库/货位 | 低 | location_id | `inventory:read` |
| 库存事务 | 出入库/调整流水 | 中 | txn_id | `inventory:read` |
| BOM | 物料清单头 | 中 | bom_id | `inventory:read` |
| BOM 行 | 子件用量 | 中 | bom_line_id | `inventory:read` |
| 材料类型 | FDM/耗材类型主数据（若有） | 低 | material_type_id | `inventory:read` |
| 材料库存 | 线材/耗材仓存（若与物料分表） | 中 | material_inv_id | `inventory:read` |
| 材料卷盘 | 料盘/线轴 | 中 | spool_id | `inventory:read` |

### 采购 / MRP / MRP

| 语义名 | 说明 | 敏感级 | 主键提示 | 建议 scope |
| --- | --- | --- | --- | --- |
| 供应商 | 供应商主数据 | 中 | vendor_id | `purchasing:read` |
| 供应商货号 | 供应商 SKU 映射 | 中 | vendor_item_id | `purchasing:read` |
| 采购订单 | PO 头 | 中 | po_id | `purchasing:read` |
| 采购订单行 | PO 明细 | 中 | po_line_id | `purchasing:read` |
| 采购事件 | PO 活动时间线（若有） | 中 | event_id | `purchasing:read` |
| 采购短缺 | Buy List / MRP 短缺 | 中 | item_id | `purchasing:read` |
| MRP 运行 | MRP 运算批次 | 中 | mrp_run_id | `purchasing:read` |
| MRP 计划单 | 建议采购/生产计划 | 中 | planned_order_id | `purchasing:read` |

### 生产 / 工艺 / 设备

| 语义名 | 说明 | 敏感级 | 主键提示 | 建议 scope |
| --- | --- | --- | --- | --- |
| 生产工单 | 生产订单头（WO / Production Order） | 中 | wo_id | `production:read` |
| 生产工序 | 工单工序进度 | 中 | wo_op_id | `production:read` |
| 工单物料 | 工单齐套/发料需求 | 中 | wo_material_id | `production:read` |
| 工作中心 | 产能单元 | 低 | work_center_id | `production:read` |
| 工艺路线 | Routing 头 | 低 | routing_id | `production:read` |
| 工艺工序 | Routing 工序 | 低 | routing_op_id | `production:read` |
| 工序类型 | 工序类型目录 | 低 | operation_type_id | `production:read` |
| 资源 | 机台/人力资源 | 低 | resource_id | `production:read` |
| 打印机 | 3D 打印设备 | 低 | printer_id | `production:read` |
| 打印任务 | 打印作业 | 中 | print_job_id | `production:read` |
| 设备台账 | 设备/工装资产 | 低 | equipment_id | `production:read` |
| 维护记录 | 维保日志 | 中 | maint_id | `production:read` |
| 维护窗口 | 计划停机窗口 | 中 | window_id | `production:read` |
| 产能负荷 | 当日/区间负荷摘要（视图可聚合） | 中 | work_center_id + date | `production:read` |

### 质量 / 追溯

| 语义名 | 说明 | 敏感级 | 主键提示 | 建议 scope |
| --- | --- | --- | --- | --- |
| 质检单 | QC 检验 | 中 | inspection_id | `quality:read` |
| 质量计划 | 检验计划 | 低 | quality_plan_id | `quality:read` |
| 序列号 | 成品序列号追溯 | 中 | serial_id | `quality:read` |
| 物料批次 | Lot 追溯 | 中 | lot_id | `quality:read` |
| 批次消耗 | 工单/工序批次耗用 | 中 | consumption_id | `quality:read` |
| 报废记录 | 报废事实 | 中 | scrap_id | `quality:read` |
| 报废原因 | 报废原因主数据 | 低 | scrap_reason_id | `quality:read` |
| 短交关闭 | 零良品/短结关单审计 | 中 | close_short_id | `quality:read` |

## 物理映射放哪里

| 内容 | 位置 |
| --- | --- |
| 跨 ERP 语义名（上表） | **本文** |
| OPCERP → `vw_agent_*` / 口径 / 列 | [`../connectors/opcerp.md`](../connectors/opcerp.md)「语义层物理映射」 |
| ERP 平台：SQL API / Catalog / 视图生命周期 | [`semantic-reporting-service.md`](semantic-reporting-service.md) |
| 其它 ERP | `../connectors/<erp_id>.md` 同级章节 |
| 运行时白名单 | 各连接器 `semantic_catalog_list(principal)`（可同步平台 Catalog） |

## Text2SQL 执行约束

| 约束 | 要求 |
| --- | --- |
| 语句类型 | 仅 `SELECT`（可 `WITH`） |
| 多语句 | 禁止 |
| 表引用 | 必须落在**当前连接器** Catalog 白名单 |
| 行数 | 强制 `LIMIT`（默认 ≤ 500） |
| 超时 | 默认 ≤ 5s |
| 注释绕过 | 禁止 |
| 高敏感对象 | 须对应 scopes；默认脱敏 PII |

校验顺序：Core 静态检查 → 连接器二次检查 → 执行。  
端到端流水线：[`text2sql-pipeline.md`](text2sql-pipeline.md)。

## 与 API 指标的关系

| 类型 | 路径 |
| --- | --- |
| 低库存、Buy List、按 SKU 库存、客户订单、报价搜索、产能、运营摘要 | **API 逻辑工具**（见连接器） |
| 跨表汇总、临时维度、非标过滤 | **Text2SQL**（语义层） |

## 验收标准

- [x] 本文按能力域列出与 OPCERP 对齐的跨 ERP 语义名，不含物理表名  
- [ ] 白名单外表名执行被拒绝  
- [ ] 非 SELECT 被拒绝；缺 LIMIT 被改写或拒绝  
- [ ] 高敏感对象无对应 scope 不可见  
- [ ] 各连接器物理映射自洽且可子集实现上表  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版占位 |
| 2026-12-15 | OPCERP 目标视图与口径、校验顺序 |
| 2026-12-16 | 物理映射迁至连接器规格 |
| 2026-12-16 | 按 OPCERP 全功能域补全语义对象 |
| 2026-12-16 | 对齐模型：目录/会计期间/MRP/工单物料/短交/维护窗口等 |
| 2026-12-17 | 链 semantic-reporting-service |
