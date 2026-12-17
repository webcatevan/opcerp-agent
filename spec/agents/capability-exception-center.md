# 能力域：异常中心

> 状态：草案  
> 修订：2026-12-17 — 聚合运营异常信号；隶属平台助理三件套  
> 总方案：[`../architecture/platform-assistants-program.md`](../architecture/platform-assistants-program.md)

## 目标

为用户提供统一的 **「今天该盯什么」** 能力：

1. 从 OPCERP **已有只读 API** 拉取异常信号（不平行造事实库）  
2. 归一化为 **异常条目（Exception Item）** 队列  
3. 支持对话查询、过滤、排序与深链  
4. 可选给出 **建议动作**（只读建议或跳转 **write-confirm** 草稿，不静默写）

## 非目标

- P1 不做独立告警推送中心（企微/邮件属后续 Outbound）  
- 不在 Agent 内重算 MRP / 重写质检判定  
- 不替代 Admin 各业务列表页的完整筛选体验  
- 不把异常中心做成可写工单系统（ERP 工单仍走 ERP）

## 异常源（P1 映射）

| source_id | 信号含义 | OPCERP 来源（逻辑） | 默认 scope |
| --- | --- | --- | --- |
| `cmd.orders_due` | 今日/逾期到期订单 | `GET /api/v1/command-center/summary`（及衍生） | `sales:read` |
| `cmd.ops_todo` | 指挥中心待办摘要 | 同上 | `sales:read` |
| `buy.shortage` | 采购短缺 / Buy List | `GET /api/v1/buy-list` | `purchasing:read` |
| `inv.low_stock` | 低库存 | `GET /api/v1/items/low-stock` | `inventory:read` |
| `qc.failed_or_pending` | 质检失败或待检队列 | `GET /api/v1/quality/...`（以连接器实测路径为准） | `quality:read` |
| `cap.overload` | 产能过载 | `GET /api/v1/scheduling/capacity/load-balance` | `production:read` |

连接器负责：HTTP → **归一化 Exception Item**；某源未部署 → 跳过并在 `sources_meta` 标记 `unsupported`，整队列仍可返回其它源。

## Exception Item（逻辑 Schema）

```json
{
  "id": "buy.shortage:SKU-001",
  "source_id": "buy.shortage",
  "severity": "high|medium|low",
  "title": "SKU-001 短缺 20",
  "summary": "在手 0，需求 20",
  "entity_type": "item|sales_order|wo|inspection|…",
  "entity_id": "string",
  "metrics": {"need": 20, "on_hand": 0},
  "suggested_actions": [
    {
      "kind": "deeplink",
      "label": "打开 Buy List",
      "url": "/admin/purchasing?tab=buy-list"
    },
    {
      "kind": "write_prepare",
      "label": "生成采购草稿",
      "action_id": "write.draft_po_from_buy_list",
      "args": {"sku": "SKU-001"}
    }
  ],
  "observed_at": "ISO-8601"
}
```

| `suggested_actions.kind` | 行为 |
| --- | --- |
| `deeplink` | 仅导航 |
| `write_prepare` | 转入 **write-confirm**：调用 `write.prepare`，仍须用户确认 |
| `query` | 触发只读追问（如「该 SKU 在途 PO」） |

## 工具 ID

| 工具 | 说明 |
| --- | --- |
| `exceptions.list` | 聚合队列；参数：`sources[]?`、`severity?`、`limit` |
| `exceptions.get` | 单条详情（可选） |
| `exceptions.summary` | 按 source 计数，适合「今天有哪些异常」一句话 |

路由信号示例：「今日异常」「该盯什么」「短缺和质检有什么问题」「异常中心」。

## 聚合策略

1. **并行拉取** 用户有 scope 的源；无 scope 的源不计为错误。  
2. **截断**：每源 `limit_per_source`（默认 20），全局 `max_items`（默认 50）。  
3. **排序**：severity → source 固定优先级 → `observed_at`。  
4. **去重**：同一 `id` 保留更高 severity。  
5. **失败隔离**：单源超时/5xx → 该源 `error`，其它源照常。  
6. **缓存**（可选）：按用户短 TTL（如 30s）防对话连刷。

## 与问数 / 写确认的关系

```text
用户：今天有什么异常？
  → exceptions.summary / list
用户：把第一条短缺生成采购单
  → suggested_actions.write_prepare
  → capability-write-confirm（仍要确认票）
用户：这个 SKU 库存多少？
  → data-query（既有 metrics.stock_by_query）
```

异常中心 **不**自己执行写。

## 对话体验（最低）

1. 摘要：「共 N 条：短缺 x、低库存 y、质检 z…」  
2. 列表：标题 + severity + 一主键指标。  
3. 每条附深链；若有 `write_prepare`，文案标明「需确认后才会提交」。  
4. 全源失败 → 明确失败，不假装「今日无异常」。

## 安全

- 只读聚合；写仅经 write-confirm。  
- 条目不得夹带其它租户/越权实体（ERP API 已按用户过滤为前提）。  
- `trace` 不回显全量原始响应（可留 source 错误码）。  
- 审计：`exceptions.list` 的 source 集合与 item 计数。

## 黄金用例（草案）

| ID | 问句 | 期望 |
| --- | --- | --- |
| E01 | 今天该盯什么 / 有哪些异常 | `exceptions.summary` 或 `list`；path=api |
| E02 | 无 purchasing scope 用户 | 无 buy.shortage 条目；其它源可有 |
| E03 | buy-list 500 | 队列仍含其它源；meta 标记该源失败 |
| E04 | 对短缺说「帮我下 PO」 | 进入 write-confirm，不直接写 |
| E05 | 「异常中心」纯导航 | 可 `nav.open_path` → Admin 异常/指挥中心页（若有） |

## 验收标准

- [ ] ≥3 个源（建议 buy-list、low_stock、command-center）归一化可测  
- [ ] scope 过滤与单源失败隔离单测  
- [ ] E01–E04 路由/执行回归  
- [ ] `connectors/opcerp.md` 列出 source → HTTP  
- [ ] 与 write-confirm 的 `write_prepare` 联调说明写入总方案 P1  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-17 | 草案初版 |
