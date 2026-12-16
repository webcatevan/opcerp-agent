# Connector SPI：方法级契约

> 状态：已定稿  
> 修订：2026-12-15 — 方法入参/出参与错误枚举

## 目标

规定 Core 与各 ERP 连接器之间的 **稳定 Protocol**：方法、字段、错误码。实现语言为 Python Protocol / ABC，逻辑契约以本文为准。

## 非目标

- 不规定各 ERP 内部表结构  
- 不在 SPI 内生成 SQL 文本（`sql.propose` 属 Core）

## 注册

```text
ConnectorRegistry.register(connector_id: str, connector: ErpConnector)
```

进程启动时注册；`GET /v1/connectors` 反映能力位。

## 能力位（`capabilities`）

| 位 | 含义 |
| --- | --- |
| `identity` | 必需 |
| `metrics` | 逻辑只读工具 |
| `semantic_catalog` | Text2SQL 目录 |
| `sql_readonly` | 只读执行 |
| `deep_link` | 深链 |
| `doc_corpus` | RAG 源 |
| `write_intent` | 写意图引导（可选） |

## 公共类型

### `Principal`

见 [`deployment-and-connectors.md`](deployment-and-connectors.md)；所有业务方法必须携带。

### `SpiError`

| `code` | 含义 | Harness 行为 |
| --- | --- | --- |
| `unauthenticated` | 身份无效 | 401 |
| `forbidden` | 无权限 | 403 |
| `unsupported` | 本连接器无此工具/能力 | 降级 / 澄清 |
| `not_found` | 实体不存在 | 纳入回答或澄清 |
| `validation_error` | 参数非法 | 修正或澄清 |
| `upstream_timeout` | ERP/DB 超时 | 可重试或失败 |
| `upstream_unavailable` | ERP 不可达 | 503 |
| `sql_rejected` | SQL 未过白名单/策略 | 不重试同 SQL |
| `rate_limited` | 上游限流 | 429 / 退避 |
| `internal` | 连接器内部错误 | 500 / failed |

成功响应不得混用 HTTP 异常与业务 `SpiError` 两套无文档语义；实现可二选一，但须映射到上表。

## 方法

### `identity.resolve(authorization_header) -> Principal`

- 输入：原始 `Authorization`（或约定的用户断言头）  
- 输出：标准化 `Principal`（须含可执行的 `scopes` / `roles`；见 [`../security/principal-scopes.md`](../security/principal-scopes.md)）  
- 错误：`unauthenticated` / `upstream_*`  
- **禁止**在 `/me` 失败时静默提权为 admin

### `metrics.list_tools() -> ToolDescriptor[]`

```json
{
  "id": "metrics.buy_list",
  "description": "…",
  "args_schema": {},
  "supported": true
}
```

### `metrics.invoke(principal, tool_id, args) -> ToolResult`

```json
{
  "ok": true,
  "data": {},
  "row_count": 0,
  "truncated": false,
  "deep_links": []
}
```

- `tool_id` 必须是逻辑 ID；未知 → `unsupported`  
- 权限不足 → `forbidden`（不得返回空数据伪装成功）  
- **`data` 必须是逻辑 Schema**（跨 ERP 稳定字段），不得把各家 ERP 原始 JSON 原样丢给 Core。归一化约定见 [`../data/tool-result-schemas.md`](../data/tool-result-schemas.md)；可用代码映射或声明式 `field_map`。

### `semantic_catalog.list_objects(principal) -> SemanticObject[]`

字段至少：`semantic_name`, `physical_name`, `description`, `sensitivity`, `columns[]`, `grain`, `filters_notes`。  
按角色过滤不可见对象。

### `sql_readonly.execute(principal, sql, opts) -> SqlResult`

- `opts`: `{timeout_ms, max_rows}`  
- 连接器内二次校验：仅 SELECT、表白名单、强制 LIMIT  
- 错误：`sql_rejected` / `forbidden` / `upstream_*`

### `deep_link.resolve(principal, entity_type, entity_id) -> {url}`

### `doc_corpus.search(principal, query, top_k) -> Hit[]`

`Hit`: `{id, title, snippet, uri, score, acl_tags}`

### `write_intent.guide(principal, intent_text) -> {message, deep_links[]}`

不执行写；仅引导。

## 健康检查

`connector.health() -> {ok: bool, detail?: string}`  
供 `/readyz` 使用；可用服务账号探活，**不得**用其查业务数据。

## 验收标准

- [ ] mock connector 实现全文方法，供 Core 单测  
- [ ] `unsupported` / `forbidden` 可被黄金用例断言  
- [ ] Core 无 `if connector_id == "opcerp"` 业务分支  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 方法级契约初版 |
