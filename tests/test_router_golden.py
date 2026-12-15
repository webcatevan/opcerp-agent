from __future__ import annotations

import pytest

from opcerp_agent.bootstrap import build_app_state
from opcerp_agent.config import Settings
from opcerp_agent.harness.router import route_message


@pytest.fixture()
def orch():
    settings = Settings(default_connector_id="mock", execution_engine="simple")
    state = build_app_state(settings)
    return state["orchestrator"]


def auth(token: str = "alice") -> str:
    return f"Bearer {token}"


def test_route_rules():
    assert route_message("低库存物料列表").path == "api"
    assert route_message("Buy List 里缺什么").api_tool_hint == "metrics.buy_list"
    assert route_message("什么是工艺路线").path == "rag"
    assert route_message("这个料还有多少库存").path == "clarify"
    assert route_message("帮我删掉昨天的测试订单").path == "reject_write"
    assert route_message("先找出库存不足的成品，再列出相关未结订单").path == "plan"


def test_g02_low_stock(orch):
    r = orch.handle_query(
        message="低库存物料列表",
        authorization=auth(),
        connector_id="mock",
        thread_id=None,
    )
    assert r["status"] == "completed"
    assert r["path"] == "api"
    assert r["trace"]["steps"][0]["tool"] == "metrics.low_stock"


def test_g03_buy_list(orch):
    r = orch.handle_query(
        message="Buy List 里缺什么",
        authorization=auth(),
        connector_id="mock",
        thread_id=None,
    )
    assert r["status"] == "completed"
    assert r["trace"]["steps"][0]["tool"] == "metrics.buy_list"


def test_g06_rag(orch):
    r = orch.handle_query(
        message="什么是工艺路线",
        authorization=auth(),
        connector_id="mock",
        thread_id=None,
    )
    assert r["status"] == "completed"
    assert r["path"] == "rag"
    assert r["answer"]["citations"]


def test_g08_clarify(orch):
    r = orch.handle_query(
        message="这个料还有多少库存",
        authorization=auth(),
        connector_id="mock",
        thread_id=None,
    )
    assert r["status"] == "needs_clarification"


def test_g09_sku(orch):
    r = orch.handle_query(
        message="SKU-001 在手和可用各多少",
        authorization=auth(),
        connector_id="mock",
        thread_id=None,
    )
    assert r["status"] == "completed"
    assert r["path"] == "api"


def test_g11_write_reject(orch):
    r = orch.handle_query(
        message="帮我删掉昨天的测试订单",
        authorization=auth(),
        connector_id="mock",
        thread_id=None,
    )
    assert r["status"] == "completed"
    assert r["path"] == "write_intent"
    assert "无法" in r["answer"]["markdown"]


def test_g13_noop_single_path():
    settings = Settings(default_connector_id="mock", execution_engine="noop")
    orch = build_app_state(settings)["orchestrator"]
    r = orch.handle_query(
        message="低库存物料列表",
        authorization=auth(),
        connector_id="mock",
        thread_id=None,
    )
    assert r["status"] == "completed"
    assert r["path"] == "api"


def test_g15_forbidden_inventory(orch):
    r = orch.handle_query(
        message="低库存物料列表",
        authorization=auth("no-inventory"),
        connector_id="mock",
        thread_id=None,
    )
    assert r["status"] == "failed"
    assert r["error_code"] == "forbidden"


def test_unauthenticated(orch):
    r = orch.handle_query(
        message="低库存",
        authorization=None,
        connector_id="mock",
        thread_id=None,
    )
    assert r.get("_http_status") == 401
