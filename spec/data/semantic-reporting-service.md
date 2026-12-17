# 数据：语义层 / 报表服务（ERP 平台能力）

> 状态：草案  
> 修订：2026-12-17 — 升格 vw_agent_* + 只读 SQL API 为平台契约  
> 总方案：[`../architecture/platform-assistants-program.md`](../architecture/platform-assistants-program.md)  
> 语义名权威：[`semantic-layer.md`](semantic-layer.md)  
> 执行流水线（Agent 侧）：[`text2sql-pipeline.md`](text2sql-pipeline.md)  
> OPCERP 映射：[`../connectors/opcerp.md`](../connectors/opcerp.md)

## 目标

将现分散在「Agent 附属」的能力明确为 **OPCERP（及兼容 ERP）平台服务**：

1. **语义 Catalog**：已发布的 `vw_agent_*`（或等价投影）清单、列、敏感级、scope  
2. **受控只读 SQL 执行**：`POST /api/v1/agent/sql/readonly`（可演进为 `/api/v1/semantic/sql/readonly`）  
3. **视图生命周期**：migration / 版本号 / 废弃策略  
4. **多客户端**：opcerp-agent、未来 BI、内部作业、Admin 只读探索 **共用同一鉴权与白名单**

## 非目标

- 不提供可写 SQL、DDL、任意 schema 探索  
- 不替代业务 REST 的事务写与领域校验  
- 不要求 Agent 进程持有生产 DB DSN（遗留 DSN 模式仅内网可选，见部署规格）  
- 不在平台服务内调用 LLM（SQL 生成仍在 Agent Core）

## 职责边界

| 层级 | 职责 |
| --- | --- |
| **ERP 平台（本规格）** | 建视图、鉴权、SQL 校验与执行、行数/超时、审计、Catalog 元数据 API |
| **Agent Connector** | `semantic_catalog_list` / `sql_readonly_execute` → 调平台 API；按 Principal 过滤 |
| **Agent Core** | `sql.propose`、静态校验、重试、展示、UNSUPPORTED 回退业务 API |
| **其它客户端** | 可直接调平台 SQL/Catalog；遵守同一契约 |

```text
sql.propose (Agent)
    → sql_validate (Agent)
    → Connector.sql_readonly_execute
         → ERP Semantic Reporting: POST …/sql/readonly
              → validate + READ ONLY txn + vw_agent_* only
              → rows
```

## HTTP 契约（平台）

### 执行：只读 SQL

| 项 | 约定 |
| --- | --- |
| 方法/路径 | `POST /api/v1/agent/sql/readonly`（P0 已有）；P1 可增别名 `/api/v1/semantic/sql/readonly` |
| 鉴权 | Staff（或映射后的业务读角色）Bearer；**用户身份**，禁止匿名 |
| 请求 | `{ "sql": string, "max_rows": int, "timeout_ms": int }` |
| 响应 | `{ ok, columns, rows, row_count, truncated, sql, error? }` |
| 校验 | 仅 `SELECT`/`WITH`；禁止多语句与危险关键字；`FROM/JOIN` 仅 `vw_agent_*`（+ CTE）；强制/截断 LIMIT |
| 执行 | `transaction_read_only` + `statement_timeout`；结果 JSON 友好类型 |

实现参考：OPCERP `agent_sql_service` + migration `115_agent_readonly_views`。

### Catalog（P1）

| 项 | 约定 |
| --- | --- |
| 路径 | `GET /api/v1/semantic/catalog`（草案） |
| 响应 | 对象列表：`semantic_name`, `physical_name`, `columns[]`, `sensitivity`, `required_scope`, `version` |
| 用途 | Agent 可改为优先拉平台 Catalog，减少连接器硬编码全集 |

P0：Agent 连接器内嵌与 migration 对齐的子集 Catalog 可接受。

## 视图生命周期

| 规则 | 说明 |
| --- | --- |
| 命名 | `vw_agent_<snake>` |
| 发布 | Alembic（或等价）migration；禁止仅在文档中「假装存在」 |
| Catalog | **仅注册已落地视图**；未建勿进 |
| 版本 | 平台维护 `semantic_schema_version`（整数或 semver）；破坏性改列须升版本并写迁移说明 |
| 废弃 | `deprecated_at` + 至少一期双写/双列兼容 |
| 口径 | 跨 ERP 语义名见 `semantic-layer.md`；物理列以连接器/平台文档为准 |

### P0 已落地（OPCERP）

与 migration 115 对齐：`vw_agent_customers`、`quotes`、`quote_lines`、`sales_orders`、`sales_order_lines`、`shipments`、`items`、`inventory_balances`、`locations`。

P1+ 按 `connectors/opcerp.md` P0/P1/P2 表继续升格，每升一批更新 Catalog 与版本号。

## 安全

- 与业务写库权限隔离；执行角色 ideally 仅 `SELECT` 于 `vw_agent_*`。  
- scopes：平台侧可做对象级拒绝；行级优先在视图内（租户/组织）强制。  
- 审计：subject、时延、row_count、`ok/error`、sql 指纹（可选存归一化 SQL，注意隐私）。  
- 限流：按用户 / IP 的 QPS 与日配额（P1）。  
- Agent `debug` 轨迹不得带 DSN。

## Agent 侧行为（兼容）

| 事件 | 行为 |
| --- | --- |
| API 404 / 视图缺失 | `UNSUPPORTED`；问数可回退 `metrics.*`（如 domain_stats） |
| `ok=false` 校验失败 | `SQL_REJECTED`；可回灌 propose |
| 超时 | `UPSTREAM_TIMEOUT` / 澄清缩小范围 |

遗留 `OPCERP_READONLY_DSN`：仅文档化为可选；**新部署默认 erp_api**。

## 非 Agent 客户端示例

- Admin「只读 SQL 探索」页（须强警告 + 同白名单）  
- 定时报表作业：服务账号 **只读** + 固定 SQL 模板（禁止拼接用户输入）  
- 外部 BI：经平台 API，不直连业务主库

## 验收标准

- [ ] 平台 SQL API 契约写入 `connectors/opcerp.md` 且与实现一致  
- [ ] 非 Agent 客户端可用同一 Token 跑通一条 `vw_agent_*` COUNT  
- [ ] Catalog（P0 硬编码或 P1 API）与真实视图集合一致  
- [ ] 破坏性视图变更有 version / migration 说明模板  
- [ ] Agent Text2SQL 黄金路径不依赖进程内 DSN  
- [ ] 安全：非法表名 / DDL 被拒的自动化测试  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-17 | 草案初版 |
