# Harness 与执行引擎（方案 B：内嵌 AgentScope）

> 状态：已定稿  
> 修订：2026-12-15 — 补全 Engine 契约、运行时、沙箱唯一入口、模型与预算

## 目标

规定 **opcerp-agent** 的分层：**自研 Harness** 拥有边界与决策权；**AgentScope** 仅作为可替换的 **Plan 执行引擎**，加速多步循环、流式事件与沙箱编排。

## 非目标

- 不把业务路由、鉴权、Connector 映射写进 AgentScope Agent/Tool 定义  
- 不 All-in AgentScope 全栈（会话、网关、多租户均不交给框架）  
- 不排除未来把引擎换成 LangGraph / 自研循环（须经同一适配层）

## 决策摘要

| 选型 | 结论 |
| --- | --- |
| **方案** | **B**：Harness 内嵌 AgentScope 跑 Plan 循环 |
| **运行时语言** | **Python 3.11+**（与 AgentScope 生态一致）；对外 HTTP 同进程提供 |
| **自研** | Gateway、AuthZ、能力域/路径路由、Connector SPI、语义层、会话、审计、HTTP |
| **AgentScope** | STEP_LOOP 编排、模型调用、流式产出 |
| **沙箱** | **唯一入口** `sandbox.run_python`（经 Tool Gateway）；AS 不得另起可出网沙箱 |
| **可替换性** | Core 只依赖 `ExecutionEngine`；业务代码禁止散落 `import agentscope` |

## 仓库目录（约定）

```text
opcerp-agent/
  spec/                          # 规格（本文档所属）
  src/
    opcerp_agent/
      gateway/                   # HTTP、鉴权入口、限流
      harness/                   # 总控、路由、Tool Gateway、预算门禁
      capabilities/
        data_query/              # 单路径 Workers
      engines/
        base.py                  # ExecutionEngine Protocol
        agentscope_engine.py     # 唯一允许 import agentscope 的模块
        noop_engine.py           # 单测 / 降级
      connectors/
        spi.py                   # SPI Protocol + 错误枚举
        opcerp/                  # 首发连接器
        mock/                    # 单测
      session/                   # 会话存储实现
      audit/                     # 审计写入
      prompts/                   # 版本化提示词加载
  tests/
  pyproject.toml
  README.md
```

## 分层逻辑

```text
┌─────────────────────────────────────────────────────────────┐
│ Gateway + AuthZ（自研）                                       │
└────────────────────────────┬────────────────────────────────┘
                             ▼
┌─────────────────────────────────────────────────────────────┐
│ Harness / Orchestrator（自研）                                │
│  能力域 · 路径路由 · 写意图 · 澄清 · 预算/步数门禁              │
│  Tool Gateway：入参校验 → AuthZ → Connector → 截断            │
└───────────────┬─────────────────────────────┬───────────────┘
                │ 单路径                        │ Plan
                ▼                             ▼
         Workers（自研）              ExecutionEngine 适配层
                                              │
                                              ▼
                                         AgentScope
```

**原则**：AgentScope **看不见** ERP 凭证与物理 API；只看到 Harness 注入的已授权逻辑工具与截断后的观察结果。

## 职责对照

| 职责 | 归属 |
| --- | --- |
| `connector_id` / Identity | Harness + Connector.Identity |
| 能力域 / 路径路由 | Harness（规则表优先，可选 LLM Router） |
| 写意图拒绝 | Harness |
| Plan 状态机语义 | `workflows/plan-execute-loop.md` |
| STEP_LOOP 执行 | ExecutionEngine → 默认 AgentScope |
| 逻辑工具 / 沙箱 | **仅** Tool Gateway |
| 流式事件对外映射 | Harness → HTTP SSE |
| 审计 / 指标 | Harness |

## ExecutionEngine 正式契约

### Protocol（逻辑）

```text
run_plan(req: PlanRequest) -> PlanResult
stream_plan(req: PlanRequest) -> Iterator[EngineEvent]
```

`run_sandbox` **不**作为 Engine 公开方法；沙箱一律走工具 `sandbox.run_python`。

### `PlanRequest`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `thread_id` | string | 会话 |
| `goal` | string | 用户目标（可含澄清合并后的文本） |
| `locale` | string | 如 `zh-CN` |
| `allowed_tools` | string[] | 本轮白名单工具 ID |
| `tool_schemas` | object[] | JSON Schema 摘要（由 Harness 生成） |
| `context_summary` | string | 截断后的只读上下文（禁止塞入密钥/DSN） |
| `prior_step_refs` | string[] | 中间结果引用 ID |
| `policy` | object | 见下表 |
| `cancel_token` | opaque | 可选；Gateway 取消时触发 |

### `policy`

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `max_steps` | 8 | 含重试 |
| `max_retries_per_step` | 2 | |
| `max_clarify_questions` | 3 | |
| `wall_clock_ms` | 60000 | 整轮墙钟 |
| `max_output_tokens` | 实现可配 | 单轮模型输出上限 |
| `max_tool_result_chars` | 8000 | 回灌观察前截断 |

### `PlanResult`

| 字段 | 说明 |
| --- | --- |
| `status` | `finish` \| `clarify` \| `failed` \| `cancelled` \| `budget_exceeded` |
| `answer_markdown` | `finish` 时可选草案（最终综合可由 Harness synthesize） |
| `questions` | `clarify` 时 |
| `error_code` | `failed` / `budget_exceeded` 时，见错误码表 |
| `steps` | 轨迹：`[{step, tool, ok, ms, error_code?}]` |
| `usage` | `{prompt_tokens, completion_tokens, model}` |

### `EngineEvent`（流式）

| `type` | 载荷 |
| --- | --- |
| `step_start` | `{step, intent?}` |
| `tool_call` | `{step, tool, args_redacted}` |
| `tool_result` | `{step, tool, ok, ms, preview}` |
| `token` | `{text}` |
| `clarify` | `{questions[]}` |
| `end` | 同 `PlanResult` 摘要 |
| `error` | `{error_code, message}` |

### 错误码（引擎 → Harness）

| `error_code` | 含义 | 建议 HTTP |
| --- | --- | --- |
| `engine_unavailable` | AS 未加载/崩溃 | 503 |
| `model_error` | 模型提供方失败 | 502 / 503 |
| `budget_exceeded` | 步数/时间/token | 504 或 200+`failed` |
| `cancelled` | 客户端取消 | 499 / 200+`cancelled` |
| `tool_forbidden` | 工具不在白名单（防御） | 200+`failed` |
| `internal` | 其它 | 500 |

Harness 可将部分错误映射为 `POST /v1/agent/query` 的 `status=failed`（见 API 规格），避免全部打成 5xx。

### 工具注入规则

1. Harness 构造本轮 `allowed_tools`（白名单子集）。  
2. 适配层包装为引擎 Tool：调用 **只** 转发到 Tool Gateway。  
3. 禁止引擎侧：任意 HTTP、任意 SQL、读宿主机密钥、自建网络沙箱。  
4. `plan.ask_user` / `plan.finish` → CLARIFY / END。

### 配置

| 配置项 | 示例 | 说明 |
| --- | --- | --- |
| `EXECUTION_ENGINE` | `agentscope` \| `noop` \| `custom` | Plan 默认 `agentscope` |
| `AGENTSCOPE_MODEL_*` | provider / model / base_url | 仅 `engines/agentscope_*` 读取 |
| `AGENT_POLICY_*` | max_steps 等 | 可覆盖 workflow 默认值（只许收紧） |

管理员可通过设置 API / UI 持久化上述项（优先级见 [`runtime-settings.md`](runtime-settings.md)）；环境变量仍作启动默认值。

单路径（纯 API / 单次 Text2SQL / RAG）**不**进入 AgentScope。

## 沙箱唯一入口

| 规则 | 说明 |
| --- | --- |
| 工具 ID | 仅 `sandbox.run_python` |
| 调用方 | 单路径 Sandbox Worker **或** Plan 内工具调用，均经 Tool Gateway |
| 实现 | Harness 托管（subprocess / bubblewrap / 容器）；**不是** AgentScope 私有沙箱直出网 |
| 约束 | 无网络、无宿主机 FS（除只读输入临时目录）、CPU/内存/时间限额见 `security/authz.md` |
| 数据 | 只能看见本轮已授权工具返回的数据引用 |

## 模型分工

| 角色 | 用途 | 建议 |
| --- | --- | --- |
| `router` | 可选 LLM 路径选择 | 小模型 / 低延迟；规则未命中时才调用 |
| `planner` | Plan 循环 | 中等推理；AgentScope 默认模型 |
| `sql_propose` | Text2SQL 生成 | 偏代码/SQL 能力；温度低 |
| `synthesize` | 最终回答润色 | 可与 planner 同模型 |
| `rag_answer` | 带引用作答 | 中小模型即可 |

配置键：`MODEL_ROUTER`、`MODEL_PLANNER`、`MODEL_SQL`、`MODEL_SYNTHESIZE`、`MODEL_RAG`。  
失败降级：`router` 失败 → 规则默认 `plan` 或 `clarify`；`sql_propose` 失败 → 澄清或 API 降级；`planner` 失败 → `status=failed` + `model_error`。

国内部署默认允许兼容 OpenAI API 的端点（Qwen / DeepSeek 等）；具体供应商写在部署配置，不写死在 Core。

## 预算与限流（Harness）

| 维度 | 默认建议 | 说明 |
| --- | --- | --- |
| 每用户 QPS | 2 | Gateway |
| 每用户日请求 | 实现可配 | |
| 并发 Plan | 每进程 8 | 超出排队或 429 |
| `wall_clock_ms` | 60000 | |
| `max_steps` | 8 | |
| 单工具结果 | 8KB 截断 | |
| SQL LIMIT | ≤ 500 | 语义层 |
| 沙箱 wall | ≤ 10s | |

超限：`budget_exceeded` 或 HTTP 429/504；须审计。

## 落地顺序

1. Harness + mock Connector + 单路径 API  
2. Tool Gateway（含沙箱工具，可先 stub）  
3. ExecutionEngine + AgentScope Plan  
4. SSE 流式  
5. 沙箱加固验收后对业务开放  

## 验收标准

- [ ] `EXECUTION_ENGINE=agentscope|noop` 可切换；SPI 单测不依赖 AS  
- [ ] AS 无法绕过 Tool Gateway  
- [ ] 单路径在关闭引擎时可用  
- [ ] 沙箱无第二入口  
- [ ] 审计含 `engine`、`model`、步骤轨迹  
- [ ] 超 `max_steps` / 越权与 workflow、authz 一致  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 方案 B 初稿 |
| 2026-12-15 | Engine 契约、目录、沙箱唯一入口、模型与预算 |
