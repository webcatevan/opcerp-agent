from __future__ import annotations

import json
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from opcerp_agent.audit.logger import audit_event
from opcerp_agent.config import Settings

CLEAR_KEY = "__CLEAR__"
DEFAULT_ALLOW_PATHS = ["api", "text2sql", "sandbox", "rag", "plan"]
VALID_ENGINES = {"noop", "simple", "agentscope"}


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class SettingsService:
    def __init__(
        self,
        env: Settings,
        *,
        path: Path | None = None,
        registry_ids: list[str] | None = None,
    ) -> None:
        self.env = env
        self.path = path or Path(env.settings_file)
        self.registry_ids = set(registry_ids or ["mock", "opcerp"])
        self._stored: dict[str, Any] = self._defaults_from_env()
        self._api_key: str = env.model_api_key or ""
        self.load()

    def _defaults_from_env(self) -> dict[str, Any]:
        return {
            "version": 1,
            "updated_at": None,
            "updated_by": None,
            "llm": {
                "provider": "openai_compatible",
                "base_url": self.env.model_base_url or "",
                "models": {
                    "router": self.env.model_router or self.env.model_planner or "",
                    "planner": self.env.model_planner or "",
                    "sql_propose": self.env.model_sql or self.env.model_planner or "",
                    "synthesize": self.env.model_synthesize or self.env.model_planner or "",
                    "rag_answer": self.env.model_rag or self.env.model_planner or "",
                },
            },
            "connector": {
                "default_connector_id": self.env.default_connector_id,
                "opcerp": {
                    "base_url": self.env.opcerp_base_url,
                    "auth_mode": self.env.opcerp_auth_mode,
                },
            },
            "engine": {
                "execution_engine": self.env.execution_engine,
                "allow_paths": list(DEFAULT_ALLOW_PATHS),
                "max_steps": self.env.max_steps,
                "wall_clock_ms": self.env.wall_clock_ms,
                "route_llm_verify": bool(self.env.route_llm_verify),
            },
        }

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        key = raw.pop("api_key", "") or raw.get("llm", {}).pop("api_key", "") or ""
        if key:
            self._api_key = key
        self._merge_dict(self._stored, raw)

    def save_file(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = deepcopy(self._stored)
        payload["api_key"] = self._api_key
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def public_view(self) -> dict[str, Any]:
        view = deepcopy(self._stored)
        view["llm"]["api_key_set"] = bool(self._api_key) or bool(self.env.model_api_key)
        view["llm"].pop("api_key", None)
        view["settings_readonly"] = self.env.settings_readonly
        view["settings_auth_mode"] = self.env.settings_auth_mode
        return view

    def get_api_key(self) -> str:
        return self._api_key or self.env.model_api_key or ""

    def update(self, patch: dict[str, Any], *, updated_by: str) -> dict[str, Any]:
        if self.env.settings_readonly:
            raise PermissionError("settings readonly")

        patch = deepcopy(patch)
        llm = patch.get("llm") or {}
        api_key = llm.pop("api_key", None)
        clear = patch.pop("clear_api_key", False) or api_key == CLEAR_KEY
        if clear:
            self._api_key = ""
        elif isinstance(api_key, str) and api_key.strip():
            self._api_key = api_key.strip()

        if "llm" in patch:
            self._merge_dict(self._stored.setdefault("llm", {}), llm)
        if "connector" in patch:
            self._merge_dict(self._stored.setdefault("connector", {}), patch["connector"])
        if "engine" in patch:
            self._merge_dict(self._stored.setdefault("engine", {}), patch["engine"])

        self._validate()
        self._stored["updated_at"] = _utcnow()
        self._stored["updated_by"] = updated_by
        self.save_file()
        audit_event(
            event="settings_update",
            updated_by=updated_by,
            keys=sorted(patch.keys()),
            api_key_changed=bool(clear or (isinstance(api_key, str) and api_key.strip())),
        )
        return self.public_view()

    def _validate(self) -> None:
        engine = self._stored.get("engine") or {}
        ee = engine.get("execution_engine")
        if ee not in VALID_ENGINES:
            raise ValueError(f"invalid execution_engine: {ee}")
        steps = int(engine.get("max_steps", 8))
        if steps < 1 or steps > 8:
            raise ValueError("max_steps must be 1..8")
        wall = int(engine.get("wall_clock_ms", 120_000))
        if wall < 1000 or wall > 180_000:
            raise ValueError("wall_clock_ms must be 1000..180000")
        cid = (self._stored.get("connector") or {}).get("default_connector_id")
        if cid and cid not in self.registry_ids:
            raise ValueError(f"unknown connector_id: {cid}")
        paths = engine.get("allow_paths") or []
        for p in paths:
            if p not in DEFAULT_ALLOW_PATHS:
                raise ValueError(f"invalid allow_path: {p}")

    def apply_to_env(self) -> None:
        """Hot-load into the live Settings object used by Orchestrator."""
        s = self.env
        llm = self._stored.get("llm") or {}
        models = llm.get("models") or {}
        conn = self._stored.get("connector") or {}
        eng = self._stored.get("engine") or {}
        opcerp = conn.get("opcerp") or {}

        s.model_base_url = llm.get("base_url") or s.model_base_url
        s.model_api_key = self.get_api_key()
        s.model_router = models.get("router") or s.model_router
        s.model_planner = models.get("planner") or s.model_planner
        s.model_sql = models.get("sql_propose") or s.model_sql
        s.model_synthesize = models.get("synthesize") or s.model_synthesize
        s.model_rag = models.get("rag_answer") or s.model_rag
        s.default_connector_id = conn.get("default_connector_id") or s.default_connector_id
        s.opcerp_base_url = opcerp.get("base_url") or s.opcerp_base_url
        s.opcerp_auth_mode = opcerp.get("auth_mode") or s.opcerp_auth_mode
        s.execution_engine = eng.get("execution_engine") or s.execution_engine
        s.max_steps = int(eng.get("max_steps") or s.max_steps)
        s.wall_clock_ms = int(eng.get("wall_clock_ms") or s.wall_clock_ms)
        if "route_llm_verify" in eng:
            s.route_llm_verify = bool(eng.get("route_llm_verify"))

    def resolve_model_name(self, preferred: str | None = None) -> str:
        """Pick a configured model id; never invent a vendor-specific default."""
        if preferred and preferred.strip():
            return preferred.strip()
        models = (self._stored.get("llm") or {}).get("models") or {}
        for key in ("planner", "sql_propose", "router", "synthesize", "rag_answer"):
            val = (models.get(key) or "").strip()
            if val:
                return val
        for attr in (
            "model_planner",
            "model_sql",
            "model_router",
            "model_synthesize",
            "model_rag",
        ):
            val = (getattr(self.env, attr, None) or "").strip()
            if val:
                return val
        return ""

    def test_llm(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        url = (base_url or self._stored["llm"].get("base_url") or self.env.model_base_url or "").rstrip("/")
        key = api_key if api_key else self.get_api_key()
        model_name = self.resolve_model_name(model)
        if not url:
            return {"ok": False, "latency_ms": 0, "detail": "base_url empty"}
        if not model_name:
            return {
                "ok": False,
                "latency_ms": 0,
                "detail": "未填写模型名。请在 planner/sql_propose 等栏填入供应商支持的 id（如 deepseek-v4-pro / deepseek-flash），勿用 gpt-4o-mini。",
            }
        # DeepSeek 根域名自动补 /v1
        if "deepseek.com" in url and not url.endswith("/v1"):
            url = url + "/v1"
        endpoint = f"{url}/chat/completions"
        t0 = time.perf_counter()
        try:
            r = httpx.post(
                endpoint,
                headers={
                    "Authorization": f"Bearer {key}" if key else "",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model_name,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                },
                timeout=15.0,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            if r.status_code >= 400:
                return {"ok": False, "latency_ms": ms, "detail": f"HTTP {r.status_code}: {r.text[:200]}"}
            return {"ok": True, "latency_ms": ms, "detail": "chat.completions reachable"}
        except Exception as e:  # noqa: BLE001
            ms = int((time.perf_counter() - t0) * 1000)
            return {"ok": False, "latency_ms": ms, "detail": str(e)[:300]}

    @staticmethod
    def _merge_dict(dst: dict[str, Any], src: dict[str, Any]) -> None:
        for k, v in src.items():
            if isinstance(v, dict) and isinstance(dst.get(k), dict):
                SettingsService._merge_dict(dst[k], v)
            else:
                dst[k] = v
