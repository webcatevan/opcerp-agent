from __future__ import annotations

import time
from typing import Any, Callable, Iterator

from opcerp_agent.engines.base import EngineEvent, PlanRequest, PlanResult
from opcerp_agent.harness.answer_format import format_tool_answer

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
        # 客户订单：走专用逻辑工具，禁止只 dump schema
        if (
            not plan_tools
            and ("订单" in goal or "销售单" in goal)
            and "客户" in goal
            and "metrics.orders_by_customer" in allowed
        ):
            from opcerp_agent.harness.router import extract_customer_query

            q = extract_customer_query(goal) or goal
            plan_tools.append(("metrics.orders_by_customer", {"q": q}))
        # 报价
        if (
            not plan_tools
            and ("报价" in goal or "quote" in goal.lower())
            and "metrics.quotes_by_query" in allowed
        ):
            from opcerp_agent.harness.router import extract_quote_query

            q = extract_quote_query(goal) or goal
            plan_tools.append(("metrics.quotes_by_query", {"q": q}))
        # 发货 / 物流
        if (
            not plan_tools
            and any(k in goal for k in ("发货", "出货", "物流", "运单", "快递", "shipping", "shipment"))
            and "metrics.shipments_by_query" in allowed
        ):
            from opcerp_agent.harness.router import extract_shipment_query

            q = extract_shipment_query(goal) or goal
            plan_tools.append(("metrics.shipments_by_query", {"q": q}))
        if (
            not plan_tools
            and any(k in goal for k in ("未结订单", "汇总", "销售额"))
            and "sql.propose" in allowed
            and "sql.execute_readonly" in allowed
        ):
            plan_tools.append(("sql.schema_lookup", {}))
            # propose+execute 由循环逐步调用；先 schema，再在下方特殊处理
            plan_tools.append(("sql.propose", {"goal": goal}))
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
            # 禁止无关问题兜底到 low_stock；仅明确库存类才用摘要
            if any(k in goal for k in ("库存", "短缺", "Buy List", "运营", "今日")):
                if "metrics.low_stock" in allowed and "库存" in goal:
                    plan_tools.append(("metrics.low_stock", {}))
                elif "metrics.command_summary" in allowed:
                    plan_tools.append(("metrics.command_summary", {}))
            if not plan_tools:
                questions = [
                    {
                        "id": "goal",
                        "prompt": "请说明要查库存、订单、报价、发货还是其它指标？",
                        "suggestions": ["低库存", "客户订单", "报价", "发货"],
                    }
                ]
                yield EngineEvent(type="clarify", data={"questions": questions})
                yield EngineEvent(
                    type="end",
                    data={"status": "clarify", "questions": questions, "steps": steps},
                )
                return

        observations: list[tuple[str, Any]] = []
        catalog: list[Any] | None = None
        i = 0
        queue = list(plan_tools)
        while queue:
            tool, args = queue.pop(0)
            i += 1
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
                data={
                    "step": i,
                    "tool": tool,
                    "args_redacted": {k: args[k] for k in args if k != "code"},
                },
            )
            try:
                # sql.propose 自动带上 catalog
                if tool == "sql.propose" and catalog is not None and "catalog" not in args:
                    args = {**args, "catalog": catalog}
                result = call(tool, args)
                ok = getattr(result, "ok", True)
                data = getattr(result, "data", result)
                ms = getattr(result, "latency_ms", 0)
                steps.append({"tool": tool, "ok": ok, "ms": ms})
                if tool == "sql.schema_lookup" and isinstance(data, list):
                    catalog = data
                    # schema 不作为用户可见依据
                else:
                    observations.append((tool, data))
                # propose 成功后排队执行
                if tool == "sql.propose" and isinstance(data, dict):
                    if data.get("needs_clarify"):
                        questions = data.get("clarify_questions") or []
                        yield EngineEvent(type="clarify", data={"questions": questions})
                        yield EngineEvent(
                            type="end",
                            data={
                                "status": "clarify",
                                "questions": questions,
                                "steps": steps,
                            },
                        )
                        return
                    sql = data.get("sql") or ""
                    if sql and "sql.execute_readonly" in allowed:
                        queue.insert(0, ("sql.execute_readonly", {"sql": sql}))
                yield EngineEvent(
                    type="tool_result",
                    data={
                        "step": i,
                        "tool": tool,
                        "ok": ok,
                        "ms": ms,
                        "preview": str(data)[:500],
                    },
                )
            except Exception as e:  # noqa: BLE001
                steps.append({"tool": tool, "ok": False, "ms": 0, "error_code": "internal"})
                yield EngineEvent(
                    type="tool_result",
                    data={"step": i, "tool": tool, "ok": False, "ms": 0, "preview": str(e)},
                )
                observations.append((tool, {"error": str(e)}))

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


def _synthesize(goal: str, observations: list[tuple[str, Any]]) -> str:
    useful = [(t, o) for t, o in observations if t != "sql.schema_lookup"]
    if not useful:
        return (
            f"未能完成「{goal}」的业务查询（可能缺少可用 API/SQL）。"
            "请换一种问法，例如「查询客户某某的订单列表」。"
        )
    # 统一展示：取最后一条业务结果（通常即主答案）
    tool, data = useful[-1]
    return format_tool_answer(tool, {}, data, goal=goal)
