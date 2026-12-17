from __future__ import annotations

from opcerp_agent.bootstrap import build_app_state
from opcerp_agent.config import Settings


def test_plan_multi_step():
    settings = Settings(
        default_connector_id="mock",
        execution_engine="simple",
        route_llm_verify=False,
    )
    orch = build_app_state(settings)["orchestrator"]
    r = orch.handle_query(
        message="先找出库存不足的成品，再列出相关未结订单",
        authorization="Bearer alice",
        connector_id="mock",
        thread_id=None,
    )
    assert r["status"] == "completed"
    assert r["path"] == "plan"
    assert r["trace"]["engine"]
    tools = [s["tool"] for s in r["trace"]["steps"]]
    assert "metrics.low_stock" in tools
