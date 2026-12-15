# API：运行时设置（Settings v1）

> 状态：草案  
> 修订：2026-12-15 — 设置页默认在 Agent；支持无 ERP 登录

## 目标

规定 **opcerp-agent** 的运行时配置读写与连通性探测 API，供：

- **默认**：Agent 自带 `/settings` 页（**不需要** OPCERP 登录）；  
- 可选：日后 OPCERP 管理端内嵌转发。

配置作用域为 **本 Agent 进程 / 本部署实例**（第一期单租户），不替代 ERP 业务主数据。

## 非目标

- 不做多租户配置中心、不做密钥托管 Vault 产品化（可后期扩展）  
- 不在此 API 中配置 ERP 业务参数（物料、价格等）  
- 不要求热更新所有进程内缓存（允许「保存后短时生效或提示重启」；见生效策略）  
- 不把「设置无登录」扩展到业务问数 API（问数仍须用户身份）

## 鉴权（设置 API 专用）

与 `/v1/agent/query` **分离**。由 `SETTINGS_AUTH_MODE` 控制：

| 模式 | 行为 |
| --- | --- |
| `open`（开发/默认可选） | `/v1/settings*` **不要求**登录或 Bearer；便于本机配置 |
| `token` | 请求头 `X-Settings-Token: <SETTINGS_TOKEN>`；无 ERP 账号体系 |
| `erp_admin`（可选后期） | 校验管理员 Bearer + `agent:settings:*` scopes |

| 约束 | 说明 |
| --- | --- |
| 公网 | **禁止** 对公网暴露 `open`；须内网、localhost 或反代 ACL，或改用 `token` |
| 审计 | `open` 模式下 `updated_by` 记为 `settings:anonymous` 或客户端 IP |
| 问数 | `/v1/agent/*` 鉴权规则不变，仍禁止无用户上下文查业务数据 |

建议环境变量：`SETTINGS_AUTH_MODE`、`SETTINGS_TOKEN`。

## 配置模型（逻辑）

### `RuntimeSettings`

```json
{
  "version": 1,
  "updated_at": "ISO-8601",
  "updated_by": "user:…",
  "llm": {
    "provider": "openai_compatible",
    "base_url": "https://api.example.com/v1",
    "api_key_set": true,
    "models": {
      "router": "qwen-turbo",
      "planner": "qwen-plus",
      "sql_propose": "qwen-plus",
      "synthesize": "qwen-plus",
      "rag_answer": "qwen-turbo"
    }
  },
  "connector": {
    "default_connector_id": "opcerp",
    "opcerp": {
      "base_url": "https://erp.example.com",
      "auth_mode": "bearer_passthrough"
    }
  },
  "engine": {
    "execution_engine": "agentscope",
    "allow_paths": ["api", "text2sql", "sandbox", "rag", "plan"],
    "max_steps": 8,
    "wall_clock_ms": 60000
  }
}
```

### 字段说明

| 段 | 字段 | 说明 |
| --- | --- | --- |
| `llm.provider` | 枚举 | 第一期：`openai_compatible`（含 Qwen/DeepSeek 等兼容端点） |
| `llm.base_url` | URL | 聊天 Completions 根路径约定由实现文档化 |
| `llm.api_key` | 仅写入 | **GET 永不返回明文**；用 `api_key_set: bool` 表示是否已配置 |
| `llm.models.*` | 字符串 | 对应 [`../architecture/harness-and-execution-engine.md`](../architecture/harness-and-execution-engine.md) 模型分工 |
| `connector.default_connector_id` | 已注册 id | 须存在于 Registry |
| `connector.opcerp.base_url` | URL | 仅当使用 opcerp 连接器时有意义 |
| `engine.execution_engine` | `noop` \| `simple` \| `agentscope` | 与现配置一致 |
| `engine.allow_paths` | 数组 | 全局默认允许路径；请求级 `options.allow_paths` 只能再收窄 |
| `engine.max_steps` 等 | int | 只许相对规格默认值 **收紧**（实现可拒绝过大值） |

### 密钥与存储

| 规则 | 说明 |
| --- | --- |
| 持久化 | 本地加密文件或 DB 密文字段；密钥不得进 git |
| 环境变量优先（可选） | 若设置 `MODEL_API_KEY` 且策略为 `env_overrides=true`，UI 显示「由环境变量托管」且不可用 UI 覆盖（或只读） |
| 审计 | 每次 PUT 记 `updated_by`、变更字段名（不含 key 值） |
| 导出 | 禁止 API 导出明文 key |

## 端点

### `GET /v1/settings`

返回当前 `RuntimeSettings`（脱敏）。  
403 无读权限。

### `PUT /v1/settings`

全量或合并更新（实现选定一种并在 OpenAPI 标明；**推荐 JSON Merge Patch 语义的部分更新**，body 只含要改的段）。

**写入 `api_key`：**

- 字段名：`llm.api_key`（仅 PUT）  
- 传空字符串或 `null`：表示「不修改」  
- 传字面量 `"__CLEAR__"`（或 `clear_api_key: true`）：清除已存 key  

响应：更新后的脱敏 `RuntimeSettings`。  
校验失败 → 422；无权限 → 403。

### `POST /v1/settings/test/llm`

探测大模型连通性（不落库）。

```json
{
  "base_url": "optional-override",
  "api_key": "optional-override-or-use-stored",
  "model": "qwen-turbo"
}
```

响应：

```json
{
  "ok": true,
  "latency_ms": 320,
  "detail": "chat.completions reachable"
}
```

失败：`ok=false` + `detail`（不得回显完整 key）。

### `POST /v1/settings/test/connector`

```json
{
  "connector_id": "opcerp",
  "base_url": "optional"
}
```

调用该连接器 `health()`（可用管理员身份；**仍禁止**用服务账号拉业务表）。

## 生效策略

| 项 | 策略 |
| --- | --- |
| LLM / 引擎枚举 | 保存后 **进程内热加载**（下一请求生效） |
| 连接器 base_url | 热加载 |
| 无法热加载的项 | 响应头或 body 含 `restart_required: true` |

## 与环境变量关系

启动时：环境变量作为初始值。  
UI 保存后：以持久化设置为准（除非 `SETTINGS_READONLY=1` 锁定为仅环境变量，用于 K8s Secret 场景）。

## 验收标准

- [ ] GET 从不返回 `api_key` 明文  
- [ ] `SETTINGS_AUTH_MODE=token` 且无 token 时 401/403；`open` 下本机可读写  
- [ ] `/v1/agent/query` 在无 Bearer 时仍 401（与设置放宽无关）  
- [ ] PUT 非法 `execution_engine` / 未知 `connector_id` → 422  
- [ ] test/llm、test/connector 可在 UI 一键调用  
- [ ] 审计可还原「谁改了哪些键」  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 草案初版 |
| 2026-12-15 | 设置鉴权与问数分离；支持 open/token |
