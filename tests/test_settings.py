from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opcerp_agent.bootstrap import build_app_state
from opcerp_agent.config import Settings, get_settings
from opcerp_agent.gateway import app as app_module
from opcerp_agent.settings.service import SettingsService


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setenv("SETTINGS_AUTH_MODE", "open")
    monkeypatch.setenv("DEFAULT_CONNECTOR_ID", "mock")
    get_settings.cache_clear()
    settings = Settings(
        settings_file=str(tmp_path / "settings.json"),
        settings_auth_mode="open",
        default_connector_id="mock",
    )
    app_module._state = build_app_state(settings)
    return TestClient(app_module.app)


def test_settings_page(client: TestClient):
    r = client.get("/settings")
    assert r.status_code == 200
    assert "智能体设置" in r.text


def test_get_put_settings_no_plaintext_key(client: TestClient):
    r = client.get("/v1/settings")
    assert r.status_code == 200
    body = r.json()
    assert "api_key" not in body.get("llm", {})
    assert body["llm"]["api_key_set"] is False

    r2 = client.put(
        "/v1/settings",
        json={
            "llm": {
                "base_url": "https://api.example.com/v1",
                "api_key": "sk-secret-should-not-echo",
                "models": {"planner": "qwen-plus"},
            },
            "engine": {"execution_engine": "simple", "max_steps": 4},
            "connector": {"default_connector_id": "mock"},
        },
    )
    assert r2.status_code == 200
    out = r2.json()
    assert out["llm"]["api_key_set"] is True
    assert "sk-secret" not in r2.text
    assert out["engine"]["execution_engine"] == "simple"
    assert out["engine"]["max_steps"] == 4


def test_invalid_engine_422(client: TestClient):
    r = client.put("/v1/settings", json={"engine": {"execution_engine": "bogus"}})
    assert r.status_code == 422


def test_token_mode_requires_header(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SETTINGS_FILE", str(tmp_path / "s.json"))
    get_settings.cache_clear()
    settings = Settings(
        settings_file=str(tmp_path / "s.json"),
        settings_auth_mode="token",
        settings_token="secret",
    )
    app_module._state = build_app_state(settings)
    c = TestClient(app_module.app)
    assert c.get("/v1/settings").status_code == 401
    ok = c.get("/v1/settings", headers={"X-Settings-Token": "secret"})
    assert ok.status_code == 200


def test_test_connector(client: TestClient):
    r = client.post("/v1/settings/test/connector", json={"connector_id": "mock"})
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_service_persist(tmp_path: Path):
    settings = Settings(settings_file=str(tmp_path / "x.json"), default_connector_id="mock")
    svc = SettingsService(settings, registry_ids=["mock", "opcerp"])
    svc.update(
        {"llm": {"base_url": "http://x", "api_key": "k1"}, "engine": {"execution_engine": "noop"}},
        updated_by="test",
    )
    svc2 = SettingsService(settings, registry_ids=["mock", "opcerp"])
    assert svc2.get_api_key() == "k1"
    assert svc2.public_view()["engine"]["execution_engine"] == "noop"
