# 能力域：数据查询与分析（多路径）

> 状态：已定稿  
> 修订：2026-12-15 — 沙箱唯一入口；工具表对齐 OPCERP；方案 B

## 目标

规定 **data-query** 能力域：简单指标走 API、探索走 Text2SQL、计算走沙箱、概念走 RAG、多步走规划循环。  
总控分发见 [`erp-agent.md`](erp-agent.md)。

## 非目标

- 不规定模型供应商（见 `architecture/harness-and-execution-engine.md`）  
- 不展开 SQL 方言细节（见 `data/semantic-layer.md`）  
- 不处理写库事务（写意图由总控拦截）  

## 本域角色

| 角色 | 职责 |
| --- | --- |
| **Path Router** | 分到 API / Text2SQL / Sandbox / RAG / Plan；可输出「需澄清」 |
| **API Worker** | 调用连接器逻辑工具（只读） |
| **SQL Worker** | 生成并执行受限 SQL |
| **Sandbox Worker** | 经 Tool Gateway 调 `sandbox.run_python` |
| **RAG Worker** | 手册/制度检索作答 |
| **Planner** | 多步调度；默认 ExecutionEngine → AgentScope |

## 路径路由决策表

优先级：**澄清 → 规则命中 →（可选）LLM → 默认 Plan 或 Text2SQL**。

| # | 信号（示例） | 路径 | 说明 |
| --- | --- | --- | --- |
| 0 | 缺时间范围 / 缺物料编码 / 指代不清 | **澄清** | 最多 1～3 个关键问题 |
| 1 | 「今天到期订单数」「低库存」「Buy List」 | **API** | 已注册逻辑工具 |
| 2 | 「按客户汇总近 30 天销售额」等探索 | **Text2SQL** | 语义层覆盖的表 |
| 3 | 「按阶梯价重算毛利」 | **沙箱** | 输入来自 API/SQL |
| 4 | 「什么是工艺路线」「付款条款怎么规定」 | **RAG** | 制度/手册 |
| 5 | 「先查库存不足再按供应商分组」 | **规划循环** | 可组合 1～4 |
| 6 | 无法判定 | **规划** 或 **API + 澄清** | 禁止无约束 Text2SQL |

### 路径组合

- 可串联：API→沙箱；SQL→沙箱；Plan 内任意只读路径。  
- 纯制度问题勿只丢 SQL；简单计数勿无必要 Text2SQL。  
- 规则表优先于 LLM 路由。  
- 单路径 **不**加载 AgentScope；仅 Plan 进入引擎。

## 工具白名单（逻辑名，跨 ERP）

由 **Connector** 映射到物理 API/SQL。禁止模型任意拼 URL。  
所有工具（含沙箱）经 **Tool Gateway**：校验 → AuthZ → 执行 → 截断。

### API

| 工具 ID | 用途 |
| --- | --- |
| `metrics.inventory_summary` | 库存汇总 |
| `metrics.stock_by_query` | 按关键字/SKU 查库存 |
| `metrics.orders_due_today` | 今日到期订单 |
| `metrics.orders_by_customer` | 按客户名查订单列表 |
| `metrics.quotes_by_query` | 按产品名/单号/客户查报价 |
| `metrics.shipments_by_query` | 按产品/订单/客户查发货 |
| `metrics.domain_stats` | 全局客户/报价/订单数量（无具体客户名） |
| `metrics.low_stock` | 低库存 |
| `metrics.buy_list` | Buy List / 短缺 |
| `metrics.capacity_today` | 产能/机台摘要 |
| `metrics.command_summary` | 今日运营摘要 |
| `nav.open_entity` | 深链 |
| `nav.open_path` | 打开固定管理端页 |

连接器 `unsupported` → 降级或澄清。映射见 `connectors/opcerp.md`。

### Text2SQL

| 工具 ID | 约束 |
| --- | --- |
| `sql.schema_lookup` | SemanticCatalog（已按 scopes 过滤） |
| `sql.propose` | **Core** 生成（LLM 或启发式）；见 `data/text2sql-pipeline.md` |
| `sql.execute_readonly` | Core 校验后 → 连接器调 ERP 只读 SQL API（或遗留 DSN）、白名单、LIMIT、超时 |

### 沙箱 / RAG / 规划元工具

| 工具 ID | 用途 |
| --- | --- |
| `sandbox.run_python` | **唯一**沙箱入口；无网络、资源限额 |
| `rag.search` / `rag.answer` | 须带 citations |
| `plan.propose_steps` / `plan.ask_user` / `plan.finish` | 规划循环 |

AgentScope **不得**再暴露第二套沙箱或 HTTP 工具。

## 纠错策略

| 失败 | 动作 |
| --- | --- |
| SQL 错 / 超时 / 可疑 0 行 | ≤2 次改写；仍失败则澄清或降级 API |
| API 参数非法 | 修正或澄清 |
| 沙箱异常 | 摘要错误；可换路径 |
| RAG 无命中 | 说明文档未覆盖 |
| 越权 | 立即停止并审计 |
| 引擎预算耗尽 | `failed` + `budget_exceeded` |

## 回答规范

1. 结论  2. 口径  3. 依据（工具/引用）  4. 可选下一步/深链  

提示词：`prompts/synthesize-v1.md`。

## 验收标准

- [ ] 路由黄金用例（含 G13–G15）可自动跑  
- [ ] 白名单外工具拒绝  
- [ ] 澄清轮无副作用  
- [ ] 沙箱仅一入口  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版（Data Agent） |
| 2026-12-15 | 更名为能力域；归属 opcerp-agent |
| 2026-12-15 | 方案 B、工具表、沙箱唯一入口 |
| 2026-12-16 | 补 shipments / domain_stats；SQL 执行经 ERP API |
