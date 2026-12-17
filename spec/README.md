# Spec 规范目录（SDD）

本目录是 **opcerp-agent** 的规格唯一真相来源。  
开发流程见 [`sdd.md`](sdd.md)。实现不得与已定稿规格冲突。

## 文档索引

| 文档 | 内容 |
| --- | --- |
| [`sdd.md`](sdd.md) | Spec‑Driven Development 流程与门禁 |
| [`architecture/overview.md`](architecture/overview.md) | 系统边界、能力域总览 |
| [`architecture/platform-assistants-program.md`](architecture/platform-assistants-program.md) | **平台助理三件套：写确认 / 异常中心 / 语义报表（草案）** |
| [`architecture/harness-and-execution-engine.md`](architecture/harness-and-execution-engine.md) | **方案 B：Harness + AgentScope、Engine 契约、模型/预算** |
| [`architecture/connector-spi.md`](architecture/connector-spi.md) | **SPI 方法级契约与错误码** |
| [`architecture/deployment-and-connectors.md`](architecture/deployment-and-connectors.md) | 独立部署、多 ERP |
| [`architecture/observability.md`](architecture/observability.md) | 指标、追踪、失败模式 |
| [`architecture/runtime-settings.md`](architecture/runtime-settings.md) | **运行时设置优先级与热加载（草案）** |
| [`api/settings-http.md`](api/settings-http.md) | **设置 API：模型/连接器/引擎（草案）** |
| [`ui/admin-settings.md`](ui/admin-settings.md) | **轻量设置页 / 嵌 OPCERP Admin（草案）** |
| [`connectors/development.md`](connectors/development.md) | **连接器开发规范**（新 ERP 落地清单） |
| [`connectors/opcerp.md`](connectors/opcerp.md) | 首发连接器 OPCERP |
| [`connectors/README.md`](connectors/README.md) | 连接器目录说明 |
| [`agents/erp-agent.md`](agents/erp-agent.md) | 总控智能体 |
| [`agents/capability-data-query.md`](agents/capability-data-query.md) | 问数多路径 |
| [`agents/capability-write-confirm.md`](agents/capability-write-confirm.md) | **写操作助理确认流（草案）** |
| [`agents/capability-exception-center.md`](agents/capability-exception-center.md) | **异常中心（草案）** |
| [`agents/routing-golden-cases.md`](agents/routing-golden-cases.md) | 路由/执行黄金用例 |
| [`workflows/plan-execute-loop.md`](workflows/plan-execute-loop.md) | 规划循环状态机 |
| [`api/agent-http.md`](api/agent-http.md) | HTTP + **SSE 流式** |
| [`data/semantic-layer.md`](data/semantic-layer.md) | 语义层与 Text2SQL |
| [`data/semantic-reporting-service.md`](data/semantic-reporting-service.md) | **语义层/报表平台服务（草案）** |
| [`data/tool-result-schemas.md`](data/tool-result-schemas.md) | **逻辑工具结果 Schema / 连接器归一化（草案）** |
| [`data/text2sql-pipeline.md`](data/text2sql-pipeline.md) | **Text2SQL：LLM 生成 + 双校验流水线** |
| [`data/session-store.md`](data/session-store.md) | **会话与澄清恢复** |
| [`security/authz.md`](security/authz.md) | 鉴权授权审计、沙箱、注入 |
| [`security/principal-scopes.md`](security/principal-scopes.md) | **Principal / 逻辑 scopes / ERP 映射** |
| [`prompts/router-v1.md`](prompts/router-v1.md) | 路由提示词 |
| [`prompts/plan-v1.md`](prompts/plan-v1.md) | Planner |
| [`prompts/sql-propose-v1.md`](prompts/sql-propose-v1.md) | Text2SQL |
| [`prompts/synthesize-v1.md`](prompts/synthesize-v1.md) | 最终回答 |
| [`prompts/write-intent-reject-v1.md`](prompts/write-intent-reject-v1.md) | 写意图拒绝 |

## 目录用途

| 目录 | 放什么 |
| --- | --- |
| `architecture/` | 边界、Harness/引擎、SPI、部署、可观测 |
| `connectors/` | 各 ERP 连接器映射 |
| `api/` | HTTP / SSE / 设置 API |
| `ui/` | 管理端设置页等 UI 规格 |
| `data/` | 语义层、会话 |
| `agents/` | 总控、capability-*、黄金用例 |
| `prompts/` | 版本化提示词 |
| `workflows/` | 状态机 |
| `security/` | 鉴权、审计、禁止事项 |

## 文档模板

```markdown
# 标题

> 状态：草案 | 评审中 | 已定稿  
> 修订：YYYY-MM-DD — 摘要

## 目标
## 非目标
## 详细说明
## 接口 / 数据（如适用）
## 验收标准
## 修订记录
```

## 命名

- 文件：`kebab-case.md`
- 破坏性变更：新文件或文内 `v2`，旧契约写明废弃期

## 与实现

| 阶段 | 动作 |
| --- | --- |
| 立项 | 改/增 spec 草案 |
| 评审 | 状态 → 已定稿 |
| 开发 | PR 写明 `依据：spec/...` |
| 变更 | 先 spec 后代码 |
