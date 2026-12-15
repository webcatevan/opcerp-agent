from __future__ import annotations

from typing import Iterator

from opcerp_agent.engines.base import EngineEvent, PlanRequest, PlanResult


class NoopEngine:
    """Does not execute plans; used when EXECUTION_ENGINE=noop (single-path still works)."""

    name = "noop"

    def run_plan(self, req: PlanRequest, invoke_tool) -> PlanResult:
        return PlanResult(
            status="failed",
            error_code="engine_unavailable",
            answer_markdown="Plan 引擎未启用（EXECUTION_ENGINE=noop）。请使用单路径查询或切换引擎。",
            engine=self.name,
        )

    def stream_plan(self, req: PlanRequest, invoke_tool) -> Iterator[EngineEvent]:
        result = self.run_plan(req, invoke_tool)
        yield EngineEvent(type="error", data={"error_code": result.error_code, "message": result.answer_markdown})
        yield EngineEvent(
            type="end",
            data={
                "status": "failed",
                "error_code": result.error_code,
                "message": result.answer_markdown,
            },
        )
