# 数据：Text2SQL 流水线（LLM 生成 SQL）

> 状态：已定稿  
> 修订：2026-12-17 — 执行侧指向 ERP 语义报表平台服务

## 目标

规定 **大模型生成只读 SQL** 的端到端流水线：谁生成、谁校验、谁执行、失败如何降级。

## 非目标

- 不在连接器内调用 LLM  
- 不开放非白名单表 / 写语句  
- 不把 ERP 全库 schema 塞进提示词  

## 流水线

```text
路由 path=text2sql（或 Plan 内调用 sql.*）
  ① sql.schema_lookup
       ← Connector.semantic_catalog_list(Principal)  （已按权限过滤）
  ② sql.propose（Core）
       ← SqlProposeService：LLM（优先）或启发式（无模型时）
       ← 提示词：prompts/sql-propose-v1.md
  ③ Core 静态校验（sql_validate）
       ← 仅 SELECT/WITH、单语句、表白名单、强制 LIMIT
  ④ sql.execute_readonly
       ← Connector → **ERP 语义报表服务**（见 semantic-reporting-service.md）
  ⑤ 回答
       ← 表格直出；可选 synthesize（有模型时）
失败：将错误回灌 propose，≤ max_retries_per_step（默认 2）
仍失败 → needs_clarification 或 failed（model_error / sql_rejected）
```

平台契约：[`semantic-reporting-service.md`](semantic-reporting-service.md)。

| 步骤 | 归属 | 说明 |
| --- | --- | --- |
| ① 目录 | Connector / 平台 Catalog | 不可见对象不得出现在 Catalog |
| ② 生成 | **Core** | 工具 ID `sql.propose`；禁止连接器生成 |
| ③ 校验 | **Core** | 执行前必过；失败不调用上游 |
| ④ 执行 | Connector → **ERP 平台** | **优先** `POST …/agent/sql/readonly`；遗留可选 DSN；再验白名单 |
| ⑤ 展示 | Harness | 不回显 DSN/密钥；执行 `UNSUPPORTED` 时可回退业务 API（如 `metrics.domain_stats`） |

## `sql.propose` 契约

### 输入（逻辑）

```json
{
  "goal": "近 30 天按客户汇总发货金额",
  "catalog": [{"semantic_name":"…","physical_name":"…","description":"…","columns":[]}],
  "dialect": "postgresql",
  "max_limit": 500,
  "prior_error": null
}
```

### 输出（逻辑）

```json
{
  "sql": "SELECT … LIMIT 100",
  "rationale": "string",
  "needs_clarify": false,
  "clarify_questions": [],
  "source": "llm|heuristic"
}
```

| `source` | 条件 |
| --- | --- |
| `llm` | 已配置 `MODEL_BASE_URL` + Key + `sql_propose` 模型且调用成功 |
| `heuristic` | 无模型或 LLM 失败后的安全兜底（仅覆盖明确规则模式） |

`needs_clarify=true` 时 **不得**执行 SQL。

### 模型配置

| 配置 | 来源 |
| --- | --- |
| endpoint | `llm.base_url` / `MODEL_BASE_URL` |
| key | `llm.api_key` / `MODEL_API_KEY` |
| 模型名 | `llm.models.sql_propose` / `MODEL_SQL` |

未配置时：允许 `heuristic`；无法匹配则澄清，**禁止**用无关模板 SQL 冒充结果。

## Core 静态校验规则

| 规则 | 动作 |
| --- | --- |
| 非 `SELECT` / `WITH…SELECT` | 拒绝 |
| 多语句 / `;` 分隔 | 拒绝 |
| DDL/DML/`INTO`/dblink 等 | 拒绝 |
| 表名 ∉ Catalog 物理名 | 拒绝 |
| 无 `LIMIT` | 注入 `LIMIT {max_limit}` 或拒绝（实现选注入） |
| `LIMIT` > 策略上限 | 改写为上限 |

## 纠错

1. 执行返回 `sql_rejected` / 语法错 / 超时 → `prior_error` 回灌 propose（计一次重试）  
2. 次数耗尽 → `needs_clarification`（请缩小范围）或 `failed`  
3. `forbidden` → 立即停止，不重试  

## 权限

- Catalog 与执行均受 `Principal.scopes` 约束（见 [`../security/authz.md`](../security/authz.md)）  
- 无 `inventory:read` 不得生成/执行引用库存视图的 SQL  

## 验收标准

- [x] `sql.propose` 在 Core；连接器不调 LLM  
- [x] 无 LIMIT / 白名单外表在 Core 或连接器被拒  
- [x] 无模型时不返回无关模板当业务答案  
- [x] 越权 scopes 在 Catalog 或执行阶段失败  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-16 | 初稿定稿 |
| 2026-12-16 | 执行通道改为优先 ERP SQL API；UNSUPPORTED 可回退业务 API |
| 2026-12-17 | 链到 semantic-reporting-service 平台规格 |
