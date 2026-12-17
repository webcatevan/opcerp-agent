# 架构：平台助理三件套方案（写确认 / 异常中心 / 语义报表）

> 状态：草案  
> 修订：2026-12-17 — 将「问数闭环后的三件下一刀」收束为一份可评审方案

## 目标

在现有 **opcerp-agent（问数）** 与 OPCERP 连接器之上，规划并规格化三块可独立演进、又能在对话入口统一调度的平台能力：

| # | 能力 | 一句话 | 主规格 |
| --- | --- | --- | --- |
| A | **写操作助理（确认流）** | 「帮我建/改」→ 草稿 + 人工确认 → ERP 写 API | [`../agents/capability-write-confirm.md`](../agents/capability-write-confirm.md) |
| B | **异常中心** | 吃 command-center / buy-list / 质检等信号 → 排队 + 建议 + 深链 | [`../agents/capability-exception-center.md`](../agents/capability-exception-center.md) |
| C | **语义层 / 报表服务** | 把 `vw_agent_*` + 只读 SQL API 升为 **ERP 平台能力**，Agent 只是客户端 | [`../data/semantic-reporting-service.md`](../data/semantic-reporting-service.md) |

三者共用：**用户身份透传、Connector SPI、Harness 能力域路由、审计、限流**；写路径永不静默落库。

## 非目标

- 不把三件塞进 OPCERP 单体前端业务页（可嵌 UI，但运行时边界清晰）  
- 不在本方案内替换完整 BI / 审批引擎 / MRP 产品  
- 不开放任意写 SQL 或无确认写工具  
- 不要求三件同一发布列车同时 GA（见分期）

## 问题陈述

| 现状痛点 | 三件套应对 |
| --- | --- |
| 问数后用户自然说「帮我建 PO / 改交期」，现仅拒写文案 | A：结构化确认流，安全闭环 |
| 指挥中心/短缺/质检信号分散，对话不会「主动盯异常」 | B：统一异常队列与自然语言入口 |
| Text2SQL 视图与 `/agent/sql/readonly` 被当成 Agent 附属 | C：ERP 平台语义/报表服务，多客户端复用 |

## 系统关系

```text
┌──────────────────────────────────────────────────────────────┐
│  客户端：OPCERP 智能应用 / Admin / 其它门户 / API               │
└────────────────────────────┬─────────────────────────────────┘
                             │ HTTPS + 用户 Bearer
                             ▼
┌──────────────────────────────────────────────────────────────┐
│  opcerp-agent（Harness 总控）                                  │
│    ├─ capability: data-query（已有）                           │
│    ├─ capability: write-confirm（A）                           │
│    ├─ capability: exception-center（B）                        │
│    └─ data-query.text2sql ──调用──► 语义报表服务客户端           │
└───────────────┬───────────────────────────────┬──────────────┘
                │ Connector SPI                 │
                ▼                               ▼
┌───────────────────────────┐     ┌─────────────────────────────┐
│ OPCERP 业务 API            │     │ OPCERP 平台：语义报表服务（C） │
│ 写 API（须确认票）          │     │ · Catalog / vw_agent_*       │
│ command-center / buy-list │     │ · POST …/sql/readonly        │
│ quality / …               │     │ · 视图版本 / 审计             │
└───────────────────────────┘     └─────────────────────────────┘
```

**部署原则**

| 组件 | 默认部署 | 说明 |
| --- | --- | --- |
| A / B | 与 opcerp-agent **同进程能力域**（首期） | 复用 Gateway / Session / 设置；后续可拆 worker |
| C | **OPCERP 后端平台模块**（已有 SQL API 雏形） | Agent / BI / 内部作业均为客户端；禁止 Agent 持生产可写 DSN |

## 能力域路由（总控扩展）

在 [`../agents/erp-agent.md`](../agents/erp-agent.md) 上扩展信号表（草案口径）：

| 信号 | 能力域 |
| --- | --- |
| 指标 / 列表 / 报表 / 跨表探索 | **data-query**（可经 C 执行 SQL） |
| 创建 / 修改 / 删除 / 过账 / 下单 / 建 PO 等 | **write-confirm**（取代「仅拒写」为主路径；拒写文案作无映射兜底） |
| 「有哪些异常」「今天该盯什么」「短缺/质检失败」 | **exception-center** |
| 概念 / 制度 | data-query.rag |
| 多步且含写 | **plan**：只读步骤可执行；写步骤只产出确认票，不直接提交 |

开启 `route_llm_verify` 时：规则结果仍须 LLM 确认/纠正（写意图硬路径除外策略见各能力规格）。

## 安全总则（三件共用）

1. **身份**：始终终端用户 Bearer → ERP；禁止服务账号冒充用户写。  
2. **写默认关闭**：仅 A 在「已确认票」状态下可调白名单写工具。  
3. **确认票**：一次性、短 TTL、绑定 `user_subject` + 载荷哈希；不可改票重放。  
4. **C 只读**：语义 SQL 通道保持 `SELECT/WITH` + `vw_agent_*`；与业务写 API 隔离。  
5. **审计**：确认票签发/确认/撤销/执行成败；异常处置建议点击；SQL 执行摘要（无全文密钥）。  
6. **scopes**：写工具与异常源各自声明所需 scope；不足 → `FORBIDDEN`，不空成功。

细则：[`../security/authz.md`](../security/authz.md)、各 capability 安全节。

## 分期与依赖

| 阶段 | 交付 | 依赖 |
| --- | --- | --- |
| **P0** | C：固化 ERP SQL API + P0 视图为平台契约；Catalog 版本字段 | migration 115、现有 `/api/v1/agent/sql/readonly` |
| **P0** | A：1～2 个写动作（如「从短缺建草稿 PO 建议」或「改交期草稿」）+ 确认 UI/SSE | 问数稳定；ERP 已有对应写 API |
| **P1** | B：异常队列聚合 command-center + buy-list + 质检；对话「今日异常」 | 现有只读 API |
| **P1** | A：扩写动作白名单；与 B「一键建议」深链/确认票打通 | P0 A |
| **P2** | C：视图版本、按 scope 行级投影、导出作业；非 Agent 客户端 | P0 C |
| **P2** | A/B 可选独立 worker（长确认、订阅推送） | 运维需要时 |

依赖箭头：`C P0 → 加强 data-query`；`A P0 与 B P1 可并行`；`A↔B 打通在 P1`。

## 与现有规格关系

| 已有规格 | 变化 |
| --- | --- |
| [`capability-data-query.md`](../agents/capability-data-query.md) | Text2SQL 执行客户端指向 C；UNSUPPORTED 回退策略保留 |
| [`write-intent-reject-v1.md`](../prompts/write-intent-reject-v1.md) | 降为「无写映射时的兜底文案」；主路径改 A |
| [`text2sql-pipeline.md`](../data/text2sql-pipeline.md) | 执行侧明确「ERP 平台语义报表服务」 |
| [`connectors/opcerp.md`](../connectors/opcerp.md) | 增补写确认工具、异常源映射、平台 SQL 契约引用 |
| [`routing-golden-cases.md`](../agents/routing-golden-cases.md) | 增 A/B 黄金用例（定稿后） |

## 验收标准（方案级）

- [ ] 三份子规格状态至少「评审中」，本文件列出分期与边界无冲突  
- [ ] 总控信号表已更新，写意图不再只有拒写一种结局  
- [ ] C 的 API/视图契约可被非 Agent 客户端按同一鉴权调用  
- [ ] A 任意写路径均可指出「确认票」状态机章节  
- [ ] B 异常源均映射到现有 OPCERP 只读 API，不新造平行事实库（P1）  
- [ ] 安全总则 6 条在子规格有对应验收项  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-17 | 草案：三件套总方案 |
