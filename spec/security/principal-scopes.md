# 安全：Principal 与逻辑 Scopes

> 状态：已定稿  
> 修订：2026-12-16 — ERP 身份映射与工具/语义对象鉴权

## 目标

规定 Agent 侧 **Principal** 如何从 ERP 用户身份得到，以及 **逻辑 scopes** 如何约束 API / Text2SQL / RAG。

## 非目标

- 不在 Agent `/settings` 里配置业务用户角色  
- 不复制各 ERP 细粒度 ACL UI（仍以 ERP 为真相来源）  

## 原则

1. **业务权限在 ERP 设置**（用户 account_type / 角色）。  
2. 连接器 `identity.resolve` 把 ERP 身份映射为 `Principal{subject, roles, scopes, …}`。  
3. 每次业务调用 **透传用户令牌**；ERP API 再做最终鉴权。  
4. Agent 侧 scopes 用于 **早失败**（工具/Catalog 过滤），不能替代 ERP 鉴权。  

## Principal 字段

| 字段 | 含义 |
| --- | --- |
| `subject` | 稳定用户标识（如 `opcerp:user:{id}`） |
| `display_name` | 展示名 |
| `roles` | ERP 角色标签（如 `admin` / `operator`） |
| `scopes` | Agent 逻辑权限码（见下） |
| `authorization_header` | 原样 Bearer，供上游调用 |
| `claims` | 可选原始声明（勿入回答） |

## 逻辑 Scopes（跨 ERP）

| Scope | 含义 |
| --- | --- |
| `inventory:read` | 库存/物料/BOM 只读 |
| `sales:read` | 订单/报价/运营摘要只读 |
| `purchasing:read` | Buy List / 采购 / 供应商只读 |
| `production:read` | 产能/工单/工艺/设备只读 |
| `customers:read` | 客户主数据（高敏感） |
| `finance:read` | 发票/收款/总账只读 |
| `quality:read` | 质检/追溯/报废只读 |
| `docs:read` | 制度/手册 RAG |
| `sales:write` / `purchasing:write` / `production:write` / … | 写确认流逻辑写权限（**草案**；由 ERP 角色映射，不得用 read 代替） |

Catalog 对象 → scope 对照见 [`../data/semantic-layer.md`](../data/semantic-layer.md) 与 [`../connectors/opcerp.md`](../connectors/opcerp.md)。  
写确认 / 异常：[`../agents/capability-write-confirm.md`](../agents/capability-write-confirm.md)、[`../agents/capability-exception-center.md`](../agents/capability-exception-center.md)。

## 工具 → 所需 Scope

| 逻辑工具 | 需要 |
| --- | --- |
| `metrics.stock_by_query` / `low_stock` / `inventory_summary` | `inventory:read` |
| `metrics.buy_list` | `purchasing:read` |
| `metrics.orders_due_today` / `orders_by_customer` / `quotes_by_query` / `shipments_by_query` / `domain_stats` / `command_summary` | `sales:read`（`domain_stats` 客户计数无 `customers:read` 时连接器内降级） |
| `metrics.capacity_today` | `production:read` |
| `exceptions.*` | 按源：sales/purchasing/inventory/quality/production **read**（聚合时缺 scope 跳过该源） |
| `write.*`（确认流） | 对应 `sales:write` / `purchasing:write` / …（**不得**用 read 放行）；见 write-confirm 规格 |
| `nav.*` | 登录即可（深链不泄数） |
| Text2SQL 引用库存视图 | `inventory:read` |
| Text2SQL 引用客户对象 | `customers:read` |
| Text2SQL 引用发票/总账 | `finance:read` |
| Text2SQL 引用质检/追溯 | `quality:read` |

不足 → `SpiError.FORBIDDEN`（禁止空列表伪装成功）。

## OPCERP 映射（首发）

Identity：`GET {OPCERP_BASE_URL}/api/v1/auth/me`（Bearer 透传）。

| `account_type` | roles | scopes |
| --- | --- | --- |
| `admin` | `["admin"]` | 上表全部（含 finance / quality / customers） |
| `operator` | `["operator"]` | inventory/sales/purchasing/production/quality + docs；**无** customers/finance |
| `customer` | `["customer"]` | `sales:read`, `docs:read` |
| 其它/未知 | `["staff"]` | `docs:read` 仅（或拒绝） |

`/me` 失败：401 → `unauthenticated`；其它 → 不得静默提权为 admin。

## 用户如何「设置权限」

| 诉求 | 操作位置 |
| --- | --- |
| 某员工能否看库存/采购 | **OPCERP 用户管理**（`account_type` 等） |
| Agent 是否允许 Text2SQL 路径 | Agent `/settings` → `engine.allow_paths` |
| 谁能改模型 Key | `SETTINGS_AUTH_MODE`（与业务权限分离） |

## mock 约定（测试）

| Bearer token | scopes |
| --- | --- |
| `alice` 等普通 | `inventory:read`, `sales:read`, `purchasing:read`, `production:read`, `docs:read` |
| `no-inventory` | 去掉 `inventory:read` |
| `admin` | 含 `customers:read` |

## 验收标准

- [x] opcerp 连接器经 `/me` 填充 subject/roles/scopes  
- [x] 无库存 scope 调用 `metrics.low_stock` → forbidden  
- [x] Catalog 对无权限用户隐藏客户/库存对象  
- [x] 规格写明权限在 ERP 维护，不在 Agent 用户表  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-16 | 初稿定稿 |
| 2026-12-17 | exceptions/write scopes；链写确认与异常中心 |
