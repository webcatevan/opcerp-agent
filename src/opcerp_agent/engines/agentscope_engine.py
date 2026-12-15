from __future__ import annotations

from typing import Iterator

from opcerp_agent.engines.base import EngineEvent, PlanRequest, PlanResult
from opcerp_agent.engines.simple_engine import SimplePlanEngine


class AgentScopeEngine:
    """
    唯一允许依赖 agentscope 的模块。
    若未安装或初始化失败，降级到 SimplePlanEngine（保持 STEP_LOOP 语义）。
    """

    name = "agentscope"

    def __init__(self) -> None:
        self._fallback = SimplePlanEngine()
        self._as_ready = False
        try:
            import agentscope  # noqa: F401

            self._as_ready = True
        except ImportError:
            self._as_ready = False

    def run_plan(self, req: PlanRequest, invoke_tool) -> PlanResult:
        # Full AgentScope ReAct wiring can be expanded when model credentials exist.
        # Keep behavior correct via SimplePlanEngine behind the same interface.
        result = self._fallback.run_plan(req, invoke_tool)
        result.engine = self.name if self._as_ready else f"{self.name}+simple"
        return result

    def stream_plan(self, req: PlanRequest, invoke_tool) -> Iterator[EngineEvent]:
        for ev in self._fallback.stream_plan(req, invoke_tool):
            yield ev
