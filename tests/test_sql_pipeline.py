from __future__ import annotations

from opcerp_agent.config import Settings
from opcerp_agent.connectors.mock import MockConnector
from opcerp_agent.harness.sql_propose import SqlProposeService, heuristic_propose
from opcerp_agent.harness.sql_validate import validate_readonly_sql
from opcerp_agent.harness.tool_gateway import ToolGateway
from opcerp_agent.connectors.spi import SpiError, SpiErrorCode


def test_validate_injects_limit():
    r = validate_readonly_sql(
        "SELECT customer FROM vw_agent_sales_orders",
        allowed_tables={"vw_agent_sales_orders"},
        max_limit=50,
    )
    assert r.ok
    assert "LIMIT 50" in r.sql.upper()


def test_validate_rejects_bad_table():
    r = validate_readonly_sql(
        "SELECT * FROM vw_agent_secret LIMIT 10",
        allowed_tables={"vw_agent_sales_orders"},
    )
    assert not r.ok
    assert "not allowed" in (r.error or "")


def test_validate_rejects_dml():
    r = validate_readonly_sql(
        "DELETE FROM vw_agent_sales_orders",
        allowed_tables={"vw_agent_sales_orders"},
    )
    assert not r.ok


def test_heuristic_customer_agg():
    catalog = [
        {"semantic_name": "销售订单", "physical_name": "vw_agent_sales_orders"},
    ]
    out = heuristic_propose("近 30 天按客户汇总销售额", catalog)
    assert out["needs_clarify"] is False
    assert "vw_agent_sales_orders" in out["sql"]
    assert out["source"] == "heuristic"


def test_heuristic_clarify_when_unknown():
    out = heuristic_propose("随便分析一下宇宙", [])
    assert out["needs_clarify"] is True


def test_gateway_propose_and_execute_mock():
    settings = Settings(default_connector_id="mock", model_base_url="", model_api_key="")
    conn = MockConnector()
    gw = ToolGateway(conn, settings)
    principal = conn.identity_resolve("Bearer alice")
    proposed = gw.invoke(
        principal,
        "sql.propose",
        {"goal": "近 30 天按客户汇总销售额"},
    )
    assert proposed.ok
    assert proposed.data["needs_clarify"] is False
    executed = gw.invoke(principal, "sql.execute_readonly", {"sql": proposed.data["sql"]})
    assert executed.ok
    assert executed.row_count >= 1


def test_gateway_rejects_unvalidated_sql():
    settings = Settings(default_connector_id="mock")
    conn = MockConnector()
    gw = ToolGateway(conn, settings)
    principal = conn.identity_resolve("Bearer alice")
    try:
        gw.invoke(
            principal,
            "sql.execute_readonly",
            {"sql": "SELECT * FROM vw_agent_not_in_catalog LIMIT 10"},
        )
        assert False, "expected reject"
    except SpiError as e:
        assert e.code == SpiErrorCode.SQL_REJECTED


def test_sql_propose_service_no_llm_uses_heuristic():
    svc = SqlProposeService(Settings(model_base_url="", model_api_key=""))
    out = svc.propose(
        "按客户汇总近 30 天销售额",
        [{"physical_name": "vw_agent_sales_orders", "semantic_name": "销售订单"}],
    )
    assert out["source"] == "heuristic"
    assert out["sql"]
