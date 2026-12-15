from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass
class AgentThread:
    thread_id: str
    connector_id: str
    user_subject: str
    created_at: float
    updated_at: float
    status: str = "active"  # active | awaiting_clarification | closed | busy
    pending_clarify: dict[str, Any] | None = None
    plan_state: dict[str, Any] | None = None
    route_hint: str | None = None
    last_goal: str = ""


class InMemorySessionStore:
    def __init__(self, *, ttl_hours: float = 24.0, clarify_ttl_hours: float = 2.0) -> None:
        self.ttl = ttl_hours * 3600
        self.clarify_ttl = clarify_ttl_hours * 3600
        self._lock = threading.Lock()
        self._threads: dict[str, AgentThread] = {}

    def create(
        self, *, connector_id: str, user_subject: str, thread_id: str | None = None
    ) -> AgentThread:
        now = time.time()
        tid = thread_id or str(uuid.uuid4())
        th = AgentThread(
            thread_id=tid,
            connector_id=connector_id,
            user_subject=user_subject,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._threads[tid] = th
        return th

    def get(self, thread_id: str) -> AgentThread | None:
        with self._lock:
            th = self._threads.get(thread_id)
            if not th:
                return None
            if time.time() - th.updated_at > self.ttl:
                th.status = "closed"
                return None
            if (
                th.status == "awaiting_clarification"
                and time.time() - th.updated_at > self.clarify_ttl
            ):
                th.status = "closed"
                return None
            return th

    def save(self, th: AgentThread) -> None:
        th.updated_at = time.time()
        with self._lock:
            self._threads[th.thread_id] = th

    def try_lock(self, thread_id: str) -> bool:
        with self._lock:
            th = self._threads.get(thread_id)
            if not th:
                return False
            if th.status == "busy":
                return False
            th.status = "busy"
            th.updated_at = time.time()
            return True

    def unlock(self, th: AgentThread, status: str = "active") -> None:
        th.status = status
        self.save(th)
