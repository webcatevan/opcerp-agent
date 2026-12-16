from __future__ import annotations

import json
import time
from typing import Any, Callable

from opcerp_agent.config import Settings
from opcerp_agent.connectors.spi import (
    ErpConnector,
    Principal,
    SpiError,
    SpiErrorCode,
    ToolResult,
)
from opcerp_agent.harness.sql_propose import SqlProposeService
from opcerp_agent.harness.sql_validate import validate_readonly_sql


SandboxRunner = Callable[[str, dict[str, Any]], ToolResult]


class ToolGateway:
    """唯一工具执行入口：校验 → AuthZ（由连接器强制）→ 执行 → 截断。"""

    ALLOWED_META = {"plan.ask_user", "plan.finish", "plan.propose_steps"}
    ALLOWED_SQL = {"sql.schema_lookup", "sql.propose", "sql.execute_readonly"}
    ALLOWED_RAG = {"rag.search", "rag.answer"}
    ALLOWED_SANDBOX = {"sandbox.run_python"}

    def __init__(
        self,
        connector: ErpConnector,
        settings: Settings,
        *,
        sandbox_runner: SandboxRunner | None = None,
    ) -> None:
        self.connector = connector
        self.settings = settings
        self.sandbox_runner = sandbox_runner or default_sandbox_runner
        self._metric_ids = {t.id for t in connector.metrics_list_tools()}
        self._sql_propose = SqlProposeService(settings)

    def allowed_tool_ids(self) -> set[str]:
        return (
            self._metric_ids
            | self.ALLOWED_META
            | self.ALLOWED_SQL
            | self.ALLOWED_RAG
            | self.ALLOWED_SANDBOX
        )

    def invoke(
        self,
        principal: Principal,
        tool_id: str,
        args: dict[str, Any] | None = None,
        *,
        whitelist: set[str] | None = None,
    ) -> ToolResult:
        args = args or {}
        allowed = whitelist if whitelist is not None else self.allowed_tool_ids()
        if tool_id not in allowed:
            raise SpiError(SpiErrorCode.FORBIDDEN, f"tool not in whitelist: {tool_id}")

        t0 = time.perf_counter()
        try:
            result = self._dispatch(principal, tool_id, args)
        except SpiError:
            raise
        except Exception as e:  # noqa: BLE001
            raise SpiError(SpiErrorCode.INTERNAL, str(e)) from e
        ms = int((time.perf_counter() - t0) * 1000)
        result = self._truncate(result)
        # stash latency for trace via dynamic attr
        result.message = result.message or None
        setattr(result, "latency_ms", ms)
        return result

    def _dispatch(
        self, principal: Principal, tool_id: str, args: dict[str, Any]
    ) -> ToolResult:
        if tool_id in self._metric_ids or tool_id.startswith("nav."):
            return self.connector.metrics_invoke(principal, tool_id, args)
        if tool_id == "sql.schema_lookup":
            objs = self.connector.semantic_catalog_list(principal)
            return ToolResult(
                ok=True,
                data=[
                    {
                        "semantic_name": o.semantic_name,
                        "physical_name": o.physical_name,
                        "description": o.description,
                        "sensitivity": getattr(o, "sensitivity", ""),
                        "columns": getattr(o, "columns", []) or [],
                    }
                    for o in objs
                ],
                row_count=len(objs),
            )
        if tool_id == "sql.propose":
            catalog = args.get("catalog")
            if catalog is None:
                objs = self.connector.semantic_catalog_list(principal)
                catalog = [
                    {
                        "semantic_name": o.semantic_name,
                        "physical_name": o.physical_name,
                        "description": o.description,
                        "columns": getattr(o, "columns", []) or [],
                    }
                    for o in objs
                ]
            proposed = self._sql_propose.propose(
                str(args.get("goal") or ""),
                list(catalog or []),
                prior_error=args.get("prior_error"),
                dialect=str(args.get("dialect") or "postgresql"),
                max_limit=int(args.get("max_limit") or self.settings.sql_default_limit),
            )
            return ToolResult(ok=True, data=proposed)
        if tool_id == "sql.execute_readonly":
            sql = args.get("sql", "")
            objs = self.connector.semantic_catalog_list(principal)
            allowed = {o.physical_name for o in objs}
            checked = validate_readonly_sql(
                sql,
                allowed_tables=allowed,
                max_limit=self.settings.sql_default_limit,
            )
            if not checked.ok:
                raise SpiError(SpiErrorCode.SQL_REJECTED, checked.error or "sql rejected")
            sr = self.connector.sql_readonly_execute(
                principal,
                checked.sql,
                timeout_ms=self.settings.sql_timeout_ms,
                max_rows=self.settings.sql_default_limit,
            )
            return ToolResult(
                ok=sr.ok,
                data={"rows": sr.rows, "sql": checked.sql},
                row_count=sr.row_count,
                truncated=sr.truncated,
                error_code=sr.error_code,
                message=sr.message,
            )
        if tool_id == "rag.search":
            hits = self.connector.doc_corpus_search(
                principal, args.get("query", ""), int(args.get("top_k", 5))
            )
            return ToolResult(
                ok=True,
                data=[h.__dict__ for h in hits],
                row_count=len(hits),
            )
        if tool_id == "rag.answer":
            hits = self.connector.doc_corpus_search(principal, args.get("query", ""), 3)
            if not hits:
                return ToolResult(ok=True, data={"answer": "文档未覆盖该问题。", "citations": []})
            answer = hits[0].snippet
            citations = [{"title": h.title, "uri": h.uri} for h in hits]
            return ToolResult(ok=True, data={"answer": answer, "citations": citations})
        if tool_id == "sandbox.run_python":
            code = args.get("code", "")
            inputs = args.get("inputs") or {}
            return self.sandbox_runner(code, inputs)
        if tool_id in self.ALLOWED_META:
            return ToolResult(ok=True, data={"meta": tool_id, "args": args})
        raise SpiError(SpiErrorCode.UNSUPPORTED, tool_id)

    def _truncate(self, result: ToolResult) -> ToolResult:
        limit = self.settings.max_tool_result_chars
        raw = json.dumps(result.data, ensure_ascii=False, default=str)
        if len(raw) <= limit:
            return result
        result.data = {"truncated": True, "preview": raw[:limit]}
        result.truncated = True
        return result


def default_sandbox_runner(code: str, inputs: dict[str, Any]) -> ToolResult:
    """No-network sandbox: tiny eval of pure expressions via Restricted-ish exec."""
    if any(x in code for x in ("import", "open(", "exec(", "eval(", "__", "socket", "subprocess")):
        return ToolResult(ok=False, error_code="forbidden", message="sandbox blocked unsafe code")
    safe_builtins = {"abs": abs, "min": min, "max": max, "sum": sum, "len": len, "round": round}
    loc: dict[str, Any] = {"inputs": inputs, "result": None}
    try:
        exec(code, {"__builtins__": safe_builtins}, loc)  # noqa: S102
    except Exception as e:  # noqa: BLE001
        return ToolResult(ok=False, error_code="sandbox_error", message=str(e))
    return ToolResult(ok=True, data={"result": loc.get("result"), "inputs": inputs})
