from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import FastAPI, Header, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from opcerp_agent.bootstrap import build_app_state
from opcerp_agent.config import get_settings

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="opcerp-agent", version="0.1.0")
_state = build_app_state()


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


def _respond(body: dict[str, Any]) -> Response:
    status = int(body.pop("_http_status", 200))
    return JSONResponse(body, status_code=status)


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
        return JSONResponse({"ok": True, "connector": settings.default_connector_id, "detail": h.detail})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"ok": False, "detail": str(e)}, status_code=503)


@app.get("/v1/connectors")
def list_connectors() -> dict[str, Any]:
    return {"connectors": _state["registry"].list_meta()}


@app.post("/v1/agent/query")
def agent_query(
    body: QueryRequest,
    authorization: str | None = Header(default=None),
    x_connector_id: str | None = Header(default=None, alias="X-Connector-Id"),
    x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
) -> Response:
    orch = _state["orchestrator"]
    connector_id = body.connector_id or x_connector_id
    result = orch.handle_query(
        message=body.message,
        authorization=authorization,
        connector_id=connector_id,
        thread_id=body.thread_id,
        locale=body.locale,
        allow_paths=body.options.allow_paths,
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
    # Resume via query with clarify answers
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

    settings = get_settings()
    uvicorn.run(
        "opcerp_agent.gateway.app:app",
        host="0.0.0.0",
        port=8090,
        reload=False,
    )


if __name__ == "__main__":
    main()
