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
from opcerp_agent.harness.router import RouteDecision, extract_stock_query, route_message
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

        decision = route_message(message)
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
        body = self._execute(decision, principal, gw, th, message, locale, debug)
        body["thread_id"] = th.thread_id
        body["connector_id"] = cid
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
        # For MVP: run sync then emit SSE-shaped events
        result = self.handle_query(**kwargs)
        yield {"event": "meta", "data": {"thread_id": result.get("thread_id"), "connector_id": result.get("connector_id"), "path": result.get("path")}}
        if result.get("status") == "needs_clarification":
            yield {"event": "clarify", "data": {"questions": result.get("questions")}}
        elif result.get("answer") and result["answer"].get("markdown"):
            yield {"event": "token", "data": {"text": result["answer"]["markdown"]}}
        if result.get("status") == "failed":
            yield {"event": "error", "data": {"error_code": result.get("error_code"), "message": result.get("message")}}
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
        md = _format_api_answer(tool, args, result.data)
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
        steps = []
        try:
            schema = gw.invoke(principal, "sql.schema_lookup", {})
            steps.append({"tool": "sql.schema_lookup", "ok": True, "ms": getattr(schema, "latency_ms", 0)})
            proposed = gw.invoke(principal, "sql.propose", {"goal": message})
            steps.append({"tool": "sql.propose", "ok": True, "ms": getattr(proposed, "latency_ms", 0)})
            sql = (proposed.data or {}).get("sql")
            executed = gw.invoke(principal, "sql.execute_readonly", {"sql": sql})
            steps.append({"tool": "sql.execute_readonly", "ok": executed.ok, "ms": getattr(executed, "latency_ms", 0)})
        except SpiError as e:
            th.status = "active"
            self.sessions.save(th)
            return {
                "status": "failed",
                "path": "text2sql",
                "error_code": e.code.value,
                "message": e.message,
                "trace": {"engine": None, "steps": steps},
            }
        th.status = "active"
        self.sessions.save(th)
        rows = (executed.data or {}).get("rows", [])
        return {
            "status": "completed",
            "path": "text2sql",
            "answer": {
                "markdown": f"**结论**\n查询返回 {len(rows)} 行。\n\n```json\n{rows}\n```",
                "metrics": [],
                "tables": rows,
                "citations": [],
                "deep_links": [],
            },
            "trace": {"engine": None, "steps": steps, "retries": 0},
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


def _format_api_answer(tool: str, args: dict[str, Any], data: Any) -> str:
    if tool == "metrics.stock_by_query":
        q = args.get("q", "")
        items = _coerce_item_list(data)
        if not items:
            return f"未找到与「{q}」匹配的库存物料。"
        # 纯文本版式（智能应用当前不渲染 Markdown 表格）
        lines = [f"查询「{q}」，共 {len(items)} 条", ""]
        for i, it in enumerate(items[:20]):
            if not isinstance(it, dict):
                continue
            if i:
                lines.append("────────")
            name = str(it.get("name") or it.get("item_name") or "—")
            sku = str(it.get("sku") or it.get("SKU") or "—")
            # 优先逻辑 Schema（连接器已归一化）；其余仅作兼容回退
            on_hand = _format_qty(
                _pick_qty(
                    it,
                    "on_hand",
                    "on_hand_qty",
                    "quantity_on_hand",
                    "variants_on_hand_qty",
                    "qty",
                )
            )
            available = _format_qty(
                _pick_qty(
                    it,
                    "available",
                    "available_qty",
                    "quantity_available",
                    "variants_available_qty",
                )
            )
            unit = _format_unit(it.get("unit"))
            lines.extend(
                [
                    name,
                    f"SKU    {sku}",
                    f"在手    {on_hand} {unit}".rstrip(),
                    f"可用    {available} {unit}".rstrip(),
                ]
            )
        return "\n".join(lines)
    return f"**结论**\n已通过 `{tool}` 查询。\n\n```json\n{data}\n```"


def _coerce_item_list(data: Any) -> list[Any]:
    if data is None:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("items", "data", "results", "rows"):
            if isinstance(data.get(key), list):
                return data[key]
        # single stock row from mock / flattened item
        if any(
            k in data
            for k in ("on_hand", "available", "on_hand_qty", "available_qty", "sku", "q")
        ):
            return [data]
    return []


def _pick_qty(item: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if k in item and item[k] is not None:
            return item[k]
    return None


def _format_qty(value: Any) -> str:
    if value is None or value == "":
        return "—"
    try:
        n = float(value)
        if n.is_integer():
            return str(int(n))
        return f"{n:.4f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return str(value)


def _format_unit(unit: Any) -> str:
    if not unit:
        return "—"
    u = str(unit).strip()
    mapping = {
        "EA": "件",
        "ea": "件",
        "PCS": "件",
        "pcs": "件",
        "PC": "件",
        "pc": "件",
        "KG": "千克",
        "kg": "千克",
        "G": "克",
        "g": "克",
        "M": "米",
        "m": "米",
        "SET": "套",
        "set": "套",
    }
    return mapping.get(u, u)
