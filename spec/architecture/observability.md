# 可观测性与失败模式

> 状态：已定稿  
> 修订：2026-12-15 — 指标、追踪、失败映射

## 目标

规定日志、指标、追踪与典型失败时的对外行为，保证可运维、可审计。

## 非目标

- 不绑定单一 APM 厂商（可 OTel 导出）

## 日志

- 结构化 JSON；禁止记录密钥、DSN、Bearer 全文、身份证号等  
- 与审计日志字段对齐处见 [`../security/authz.md`](../security/authz.md)  
- 工具参数默认脱敏（`args_redacted`）

## 指标（最低）

| 指标 | 标签 |
| --- | --- |
| `agent_requests_total` | `path`, `status`, `connector_id` |
| `agent_request_latency_ms` | `path` |
| `agent_clarify_total` | `connector_id` |
| `agent_tool_calls_total` | `tool`, `ok` |
| `agent_engine_runs_total` | `engine`, `status` |
| `agent_budget_exceeded_total` | `reason` |
| `agent_model_errors_total` | `role` |

## 追踪

- 每个请求一个 `trace_id`（可用 `X-Request-Id`）  
- Span：`gateway` → `route` → `worker|engine` → `tool` → `connector`  
- 引擎内部 span 可选；对外不暴露 AgentScope 类型名

## SLO（初版建议）

| 项 | 目标 |
| --- | --- |
| 单路径 API p95 | ≤ 3s（不含上游异常） |
| Plan p95 | ≤ 60s（与 `wall_clock_ms` 一致） |
| `/healthz` | 可用性单独探活 |

## 失败模式映射

| 场景 | 对外 `status` / HTTP | 是否可重试 |
| --- | --- | --- |
| 身份无效 | 401 | 否 |
| 无权限 | 403 | 否 |
| 未知连接器 | 404 | 否 |
| 会话冲突 | 409 | 是（稍后） |
| 限流 | 429 | 是（退避） |
| 连接器未就绪 | 503 | 是 |
| 模型/引擎不可用 | `failed` + `model_error` / 503 | 是 |
| 超步数/超时 | `failed` + `budget_exceeded` / 504 | 可缩小问题后重试 |
| 客户端取消 | `cancelled` | — |
| SQL 拒绝 | `failed` 或降级路径 | 换路径 |
| 半步成功后引擎崩溃 | `failed`；`trace.steps` 保留已成功步 | 同 thread 可续（若会话仍在） |
| 写意图 | `completed` 引导 或专用拒绝体 | 否（不执行写） |

## 验收标准

- [ ] 预发可按 `path`/`status` 看仪表盘  
- [ ] 失败响应含稳定 `error_code`（若 `failed`）  
- [ ] 日志抽样无密钥泄漏  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版 |
