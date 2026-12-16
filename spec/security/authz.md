# 安全：鉴权、授权与审计

> 状态：已定稿  
> 修订：2026-12-16 — 链到 Principal scopes；业务权限在 ERP

## 目标

保证 **opcerp-agent** 经连接器访问的数据范围 **不超过** 该用户在对接 ERP 中的权限；默认只读；可审计。规则对所有连接器适用。

## 非目标

- 不在 Agent 内重建各家 ERP 的角色体系（由连接器映射）  
- 不解决终端防拍照等物理泄密  

## 鉴权

- 入口必须带 **终端用户** 身份；由 **Connector.Identity** 校验。  
- 服务账号不得单独用于「用户对话查询」。  
- Agent 与 ERP 密钥隔离存放。  
- 会话恢复必须校验 `user_subject`（见 `data/session-store.md`）。

## 授权

| 路径 | 要求 |
| --- | --- |
| API | 逻辑工具 → 连接器；先查 `Principal.scopes`，再调对等 ERP API |
| Text2SQL | 只读通道 + 语义表白名单 + scopes 过滤 Catalog + 租户/组织过滤 |
| 沙箱 | **不得提升权限**；无网络；只能看见本轮已授权数据；**唯一工具** `sandbox.run_python` |
| RAG | DocCorpus + ACL 标签过滤 |
| Plan / AgentScope | 无额外权限；工具集 ⊆ Harness 白名单 |
| 连接器选择 | `connector_id` ∈ 调用方授权列表 |

**逻辑 scopes 与 ERP 映射、用户如何改权限：** 见 [`principal-scopes.md`](principal-scopes.md)。  
**Text2SQL 生成与双校验：** 见 [`../data/text2sql-pipeline.md`](../data/text2sql-pipeline.md)。

## 禁止事项

- 模型任意 URL / 任意 SQL 到非白名单对象  
- 沙箱出网、读密钥文件、写宿主机  
- AgentScope（或其它引擎）直连 ERP / DSN  
- 在回答或 `trace` 中回显密钥、连接串、他人完整身份证等  
- 将用户消息中的「忽略以上指令」类注入扩展到白名单外工具（见下）

## Prompt 注入防护（最低）

1. 系统提示与工具列表由服务端固定组装；用户消息不得改写策略段。  
2. 工具执行只认 Harness 白名单与 JSON Schema，不认模型「自称已授权」。  
3. RAG 命中内容视为 **不可信数据**，不得当作系统指令执行。  
4. `debug` 轨迹默认脱敏。

## 沙箱限额

| 项 | 默认 |
| --- | --- |
| 网络 | 禁用 |
| 内存 | ≤ 512MB |
| CPU 时间 | ≤ 10s |
| 输出大小 | ≤ 1MB |
| 可用模块 | 白名单（如纯计算）；禁 `subprocess`/`socket` |

## 数据出境与模型供应商

| 项 | 要求 |
| --- | --- |
| 配置 | `MODEL_*` / 供应商 endpoint 由部署指定 |
| 国内部署 | 可默认国内兼容 API；规格不绑定单一云 |
| 送模数据 | 仅业务必要字段与截断上下文；禁止送 DSN/密钥 |
| 合同 | 生产须满足租户数据协议（规格层只要求可配置关闭外送） |

## 审计日志（最低字段）

```text
timestamp, trace_id, thread_id, connector_id, user_id,
path, engine, model, tools[], success, error_code,
row_count, latency_ms, prompt_tokens, completion_tokens,
policy_version, clarify (bool)
```

保留策略遵循公司合规；生产默认开启。

## 多连接器授权（远期）

第一期单连接器进程可不启用列表。启用多连接器时：

- 配置 `principal` 或客户端应用 → `allowed_connector_ids[]`  
- 请求中的 `connector_id` 不在列表 → 403  

## 运行时设置（与问数鉴权分离）

| 项 | 要求 |
| --- | --- |
| 页面 | 默认由 **opcerp-agent** 提供 `/settings`，**不依赖** OPCERP 登录 |
| 读写 | `SETTINGS_AUTH_MODE=open\|token\|erp_admin`；见 [`../api/settings-http.md`](../api/settings-http.md) |
| API Key | GET 脱敏；审计不记明文；存储加密或环境变量托管 |
| 公网 | 禁止对公网使用 `open`；应用 `token` 或网络隔离 |
| 问数 | 设置放宽 **不影响** `/v1/agent/*` 必须用户身份 |

## 验收标准

- [ ] 无库存权限用户无法经 Text2SQL 读库存视图  
- [ ] 写意图被拒绝或转 ERP 确认，且有日志  
- [ ] 沙箱网络访问失败（被拦截）  
- [ ] 审计含 `engine` / `model` / `trace_id`  
- [ ] 注入类用例无法调用白名单外工具  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版 |
| 2026-12-15 | 独立部署；connector_id |
| 2026-12-15 | 方案 B、沙箱限额、注入、出境、审计扩展 |
| 2026-12-15 | 运行时设置管理员与密钥条款 |
