from __future__ import annotations

from fastapi.testclient import TestClient

from opcerp_agent.gateway import app as app_module


client = TestClient(app_module.app)


def test_healthz():
    r = client.get("/healthz")
    assert r.status_code == 200


def test_connectors():
    r = client.get("/v1/connectors")
    assert r.status_code == 200
    ids = {c["connector_id"] for c in r.json()["connectors"]}
    assert "mock" in ids
    assert "opcerp" in ids


def test_query_low_stock():
    r = client.post(
        "/v1/agent/query",
        headers={"Authorization": "Bearer alice"},
        json={"message": "低库存物料列表", "connector_id": "mock"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "completed"
    assert body["path"] == "api"


def test_stream():
    with client.stream(
        "POST",
        "/v1/agent/query/stream",
        headers={"Authorization": "Bearer alice"},
        json={"message": "什么是工艺路线", "connector_id": "mock"},
    ) as r:
        assert r.status_code == 200
        text = "".join(r.iter_text())
        assert "event: end" in text
