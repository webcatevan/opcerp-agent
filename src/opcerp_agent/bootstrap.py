from __future__ import annotations

from opcerp_agent.config import Settings, get_settings
from opcerp_agent.connectors.mock import MockConnector
from opcerp_agent.connectors.opcerp import OpcerpConnector
from opcerp_agent.connectors.spi import ConnectorRegistry
from opcerp_agent.harness.orchestrator import Orchestrator
from opcerp_agent.session.store import InMemorySessionStore
from opcerp_agent.settings.service import SettingsService


def build_registry(settings: Settings | None = None) -> ConnectorRegistry:
    settings = settings or get_settings()
    registry = ConnectorRegistry()
    registry.register(MockConnector())
    registry.register(OpcerpConnector(settings.opcerp_base_url))
    return registry


def apply_runtime(state: dict) -> None:
    """Hot-load SettingsService snapshot into env + connectors."""
    svc: SettingsService = state["settings_service"]
    svc.apply_to_env()
    settings: Settings = state["settings"]
    registry: ConnectorRegistry = state["registry"]
    try:
        opcerp = registry.get("opcerp")
        if hasattr(opcerp, "base_url"):
            opcerp.base_url = settings.opcerp_base_url.rstrip("/")
    except KeyError:
        pass


def build_app_state(settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    registry = build_registry(settings)
    sessions = InMemorySessionStore(
        ttl_hours=settings.session_ttl_hours,
        clarify_ttl_hours=settings.clarify_ttl_hours,
    )
    orch = Orchestrator(registry, sessions, settings)
    svc = SettingsService(settings, registry_ids=registry.list_ids())
    state = {
        "settings": settings,
        "registry": registry,
        "sessions": sessions,
        "orchestrator": orch,
        "settings_service": svc,
    }
    apply_runtime(state)
    return state
