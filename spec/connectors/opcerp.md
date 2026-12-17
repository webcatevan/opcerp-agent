# 连接器：opcerp（首发）

> 状态：已定稿  
> 修订：2026-12-16 — 按 OPCERP Core 全功能域（模型/导航/API）补全语义物理映射、工具与深链

## 目标

定义 **opcerp-agent** 对接 **OPCERP** 的 Identity / Metrics / SQL / RAG / DeepLink 映射，作为 Connector SPI 的参考实现。  
语义名对齐 [`../data/semantic-layer.md`](../data/semantic-layer.md)；本文只写 **OPCERP 物理对象与 HTTP**。

## 非目标

- 不修改 OPCERP 写操作事务边界  
- 不在连接器内实现 Text2SQL 生成（属 Core）  
- 不要求第一期把下表全部视图建齐（可分期；未建则勿进 Catalog）  
- 不把 PRO 专属域（Intake Studio、Bambuddy 农场等）默认进 Catalog（可后续扩展）

## 能力矩阵

| SPI | 支持 | 说明 |
| --- | --- | --- |
| Identity | ✅ | `GET /api/v1/auth/me` + scopes 映射 |
| Metrics/Tools | ✅ | 逻辑工具 → OPCERP HTTP |
| SemanticCatalog | ✅ | `vw_agent_*`（需 ERP 侧建视图） |
| SqlReadonly | ✅ | 优先 `POST /api/v1/agent/sql/readonly`；视图未就绪 / API 缺失 → `unsupported`（可回退业务 API） |
| DeepLink | ✅ | `/admin/...` |
| DocCorpus | ✅ | docs、运营手册 |
| WriteIntent | ✅ | 引导回 OPCERP UI |

## 逻辑工具 → OPCERP

逻辑 ID 跨 ERP 稳定。未实现 → `unsupported`，Core 降级或澄清。

### 库存 / 物料

| 逻辑工具 ID | OPCERP HTTP / 行为 | 备注 |
| --- | --- | --- |
| `metrics.inventory_summary` | `GET /api/v1/items/stats` | 库存汇总 |
| `metrics.stock_by_query` | `GET /api/v1/items?search={q}` → `{items:[{sku,name,on_hand,available,unit}]}` | `on_hand_qty`→`on_hand` |
| `metrics.low_stock` | `GET /api/v1/items/low-stock` | |

### 销售 / 报价 / 订单

| 逻辑工具 ID | OPCERP HTTP / 行为 | 备注 |
| --- | --- | --- |
| `metrics.quotes_by_query` | `GET /api/v1/quotes/?search={q}` | 产品/单号/客户 |
| `metrics.orders_by_customer` | `GET /api/v1/sales-orders` + 客户过滤 | 可辅以 `/api/v1/admin/customers/search` |
| `metrics.shipments_by_query` | `GET /api/v1/sales-orders` + 产品/单号/运单过滤 | 返回 tracking / shipped_at / 地址 |
| `metrics.domain_stats` | 客户分页计数 + `GET /api/v1/quotes/stats` + 订单分页计数 | **全局**客户/报价/订单数量；指定客户名勿走此工具 |
| `metrics.orders_due_today` | `GET /api/v1/command-center/summary` 或订单 due 过滤 | |
| `metrics.command_summary` | `GET /api/v1/command-center/summary` | 今日运营 |

### 采购 / 产能

| 逻辑工具 ID | OPCERP HTTP / 行为 | 备注 |
| --- | --- | --- |
| `metrics.buy_list` | `GET /api/v1/buy-list` | 短缺 |
| `metrics.capacity_today` | `GET /api/v1/scheduling/capacity/load-balance` | |

### 导航

| 逻辑工具 ID | 行为 |
| --- | --- |
| `nav.open_entity` | 实体深链 |
| `nav.open_path` | 固定管理端 path |

### 规划中（有 ERP 能力、Agent 可后续接线）

| 逻辑工具 ID | 建议 HTTP | 域 |
| --- | --- | --- |
| `metrics.po_by_query` | `GET /api/v1/purchase-orders?search=` | 采购 |
| `metrics.vendors_by_query` | `GET /api/v1/vendors?search=` | 采购 |
| `metrics.wo_by_query` | `GET /api/v1/production-orders?search=` | 生产 |
| `metrics.invoices_by_query` | `GET /api/v1/invoices?search=` | 财务 |
| `metrics.payments_by_query` | `GET /api/v1/payments` | 财务 |
| `metrics.quality_summary` | `GET /api/v1/quality` | 质量 |
| `metrics.shipments_due` | 发货队列 / `sales-orders` can-ship | 待发队列（按产品已由 `shipments_by_query` 覆盖） |
| `metrics.mrp_planned` | `GET /api/v1/mrp/...` / planned_orders | MRP |

## 深链模板

与 Admin `navConfig` / `App.jsx` 路由对齐；UI 深链只展示「标签 →」，不展示 path 明文。

| 意图 | path |
| --- | --- |
| 智能工作台 | `/admin` |
| 分析 | `/admin/dashboard` |
| 高级分析（PRO） | `/admin/analytics` |
| 客户 | `/admin/customers` |
| 报价 | `/admin/quotes` |
| 销售订单 | `/admin/orders`；搜索 `/admin/orders?search={q}`；详情 `/admin/orders/{id}` |
| 订单导入 | `/admin/orders/import` |
| 发货 | `/admin/shipping` |
| 消息 | `/admin/messages` |
| 发票 | `/admin/invoices` |
| 收款 | `/admin/payments` |
| 会计 | `/admin/accounting` |
| 价格等级 | `/admin/price-levels` |
| 产品目录 | `/admin/catalogs` |
| 生产 | `/admin/production`；详情 `/admin/production/{id}`；产能 `?view=capacity` |
| 工作中心/工艺 | `/admin/manufacturing` |
| 打印机 | `/admin/printers` |
| 设备 | `/admin/equipment` |
| 料盘 | `/admin/spools` |
| Bambuddy（PRO） | `/admin/bambuddy` |
| 物料 | `/admin/items`；SKU `/admin/items?q={sku}` |
| 材料导入 | `/admin/materials/import` |
| BOM | `/admin/bom` |
| 库位 | `/admin/locations` |
| 库存事务 | `/admin/inventory/transactions` |
| 循环盘点 | `/admin/inventory/cycle-count` |
| 采购 / Buy List | `/admin/purchasing`；`?tab=buy-list` |
| 新建采购（仅 UI） | `/admin/purchasing?tab=orders&create_po=true` |
| 质量 | `/admin/quality` |
| 质量计划 | `/admin/quality/plans` |
| 追溯 | `/admin/quality/traceability` |
| 报废原因 | `/admin/scrap-reasons` |
| 团队成员 | `/admin/users` |
| 集成 | `/admin/integrations` |
| 安全审计 | `/admin/security` |
| 系统参数 | `/admin/system-parameters` |
| 设置 | `/admin/settings` |
| 许可 | `/admin/license` |

## 鉴权 / Identity

| 模式 | 行为 |
| --- | --- |
| `bearer_passthrough`（推荐） | 用户 JWT 原样调 OPCERP |
| `cookie_relay` | 仅同站点 BFF |
| `introspection` | 服务凭证换身份（须防提权） |

1. `GET /api/v1/auth/me` → `account_type` → roles/scopes（[`../security/principal-scopes.md`](../security/principal-scopes.md)）。  
2. Catalog / metrics 先查 scopes，再透传令牌。

| OPCERP `account_type` | Agent scopes（摘要） |
| --- | --- |
| `admin` | 全部业务 scope（含 customers / finance / quality） |
| `operator` | inventory/sales/purchasing/production/quality + docs；无 customers/finance |
| `customer` | `sales:read`, `docs:read` |

## 配置项

| 变量 | 含义 |
| --- | --- |
| `DEFAULT_CONNECTOR_ID=opcerp` | 启用 |
| `OPCERP_BASE_URL` | ERP 根地址 |
| `OPCERP_READONLY_DSN` | （可选，遗留）Agent 直连只读库；**优先用 ERP SQL API** |
| `OPCERP_RAG_ROOTS` | 文档根 |
| `OPCERP_AUTH_MODE` | `bearer_passthrough` 等 |

### Text2SQL 执行（推荐 · 平台能力）

完整平台契约见 [`../data/semantic-reporting-service.md`](../data/semantic-reporting-service.md)。  
写确认 / 异常源映射见 [`../architecture/platform-assistants-program.md`](../architecture/platform-assistants-program.md)。

| 项 | 说明 |
| --- | --- |
| ERP API | `POST /api/v1/agent/sql/readonly`（staff Bearer） |
| 请求 | `{ "sql", "max_rows", "timeout_ms" }` |
| 响应 | `{ ok, columns, rows, row_count, truncated, sql, error? }` |
| 约束 | 仅 `SELECT`/`WITH`；对象白名单 `vw_agent_*`；只读事务 + `statement_timeout`；自动补/截断 `LIMIT` |
| Agent | `sql.execute_readonly` → 上述 API；API/视图未就绪 → `UNSUPPORTED`（可回退业务 API） |

### 异常源 → HTTP（草案 · exception-center）

| source_id | HTTP |
| --- | --- |
| `cmd.orders_due` / `cmd.ops_todo` | `GET /api/v1/command-center/summary` |
| `buy.shortage` | `GET /api/v1/buy-list` |
| `inv.low_stock` | `GET /api/v1/items/low-stock` |
| `qc.failed_or_pending` | `GET /api/v1/quality/…`（以现网路径为准） |
| `cap.overload` | `GET /api/v1/scheduling/capacity/load-balance` |

### 写确认动作 → HTTP（草案 · write-confirm）

| action_id | 建议行为 |
| --- | --- |
| `write.update_so_due_date` | 既有销售订单 PATCH/更新交期 API（须确认票后调用） |
| `write.draft_po_from_buy_list` | 采购草稿创建或深链预填；无 API 则仅 deeplink |
| 未映射写意图 | `write_intent.guide` 深链 + 拒写文案 |

## 语义层物理映射（本连接器）

跨 ERP 语义名见 [`../data/semantic-layer.md`](../data/semantic-layer.md)。  
物理目标命名：`vw_agent_<snake>`。实现前在 OPCERP 库创建只读视图（migration `115_agent_readonly_views` 起）。**未建则勿注册进 Catalog**；`sql_readonly` → `unsupported`，问数走 API。  
真表名以 OPCERP `backend/app/models` 为准；「工单」对应 **`production_orders`**（非独立 `work_orders` 表）。

### P0 — 首发建议实现（与现有 Agent 问数对齐）

| 语义名 | 物理对象 | 建议列（摘要） | 口径 / 真表来源 | scope |
| --- | --- | --- | --- | --- |
| 客户 | `vw_agent_customers` | customer_id, customer_number, company_name, email, status | `customers`；脱敏 phone | `customers:read` |
| 报价单 | `vw_agent_quotes` | quote_id, quote_number, product_name, customer_name, status, total_price, created_at, expires_at | `quotes` | `sales:read` |
| 报价行 | `vw_agent_quote_lines` | quote_line_id, quote_id, description, qty, unit_price, total | `quote_lines` | `sales:read` |
| 销售订单 | `vw_agent_sales_orders` | order_id, order_number, customer_name, status, fulfillment_status, total, order_date | `sales_orders`；默认排除作废 | `sales:read` |
| 订单行 | `vw_agent_sales_order_lines` | line_id, order_id, sku, product_name, qty, shipped_qty, total | `sales_order_lines` | `sales:read` |
| 发货记录 | `vw_agent_shipments` | shipment_id, order_id, tracking_number, shipped_at, status | `shipping_events` | `sales:read` |
| 物料 | `vw_agent_items` | item_id, sku, name, item_type, unit, status | `products`（统一 Items） | `inventory:read` |
| 库存余额 | `vw_agent_inventory_balances` | item_id, sku, item_name, on_hand, available, reserved, location_code, updated_at | `inventory` + `inventory_locations` | `inventory:read` |
| 库位 | `vw_agent_locations` | location_id, code, name | `inventory_locations` | `inventory:read` |
| 采购短缺 | `vw_agent_buy_list` | sku, item_name, need, on_hand, shortfall | buy-list / MRP 短缺投影 | `purchasing:read` |
| 生产工单 | `vw_agent_production_orders` | wo_id, wo_number, product_sku, status, qty_ordered, qty_good, due_date | `production_orders` | `production:read` |
| 产能负荷 | `vw_agent_capacity_load` | work_center_id, name, load_pct, date | scheduling 聚合 | `production:read` |
| 运营日报 | `vw_agent_command_daily` | report_date, orders_due, low_stock_count, … | command-center 投影 | `sales:read` |

### P1 — 采购 / BOM / 库存流水 / 销售附属

| 语义名 | 物理对象 | 建议列（摘要） | 真表来源 | scope |
| --- | --- | --- | --- | --- |
| 报价用料 | `vw_agent_quote_materials` | quote_material_id, quote_id, sku, qty | `quote_materials` | `sales:read` |
| 订单事件 | `vw_agent_order_events` | event_id, order_id, event_type, created_at | `order_events` | `sales:read` |
| 运营通知 | `vw_agent_notifications` | notification_id, title, status, created_at | `notifications` | `sales:read` |
| 价格等级 | `vw_agent_price_levels` | price_level_id, name, status | `price_levels` | `sales:read` |
| 产品目录 | `vw_agent_catalogs` | catalog_id, name, status | `catalogs` | `sales:read` |
| 目录产品 | `vw_agent_catalog_products` | catalog_product_id, catalog_id, sku | `catalog_products` | `sales:read` |
| 供应商 | `vw_agent_vendors` | vendor_id, name, status, email | `vendors` | `purchasing:read` |
| 供应商货号 | `vw_agent_vendor_items` | vendor_item_id, vendor_id, vendor_sku, item_sku | `vendor_items` | `purchasing:read` |
| 采购订单 | `vw_agent_purchase_orders` | po_id, po_number, vendor_name, status, total, order_date | `purchase_orders` | `purchasing:read` |
| 采购订单行 | `vw_agent_purchase_order_lines` | po_line_id, po_id, sku, qty, received_qty, unit_price | `purchase_order_lines` | `purchasing:read` |
| 采购事件 | `vw_agent_purchasing_events` | event_id, po_id, event_type, created_at | `purchasing_events` | `purchasing:read` |
| MRP 运行 | `vw_agent_mrp_runs` | mrp_run_id, status, started_at, finished_at | `mrp_runs` | `purchasing:read` |
| MRP 计划单 | `vw_agent_planned_orders` | planned_order_id, item_sku, qty, due_date, order_type | `planned_orders` | `purchasing:read` |
| BOM | `vw_agent_boms` | bom_id, parent_sku, status, version | `boms` | `inventory:read` |
| BOM 行 | `vw_agent_bom_lines` | bom_line_id, bom_id, component_sku, qty | `bom_lines` | `inventory:read` |
| 物料分类 | `vw_agent_item_categories` | category_id, name | `item_categories` | `inventory:read` |
| 物料来源 | `vw_agent_product_sources` | source_id, item_sku, url, vendor_name | `product_sources` | `inventory:read` |
| 计量单位 | `vw_agent_uom` | uom_id, code, name | `units_of_measure` | `inventory:read` |
| 库存事务 | `vw_agent_inventory_txns` | txn_id, sku, location_code, qty, txn_type, created_at | `inventory_transactions` | `inventory:read` |
| 材料类型 | `vw_agent_material_types` | material_type_id, name | `material_types` | `inventory:read` |
| 材料库存 | `vw_agent_material_inventory` | material_inv_id, sku, on_hand, unit | `material_inventory` | `inventory:read` |
| 材料卷盘 | `vw_agent_material_spools` | spool_id, material_sku, remaining_qty, status | `material_spools` | `inventory:read` |

### P2 — 工艺 / 设备 / 质量 / 财务

| 语义名 | 物理对象 | 建议列（摘要） | 真表来源 | scope |
| --- | --- | --- | --- | --- |
| 生产工序 | `vw_agent_wo_operations` | wo_op_id, wo_id, seq, status, work_center_id | `production_order_operations` | `production:read` |
| 工单物料 | `vw_agent_wo_materials` | wo_material_id, wo_id, sku, qty_required, qty_issued | `production_order_materials` | `production:read` |
| 工作中心 | `vw_agent_work_centers` | work_center_id, code, name | `work_centers` | `production:read` |
| 工艺路线 | `vw_agent_routings` | routing_id, name, product_sku, status | `routings` | `production:read` |
| 工艺工序 | `vw_agent_routing_operations` | routing_op_id, routing_id, seq, operation_type_id | `routing_operations` | `production:read` |
| 工序类型 | `vw_agent_operation_types` | operation_type_id, code, name | `operation_types` | `production:read` |
| 资源 | `vw_agent_resources` | resource_id, name, work_center_id | `resources` | `production:read` |
| 打印机 | `vw_agent_printers` | printer_id, name, status | `printers` | `production:read` |
| 打印任务 | `vw_agent_print_jobs` | print_job_id, printer_id, wo_id, status | `print_jobs` | `production:read` |
| 设备台账 | `vw_agent_equipment` | equipment_id, name, status | `equipment` | `production:read` |
| 维护记录 | `vw_agent_maintenance_logs` | maint_id, equipment_or_printer_id, performed_at | `maintenance_logs` | `production:read` |
| 维护窗口 | `vw_agent_maintenance_windows` | window_id, resource_id, starts_at, ends_at | `maintenance_windows` | `production:read` |
| 质检单 | `vw_agent_qc_inspections` | inspection_id, wo_id, result, inspected_at | `qc_inspections` | `quality:read` |
| 质量计划 | `vw_agent_quality_plans` | quality_plan_id, product_sku, name | `quality_plans` | `quality:read` |
| 序列号 | `vw_agent_serial_numbers` | serial_id, serial_number, product_sku, order_id | `serial_numbers` | `quality:read` |
| 物料批次 | `vw_agent_material_lots` | lot_id, lot_code, material_sku | `material_lots` | `quality:read` |
| 批次消耗 | `vw_agent_lot_consumptions` | consumption_id, lot_id, wo_id, qty | `production_lot_consumptions` | `quality:read` |
| 报废记录 | `vw_agent_scrap_records` | scrap_id, wo_id, qty, reason_id | `scrap_records` | `quality:read` |
| 报废原因 | `vw_agent_scrap_reasons` | scrap_reason_id, code, name | `scrap_reasons` | `quality:read` |
| 短交关闭 | `vw_agent_close_short` | close_short_id, order_or_wo_id, created_at | `close_short_records` | `quality:read` |
| 发票 | `vw_agent_invoices` | invoice_id, invoice_number, customer_name, status, total | `invoices` | `finance:read` |
| 发票行 | `vw_agent_invoice_lines` | invoice_line_id, invoice_id, description, qty, amount | `invoice_lines` | `finance:read` |
| 收款 | `vw_agent_payments` | payment_id, amount, paid_at, invoice_id, order_id | `payments` | `finance:read` |
| 会计科目 | `vw_agent_gl_accounts` | account_id, code, name, type | `gl_accounts` | `finance:read` |
| 会计期间 | `vw_agent_gl_periods` | period_id, name, starts_on, ends_on, status | `gl_fiscal_periods` | `finance:read` |
| 会计凭证 | `vw_agent_gl_journals` | journal_id, number, posted_at, status | `gl_journal_entries` | `finance:read` |
| 会计分录 | `vw_agent_gl_journal_lines` | journal_line_id, journal_id, account_id, debit, credit | `gl_journal_entry_lines` | `finance:read` |
| 税率 | `vw_agent_tax_rates` | tax_rate_id, name, rate | `tax_rates` | `finance:read` |

### 默认不进 Agent Catalog（除非明确需求）

| 类别 | 真表 / 对象示例 |
| --- | --- |
| 认证与密钥 | `users`, `refresh_tokens`, `password_reset_requests` |
| 系统配置 | `company_settings`, `system_settings`, 许可证 |
| 助手配置 | `assistant_api_tools` |
| 附件/BLOB | `quote_files`, `purchase_order_documents`, `qc_inspection_photos`, `routing_model_files` |
| 细粒度测量 | `qc_inspection_measurements`, `quality_plan_characteristics` |
| 原因/调整码目录（可选升格） | `adjustment_reasons`, `defect_reasons`（报废原因已在 P2） |
| 门户绑定明细 | `customer_catalogs`, `customer_traceability_profiles` |
| 工艺工序物料细节 | `routing_operation_materials`, `production_order_operation_materials`, `production_order_spools` |
| 安全审计明细 | audit export API，非业务事实视图 |
| PRO 专属 | Intake / print-batches / Bambuddy 农场等（可另开连接器扩展章节） |

运行时：`OpcerpConnector.semantic_catalog_list` 注册**已建视图**子集，并按 `Principal.scopes` 过滤。

## WriteIntent

写意图只返回引导 + 深链（如新建 PO）；**不**调用写 API。

## 智能体设置

默认在 **opcerp-agent** `/settings`；可选后期嵌入 OPCERP Admin。

## 验收标准

- [ ] Identity + 库存/报价/订单/Buy List/低库存 API 工具可联调  
- [ ] Catalog 仅含已建视图；scopes 过滤客户/财务等  
- [ ] 无用户 token 时业务查询 401/403  
- [ ] 写意图不打到 OPCERP 写接口  
- [ ] 深链 path 与现行 Admin 路由一致（`/admin/orders` 等）  
- [ ] 语义名与 [`../data/semantic-layer.md`](../data/semantic-layer.md) 一一可对照；真表名与 OPCERP models 一致  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版 |
| 2026-12-15 | 对齐 assistant 工具与 API |
| 2026-12-15 | 管理端设置嵌入说明 |
| 2026-12-16 | 迁入物理映射；补订单/报价工具 |
| 2026-12-16 | 按 OPCERP 全功能域补全语义物理映射 P0–P2 与深链 |
| 2026-12-16 | 对齐 models：目录/MRP/工单物料/短交/会计期间/排除表清单 |
| 2026-12-16 | SqlReadonly→ERP SQL API；`metrics.domain_stats`；migration 115 视图 |
| 2026-12-17 | 链平台语义报表；异常源/写确认动作映射草案 |
