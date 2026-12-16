# 提示词：SQL Propose v1

> 状态：已定稿  
> 修订：2026-12-16 — 对齐 text2sql-pipeline；输出含 source

## 目标

约定 Text2SQL 生成行为：只产出只读 SQL，且仅引用语义层对象。

## 行为要求

1. 仅 `SELECT` 或 `WITH … SELECT`；单语句。  
2. 表/视图名必须来自提供的 SemanticCatalog；用物理名或目录给定名称。  
3. 必须带 `LIMIT`（≤ 策略上限，默认 500）。  
4. 不明时间区/币种/含税口径时，宁可少返回并在注释或附属字段说明假设；关键缺失则不要生成，返回需澄清信号。  
5. 禁止：多语句、DDL/DML、`INTO`、文件、dblink、注释绕过。  
6. 温度低；不要解释性长文，优先可执行 SQL + 简短 rationale。

## 输出 JSON（逻辑）

```json
{
  "sql": "SELECT … LIMIT 100",
  "rationale": "string",
  "needs_clarify": false,
  "clarify_questions": [],
  "source": "llm"
}
```

流水线与无模型降级：[`../data/text2sql-pipeline.md`](../data/text2sql-pipeline.md)。

## 验收

- [ ] 白名单外表面名在执行层被拒  
- [ ] 无 LIMIT 被改写或拒绝  

## 修订记录

| 日期 | 说明 |
| --- | --- |
| 2026-12-15 | 初版 |
