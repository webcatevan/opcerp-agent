# opcerp-agent

**opcerp-agent** 是一个可独立部署的 **ERP 智能体（ERP Agent）** 服务：用自然语言查询库存、订单、产能等业务数据，回答制度与操作说明，并在识别到写操作意图时引导用户回到 ERP 确认，而不是代写数据。

面向制造与进销存场景，默认对接 **[OPCERP](https://github.com/)**（开源 ERP），也可通过连接器扩展到其它 ERP。服务与具体 ERP 进程解耦，适合作为智能应用、门户或 BFF 背后的统一 Agent 运行时。

设计与行为以仓库内 [`spec/`](spec/) 规格为准（Spec‑Driven Development）；实现代码在 `src/opcerp_agent/`。

## 能做什么

| 能力 | 说明 |
| --- | --- |
| **业务问数** | 如低库存、Buy List、到期订单、按 SKU 查在手/可用等 |
| **自由分析** | 受控 Text2SQL（只读、表白名单、LIMIT），跨表汇总与探索 |
| **复杂计算** | 在无网络沙箱中对已授权数据做二次计算 |
| **知识问答** | RAG：工艺路线、付款条款等概念与制度说明（带引用） |
| **多步任务** | 规划循环：先查短缺再关联未结订单等组合问题 |
| **写意图拦截** | 删除/改单/下单等请求不直接改库，引导至 ERP 确认流 |
| **多 ERP** | 连接器模式：Core 稳定，差异留在 `connectors/*` |

对外 HTTP：`POST /v1/agent/query`（同步）、`/v1/agent/query/stream`（SSE 流式）、`/v1/agent/clarify`（澄清续问）。

## 快速开始

```bash
cd opcerp-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

export DEFAULT_CONNECTOR_ID=mock
opcerp-agent
# 默认监听 http://0.0.0.0:8090
```

```bash
curl -s localhost:8090/healthz

curl -s -X POST localhost:8090/v1/agent/query \
  -H 'Authorization: Bearer alice' \
  -H 'Content-Type: application/json' \
  -d '{"message":"低库存物料列表","connector_id":"mock"}'
```

对接真实 OPCERP：

```bash
export DEFAULT_CONNECTOR_ID=opcerp
export OPCERP_BASE_URL=https://your-erp.example.com
```

可选：`pip install -e ".[agentscope]"` 以启用 AgentScope 相关执行引擎。

## 测试

```bash
pytest -q
```

## 仓库结构

| 路径 | 说明 |
| --- | --- |
| `spec/` | 产品与技术规格（架构、API、安全、连接器、黄金用例等） |
| `src/opcerp_agent/gateway/` | FastAPI 入口与鉴权 |
| `src/opcerp_agent/harness/` | 总控编排、路径路由、工具网关 |
| `src/opcerp_agent/engines/` | 多步规划执行引擎 |
| `src/opcerp_agent/connectors/` | ERP 连接器（mock / opcerp） |
| `tests/` | 路由与 API 回归测试 |

## 常用配置

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `DEFAULT_CONNECTOR_ID` | `mock` | 默认连接器：`mock` 或 `opcerp` |
| `EXECUTION_ENGINE` | `agentscope` | 多步引擎：`noop` / `simple` / `agentscope` |
| `OPCERP_BASE_URL` | `http://127.0.0.1:8000` | OPCERP 服务根地址 |
| `MAX_STEPS` | `8` | 多步任务最大步数 |

更多契约与安全边界见 [`spec/README.md`](spec/README.md)。
