# 系统概览：opcerp-agent（独立 ERP 智能体）

> 状态：已定稿  
> 修订：2026-12-17 — 挂接平台助理三件套（草案）

## 目标

提供可 **独立部署** 的 **ERP 智能体** 运行时：统一对话入口，按能力域处理问数、说明导引、写意图引导等；通过 **连接器** 对接 OPCERP 及未来其它 ERP。

**执行分层（方案 B）**：**Harness / 路由 / AuthZ / Connector SPI 自研**；**AgentScope 仅内嵌跑 Plan 循环**。详见 [`harness-and-execution-engine.md`](harness-and-execution-engine.md)。

**运行时**：Python 3.11+；目录约定见引擎规格。

## 非目标

- 不在 Agent 内直接执行不可逆写操作  
- 不替代完整 BI 产品  
- 不绑定单一 ERP 源码树  
- 不把业务决策外包给 AgentScope（或其它框架）  

## 上下文关系

```text
┌─────────────────────────────────────────────┐
│  客户端：OPCERP 智能应用 / 其它 ERP 门户 / API  │
└─────────────────────┬───────────────────────┘
                      │ HTTPS + 用户身份
                      ▼
┌─────────────────────────────────────────────┐
│          opcerp-agent（独立服务 · Core）       │
│  Gateway → Harness / Orchestrator（自研）    │
│       ├─ capability: data-query（多路径）     │
│       ├─ capability: write-confirm（草案）   │
│       ├─ capability: exception-center（草案）│
│       ├─ session store                       │
│       ├─（未来）其它 capability-*             │
│       └─ Plan → ExecutionEngine → AgentScope │
└─────────────────────┬───────────────────────┘
                      │ Connector SPI / 平台 SQL
          ┌───────────┼───────────┐
          ▼           ▼           ▼
     connector     语义报表服务    connector
      .opcerp      （ERP 平台）    .未来ERP
```

## 能力域与问数多路径

总控见 [`../agents/erp-agent.md`](../agents/erp-agent.md)。  
问数路径见 [`../agents/capability-data-query.md`](../agents/capability-data-query.md)。

| 路径 | 适用 |
| --- | --- |
| API | 简单高频指标 |
| Text2SQL | 自由分析、跨表 |
| 沙箱 | 复杂计算（唯一工具入口） |
| RAG | 概念、流程、制度 |
| 规划循环 | 多步；默认 AgentScope |

相关规格：

| 主题 | 文档 |
| --- | --- |
| 引擎 / 预算 / 模型 | [`harness-and-execution-engine.md`](harness-and-execution-engine.md) |
| SPI 方法 | [`connector-spi.md`](connector-spi.md) |
| 部署与连接器 | [`deployment-and-connectors.md`](deployment-and-connectors.md) |
| 平台助理三件套 | [`platform-assistants-program.md`](platform-assistants-program.md) |
| 可观测 / 失败 | [`observability.md`](observability.md) |
| 运行时设置 | [`runtime-settings.md`](runtime-settings.md) |
| 会话 | [`../data/session-store.md`](../data/session-store.md) |
| HTTP / SSE | [`../api/agent-http.md`](../api/agent-http.md) |
| 设置 API / UI | [`../api/settings-http.md`](../api/settings-http.md)、[`../ui/admin-settings.md`](../ui/admin-settings.md) |

## 端到端请求流（单轮）

```text
用户消息
  → Gateway（鉴权、限流、connector_id）
  → Harness 总控（能力域 / 写意图）
  → data-query 路径路由
       ├─ 单路径 Worker（可不经引擎）
       └─ Plan → ExecutionEngine（默认 AgentScope）
  → 校验 / 纠错 / 澄清（策略在 Harness；状态见 session-store）
  → 回答 + 审计 + 指标
```

## 部署原则

| 原则 | 说明 |
| --- | --- |
| 独立默认 | 独立镜像与配置 |
| 连接器隔离 | ERP 差异在 `connectors/*` |
| 身份透传 | 用户令牌访问 ERP |
| 只读默认 | 写意图回 ERP 确认流 |
| 能力可插拔 | 新能力 = 新 `capability-*.md` + 注册 |
| 引擎可替换 | Plan 经 `ExecutionEngine`；单测可用 noop |

## 验收标准

- [ ] 仓库与对外名称为 `opcerp-agent`  
- [ ] mock connector 可单测 Core（含总控）  
- [ ] `connector.opcerp` 可交付问数黄金用例  
- [ ] 写意图不进入破坏性 SQL  
- [ ] 流式与同步语义一致（见 API）  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 多路径问数初版 |
| 2026-12-15 | 独立部署 + 连接器 |
| 2026-12-15 | 更名 opcerp-agent；能力域模型 |
| 2026-12-15 | 方案 B |
| 2026-12-15 | 完善：会话/SPI/可观测交叉引用 |
| 2026-12-17 | 平台助理三件套（写确认/异常/语义报表） |
