# 架构：运行时设置与配置源

> 状态：草案  
> 修订：2026-12-15 — 设置持久化、优先级、与 Harness 加载

## 目标

规定配置如何进入 Harness：**环境变量、持久化设置、请求级覆盖** 的优先级与模块边界，支撑 [`../api/settings-http.md`](../api/settings-http.md) 与 [`../ui/admin-settings.md`](../ui/admin-settings.md)。

## 非目标

- 不规定具体 DB 表名以外的存储引擎选型强制（文件 / SQLite / Postgres 均可，生产建议可备份存储）

## 配置优先级（高 → 低）

1. **请求级** `options.allow_paths` 等（只能收窄，不能突破全局禁止）  
2. **持久化 RuntimeSettings**（管理员 UI / PUT `/v1/settings`）  
3. **环境变量 / `.env`**（启动默认与 K8s Secret）  
4. **代码内建默认值**（规格默认：`max_steps=8` 等）

若 `SETTINGS_READONLY=1`：忽略持久化写入，仅环境变量 + 默认值；GET 仍可读快照，PUT → 403。

## 模块

```text
Gateway /v1/settings*
       │
       ▼
SettingsService（自研）
  ├─ load() / save() / test_llm() / test_connector()
  ├─ 脱敏视图
  └─ 通知 HarnessConfig.reload()
       │
       ▼
Harness / Engines / Connectors 读「当前快照」
```

- **禁止** 在 AgentScope 内持久化业务配置。  
- Connectors 构造可订阅 `reload`（例如更新 `opcerp.base_url`）。

## 持久化建议

| 环境 | 建议 |
| --- | --- |
| 开发 | `data/settings.json`（api_key 加密或分文件权限 0600） |
| 生产 | DB 密文列或挂载 Secret + 可选 UI 覆盖策略 |

密钥加密：用部署级 `SETTINGS_SECRET`（或 OS keychain）；轮换时需重写密文。

## 与现有环境变量映射

| Settings 字段 | 环境变量（启动/只读模式） |
| --- | --- |
| `llm.base_url` | `MODEL_BASE_URL` |
| `llm.api_key` | `MODEL_API_KEY` |
| `llm.models.planner` 等 | `MODEL_PLANNER` / `MODEL_ROUTER` / … |
| `connector.default_connector_id` | `DEFAULT_CONNECTOR_ID` |
| `connector.opcerp.base_url` | `OPCERP_BASE_URL` |
| `engine.execution_engine` | `EXECUTION_ENGINE` |
| `engine.max_steps` | `MAX_STEPS` |
| `engine.route_llm_verify` | （持久化为主；true 时规则后**必过** LLM 校验，写意图除外） |

## 验收标准

- [ ] 单测可在无 UI 下通过 SettingsService 改引擎并影响 Orchestrator  
- [ ] READONLY 模式 PUT 被拒  
- [ ] reload 后新请求读到新 base_url / model  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 草案初版 |
