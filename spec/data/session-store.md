# 数据：会话与澄清恢复

> 状态：已定稿  
> 修订：2026-12-15 — thread / plan_state / TTL

## 目标

规定 `thread_id` 会话存储内容、生命周期，以及澄清后如何恢复 Plan / 路由上下文。

## 非目标

- 不规定具体数据库产品（可用 Postgres / Redis / 内存；生产需持久化）  
- 不把大结果集全文持久化进会话

## 会话记录 `AgentThread`

| 字段 | 说明 |
| --- | --- |
| `thread_id` | UUID |
| `connector_id` | 创建时绑定；后续请求不一致 → 422 |
| `user_subject` | `Principal.subject`；他人不可恢复 |
| `created_at` / `updated_at` | |
| `status` | `active` \| `awaiting_clarification` \| `closed` |
| `pending_clarify` | `{question_ids[], prompts[]}` 或 null |
| `plan_state` | 见下；无 Plan 时为 null |
| `route_hint` | 最近一次路径 / api_tool_hint |
| `message_fingerprints` | 可选，防短时重复提交 |

### `plan_state`

| 字段 | 说明 |
| --- | --- |
| `goal` | 原始或合并后目标 |
| `step_index` | 当前步 |
| `max_steps` | 快照 |
| `completed_steps` | `[{tool, ok, result_ref}]` |
| `result_refs` | 引用 → 对象存储/缓存键（截断摘要可内联） |
| `engine` | 如 `agentscope` |
| `version` | 状态机版本，防旧客户端 |

## 中间结果引用

| 规则 | 说明 |
| --- | --- |
| 存引用不存全量 | 超过阈值（如 4KB）进侧车缓存，会话只留 `ref_id` + 摘要 |
| TTL | 与会话相同或更短 |
| 权限 | 读取时再次校验 `user_subject` + AuthZ |

## TTL 与清理

| 项 | 默认建议 |
| --- | --- |
| 会话 TTL | 24h 无活动则过期 |
| `awaiting_clarification` | 2h 未答则 `closed` |
| 硬删除 | 过期后异步清理 refs |

## 澄清恢复流程

```text
query → needs_clarification
     → 持久化 status=awaiting_clarification + pending_clarify + plan_state?
clarify 或 同 thread_id 再 query（带答案）
     → 校验 user_subject + connector_id
     → 合并答案到 goal / slots
     → 若有 plan_state：从 STEP_LOOP 恢复（不重复成功步）
     → 若无 plan_state：从 ROUTE 重跑
```

| API | 行为 |
| --- | --- |
| `POST /v1/agent/clarify` | 专用；`answers` map |
| `POST /v1/agent/query` 同 `thread_id` | 若 `awaiting_clarification`，允许用 `message` 作自然语言补全 |

恢复失败（过期/错用户）→ 404 或 409，提示新开线程。

## 并发

同一 `thread_id` 同时只允许一个执行中请求；冲突 → 409。

## 验收标准

- [ ] 澄清后同用户可恢复；跨用户 403  
- [ ] 过期线程不可静默用全局账号续跑  
- [ ] 审计能关联同一 `thread_id` 的 query→clarify→完成  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版 |
