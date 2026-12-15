# UI：智能体轻量设置页

> 状态：草案  
> 修订：2026-12-15 — **默认写在 opcerp-agent**；不依赖 OPCERP 登录

## 目标

在 **opcerp-agent 进程内** 提供一页式设置界面，配置：

1. 模型供应商（OpenAI 兼容）、API Key、各角色默认模型  
2. 默认连接器与 OPCERP Base URL  
3. 执行引擎开关与路径/步数策略  

并支持「测试连通」后保存。**不要求 OPCERP / 业务系统登录。**

## 非目标

- 不做通用低代码配置平台、不做 Prompt 可视化 IDE（本期）  
- 不在设置页展示业务单据、库存等  
- 不强制对接 OPCERP 用户体系（嵌入 Admin 为可选增强）

## 交付形态（默认）

### B. Agent 自带设置页（第一期默认）

| 项 | 说明 |
| --- | --- |
| 仓库 | **opcerp-agent**（静态页或同进程模板，随 Gateway 一起提供） |
| 路径 | `GET /settings`（页面）+ 调用同域 `/v1/settings*` |
| 登录 | **不需要** ERP / 账号密码登录 |
| 适用 | 本机与内网实施配置；与问数 API 同服务 |

页面打开即可改配置；鉴权模式见下方「无登录时的防护」与 [`../api/settings-http.md`](../api/settings-http.md)。

### A. OPCERP 管理端内嵌（可选后期）

| 项 | 说明 |
| --- | --- |
| 路由 | `/admin/settings/agent` |
| 鉴权 | 复用 OPCERP ADMIN |
| 调用 | BFF → Agent `/v1/settings*` |

有统一管理后台需求时再做；**不阻塞** 形态 B。

## 无登录时的防护（必须写清）

「不登录」≠「可以裸奔在公网」。

| 措施 | 要求 |
| --- | --- |
| 默认绑定 | 生产建议 Agent **仅监听内网 / localhost**；公网须反代 + 网络 ACL |
| 可选口令 | `SETTINGS_TOKEN`：设置页与 `/v1/settings*` 校验头 `X-Settings-Token`（仍无「用户登录页」，只是共享口令） |
| 模式开关 | `SETTINGS_AUTH_MODE=open \| token`；默认实现可 `open`（开发友好），文档强调勿对公网 `open` |
| 问数 API | **业务问数仍要用户 Bearer**；仅设置页/设置 API 可按上表放宽 |

## 页面信息架构（一页）

```text
智能体设置
├─ 大模型
│   ├─ 供应商（openai_compatible）
│   ├─ API Base URL
│   ├─ API Key（密码框；已配置显示「已设置」+ 更改/清除）
│   └─ 角色模型：router / planner / sql_propose / synthesize / rag_answer
├─ 连接器
│   ├─ 默认连接器（下拉：已注册列表）
│   └─ OPCERP Base URL（当选 opcerp 时显示）
├─ 引擎与策略
│   ├─ 执行引擎：noop | simple | agentscope
│   ├─ 允许路径：多选 api / text2sql / sandbox / rag / plan
│   └─ max_steps、wall_clock_ms（高级，可折叠）
└─ 操作区
    ├─ [测试大模型] [测试连接器]
    └─ [保存]
```

### 文案与安全提示

- 页头短提示：「本页不登录；请仅在可信网络访问。API Key 不会在日志中完整打印。」  
- 若启用 `SETTINGS_TOKEN`：首次打开可要求填入口令（记在 sessionStorage），非 ERP 账号体系。  
- 引擎 `noop`：说明「多步规划不可用，单路径问数仍可用」。  

### 交互规则

| 规则 | 说明 |
| --- | --- |
| 未改 Key | 提交时不传 `api_key` |
| 测试 | 可不保存先测 |
| 校验 | Base URL 合法；模型名在启用对应能力时非空 |

## 视觉约束

- 独立页：极简单列表单即可；避免营销大图与卡片墙。  
- 若日后嵌 OPCERP：再跟随 Admin 视觉。

## 与规格关系

| 文档 | 关系 |
| --- | --- |
| [`../api/settings-http.md`](../api/settings-http.md) | 字段与 API、无登录鉴权模式 |
| [`../architecture/runtime-settings.md`](../architecture/runtime-settings.md) | 持久化与优先级 |
| [`../security/authz.md`](../security/authz.md) | 问数仍鉴权；设置可放宽 |

## 验收标准

- [ ] 打开 `http://<agent>/settings` **无需** OPCERP 登录即可配置  
- [ ] 测模型 → 测连接器 → 保存可用  
- [ ] Key 刷新后为「已设置」、无明文回显  
- [ ] 改引擎/连接器后新问数请求行为符合配置  
- [ ] `SETTINGS_AUTH_MODE=token` 时无 token 无法改配置  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 草案初版（嵌 OPCERP 优先） |
| 2026-12-15 | 改为默认写在 opcerp-agent、不登录 |
