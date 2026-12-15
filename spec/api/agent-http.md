# API：opcerp-agent HTTP 契约（v1）

> 状态：已定稿  
> 修订：2026-12-15 — 补全流式 SSE、失败 status、会话错误码

## 目标

定义 **独立部署** 的 **opcerp-agent** 对客户端（OPCERP 智能应用及其它门户）的 HTTP 契约。

## 非目标

- 不替代各 ERP 自身的 CRUD API  
- 不规定 WebSocket（SSE 为 v1 流式标准）  
- 运行时设置（模型/连接器/引擎）见 [`settings-http.md`](settings-http.md)（草案）

## 鉴权

| 模式 | 说明 |
| --- | --- |
| 用户令牌透传（推荐） | `Authorization: Bearer <user_token>`；Agent 调 ERP 时原样携带 |
| 服务间 + 用户断言 | mTLS / 服务令牌之外，必须带标准化用户声明 |

禁止：仅用服务账号、不带用户上下文查业务数据。

可选头：

- `X-Connector-Id: opcerp` — 覆盖默认连接器（须策略允许）  
- `X-Request-Id` — 追踪（亦作 trace_id）  

## 端点

### `GET /healthz`

进程存活。

### `GET /readyz`

就绪：默认连接器 `health()` 通过；可选检查会话存储。

### `GET /v1/connectors`

列出已注册连接器及能力位。

### `POST /v1/agent/query`

单轮智能体请求（同步返回；可含多步 Plan）。

**Request**

```json
{
  "thread_id": "optional-uuid",
  "message": "近 7 天按客户汇总发货金额",
  "locale": "zh-CN",
  "connector_id": "opcerp",
  "options": {
    "allow_paths": ["api", "text2sql", "sandbox", "rag", "plan"],
    "debug": false,
    "stream": false
  }
}
```

`connector_id` 可省略 → 服务默认值。

**Response 200 — completed**

```json
{
  "thread_id": "uuid",
  "connector_id": "opcerp",
  "status": "completed",
  "path": "plan",
  "answer": {
    "markdown": "……",
    "metrics": [],
    "tables": [],
    "citations": [],
    "deep_links": []
  },
  "trace": {
    "engine": "agentscope",
    "model": "optional",
    "steps": [
      {"tool": "sql.execute_readonly", "ok": true, "ms": 120}
    ],
    "retries": 0,
    "usage": {"prompt_tokens": 0, "completion_tokens": 0}
  }
}
```

**Response 200 — needs_clarification**

```json
{
  "thread_id": "uuid",
  "connector_id": "opcerp",
  "status": "needs_clarification",
  "questions": [
    {"id": "time_range", "prompt": "请确认统计时间范围？", "suggestions": ["今天", "近7天", "本月"]}
  ],
  "answer": null
}
```

**Response 200 — failed / cancelled**

```json
{
  "thread_id": "uuid",
  "connector_id": "opcerp",
  "status": "failed",
  "error_code": "budget_exceeded",
  "message": "超过最大步数或超时",
  "trace": {"engine": "agentscope", "steps": []}
}
```

`status` 枚举：`completed` | `needs_clarification` | `failed` | `cancelled`。

**错误（HTTP）**

| HTTP | 含义 |
| --- | --- |
| 401 / 403 | 未登录、无权限 |
| 404 | 未知 `connector_id` 或会话不存在/过期 |
| 409 | 同线程并发执行冲突 |
| 422 | 请求体非法或 connector 与会话不一致 |
| 429 | 限流 |
| 503 | 连接器或引擎未就绪 |
| 504 | 整轮墙钟超时（亦可 200+`budget_exceeded`，实现二选一须文档化；**推荐** 200+`failed` 便于客户端统一解析 body） |

`debug=false` 时 `trace` 可省略敏感预览；禁止 DSN/密钥。

### `POST /v1/agent/query/stream`

与 `query` 相同 Request；响应 `Content-Type: text/event-stream`。

**SSE 事件**（`event:` + `data:` JSON）映射自 EngineEvent：

| `event` | `data` 摘要 |
| --- | --- |
| `meta` | `{thread_id, connector_id, path?}` |
| `step_start` | `{step, intent?}` |
| `tool_call` | `{step, tool, args_redacted}` |
| `tool_result` | `{step, tool, ok, ms, preview?}` |
| `token` | `{text}` |
| `clarify` | `{questions[]}` |
| `end` | 与同步响应同构的最终 body（含 `status`） |
| `error` | `{error_code, message}`（随后连接可关闭） |

规则：

- 最终以 `end` 或 `error` 收束；客户端以 `end.status` 为准  
- 单路径也可流式（可仅 `token` + `end`）  
- 不暴露 AgentScope 类型名  

### `POST /v1/agent/clarify`

```json
{
  "thread_id": "uuid",
  "connector_id": "opcerp",
  "answers": {"time_range": "近7天"}
}
```

行为见 [`../data/session-store.md`](../data/session-store.md)。  
也可同 `thread_id` 再调 `query`，用自然语言补全。

可选：`clarify` 支持 `?stream=1` 或并行 ` /clarify/stream`（实现阶段二；语义同 stream）。

## 客户端：OPCERP 智能应用

| 职责 | 归属 |
| --- | --- |
| 登录与会话 | OPCERP |
| 问数 UI | OPCERP（或其它客户端） |
| 路由 / Workers / Plan | **opcerp-agent** |
| 业务写操作 | 仍在 OPCERP |

OPCERP 薄 BFF：`/api/v1/assistant/run` → 转发 `POST /v1/agent/query`（或 stream）。

## 其它 ERP 客户端

同一套 `/v1/agent/*`；配置对应连接器或请求带 `connector_id`。

## 验收标准

- [ ] 独立 OpenAPI 可发布  
- [ ] `needs_clarification` / `completed` / `failed` / `cancelled` 可分支  
- [ ] SSE 事件名与本文一致，可被简单 EventSource 客户端消费  
- [ ] `debug=false` 不泄露密钥与 DSN  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版 |
| 2026-12-15 | 独立服务、connector_id |
| 2026-12-15 | SSE 流式、failed/cancelled、409 会话冲突 |
