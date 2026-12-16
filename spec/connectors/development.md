# 连接器开发规范

> 状态：已定稿  
> 修订：2026-12-15 — 新连接器落地清单、归一化与禁止事项

## 目标

规定如何为 **opcerp-agent** 新增或演进一个 ERP **连接器（Connector）**：规格先行、SPI 实现、结果归一化、注册与验收。

## 非目标

- 不改 Harness / 路由去适配某家 ERP 字段  
- 不要求各 ERP 改自家 API 字段名  
- 不在连接器内生成 Text2SQL（属 Core）

## 原则

| 原则 | 说明 |
| --- | --- |
| **SDD** | 先写 `spec/connectors/<erp_id>.md`，再改代码 |
| **Core 稳定** | Core 只认逻辑工具 ID + 逻辑 Schema；差异全在连接器 |
| **用户令牌透传** | 业务调用必须带用户 `Authorization`，禁止只用服务账号代查 |
| **只读优先** | 写意图走 `write_intent` 引导回 ERP UI，连接器不代写事务 |
| **归一化出口** | `metrics.invoke` 的 `data` 必须是逻辑 Schema，不得原样甩 ERP JSON |

相关契约：

- SPI 方法：[`../architecture/connector-spi.md`](../architecture/connector-spi.md)
- 逻辑结果形状：[`../data/tool-result-schemas.md`](../data/tool-result-schemas.md)
- 部署与注册：[`../architecture/deployment-and-connectors.md`](../architecture/deployment-and-connectors.md)
- 参考实现规格：[`opcerp.md`](opcerp.md) · 代码：`src/opcerp_agent/connectors/opcerp/`、`mock/`

## 落地步骤

### 1. 规格

新建 `spec/connectors/<erp_id>.md`，至少包含：

1. 能力矩阵（`identity` / `metrics` / …）  
2. **逻辑工具 → 该 ERP 物理 API** 对照表  
3. **语义名 → 物理表/视图**（本连接器专属；跨 ERP 名见 `data/semantic-layer.md`）  
4. 深链模板（如有）  
5. 鉴权方式（Bearer 透传 / 会话校验等）  
6. 字段归一化说明（或指向 `field_map`）

### 2. 包结构

```text
src/opcerp_agent/connectors/<erp_id>/
  __init__.py          # export XxxConnector
  connector.py         # 实现 ErpConnector Protocol
```

可复用 [`normalize.py`](../../src/opcerp_agent/connectors/normalize.py) 的 `normalize_list` / `map_item`，或在本包声明 `FIELD_MAP`。

### 3. 必实现能力

| 方法 | 最低要求 |
| --- | --- |
| `health` | 连通性探测 |
| `identity_resolve` | 解析 Bearer → `Principal`（含 `scopes`）；失败抛 `SpiError(UNAUTHENTICATED)`；映射见 [`../security/principal-scopes.md`](../security/principal-scopes.md) |
| `metrics_list_tools` | 声明支持的逻辑工具 |
| `metrics_invoke` | 调 ERP → **归一化** → `ToolResult`；未知工具 → `UNSUPPORTED` |
| `semantic_catalog_list` | 无视图时可返回空或 `UNSUPPORTED`（能力位如实） |
| `sql_readonly_execute` | 未就绪则 `UNSUPPORTED` / `SQL_REJECTED` |
| `deep_link` / `doc_search` / `write_intent_*` | 按能力位实现；未声明可不支持 |

错误码语义见 SPI；**权限不足用 `FORBIDDEN`，不得用空列表伪装成功。**

### 4. 结果归一化（强制）

```text
ERP 原始 JSON
    → Connector（代码或 field_map）
    → 逻辑 ToolResult.data
    → Harness 展示
```

示例（库存）：逻辑字段为 `on_hand` / `available`；OPCERP 物理字段 `on_hand_qty` / `available_qty` 只在连接器映射表中出现。  
内置映射可参考 `normalize.OPCERP_STOCK_BY_QUERY`；其它 ERP 增加各自常量或 settings 中的声明式 `field_map`。

### 5. 注册

在 [`bootstrap.py`](../../src/opcerp_agent/bootstrap.py) 的 `build_registry` 中：

```python
registry.register(YourConnector(...))
```

配置 `DEFAULT_CONNECTOR_ID=<erp_id>`，或请求 Body/`X-Connector-Id` 指定（须策略允许）。  
`GET /v1/connectors` 应能看到新 id。

### 6. 验收

- [ ] 规格已定稿且与代码对照表一致  
- [ ] `metrics.stock_by_query`（若支持）返回逻辑 `items[].on_hand` / `available`  
- [ ] 无 Harness 内 `if connector_id == "<erp_id>"` 业务分支  
- [ ] 黄金用例 / 单测覆盖关键路径（可对照 [`../agents/routing-golden-cases.md`](../agents/routing-golden-cases.md)）  
- [ ] 用真实用户令牌联调至少一条问数

## 禁止事项

- 在 `harness/`、`engines/`、路由提示词里写某 ERP 私有字段名作为主路径  
- 把 ERP OpenAPI 全量丢给模型当「工具」而不经逻辑工具与白名单  
- 连接器代执行写库 / 过账  
- 仅用服务账号查询用户业务数据并当作该用户结果返回

## 目录索引

| 文档 | 用途 |
| --- | --- |
| [`README.md`](README.md) | 已注册连接器一览 |
| [`opcerp.md`](opcerp.md) | 首发 OPCERP 映射 |
| 本文 | **开发规范（怎么做新连接器）** |

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初稿定稿：步骤、归一化、禁止事项 |
