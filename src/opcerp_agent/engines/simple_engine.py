from __future__ import annotations

import time
from typing import Any, Callable, Iterator

from opcerp_agent.engines.base import EngineEvent, PlanRequest, PlanResult

InvokeTool = Callable[[str, dict[str, Any]], Any]


class SimplePlanEngine:
    """
    Spec-aligned STEP_LOOP without AgentScope dependency.
    Heuristic multi-step for common ERP ask patterns; used as default when AS未装.
    """

    name = "simple"

    def run_plan(self, req: PlanRequest, invoke_tool: InvokeTool) -> PlanResult:
        events = list(self.stream_plan(req, invoke_tool))
        end = next((e for e in reversed(events) if e.type == "end"), None)
        if not end:
            return PlanResult(status="failed", error_code="internal", engine=self.name)
        d = end.data
        return PlanResult(
            status=d.get("status", "failed"),
            answer_markdown=d.get("answer_markdown"),
            questions=d.get("questions") or [],
            error_code=d.get("error_code"),
            steps=d.get("steps") or [],
            usage=d.get("usage") or {},
            engine=self.name,
        )

    def stream_plan(self, req: PlanRequest, invoke_tool: InvokeTool) -> Iterator[EngineEvent]:
        t0 = time.perf_counter()
        steps: list[dict[str, Any]] = []
        goal = req.goal
        allowed = set(req.allowed_tools)

        def timed_out() -> bool:
            return (time.perf_counter() - t0) * 1000 > req.policy.wall_clock_ms

        def call(tool: str, args: dict[str, Any] | None = None) -> Any:
            if tool not in allowed and tool not in {"plan.finish", "plan.ask_user"}:
                raise RuntimeError(f"tool not allowed: {tool}")
            return invoke_tool(tool, args or {})

        # Clarify if vague inventory
        if any(x in goal for x in ("这个料", "该物料", "那批货")) and "SKU" not in goal.upper():
            questions = [
                {
                    "id": "sku",
                    "prompt": "请提供物料编码（SKU）？",
                    "suggestions": [],
                }
            ]
            yield EngineEvent(type="clarify", data={"questions": questions})
            yield EngineEvent(
                type="end",
                data={"status": "clarify", "questions": questions, "steps": steps},
            )
            return

        plan_tools: list[tuple[str, dict[str, Any]]] = []
        if any(k in goal for k in ("低库存", "库存不足", "短缺")):
            if "metrics.low_stock" in allowed:
                plan_tools.append(("metrics.low_stock", {}))
        if any(k in goal for k in ("Buy List", "buy list", "缺什么", "采购清单")):
            if "metrics.buy_list" in allowed:
                plan_tools.append(("metrics.buy_list", {}))
        # 具体物料库存（品名/SKU），优先 stock_by_query，禁止掉进 command_summary
        if (
            not plan_tools
            and any(k in goal for k in ("库存", "在手", "可用", "stock"))
            and "metrics.stock_by_query" in allowed
        ):
            from opcerp_agent.harness.router import extract_stock_query

            q = extract_stock_query(goal) or goal
            plan_tools.append(("metrics.stock_by_query", {"q": q}))
        if any(k in goal for k in ("未结订单", "订单", "客户")) and "sql.execute_readonly" in allowed:
            plan_tools.append(("sql.schema_lookup", {}))
            plan_tools.append(
                (
                    "sql.execute_readonly",
                    {
                        "sql": "SELECT customer, amount FROM vw_agent_sales_orders LIMIT 100"
                    },
                )
            )
        if any(k in goal for k in ("比例", "占比", "重算", "计算")):
            if "sandbox.run_python" in allowed:
                plan_tools.append(
                    (
                        "sandbox.run_python",
                        {
                            "code": "result = (inputs.get('a') or 0) / (inputs.get('b') or 1)",
                            "inputs": {"a": 100, "b": 40},
                        },
                    )
                )

        if not plan_tools:
            # fallback: prefer stock/low_stock over unrelated command summary
            if "metrics.low_stock" in allowed:
                plan_tools.append(("metrics.low_stock", {}))
            elif "metrics.command_summary" in allowed:
                plan_tools.append(("metrics.command_summary", {}))

        observations: list[Any] = []
        for i, (tool, args) in enumerate(plan_tools, start=1):
            if i > req.policy.max_steps or timed_out():
                yield EngineEvent(
                    type="end",
                    data={
                        "status": "budget_exceeded",
                        "error_code": "budget_exceeded",
                        "steps": steps,
                    },
                )
                return
            yield EngineEvent(type="step_start", data={"step": i, "intent": tool})
            yield EngineEvent(
                type="tool_call",
                data={"step": i, "tool": tool, "args_redacted": {k: args[k] for k in args if k != "code"}},
            )
            try:
                result = call(tool, args)
                ok = getattr(result, "ok", True)
                data = getattr(result, "data", result)
                ms = getattr(result, "latency_ms", 0)
                steps.append({"tool": tool, "ok": ok, "ms": ms})
                observations.append(data)
                yield EngineEvent(
                    type="tool_result",
                    data={"step": i, "tool": tool, "ok": ok, "ms": ms, "preview": str(data)[:500]},
                )
            except Exception as e:  # noqa: BLE001
                steps.append({"tool": tool, "ok": False, "ms": 0, "error_code": "internal"})
                yield EngineEvent(
                    type="tool_result",
                    data={"step": i, "tool": tool, "ok": False, "ms": 0, "preview": str(e)},
                )

        md = _synthesize(goal, observations)
        yield EngineEvent(type="token", data={"text": md})
        yield EngineEvent(
            type="end",
            data={
                "status": "finish",
                "answer_markdown": md,
                "steps": steps,
                "usage": {},
            },
        )


def _synthesize(goal: str, observations: list[Any]) -> str:
    parts = [f"**结论**\n针对「{goal}」的只读分析结果如下。\n"]
    for i, obs in enumerate(observations, 1):
        parts.append(f"**依据 {i}**\n```\n{str(obs)[:800]}\n```\n")
    parts.append("\n**口径**：数据来自已授权只读工具；未执行任何写操作。")
    return "\n".join(parts)
