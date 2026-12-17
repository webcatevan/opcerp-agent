from __future__ import annotations

from opcerp_agent.config import Settings
from opcerp_agent.harness.route_verify import verify_route_decision
from opcerp_agent.harness.router import RouteDecision


def test_verify_skipped_when_disabled():
    s = Settings(route_llm_verify=False, model_base_url="https://x", model_api_key="k", model_router="m")
    d = RouteDecision("data-query", "api", api_tool_hint="metrics.low_stock", reason="rule")
    out, meta = verify_route_decision(s, "低库存", d)
    assert out.path == "api"
    assert meta["skipped"] is True


def test_verify_skipped_without_llm():
    s = Settings(route_llm_verify=True, model_base_url="", model_api_key="")
    d = RouteDecision("data-query", "text2sql", reason="report")
    out, meta = verify_route_decision(s, "统计表", d)
    assert out is d
    assert meta["skipped"] is True


def test_verify_override(monkeypatch):
    s = Settings(
        route_llm_verify=True,
        model_base_url="https://api.example.com/v1",
        model_api_key="sk",
        model_router="demo",
    )
    d = RouteDecision(
        "data-query",
        "clarify",
        reason="missing quote query",
        clarify_questions=[{"id": "q", "prompt": "?"}],
    )

    def fake_chat(*_a, **_k):
        return (
            '{"confirm":false,"path":"text2sql","api_tool_hint":null,'
            '"reason":"这是多对象统计不是单条报价","clarify_questions":[]}'
        )

    monkeypatch.setattr(
        "opcerp_agent.harness.route_verify.chat_completion",
        fake_chat,
    )
    out, meta = verify_route_decision(
        s,
        "生成一份客户，报价，订单的全部的统计表",
        d,
        allowed_tools=["metrics.quotes_by_query"],
    )
    assert meta["overridden"] is True
    assert out.path == "text2sql"
    assert meta["confirmed"] is False


def test_verify_confirm(monkeypatch):
    s = Settings(
        route_llm_verify=True,
        model_base_url="https://api.example.com/v1",
        model_api_key="sk",
        model_router="demo",
    )
    d = RouteDecision("data-query", "api", api_tool_hint="metrics.low_stock", reason="rule")

    def fake_chat(*_a, **_k):
        return '{"confirm":true,"path":"api","api_tool_hint":"metrics.low_stock","reason":"低库存列表正确"}'

    monkeypatch.setattr(
        "opcerp_agent.harness.route_verify.chat_completion",
        fake_chat,
    )
    out, meta = verify_route_decision(s, "低库存物料列表", d, allowed_tools=["metrics.low_stock"])
    assert out.path == "api"
    assert meta["confirmed"] is True
    assert meta["overridden"] is False


def test_skip_reject_write():
    s = Settings(
        route_llm_verify=True,
        model_base_url="https://api.example.com/v1",
        model_api_key="sk",
        model_router="demo",
    )
    d = RouteDecision("write-intent", "reject_write", reason="write")
    out, meta = verify_route_decision(s, "删掉订单", d)
    assert out.path == "reject_write"
    assert meta["skipped"] is True


def test_high_confidence_still_calls_llm(monkeypatch):
    """开启 route_llm_verify 后，即便是高置信规则也不得跳过 LLM 校验。"""
    s = Settings(
        route_llm_verify=True,
        model_base_url="https://api.example.com/v1",
        model_api_key="sk",
        model_router="demo",
    )
    d = RouteDecision(
        "data-query",
        "api",
        api_tool_hint="metrics.domain_stats",
        reason="domain stats api",
    )
    called = {"n": 0}

    def fake_chat(*_a, **_k):
        called["n"] += 1
        return (
            '{"confirm":true,"path":"api","api_tool_hint":"metrics.domain_stats",'
            '"reason":"全局统计正确","clarify_questions":[]}'
        )

    monkeypatch.setattr(
        "opcerp_agent.harness.route_verify.chat_completion",
        fake_chat,
    )
    out, meta = verify_route_decision(
        s,
        "生成一份客户，报价，订单的全部的统计表",
        d,
        allowed_tools=["metrics.domain_stats"],
    )
    assert called["n"] == 1
    assert meta["skipped"] is False
    assert meta["confirmed"] is True
    assert out.path == "api"
    assert "high-confidence" not in (meta.get("llm_reason") or "")
