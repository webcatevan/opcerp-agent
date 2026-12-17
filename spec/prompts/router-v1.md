# 提示词：Router v1（路径选择 + 规则校验）

> 状态：已定稿  
> 修订：2026-12-16 — 工作流：规则路由 → LLM 校验

## 目标

约定 Router 系统提示的行为与 JSON 输出格式，便于版本化与评测。  
运行时默认工作流：**规则引擎先判路径 →（可选）大模型校验确认或纠正**。

## 非目标

- 不把长业务手册塞进 Router（手册走 RAG）  
- 不让 LLM 推翻 `reject_write` / 写意图拒绝（安全优先）

## 工作流

```text
用户输入
  → route_message（规则）
  → route_verify（LLM，需配置模型且 engine.route_llm_verify=true；开启后不因「高置信规则」跳过）
  → 执行 api / text2sql / plan / …
```

校验器输入：`user_message` + `rule_decision` + `allowed_tools`。  
输出：

```json
{
  "confirm": true,
  "path": "api|text2sql|sandbox|rag|plan|clarify",
  "api_tool_hint": "metrics.xxx|null",
  "reason": "string",
  "clarify_questions": []
}
```

- `confirm=true`：沿用规则  
- `confirm=false`：采用模型给出的 path（须在白名单；api 工具须在 allowed_tools）  
- 模型失败 / 未配置：沿用规则，thinking 标记「校验跳过」

## 系统行为要求（规则与校验共用口径）

可选路径：`clarify` | `api` | `text2sql` | `sandbox` | `rag` | `plan`。

1. 缺关键槽位 → `clarify`  
2. 标准高频指标 → `api`  
3. 跨表探索 / 多对象统计报表 → `text2sql`  
4. 复杂计算 → `sandbox`（常与 plan 组合）  
5. 概念/流程/制度 → `rag`  
6. 多步 → `plan`  

## 评测集（摘要）

| 问句 | 期望 path |
| --- | --- |
| 今天到期订单有多少 | `api` |
| 近 30 天按客户汇总发货金额 | `text2sql` 或 `plan` |
| 生成一份客户，报价，订单的全部的统计表 | `api` → `metrics.domain_stats` |
| 查询客户王小小的报价和订单统计 | `text2sql`（按客户过滤） |
| 工艺路线是什么意思 | `rag` |
| 这个料还有多少 | `clarify`（缺物料）或 `api`（若上下文已有料号） |

`engine.route_llm_verify=true` 时：上表规则结果**必须**经 `route_verify` LLM 确认/纠正；仅写意图路径与未配置模型时可跳过。

## 验收标准

- [ ] 固定评测集准确率达团队约定阈值（初版建议 ≥ 80%）  
- [ ] `clarify` 时不附带执行类 tool 调用  
- [ ] 配置模型且开启校验时，thinking 含「规则路由」与「大模型校验」  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版 |
| 2026-12-15 | 状态升为评审中；评测对齐黄金用例 |
| 2026-12-16 | 规则 → LLM 校验工作流 |
| 2026-12-16 | 开启校验后禁止高置信跳过；评测对齐 domain_stats / 指定客户 |
