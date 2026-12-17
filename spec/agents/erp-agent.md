# ERP Agent 总控

> 状态：已定稿  
> 修订：2026-12-17 — 挂接写确认 / 异常中心能力域（草案）

## 目标

定义 **opcerp-agent** 的总控角色：统一入口、能力域分发、与连接器协作；**数据查询与分析只是能力域之一**。  
总控运行在 **自研 Harness**；仅多步 **Plan** 经 `ExecutionEngine` 调用 **AgentScope**（方案 B）。

## 非目标

- 不在总控里写死某一家 ERP 的 API 细节（见 `connectors/`）  
- 不替代 ERP 内的事务写与审批流  
- 不把能力域路由交给 AgentScope  

## 角色

| 角色 | 职责 |
| --- | --- |
| **Gateway** | 鉴权、限流、选择 `connector_id` |
| **Harness / Orchestrator（总控）** | 能力域 → 子能力；多步调执行引擎 |
| **ExecutionEngine** | Plan 适配层；默认 AgentScope |
| **Capability: Data Query** | 问数多路径；Text2SQL 经语义报表平台 |
| **Capability: Write Confirm** | 写操作草稿 + 确认票（草案） |
| **Capability: Exception Center** | 异常队列聚合（草案） |
| **Capability:（未来）** | 其它 `capability-*.md` |
| **Session Store** | 线程与澄清恢复；确认票状态 |
| **Connector** | 逻辑工具 → 具体 ERP |

平台三件套总方案：[`../architecture/platform-assistants-program.md`](../architecture/platform-assistants-program.md)。

## 能力域路由（总控层）

| 信号 | 能力域 |
| --- | --- |
| 要指标、列表、分析、报表口径、跨表探索 | **data-query** → [`capability-data-query.md`](capability-data-query.md) |
| 纯概念 / 菜单怎么走 / 制度条文 | **data-query.rag** 或导航说明 |
| 今日异常 / 该盯什么 / 短缺与质检问题 | **exception-center** → [`capability-exception-center.md`](capability-exception-center.md) |
| 创建/修改/删除/过账/下单等写意图 | **write-confirm** → [`capability-write-confirm.md`](capability-write-confirm.md)；无白名单映射时拒写引导（`prompts/write-intent-reject-v1.md`） |
| 多域混合（先查库存再建议建 PO） | **plan**：只读可执行；写步骤只产出确认票 / 引导 |

## 与数据能力的关系

```text
用户消息
  → Harness 总控（erp-agent）
       ├─ write-confirm → 草稿 / 确认票 / 执行或拒写兜底
       ├─ exception-center → 异常队列 / 建议动作
       ├─ data-query → capability-data-query
       │     ├─ 单路径 Workers
       │     ├─ Text2SQL → ERP 语义报表服务
       │     └─ Plan → ExecutionEngine → AgentScope
       └─（未来）其它 capability-*
```

引擎边界：[`../architecture/harness-and-execution-engine.md`](../architecture/harness-and-execution-engine.md)。

## 验收标准

- [ ] 规格与仓库名均为 `opcerp-agent`  
- [ ] 新增能力域只需加 `capability-*.md` + 注册，不改 Connector SPI  
- [ ] 写意图用例不走到 Text2SQL 删除/更新  
- [ ] 有白名单映射的写意图走确认票，无映射才拒写文案  
- [ ] 能力域路由在 Harness 完成，不依赖 AgentScope 是否加载  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版总控 |
| 2026-12-15 | 方案 B |
| 2026-12-15 | 会话与写意图提示词交叉引用 |
| 2026-12-17 | 挂接 write-confirm / exception-center；指向平台三件套 |
