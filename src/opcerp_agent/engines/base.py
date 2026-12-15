from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator, Protocol


@dataclass
class PlanPolicy:
    max_steps: int = 8
    max_retries_per_step: int = 2
    max_clarify_questions: int = 3
    wall_clock_ms: int = 60_000
    max_tool_result_chars: int = 8_000


@dataclass
class PlanRequest:
    thread_id: str
    goal: str
    locale: str = "zh-CN"
    allowed_tools: list[str] = field(default_factory=list)
    tool_schemas: list[dict[str, Any]] = field(default_factory=list)
    context_summary: str = ""
    prior_step_refs: list[str] = field(default_factory=list)
    policy: PlanPolicy = field(default_factory=PlanPolicy)


@dataclass
class PlanResult:
    status: str  # finish | clarify | failed | cancelled | budget_exceeded
    answer_markdown: str | None = None
    questions: list[dict[str, Any]] = field(default_factory=list)
    error_code: str | None = None
    steps: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    engine: str = "noop"


@dataclass
class EngineEvent:
    type: str
    data: dict[str, Any] = field(default_factory=dict)


class ExecutionEngine(Protocol):
    name: str

    def run_plan(self, req: PlanRequest, invoke_tool) -> PlanResult: ...

    def stream_plan(self, req: PlanRequest, invoke_tool) -> Iterator[EngineEvent]: ...
