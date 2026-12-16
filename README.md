# opcerp-agent

**opcerp-agent** 是一个可独立部署的 **ERP 智能体（ERP Agent）** 服务：用自然语言查询库存、订单、产能等业务数据，回答制度与操作说明，并在识别到写操作意图时引导用户回到 ERP 确认，而不是代写数据。

面向制造与进销存场景，默认对接 **[OPCERP](https://github.com/webcatevan/opcerp)**（开源 ERP），也可通过 **[连接器（Connector）](spec/connectors/development.md)** 扩展到其它 ERP。服务与具体 ERP 进程解耦，适合作为智能应用、门户或 BFF 背后的统一 Agent 运行时。

设计与行为以仓库内 [`spec/`](spec/) 规格为准（Spec‑Driven Development）；实现代码在 `src/opcerp_agent/`。

## 能做什么

| 能力 | 说明 |
| --- | --- |
| **业务问数** | 如低库存、Buy List、到期订单、按 SKU 查在手/可用等 |
| **自由分析** | 受控 Text2SQL（只读、表白名单、LIMIT），跨表汇总与探索 |
| **复杂计算** | 在无网络沙箱中对已授权数据做二次计算 |
| **知识问答** | RAG：工艺路线、付款条款等概念与制度说明（带引用） |
| **多步任务** | 规划循环：先查短缺再关联未结订单等组合问题 |
| **写意图拦截** | 删除/改单/下单等请求不直接改库，引导至 ERP 确认流 |
| **多 ERP** | 连接器模式：Core 稳定，差异留在 `connectors/*` |

对外 HTTP：`POST /v1/agent/query`（同步）、`/v1/agent/query/stream`（SSE 流式）、`/v1/agent/clarify`（澄清续问）。

## 快速开始

```bash
cd opcerp-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

export DEFAULT_CONNECTOR_ID=mock
opcerp-agent
# 默认监听 http://0.0.0.0:8090
```

浏览器打开设置页（无需 ERP 登录）：[http://127.0.0.1:8090/settings](http://127.0.0.1:8090/settings)

```bash
curl -s localhost:8090/healthz

curl -s -X POST localhost:8090/v1/agent/query \
  -H 'Authorization: Bearer alice' \
  -H 'Content-Type: application/json' \
  -d '{"message":"低库存物料列表","connector_id":"mock"}'
```

对接真实 OPCERP：

```bash
export DEFAULT_CONNECTOR_ID=opcerp
export OPCERP_BASE_URL=https://your-erp.example.com
```

可选：`pip install -e ".[agentscope]"` 以启用 AgentScope 相关执行引擎。

## 连接器与配置

Agent **不**直接绑定某一家 ERP 源码。Core 只认 **Connector SPI**；每家 ERP 一个连接器包，把「逻辑工具」映射到该系统的只读 API / SQL / 文档源。开发新连接器请遵循 **[连接器开发规范](spec/connectors/development.md)**。

```text
客户端（OPCERP 智能应用 / 其它门户）
        │  Bearer 用户令牌
        ▼
   opcerp-agent（路由 / Plan / 沙箱）
        │  Connector SPI
        ▼
   connector.opcerp / connector.<其它ERP>
        │  同一用户令牌调业务只读接口
        ▼
      各 ERP 后端
```

### 配置写在哪

| 配置项 | 方式 | 说明 |
| --- | --- | --- |
| 默认连接器、OPCERP 地址、模型、引擎 | 环境变量 或 **[/settings](http://127.0.0.1:8090/settings)** | 设置页持久化到 `SETTINGS_FILE`（默认 `data/settings.json`） |
| 逻辑工具 → 物理 API | **连接器实现 + 规格** | 不是把 ERP 全量 OpenAPI 扔给模型 |
| 语义表 / Text2SQL 白名单 | `spec/data/semantic-layer.md` + 连接器 `SemanticCatalog` | 按 ERP 维护只读视图 |
| 请求覆盖连接器 | Body `connector_id` 或头 `X-Connector-Id` | 须策略允许 |

查看本进程已注册连接器：`GET /v1/connectors`。

### 逻辑工具（跨 ERP 稳定名）

路由与模型只看见逻辑 ID，例如：

- `metrics.low_stock`、`metrics.buy_list`、`metrics.stock_by_query`
- `sql.schema_lookup` / `sql.execute_readonly`
- `rag.search` / `sandbox.run_python`

OPCERP 首发映射见 [`spec/connectors/opcerp.md`](spec/connectors/opcerp.md)；代码在 [`src/opcerp_agent/connectors/opcerp/`](src/opcerp_agent/connectors/opcerp/)。  
新增或变更「ERP 能提供哪些只读能力」时：**先改该连接器规格，再改连接器代码**（SDD）。

各家 ERP 返回字段名不同（如 `on_hand_qty` vs `on_hand`）：**在连接器内归一化**为逻辑 Schema，Core 不解析各家原始 JSON。约定见 [`spec/data/tool-result-schemas.md`](spec/data/tool-result-schemas.md)；实现可参考 [`normalize.py`](src/opcerp_agent/connectors/normalize.py) 的 `field_map`。

**用户业务权限**在 ERP 维护；连接器把身份映射为 `Principal.scopes`（见 [`spec/security/principal-scopes.md`](spec/security/principal-scopes.md)）。  
**Text2SQL**：Core `sql.propose`（LLM 或启发式）→ 静态校验 → 连接器执行（[`spec/data/text2sql-pipeline.md`](spec/data/text2sql-pipeline.md)）。

SPI 方法契约：[`spec/architecture/connector-spi.md`](spec/architecture/connector-spi.md)。  
部署与多 ERP：[`spec/architecture/deployment-and-connectors.md`](spec/architecture/deployment-and-connectors.md)。

## 三方 / 客户端如何接入

### 1）门户或智能应用（调用方）

典型做法：**ERP 后端做薄 BFF**，浏览器不直连 agent 内网地址。

1. 用户仍在 ERP 登录。  
2. 前端把自然语言交给 ERP 的 `/api/.../assistant`（或等价接口）。  
3. ERP 后端转发到 agent：

```http
POST {OPCERP_AGENT_URL}/v1/agent/query
Authorization: Bearer <用户原样 JWT>
Content-Type: application/json

{
  "message": "低库存物料列表",
  "connector_id": "opcerp",
  "thread_id": "optional-uuid",
  "locale": "zh-CN"
}
```

4. 按 `status` 展示：`completed` → `answer.markdown`；`needs_clarification` → 澄清后续问。  
5. **必须**透传用户令牌；禁止仅用服务账号代替用户查业务数据。

流式：`POST /v1/agent/query/stream`（SSE）。契约见 [`spec/api/agent-http.md`](spec/api/agent-http.md)。

### 2）对接另一套 ERP（做新连接器）

完整清单见 **[连接器开发规范](spec/connectors/development.md)**（规格 → 实现 → 归一化 → 注册 → 验收）。

摘要：

1. 新增规格 `spec/connectors/<erp_id>.md`（能力矩阵、逻辑工具 → 该 ERP API/视图）。  
2. 实现 `src/opcerp_agent/connectors/<erp_id>/`，满足 SPI。  
3. 在 [`bootstrap.py`](src/opcerp_agent/bootstrap.py) `registry.register(...)`。  
4. 配置 `DEFAULT_CONNECTOR_ID=<erp_id>`，或请求里带 `connector_id`。  
5. 用 [`spec/agents/routing-golden-cases.md`](spec/agents/routing-golden-cases.md) 做回归；可用 `mock` 测 Core。

**禁止**在 Harness / 路由里写 `if connector == "xxx"` 业务分支；差异只留在连接器内。

可先对照 `connectors/mock`（单测）与 `connectors/opcerp`（首发参考实现）。

### 3）只读 API 由谁维护

| 系统 | 维护内容 |
| --- | --- |
| 各 ERP 自身 | 真实 HTTP/SQL 接口与权限 |
| **本仓库连接器** | 告知 agent「允许调用哪些逻辑工具、对应哪条物理接口」 |
| ERP 内置助手工具表（如 OPCERP `assistant_api_tools`） | 仅服务 ERP **本机**智能应用；**不会**自动同步到 agent |

要对齐能力时：以连接器规格/代码为 agent 侧真相来源，并与 ERP 只读 API 文档保持一致。

## 测试

```bash
pytest -q
```

## 仓库结构

| 路径 | 说明 |
| --- | --- |
| `spec/` | 产品与技术规格（架构、API、安全、连接器、黄金用例等） |
| `spec/connectors/` | 各 ERP 连接器映射规格；[开发规范](spec/connectors/development.md) |
| `src/opcerp_agent/gateway/` | FastAPI 入口与鉴权 |
| `src/opcerp_agent/harness/` | 总控编排、路径路由、工具网关 |
| `src/opcerp_agent/engines/` | 多步规划执行引擎 |
| `src/opcerp_agent/connectors/` | ERP 连接器实现（mock / opcerp / …） |
| `src/opcerp_agent/settings/` | 运行时设置服务与 `/settings` 页 |
| `tests/` | 路由与 API 回归测试 |

## 常用配置

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `DEFAULT_CONNECTOR_ID` | `mock` | 默认连接器：`mock` / `opcerp` / 自研 id |
| `EXECUTION_ENGINE` | `agentscope` | 多步引擎：`noop` / `simple` / `agentscope` |
| `OPCERP_BASE_URL` | `http://127.0.0.1:8000` | OPCERP 服务根地址（opcerp 连接器） |
| `MAX_STEPS` | `8` | 多步任务最大步数 |
| `SETTINGS_AUTH_MODE` | `open` | 设置页鉴权：`open` / `token` |
| `SETTINGS_TOKEN` | （空） | `token` 模式下的共享口令 |
| `SETTINGS_FILE` | `data/settings.json` | 设置持久化路径 |
| `MODEL_BASE_URL` / `MODEL_API_KEY` | （空） | 大模型；也可在 `/settings` 填写 |

运行时设置页：本服务 **`/settings`**（不需 OPCERP 登录）。规格：  
[`spec/ui/admin-settings.md`](spec/ui/admin-settings.md)、[`spec/api/settings-http.md`](spec/api/settings-http.md)。

更多契约与安全边界见 [`spec/README.md`](spec/README.md)。
