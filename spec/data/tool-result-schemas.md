# 数据：逻辑工具结果规范（跨 ERP）

> 状态：草案  
> 修订：2026-12-15 — 连接器负责归一化；Harness 不解析各家 ERP 原始字段

## 目标

规定各连接器在 `metrics.invoke` 等返回给 Core 的 **逻辑结果形状**。  
不同 ERP HTTP/JSON 字段名不同，**必须在连接器内映射**；Harness / 回答格式化只认本文字段。

## 非目标

- 不要求各 ERP 改自家 API  
- 不在 Harness 里写 `if connector_id == "opcerp"` 解析字段  

## 原则

```text
ERP 原始响应
    │
    ▼
Connector.normalize（代码或声明式 field_map）
    │
    ▼
逻辑 ToolResult.data（本文 Schema）
    │
    ▼
Harness 展示 / Plan 观察
```

| 层级 | 职责 |
| --- | --- |
| ERP API | 任意结构 |
| **连接器** | 归一化、补默认值、单位换算（如需要） |
| Core | 只消费逻辑 Schema |

## 声明式映射（可选，便于三方快接）

连接器配置可带 `field_map`（示例）：

```json
{
  "metrics.stock_by_query": {
    "items_path": "items",
    "fields": {
      "sku": "sku",
      "name": "name",
      "on_hand": "on_hand_qty",
      "available": "available_qty",
      "unit": "unit"
    }
  }
}
```

实现可用通用 `apply_field_map(raw, map)`；复杂分页/嵌套仍建议在连接器代码中处理。  
**opcerp** 首发以代码归一化为主，映射表写在 `connectors/opcerp.md`。

## 逻辑 Schema（摘录）

### `metrics.stock_by_query`

```json
{
  "query": "IP5306",
  "items": [
    {
      "sku": "WM-IP5306",
      "name": "…",
      "on_hand": 1,
      "available": 1,
      "unit": "EA",
      "item_id": 123
    }
  ]
}
```

| 逻辑字段 | 类型 | 说明 |
| --- | --- | --- |
| `query` | string | 检索词 |
| `items[].sku` | string | |
| `items[].name` | string | |
| `items[].on_hand` | number | 在手 |
| `items[].available` | number | 可用 |
| `items[].unit` | string | 原始单位码；展示层可再本地化 |
| `items[].item_id` | any | 可选，深链用 |

### 其它工具

| 工具 | 逻辑 `data` 要点 |
| --- | --- |
| `metrics.low_stock` | `{ items: [{ sku, name, on_hand, reorder_point, … }] }` |
| `metrics.buy_list` | `{ shortages: [{ sku, need, on_hand, … }] }` |
| `metrics.command_summary` | 稳定键：`orders_due_today`, `production_in_progress`, …（连接器从各 ERP 摘要 API 填入） |

新增逻辑工具时：先在 `capability-data-query.md` 登记工具 ID，再在本文补 Schema，最后各连接器实现映射。

## 验收标准

- [x] Harness 库存展示不依赖 `on_hand_qty` 等 ERP 私有字段名（仅作兼容回退）  
- [x] `connector.opcerp` 的 `stock_by_query` 返回含 `items[].on_hand` / `available`  
- [x] mock 连接器与逻辑 Schema 一致  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 草案：归一化原则 + stock schema |
