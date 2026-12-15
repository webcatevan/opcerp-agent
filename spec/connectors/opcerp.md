# 连接器：opcerp（首发）

> 状态：已定稿  
> 修订：2026-12-15 — 对齐 OPCERP 现行只读 API / assistant 工具

## 目标

定义 **opcerp-agent** 对接 **OPCERP** 的 Identity / Metrics / SQL / RAG / DeepLink 映射，作为 Connector SPI 的参考实现。

## 非目标

- 不修改 OPCERP 写操作事务边界  
- 不在连接器内实现 Text2SQL 生成（属 Core）

## 能力矩阵

| SPI | 支持 | 说明 |
| --- | --- | --- |
| Identity | ✅ | Bearer 透传 / 会话校验 |
| Metrics/Tools | ✅ | 逻辑工具 → OPCERP HTTP |
| SemanticCatalog | ✅ | `vw_agent_*`（需 ERP 侧建视图） |
| SqlReadonly | ✅ | 只读 DSN；视图未就绪时可 `unsupported` |
| DeepLink | ✅ | 管理端 path |
| DocCorpus | ✅ | docs、运营手册 |
| WriteIntent | ✅ | 引导回 OPCERP UI |

## 逻辑工具 → OPCERP（已按仓库校准）

依据 OPCERP `assistant_api_tools` 种子与 `docs/API-REFERENCE.md`。逻辑 ID 保持跨 ERP 稳定；括号内为 OPCERP 侧。

| 逻辑工具 ID | OPCERP HTTP / 行为 | 备注 |
| --- | --- | --- |
| `metrics.inventory_summary` | `GET /api/v1/items/stats` 或聚合 `items`+库存摘要 | 若无单一 summary，可组合只读调用后在连接器内整形 |
| `metrics.stock_by_query` | `GET /api/v1/items?search={q}` → 归一化为逻辑 `{items:[{sku,name,on_hand,available,unit}]}`（`on_hand_qty`→`on_hand` 等） | 见 `tool-result-schemas.md` / `normalize.OPCERP_STOCK_BY_QUERY` |
| `metrics.orders_due_today` | `GET /api/v1/command-center/summary` 中到期/待办字段，或销售订单列表过滤 due | 若 summary 无单独字段 → `unsupported` 并降级澄清 |
| `metrics.low_stock` | `GET /api/v1/items/low-stock` | assistant `low_stock` |
| `metrics.buy_list` | `GET /api/v1/buy-list` | assistant `buy_list` |
| `metrics.capacity_today` | `GET /api/v1/scheduling/capacity/load-balance` | assistant `capacity_load` |
| `metrics.command_summary` | `GET /api/v1/command-center/summary` | 今日运营 |
| `nav.open_entity` | 深链模板（见下） | `NAV`，不改数据 |
| `nav.open_path` | 固定管理端 path | 如生产/采购/发货 |

### 深链模板（示例）

| 意图 | path |
| --- | --- |
| Buy List | `/admin/purchasing?tab=buy-list` |
| 产能 | `/admin/production?view=capacity` |
| 生产 | `/admin/production` |
| 新建采购（仅打开 UI） | `/admin/purchasing?tab=orders&create_po=true` |
| 物料 | `/admin/items?sku={sku}`（以现行前端为准） |

未实现工具 → `unsupported`，Core 降级或澄清。

## 鉴权模式

| 模式 | 行为 |
| --- | --- |
| `bearer_passthrough`（推荐） | 用户 JWT 原样调 OPCERP |
| `cookie_relay` | 仅同站点 BFF |
| `introspection` | 服务凭证换身份后再调业务 API（须防提权） |

## 配置项

| 变量 | 含义 |
| --- | --- |
| `CONNECTOR_ID=opcerp` | 启用 |
| `OPCERP_BASE_URL` | 如 `https://erp.example.com` |
| `OPCERP_READONLY_DSN` | Text2SQL 只读库 |
| `OPCERP_RAG_ROOTS` | 文档根（逗号分隔） |
| `OPCERP_AUTH_MODE` | `bearer_passthrough` 等 |

## SQL / 语义层

见 [`../data/semantic-layer.md`](../data/semantic-layer.md)。  
视图未部署时：`semantic_catalog` 可返回空或 `sql_readonly` 对业务 SQL 返回 `unsupported`，问数走 API。

## WriteIntent

识别到写意图时返回引导文案 + 可选深链（如新建 PO 页）；**不**调用写 API。

## 智能体设置

**第一期默认**：在 **opcerp-agent** 打开 `/settings` 配置（无需 OPCERP 登录），见 [`../ui/admin-settings.md`](../ui/admin-settings.md)。

可选后期：OPCERP Admin `/admin/settings/agent` 内嵌并 BFF 转发；Identity 可将 ADMIN 映射为 `erp_admin` 设置模式。

## 验收标准

- [ ] 独立进程 + OPCERP 配置可跑通 G01/G02/G03/G06  
- [ ] 无用户 token 时业务查询 401/403  
- [ ] `metrics.buy_list` / `low_stock` 与现行 API 路径一致  
- [ ] 写意图不打到 OPCERP 写接口  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版 |
| 2026-12-15 | 对齐 assistant 工具与 API-REFERENCE |
| 2026-12-15 | 管理端智能体设置嵌入说明 |
