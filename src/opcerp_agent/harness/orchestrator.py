from __future__ import annotations

import time
import uuid
from typing import Any, Iterator

from opcerp_agent.audit.logger import audit_event
from opcerp_agent.config import Settings
from opcerp_agent.connectors.spi import ConnectorRegistry, Principal, SpiError, SpiErrorCode
from opcerp_agent.engines.agentscope_engine import AgentScopeEngine
from opcerp_agent.engines.base import PlanPolicy, PlanRequest
from opcerp_agent.engines.noop_engine import NoopEngine
from opcerp_agent.engines.simple_engine import SimplePlanEngine
from opcerp_agent.harness.answer_format import format_tool_answer
from opcerp_agent.harness.route_verify import verify_route_decision
from opcerp_agent.harness.router import (
    RouteDecision,
    extract_customer_query,
    extract_quote_query,
    extract_shipment_query,
    extract_stock_query,
    route_message,
)
from opcerp_agent.harness.tool_gateway import ToolGateway
from opcerp_agent.session.store import InMemorySessionStore


class Orchestrator:
    def __init__(
        self,
        registry: ConnectorRegistry,
        sessions: InMemorySessionStore,
        settings: Settings,
    ) -> None:
        self.registry = registry
        self.sessions = sessions
        self.settings = settings
        self._engines = {
            "noop": NoopEngine(),
            "simple": SimplePlanEngine(),
            "agentscope": AgentScopeEngine(),
        }

    def engine(self):
        return self._engines.get(self.settings.execution_engine, self._engines["simple"])

    def handle_query(
        self,
        *,
        message: str,
        authorization: str | None,
        connector_id: str | None,
        thread_id: str | None,
        locale: str = "zh-CN",
        allow_paths: list[str] | None = None,
        debug: bool = False,
        clarify_answers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        cid = connector_id or self.settings.default_connector_id
        try:
            connector = self.registry.get(cid)
        except KeyError:
            return _httpish_error(404, "unknown connector")

        try:
            principal = connector.identity_resolve(authorization)
        except SpiError as e:
            code = 401 if e.code == SpiErrorCode.UNAUTHENTICATED else 403
            return _httpish_error(code, e.message, error_code=e.code.value)

        th = None
        if thread_id:
            th = self.sessions.get(thread_id)
            if not th:
                return _httpish_error(404, "thread not found or expired")
            if th.user_subject != principal.subject:
                return _httpish_error(403, "thread belongs to another user")
            if th.connector_id != cid:
                return _httpish_error(422, "connector_id mismatch with thread")
            if th.status == "busy":
                return _httpish_error(409, "thread busy")
        else:
            th = self.sessions.create(connector_id=cid, user_subject=principal.subject)

        if clarify_answers and th.pending_clarify:
            slots = ", ".join(f"{k}={v}" for k, v in clarify_answers.items())
            message = f"{th.last_goal}\n澄清：{slots}"
            th.pending_clarify = None
            th.status = "active"

        th.last_goal = message
        self.sessions.save(th)

        rule_decision = route_message(message)
        decision = rule_decision
        if allow_paths and decision.path not in allow_paths and decision.path not in {
            "clarify",
            "reject_write",
        }:
            decision = RouteDecision(
                capability="data-query",
                path="clarify",
                clarify_questions=[{"id": "path", "prompt": "当前不允许该路径，请换一种问法。"}],
                reason="path not allowed",
            )

        gw = ToolGateway(connector, self.settings)
        allowed_tools = sorted(gw.allowed_tool_ids())
        decision, route_verify = verify_route_decision(
            self.settings,
            message,
            decision,
            allowed_tools=allowed_tools,
        )
        if allow_paths and decision.path not in allow_paths and decision.path not in {
            "clarify",
            "reject_write",
        }:
            decision = RouteDecision(
                capability="data-query",
                path="clarify",
                clarify_questions=[{"id": "path", "prompt": "当前不允许该路径，请换一种问法。"}],
                reason="path not allowed after llm verify",
            )

        body = self._execute(decision, principal, gw, th, message, locale, debug)
        body["thread_id"] = th.thread_id
        body["connector_id"] = cid
        body["route_verify"] = route_verify
        body["rule_path"] = rule_decision.path
        body["thinking"] = _build_thinking(decision, body, message, rule_decision=rule_decision)
        latency = int((time.perf_counter() - t0) * 1000)
        audit_event(
            trace_id=str(uuid.uuid4()),
            thread_id=th.thread_id,
            connector_id=cid,
            user_id=principal.subject,
            path=body.get("path"),
            engine=(body.get("trace") or {}).get("engine"),
            success=body.get("status") == "completed",
            error_code=body.get("error_code"),
            latency_ms=latency,
            clarify=body.get("status") == "needs_clarification",
        )
        return body

    def stream_query(self, **kwargs) -> Iterator[dict[str, Any]]:
        """SSE: thinking → meta → tool/token/clarify → end（当前执行仍同步，事件按阶段回放）。"""
        message = kwargs.get("message") or ""
        yield {
            "event": "thinking",
            "data": {
                "id": "understand",
                "title": "理解问题",
                "detail": str(message).strip()[:120],
            },
        }
        # 先回放规则预判，避免长时间无输出导致前端/BFF 误以为卡死
        from opcerp_agent.harness.router import route_message as _peek

        peek = _peek(str(message))
        yield {
            "event": "thinking",
            "data": {
                "id": "rule_preview",
                "title": f"规则预判 → {_PATH_TITLE.get(peek.path, peek.path)}",
                "detail": peek.reason or (peek.api_tool_hint or ""),
            },
        }
        result = self.handle_query(**kwargs)
        for step in result.get("thinking") or []:
            if step.get("id") in {"understand", "rule"}:
                continue
            yield {"event": "thinking", "data": step}
        yield {
            "event": "meta",
            "data": {
                "thread_id": result.get("thread_id"),
                "connector_id": result.get("connector_id"),
                "path": result.get("path"),
            },
        }
        for st in (result.get("trace") or {}).get("steps") or []:
            tool = st.get("tool") if isinstance(st, dict) else None
            if tool:
                yield {
                    "event": "tool_call",
                    "data": {"tool": tool, "ok": st.get("ok"), "ms": st.get("ms")},
                }
        if result.get("status") == "needs_clarification":
            yield {"event": "clarify", "data": {"questions": result.get("questions")}}
        elif result.get("answer") and result["answer"].get("markdown"):
            yield {"event": "token", "data": {"text": result["answer"]["markdown"]}}
        if result.get("status") == "failed":
            yield {
                "event": "error",
                "data": {
                    "error_code": result.get("error_code"),
                    "message": result.get("message"),
                },
            }
        yield {"event": "end", "data": result}

    def _execute(
        self,
        decision: RouteDecision,
        principal: Principal,
        gw: ToolGateway,
        th,
        message: str,
        locale: str,
        debug: bool,
    ) -> dict[str, Any]:
        if decision.path == "reject_write" or decision.capability == "write-intent":
            guide = gw.connector.write_intent_guide(principal, message)
            th.status = "active"
            self.sessions.save(th)
            return {
                "status": "completed",
                "path": "write_intent",
                "answer": {
                    "markdown": guide.get("message", ""),
                    "metrics": [],
                    "tables": [],
                    "citations": [],
                    "deep_links": guide.get("deep_links") or [],
                },
                "trace": {"engine": None, "steps": [], "retries": 0},
            }

        if decision.path == "clarify":
            th.status = "awaiting_clarification"
            th.pending_clarify = {"questions": decision.clarify_questions}
            self.sessions.save(th)
            return {
                "status": "needs_clarification",
                "path": "clarify",
                "questions": decision.clarify_questions,
                "answer": None,
            }

        if decision.path == "api":
            return self._run_api(decision, principal, gw, th, debug)
        if decision.path == "rag":
            return self._run_rag(principal, gw, th, message, debug)
        if decision.path == "text2sql":
            return self._run_sql(principal, gw, th, message, debug)
        if decision.path == "sandbox":
            return self._run_sandbox(principal, gw, th, debug)
        # plan
        return self._run_plan(principal, gw, th, message, locale, debug)

    def _run_api(self, decision, principal, gw, th, debug) -> dict[str, Any]:
        tool = decision.api_tool_hint or "metrics.command_summary"
        args: dict[str, Any] = {}
        if tool == "metrics.stock_by_query":
            q = extract_stock_query(th.last_goal) or th.last_goal.strip()
            args["q"] = q
        if tool == "metrics.orders_by_customer":
            q = extract_customer_query(th.last_goal) or th.last_goal.strip()
            args["q"] = q
        if tool == "metrics.quotes_by_query":
            q = extract_quote_query(th.last_goal) or th.last_goal.strip()
            args["q"] = q
        if tool == "metrics.shipments_by_query":
            q = extract_shipment_query(th.last_goal) or th.last_goal.strip()
            args["q"] = q
        try:
            result = gw.invoke(principal, tool, args)
        except SpiError as e:
            th.status = "active"
            self.sessions.save(th)
            if e.code == SpiErrorCode.FORBIDDEN:
                return {
                    "status": "failed",
                    "path": "api",
                    "error_code": e.code.value,
                    "message": e.message,
                    "trace": {"engine": None, "steps": [{"tool": tool, "ok": False}]},
                }
            return {
                "status": "failed",
                "path": "api",
                "error_code": e.code.value,
                "message": e.message,
                "trace": {"engine": None, "steps": []},
            }
        th.status = "active"
        self.sessions.save(th)
        md = format_tool_answer(tool, args, result.data, goal=th.last_goal)
        return {
            "status": "completed",
            "path": "api",
            "answer": {
                "markdown": md,
                "metrics": [result.data] if result.ok else [],
                "tables": [],
                "citations": [],
                "deep_links": result.deep_links,
            },
            "trace": {
                "engine": None,
                "steps": [{"tool": tool, "ok": result.ok, "ms": getattr(result, "latency_ms", 0)}],
                "retries": 0,
            },
        }

    def _run_rag(self, principal, gw, th, message, debug) -> dict[str, Any]:
        result = gw.invoke(principal, "rag.answer", {"query": message})
        data = result.data or {}
        th.status = "active"
        self.sessions.save(th)
        return {
            "status": "completed",
            "path": "rag",
            "answer": {
                "markdown": data.get("answer", ""),
                "metrics": [],
                "tables": [],
                "citations": data.get("citations") or [],
                "deep_links": [],
            },
            "trace": {
                "engine": None,
                "steps": [{"tool": "rag.answer", "ok": True, "ms": getattr(result, "latency_ms", 0)}],
                "retries": 0,
            },
        }

    def _run_sql(self, principal, gw, th, message, debug) -> dict[str, Any]:
        steps: list[dict[str, Any]] = []
        retries = 0
        max_retries = max(0, int(self.settings.max_retries_per_step))
        try:
            schema = gw.invoke(principal, "sql.schema_lookup", {})
            steps.append(
                {
                    "tool": "sql.schema_lookup",
                    "ok": True,
                    "ms": getattr(schema, "latency_ms", 0),
                }
            )
            catalog = schema.data if isinstance(schema.data, list) else []
            prior_error: str | None = None
            executed = None
            proposed_data: dict[str, Any] = {}

            while True:
                proposed = gw.invoke(
                    principal,
                    "sql.propose",
                    {
                        "goal": message,
                        "catalog": catalog,
                        "prior_error": prior_error,
                    },
                )
                steps.append(
                    {
                        "tool": "sql.propose",
                        "ok": True,
                        "ms": getattr(proposed, "latency_ms", 0),
                        "source": (proposed.data or {}).get("source"),
                    }
                )
                proposed_data = proposed.data if isinstance(proposed.data, dict) else {}
                if proposed_data.get("needs_clarify"):
                    questions = proposed_data.get("clarify_questions") or [
                        {
                            "id": "sql_goal",
                            "prompt": proposed_data.get("rationale")
                            or "请补充查询对象与时间范围。",
                            "suggestions": [],
                        }
                    ]
                    th.status = "awaiting_clarification"
                    th.pending_clarify = {"questions": questions}
                    self.sessions.save(th)
                    return {
                        "status": "needs_clarification",
                        "path": "text2sql",
                        "questions": questions,
                        "answer": None,
                        "trace": {"engine": None, "steps": steps, "retries": retries},
                    }

                sql = proposed_data.get("sql") or ""
                try:
                    executed = gw.invoke(principal, "sql.execute_readonly", {"sql": sql})
                except SpiError as e:
                    if e.code == SpiErrorCode.FORBIDDEN:
                        raise
                    steps.append(
                        {
                            "tool": "sql.execute_readonly",
                            "ok": False,
                            "error": e.message,
                        }
                    )
                    # 视图/DSN 未就绪：优先 API 域统计回退，再退回 SQL 说明
                    if e.code == SpiErrorCode.UNSUPPORTED:
                        th.status = "active"
                        self.sessions.save(th)
                        try:
                            api_fb = gw.invoke(principal, "metrics.domain_stats", {})
                            if api_fb.ok:
                                steps.append(
                                    {
                                        "tool": "metrics.domain_stats",
                                        "ok": True,
                                        "ms": getattr(api_fb, "latency_ms", 0),
                                        "fallback": "sql_unsupported",
                                    }
                                )
                                md = format_tool_answer(
                                    "metrics.domain_stats",
                                    {},
                                    api_fb.data,
                                    goal=message,
                                )
                                return {
                                    "status": "completed",
                                    "path": "api",
                                    "answer": {
                                        "markdown": md,
                                        "metrics": [api_fb.data],
                                        "tables": [],
                                        "citations": [],
                                        "deep_links": api_fb.deep_links,
                                    },
                                    "trace": {
                                        "engine": None,
                                        "steps": steps,
                                        "retries": retries,
                                    },
                                }
                        except SpiError:
                            pass
                        md = (
                            "已生成统计 SQL，但 ERP 只读 SQL API / `vw_agent_*` 尚未就绪，无法执行。\n\n"
                            f"```sql\n{sql}\n```\n\n"
                            "可先用具体问法（如「低库存」「客户 aaa 的订单」），"
                            "或升级 OPCERP（`POST /api/v1/agent/sql/readonly` + migration 115）。"
                        )
                        return {
                            "status": "completed",
                            "path": "text2sql",
                            "answer": {
                                "markdown": md,
                                "metrics": [],
                                "tables": [],
                                "citations": [],
                                "deep_links": [
                                    {"url": "/admin/customers", "label": "客户"},
                                    {"url": "/admin/quotes", "label": "报价"},
                                    {"url": "/admin/orders", "label": "订单"},
                                ],
                            },
                            "trace": {"engine": None, "steps": steps, "retries": retries},
                        }
                    if retries >= max_retries:
                        raise
                    prior_error = e.message
                    retries += 1
                    continue

                steps.append(
                    {
                        "tool": "sql.execute_readonly",
                        "ok": executed.ok,
                        "ms": getattr(executed, "latency_ms", 0),
                    }
                )
                if executed.ok:
                    break
                err = executed.message or executed.error_code or "execute failed"
                if retries >= max_retries:
                    raise SpiError(SpiErrorCode.SQL_REJECTED, err)
                prior_error = err
                retries += 1
        except SpiError as e:
            th.status = "active"
            self.sessions.save(th)
            return {
                "status": "failed",
                "path": "text2sql",
                "error_code": e.code.value,
                "message": e.message,
                "trace": {"engine": None, "steps": steps, "retries": retries},
            }

        th.status = "active"
        self.sessions.save(th)
        payload = executed.data if executed else {"rows": []}
        rows = (payload or {}).get("rows", []) if isinstance(payload, dict) else []
        md = format_tool_answer("sql.execute_readonly", {}, payload, goal=message)
        return {
            "status": "completed",
            "path": "text2sql",
            "answer": {
                "markdown": md,
                "metrics": [],
                "tables": rows,
                "citations": [],
                "deep_links": [],
            },
            "trace": {"engine": None, "steps": steps, "retries": retries},
        }

    def _run_sandbox(self, principal, gw, th, debug) -> dict[str, Any]:
        result = gw.invoke(
            principal,
            "sandbox.run_python",
            {"code": "result = sum(inputs.get('nums', [1,2,3]))", "inputs": {"nums": [1, 2, 3]}},
        )
        th.status = "active"
        self.sessions.save(th)
        return {
            "status": "completed",
            "path": "sandbox",
            "answer": {
                "markdown": f"**结论**\n沙箱结果：`{result.data}`",
                "metrics": [],
                "tables": [],
                "citations": [],
                "deep_links": [],
            },
            "trace": {
                "engine": None,
                "steps": [{"tool": "sandbox.run_python", "ok": result.ok}],
                "retries": 0,
            },
        }

    def _run_plan(self, principal, gw, th, message, locale, debug) -> dict[str, Any]:
        eng = self.engine()
        # When noop engine, still allow degrading? Spec: plan fails with engine_unavailable
        whitelist = gw.allowed_tool_ids()
        policy = PlanPolicy(
            max_steps=self.settings.max_steps,
            max_retries_per_step=self.settings.max_retries_per_step,
            wall_clock_ms=self.settings.wall_clock_ms,
            max_tool_result_chars=self.settings.max_tool_result_chars,
        )
        req = PlanRequest(
            thread_id=th.thread_id,
            goal=message,
            locale=locale,
            allowed_tools=sorted(whitelist),
            policy=policy,
        )

        def invoke_tool(tool_id: str, args: dict[str, Any]):
            return gw.invoke(principal, tool_id, args, whitelist=whitelist)

        result = eng.run_plan(req, invoke_tool)
        if result.status == "clarify":
            th.status = "awaiting_clarification"
            th.pending_clarify = {"questions": result.questions}
            th.plan_state = {"goal": message, "steps": result.steps}
            self.sessions.save(th)
            return {
                "status": "needs_clarification",
                "path": "plan",
                "questions": result.questions,
                "answer": None,
                "trace": {"engine": result.engine, "steps": result.steps, "retries": 0},
            }
        if result.status in {"failed", "budget_exceeded", "cancelled"}:
            th.status = "active"
            self.sessions.save(th)
            return {
                "status": "failed",
                "path": "plan",
                "error_code": result.error_code or result.status,
                "message": result.answer_markdown or result.status,
                "trace": {"engine": result.engine, "steps": result.steps, "retries": 0, "usage": result.usage},
            }
        th.status = "active"
        th.plan_state = None
        self.sessions.save(th)
        return {
            "status": "completed",
            "path": "plan",
            "answer": {
                "markdown": result.answer_markdown or "",
                "metrics": [],
                "tables": [],
                "citations": [],
                "deep_links": [],
            },
            "trace": {
                "engine": result.engine,
                "steps": result.steps,
                "retries": 0,
                "usage": result.usage,
            },
        }


def _httpish_error(http_status: int, message: str, error_code: str | None = None) -> dict[str, Any]:
    return {
        "_http_status": http_status,
        "status": "failed",
        "error_code": error_code or str(http_status),
        "message": message,
    }


_PATH_TITLE = {
    "api": "调用业务接口",
    "text2sql": "Text2SQL 问数",
    "plan": "多步规划执行",
    "rag": "检索文档知识",
    "sandbox": "沙箱计算",
    "clarify": "需要澄清",
    "write_intent": "写意图引导",
    "reject_write": "拒绝写操作",
}


def _build_thinking(
    decision: RouteDecision,
    body: dict[str, Any],
    message: str,
    *,
    rule_decision: RouteDecision | None = None,
) -> list[dict[str, str]]:
    """Human-readable thinking steps for Smart Apps UI (not model chain-of-thought)."""
    steps: list[dict[str, str]] = [
        {
            "id": "understand",
            "title": "理解问题",
            "detail": (message or "").strip()[:160],
        }
    ]
    rule = rule_decision or decision
    steps.append(
        {
            "id": "rule",
            "title": f"规则路由 → {_PATH_TITLE.get(rule.path, rule.path)}",
            "detail": rule.reason or (rule.api_tool_hint or rule.path or ""),
        }
    )
    rv = body.get("route_verify") or {}
    if rv and not rv.get("skipped"):
        if rv.get("overridden"):
            steps.append(
                {
                    "id": "llm_verify",
                    "title": "大模型校验 → 纠正",
                    "detail": rv.get("llm_reason")
                    or f"{rv.get('rule_path')} → {rv.get('final_path')}",
                }
            )
        elif rv.get("confirmed"):
            steps.append(
                {
                    "id": "llm_verify",
                    "title": "大模型校验 → 确认",
                    "detail": rv.get("llm_reason") or "规则建议合理",
                }
            )
        elif rv.get("error"):
            steps.append(
                {
                    "id": "llm_verify",
                    "title": "大模型校验 → 跳过",
                    "detail": str(rv.get("error"))[:160],
                }
            )
    elif rv.get("skipped") and rv.get("llm_reason"):
        steps.append(
            {
                "id": "llm_verify",
                "title": "大模型校验 → 跳过",
                "detail": str(rv.get("llm_reason"))[:160],
            }
        )

    path = body.get("path") or decision.path
    reason = decision.reason or ""
    steps.append(
        {
            "id": "route",
            "title": f"最终路径 → {_PATH_TITLE.get(path, path)}",
            "detail": reason or (decision.api_tool_hint or path or ""),
        }
    )
    if decision.api_tool_hint:
        steps.append(
            {
                "id": "tool",
                "title": "选择工具",
                "detail": decision.api_tool_hint,
            }
        )
    for i, st in enumerate((body.get("trace") or {}).get("steps") or []):
        if not isinstance(st, dict):
            continue
        tool = st.get("tool")
        if not tool:
            continue
        ok = st.get("ok")
        ms = st.get("ms")
        suffix = []
        if ok is True:
            suffix.append("成功")
        elif ok is False:
            suffix.append("失败")
        if ms is not None:
            suffix.append(f"{ms}ms")
        steps.append(
            {
                "id": f"step-{i}",
                "title": f"执行 {tool}",
                "detail": " · ".join(suffix) if suffix else "",
            }
        )
    engine = (body.get("trace") or {}).get("engine")
    if engine:
        steps.append({"id": "engine", "title": "执行引擎", "detail": str(engine)})
    status = body.get("status")
    if status == "needs_clarification":
        steps.append({"id": "clarify", "title": "等待澄清", "detail": "需要补充信息后继续"})
    elif status == "completed":
        steps.append({"id": "done", "title": "生成回答", "detail": "完成"})
    elif status == "failed":
        steps.append(
            {
                "id": "failed",
                "title": "执行失败",
                "detail": body.get("message") or body.get("error_code") or "",
            }
        )
    return steps
