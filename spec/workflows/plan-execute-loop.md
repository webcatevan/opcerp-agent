# 工作流：规划 + 工具调用循环（含纠错与澄清）

> 状态：已定稿  
> 修订：2026-12-15 — 对齐方案 B、会话恢复、预算错误码

## 目标

规定多步分析时的状态机：规划、执行、观察、纠错、反问澄清、结束。  
**语义与门禁以本文为准**；默认由 Harness 经 ExecutionEngine 调用 AgentScope 实现 STEP_LOOP（见 [`../architecture/harness-and-execution-engine.md`](../architecture/harness-and-execution-engine.md)）。

## 非目标

- 不定义具体 Prompt 全文（见 `prompts/plan-v1.md`）  
- 不定义各 Worker 内部实现  
- 不把 AgentScope 对象模型暴露为对外契约  

## 实现载体（方案 B）

| 层次 | 职责 |
| --- | --- |
| 本文状态机 | ROUTE / PLAN / STEP_LOOP / CLARIFY / END 权威语义 |
| Harness | 路由与写拦截；工具白名单与 `max_*`；流式映射；审计 |
| AgentScope | 执行 STEP_LOOP |
| Tool Gateway | AuthZ + Connector SPI；含唯一沙箱工具 |
| Session | 澄清与恢复见 [`../data/session-store.md`](../data/session-store.md) |

单路径请求不必进入 STEP_LOOP，也不必加载 AgentScope。

## 状态机

```text
                     ┌──────────────┐
                     │   RECEIVED   │
                     └──────┬───────┘
                            ▼
                     ┌──────────────┐
              ┌──────│    ROUTE     │──────┐
              │      └──────┬───────┘      │
              │ 需澄清       │ 单路径        │ 多步
              ▼             ▼              ▼
       ┌────────────┐  ┌─────────┐  ┌────────────┐
       │ CLARIFY    │  │ EXECUTE │  │   PLAN     │
       │ (ask_user) │  └────┬────┘  └─────┬──────┘
       └─────┬──────┘       │             ▼
             │              │      ┌────────────┐
             ▼              │      │  STEP_LOOP │◄──┐
       ┌────────────┐       │      └─────┬──────┘   │
       │   END      │◄──────┼────────────┤          │
       │ (wait user)│       │            ▼          │
       └────────────┘       │     OBSERVE / CHECK   │
                            │            │          │
                            │     失败且可重试       │
                            │            ├─ retry ──┘
                            │            │
                            │     失败且需澄清 ─► CLARIFY
                            │            │
                            │          成功 / 预算耗尽
                            ▼            ▼
                     ┌─────────────────────┐
                     │   SYNTHESIZE / END  │
                     └─────────────────────┘
```

预算耗尽 → END，`status=failed`，`error_code=budget_exceeded`。

## 步骤循环（STEP_LOOP）约束

| 参数 | 默认建议 | 说明 |
| --- | --- | --- |
| `max_steps` | 8 | 含纠错重试步 |
| `max_retries_per_step` | 2 | 单步工具失败重试 |
| `max_clarify_questions` | 3 | 单次澄清问题数 |
| `wall_clock_ms` | 60000 | 整轮超时 |

超限由 **Harness 强制** END，不依赖模型自觉。

## 观察与校验（OBSERVE / CHECK）

1. **权限 / 策略错误** → 直接 END（失败），不重试  
2. **可恢复错误**（SQL 错、超时）→ 带错误上下文 retry  
3. **空结果** → Planner 判断：换过滤 / 换路径 / 澄清  
4. **结果过大** → 截断并注明  
5. **引擎崩溃** → END failed；已成功步写入 trace / plan_state，可按会话策略续跑  

## 澄清（CLARIFY）

触发：时间窗缺失、实体无法解析、多义指标等。

行为：

- `plan.ask_user`；本轮结束；持久化 `awaiting_clarification`  
- 不继续写意图或高成本 SQL  
- 下一轮：`clarify` API 或同 `thread_id` 的 `query` 恢复（见 session-store）

## 会话上下文

| 字段 | 说明 |
| --- | --- |
| `thread_id` | 对话线程 |
| `user_id` / `roles` | 鉴权 |
| `plan_state` | 当前步骤、中间结果引用 |
| `pending_clarify` | 等待中的澄清槽位 |

中间结果只存引用或截断摘要。

## 验收标准

- [ ] 超 `max_steps` 必须结束并说明原因  
- [ ] 澄清态不执行 `sql.execute_readonly`（除非规格显式允许）  
- [ ] 审计可还原路径、工具序列、重试、澄清、`engine`  
- [ ] 更换 `EXECUTION_ENGINE` 不改变对外状态机语义  
- [ ] 澄清恢复校验用户与 connector  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版 |
| 2026-12-15 | 方案 B |
| 2026-12-15 | 会话恢复、预算、崩溃半步 |
