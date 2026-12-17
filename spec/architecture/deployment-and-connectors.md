# 独立部署与多 ERP 连接器

> 状态：已定稿  
> 修订：2026-12-15 — SPI 方法级见 connector-spi；会话与沙箱组件

## 目标

规定 **opcerp-agent** 以 **独立可部署服务** 为默认形态；通过 **ERP Connector（连接器）** 对接后端业务系统。

- **当前**：实现并交付 `connector.opcerp`
- **将来**：可插拔增加 `connector.<erp_id>`（其它开源/商业 ERP），**不改** Agent 核心路由与规划循环

## 非目标

- 不在本服务内实现完整 ERP  
- 不要求所有 ERP 暴露相同物理表结构（语义层按连接器映射）  
- 第一期不强制多租户「一进程挂多家 ERP」（可后期扩展 `tenant → connector`）

## 逻辑架构

```text
┌──────────────────────────────────────────────────────────┐
│  客户端（OPCERP 智能应用 / 其它门户 / API 调用方）            │
└────────────────────────────┬─────────────────────────────┘
                             │ HTTPS  + 用户身份断言
                             ▼
┌──────────────────────────────────────────────────────────┐
│                 opcerp-agent（独立进程）                 │
│  ┌─────────┐  ┌──────────────────────────────────────┐  │
│  │ Gateway │→ │ Core Harness：总控 + 能力域 + Plan    │  │
│  │ AuthZ   │  │ Plan→ExecutionEngine→AgentScope      │  │
│  └─────────┘  └───────────────┬──────────────────────┘  │
│                               │ Connector SPI            │
│               ┌───────────────┼───────────────┐          │
│               ▼               ▼               ▼          │
│        connector.opcerp  connector.xxx   connector.yyy   │
│        (API+SQL+深链+文档源)  (未来)         (未来)        │
└──────────────────────────────────────────────────────────┘
```

**Core** 只依赖 **Connector SPI**（方法级契约见 [`connector-spi.md`](connector-spi.md)），不 `import` OPCERP 业务代码。  
Plan 执行经 **ExecutionEngine** 适配，默认内嵌 AgentScope；边界见 [`harness-and-execution-engine.md`](harness-and-execution-engine.md)。

## 部署形态

| 形态 | 说明 | 推荐 |
| --- | --- | --- |
| **独立服务（默认）** | 独立镜像 / compose / k8s；自有配置与密钥 | ✅ 默认 |
| 边车 | 与 OPCERP 同 Pod，仍进程隔离 | 可选 |
| ~~进程内嵌 OPCERP~~ | 仅作过渡/开发便利，**不得**作为多 ERP 扩展方式 | 不推荐长期 |

独立部署最低组件：

1. **agent API** 进程（Python 3.11+）  
2. **配置**：默认 `ERP_CONNECTOR=opcerp`、连接器端点、`MODEL_*`、`EXECUTION_ENGINE`  
3. **会话存储**：生产须持久化（见 `data/session-store.md`）；开发可用内存  
4. **可选**：Postgres（会话/审计）、向量库、对象存储（RAG / 大结果 ref）、沙箱运行时  
5. **网络**：能访问目标 ERP API（含 Text2SQL 的 `/api/v1/agent/sql/readonly`）；遗留模式下可另访只读库；**沙箱默认无出网**  

健康检查：`GET /healthz`、`GET /readyz`（ready 含默认连接器探测；可选会话存储）。

资源建议（初版）：API 2 CPU / 2GB；启用沙箱另加隔离配额；无强制 GPU。

## Connector SPI（连接器必须实现的能力）

每个连接器用稳定 `connector_id`（如 `opcerp`、`odoo`、`erpnext`）注册。  
**方法签名、错误码、返回体** 以 [`connector-spi.md`](connector-spi.md) 为准；下表为能力面摘要。

| 能力面 | 接口语义 | 用于路径 |
| --- | --- | --- |
| **Identity** | 校验/解析用户断言 → 标准化 `Principal` | 全路径 |
| **Metrics / Tools** | 按 **逻辑工具 ID** 执行只读工具 | API |
| **SemanticCatalog** | 语义表/字段/口径 → 物理视图名 | Text2SQL |
| **SqlReadonly** | 只读通道执行已校验 SQL | Text2SQL |
| **DeepLink** | 逻辑实体 → 前端 URL | 回答深链 |
| **DocCorpus** | RAG 语料源（手册 URL、目录、ACL 标签） | RAG |
| **WriteIntent** | （可选）写操作引导，**不代写** | 拒写 UX |

### 逻辑工具 ID（跨 ERP 稳定）

Core 与路由只认逻辑名，例如：

- `metrics.inventory_summary`
- `metrics.orders_due_today`
- `metrics.low_stock`
- `metrics.buy_list`

连接器负责映射到具体 REST/RPC。某 ERP 不支持的工具：返回 `unsupported`，Router/Plan 降级或澄清。

### 标准化 Principal

```json
{
  "connector_id": "opcerp",
  "subject": "user:42",
  "display_name": "…",
  "roles": ["operator"],
  "scopes": ["inventory:read", "sales:read"],
  "tenant_id": "optional",
  "claims": {}
}
```

行级权限：优先在连接器/ERP 侧强制；Agent 不得用「全局只读账号」代替用户身份查业务数据（服务账号仅用于健康检查或元数据，见安全规格）。

## 首发连接器：`opcerp`

| SPI | OPCERP 映射（摘要） |
| --- | --- |
| Identity | 校验 OPCERP 签发的 JWT/Cookie 会话，或 OPCERP 提供的 introspection |
| Metrics | 现有 `/api/v1/...` 只读接口或 assistant 白名单 handler |
| SemanticCatalog | 物理视图/表由各连接器规格维护（语义名见 `data/semantic-layer.md`；opcerp 见 `connectors/opcerp.md`） |
| SqlReadonly | 受控只读 SQL API（推荐）或专用只读 DB role + 表白名单 |
| DeepLink | OPCERP 前端路由 |
| DocCorpus | OPCERP docs / 运营手册目录 |

配置示例（逻辑）：

```yaml
connector:
  id: opcerp
  base_url: https://erp.example.com
  auth:
    mode: bearer_passthrough   # 客户端传来的用户 token 原样调 ERP
  sql:
    # 推荐：经 ERP API 执行（Bearer 透传）；DSN 仅遗留/内网可选
    execute_via: erp_api   # erp_api | dsn
    dsn_env: OPCERP_READONLY_DSN
  rag:
    roots: ["https://erp.example.com/docs/"]
```

## 未来连接器接入步骤（SDD）

1. 在 `spec/connectors/<id>.md` 写能力矩阵与映射表（草案 → 定稿）  
2. 实现 `connectors/<id>/` 包，注册到 SPI  
3. 配置 `ERP_CONNECTOR=<id>` 或请求级 `connector_id`（若启用多连接器）  
4. 跑黄金用例 + 该 ERP 的权限回归  

**禁止**：在 Core 里写 `if connector == "opcerp"` 业务分支；差异留在连接器内。

## 多连接器（远期）

| 模式 | 说明 |
| --- | --- |
| 单连接器进程 | 一部署挂一个 ERP（默认，简单） |
| 请求指定 | Header / body：`connector_id`；须鉴权允许该连接 |
| 租户路由 | `tenant_id → connector_id` 配置表 |

第一期只要求 **单连接器进程** 可独立上线。

## 客户端集成（OPCERP）

OPCERP 智能应用作为 **Client**：

1. 用户登录仍在 OPCERP  
2. 问数时 OPCERP（或浏览器）调用 ERP Agent `POST /v1/agent/query`，带：  
   - `Authorization`（用户令牌）  
   - 可选 `X-Connector-Id: opcerp`  
3. ERP Agent 用该令牌经 `connector.opcerp` 访问 ERP  

OPCERP **不**再内嵌 Agent 引擎为唯一实现；可保留薄 BFF 转发。

## 验收标准

- [ ] 无 OPCERP 源码在同一进程内也可启动 Agent（用 mock connector 测 Core）  
- [ ] 切换连接器只需配置 + 连接器包，不改 Router/Plan 代码路径  
- [ ] `connector.opcerp` 能完成 API / SQL / RAG 至少各 1 条黄金用例  
- [ ] 文档中明确「独立部署」为默认  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版：独立部署 + Connector SPI |
| 2026-12-15 | 对齐方案 B：Harness + AgentScope |
| 2026-12-15 | 会话组件、SPI 方法级文档、资源建议 |
