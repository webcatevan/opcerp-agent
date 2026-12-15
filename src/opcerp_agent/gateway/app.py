from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from opcerp_agent.bootstrap import apply_runtime, build_app_state
from opcerp_agent.config import get_settings

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="opcerp-agent", version="0.1.0")
_state = build_app_state()
_PAGE = (Path(__file__).resolve().parents[1] / "settings" / "page.html").read_text(encoding="utf-8")


class QueryOptions(BaseModel):
    allow_paths: list[str] | None = None
    debug: bool = False
    stream: bool = False


class QueryRequest(BaseModel):
    thread_id: str | None = None
    message: str
    locale: str = "zh-CN"
    connector_id: str | None = None
    options: QueryOptions = Field(default_factory=QueryOptions)


class ClarifyRequest(BaseModel):
    thread_id: str
    connector_id: str | None = None
    answers: dict[str, str] = Field(default_factory=dict)


class LlmTestRequest(BaseModel):
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None


class ConnectorTestRequest(BaseModel):
    connector_id: str | None = None
    base_url: str | None = None


def _respond(body: dict[str, Any]) -> Response:
    status = int(body.pop("_http_status", 200))
    return JSONResponse(body, status_code=status)


def _settings_auth(x_settings_token: str | None) -> Response | None:
    mode = _state["settings"].settings_auth_mode
    if mode == "open":
        return None
    if mode == "token":
        expected = _state["settings"].settings_token
        if not expected or x_settings_token != expected:
            return JSONResponse({"detail": "invalid or missing X-Settings-Token"}, status_code=401)
        return None
    return JSONResponse({"detail": f"unsupported SETTINGS_AUTH_MODE={mode}"}, status_code=500)


def _updated_by(request: Request, x_settings_token: str | None) -> str:
    if _state["settings"].settings_auth_mode == "token" and x_settings_token:
        return "settings:token"
    client = request.client.host if request.client else "unknown"
    return f"settings:anonymous@{client}"


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
def readyz() -> Response:
    settings = _state["settings"]
    registry = _state["registry"]
    try:
        c = registry.get(settings.default_connector_id)
        h = c.health()
        if not h.ok:
            return JSONResponse({"ok": False, "detail": h.detail}, status_code=503)
        return JSONResponse(
            {"ok": True, "connector": settings.default_connector_id, "detail": h.detail}
        )
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"ok": False, "detail": str(e)}, status_code=503)


@app.get("/settings", response_class=HTMLResponse)
def settings_page() -> HTMLResponse:
    return HTMLResponse(_PAGE)


@app.get("/v1/connectors")
def list_connectors() -> dict[str, Any]:
    return {"connectors": _state["registry"].list_meta()}


@app.get("/v1/settings")
def get_settings_api(
    x_settings_token: str | None = Header(default=None, alias="X-Settings-Token"),
) -> Response:
    denied = _settings_auth(x_settings_token)
    if denied:
        return denied
    return JSONResponse(_state["settings_service"].public_view())


@app.put("/v1/settings")
async def put_settings_api(
    request: Request,
    x_settings_token: str | None = Header(default=None, alias="X-Settings-Token"),
) -> Response:
    denied = _settings_auth(x_settings_token)
    if denied:
        return denied
    if _state["settings"].settings_readonly:
        return JSONResponse({"detail": "settings readonly"}, status_code=403)
    body = await request.json()
    if not isinstance(body, dict):
        return JSONResponse({"detail": "body must be object"}, status_code=422)
    try:
        view = _state["settings_service"].update(
            body, updated_by=_updated_by(request, x_settings_token)
        )
        apply_runtime(_state)
        view["restart_required"] = False
        return JSONResponse(view)
    except ValueError as e:
        return JSONResponse({"detail": str(e)}, status_code=422)
    except PermissionError as e:
        return JSONResponse({"detail": str(e)}, status_code=403)


@app.post("/v1/settings/test/llm")
def test_llm(
    body: LlmTestRequest,
    x_settings_token: str | None = Header(default=None, alias="X-Settings-Token"),
) -> Response:
    denied = _settings_auth(x_settings_token)
    if denied:
        return denied
    result = _state["settings_service"].test_llm(
        base_url=body.base_url, api_key=body.api_key, model=body.model
    )
    return JSONResponse(result)


@app.post("/v1/settings/test/connector")
def test_connector(
    body: ConnectorTestRequest,
    x_settings_token: str | None = Header(default=None, alias="X-Settings-Token"),
) -> Response:
    denied = _settings_auth(x_settings_token)
    if denied:
        return denied
    cid = body.connector_id or _state["settings"].default_connector_id
    registry = _state["registry"]
    try:
        conn = registry.get(cid)
    except KeyError:
        return JSONResponse({"ok": False, "detail": f"unknown connector {cid}"}, status_code=422)
    if body.base_url and cid == "opcerp" and hasattr(conn, "base_url"):
        old = conn.base_url
        conn.base_url = body.base_url.rstrip("/")
        try:
            h = conn.health()
        finally:
            conn.base_url = old
    else:
        h = conn.health()
    return JSONResponse({"ok": h.ok, "detail": h.detail, "connector_id": cid})


@app.post("/v1/agent/query")
def agent_query(
    body: QueryRequest,
    authorization: str | None = Header(default=None),
    x_connector_id: str | None = Header(default=None, alias="X-Connector-Id"),
    x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
) -> Response:
    orch = _state["orchestrator"]
    connector_id = body.connector_id or x_connector_id
    allow = body.options.allow_paths
    global_allow = (_state["settings_service"].public_view().get("engine") or {}).get("allow_paths")
    if allow and global_allow:
        allow = [p for p in allow if p in global_allow]
    elif not allow and global_allow:
        allow = list(global_allow)
    result = orch.handle_query(
        message=body.message,
        authorization=authorization,
        connector_id=connector_id,
        thread_id=body.thread_id,
        locale=body.locale,
        allow_paths=allow,
        debug=body.options.debug,
    )
    if x_request_id:
        result["trace_id"] = x_request_id
    return _respond(result)


@app.post("/v1/agent/query/stream")
async def agent_query_stream(
    body: QueryRequest,
    authorization: str | None = Header(default=None),
    x_connector_id: str | None = Header(default=None, alias="X-Connector-Id"),
) -> StreamingResponse:
    orch = _state["orchestrator"]

    def gen():
        for ev in orch.stream_query(
            message=body.message,
            authorization=authorization,
            connector_id=body.connector_id or x_connector_id,
            thread_id=body.thread_id,
            locale=body.locale,
            allow_paths=body.options.allow_paths,
            debug=body.options.debug,
        ):
            payload = json.dumps(ev["data"], ensure_ascii=False, default=str)
            yield f"event: {ev['event']}\ndata: {payload}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/v1/agent/clarify")
def agent_clarify(
    body: ClarifyRequest,
    authorization: str | None = Header(default=None),
    x_connector_id: str | None = Header(default=None, alias="X-Connector-Id"),
) -> Response:
    orch = _state["orchestrator"]
    th = _state["sessions"].get(body.thread_id)
    if not th:
        return _respond({"_http_status": 404, "status": "failed", "message": "thread not found"})
    result = orch.handle_query(
        message=th.last_goal or "继续",
        authorization=authorization,
        connector_id=body.connector_id or x_connector_id or th.connector_id,
        thread_id=body.thread_id,
        clarify_answers=body.answers,
    )
    return _respond(result)


def main() -> None:
    import uvicorn

    get_settings()
    uvicorn.run(
        "opcerp_agent.gateway.app:app",
        host="0.0.0.0",
        port=8090,
        reload=False,
    )


if __name__ == "__main__":
    main()
