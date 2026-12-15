from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol


class SpiErrorCode(str, Enum):
    UNAUTHENTICATED = "unauthenticated"
    FORBIDDEN = "forbidden"
    UNSUPPORTED = "unsupported"
    NOT_FOUND = "not_found"
    VALIDATION_ERROR = "validation_error"
    UPSTREAM_TIMEOUT = "upstream_timeout"
    UPSTREAM_UNAVAILABLE = "upstream_unavailable"
    SQL_REJECTED = "sql_rejected"
    RATE_LIMITED = "rate_limited"
    INTERNAL = "internal"


class SpiError(Exception):
    def __init__(self, code: SpiErrorCode, message: str = "") -> None:
        self.code = code
        self.message = message or code.value
        super().__init__(self.message)


@dataclass
class Principal:
    connector_id: str
    subject: str
    display_name: str = ""
    roles: list[str] = field(default_factory=list)
    scopes: list[str] = field(default_factory=list)
    tenant_id: str | None = None
    claims: dict[str, Any] = field(default_factory=dict)
    authorization_header: str = ""


@dataclass
class ToolDescriptor:
    id: str
    description: str
    args_schema: dict[str, Any] = field(default_factory=dict)
    supported: bool = True


@dataclass
class ToolResult:
    ok: bool
    data: Any = None
    row_count: int = 0
    truncated: bool = False
    deep_links: list[dict[str, str]] = field(default_factory=list)
    error_code: str | None = None
    message: str | None = None


@dataclass
class SemanticObject:
    semantic_name: str
    physical_name: str
    description: str = ""
    sensitivity: str = "medium"
    columns: list[dict[str, str]] = field(default_factory=list)
    grain: str = ""
    filters_notes: str = ""


@dataclass
class SqlResult:
    ok: bool
    rows: list[dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    error_code: str | None = None
    message: str | None = None


@dataclass
class DocHit:
    id: str
    title: str
    snippet: str
    uri: str = ""
    score: float = 0.0
    acl_tags: list[str] = field(default_factory=list)


@dataclass
class HealthStatus:
    ok: bool
    detail: str = ""


class ErpConnector(Protocol):
    connector_id: str
    capabilities: set[str]

    def health(self) -> HealthStatus: ...

    def identity_resolve(self, authorization_header: str | None) -> Principal: ...

    def metrics_list_tools(self) -> list[ToolDescriptor]: ...

    def metrics_invoke(
        self, principal: Principal, tool_id: str, args: dict[str, Any]
    ) -> ToolResult: ...

    def semantic_catalog_list(self, principal: Principal) -> list[SemanticObject]: ...

    def sql_readonly_execute(
        self,
        principal: Principal,
        sql: str,
        *,
        timeout_ms: int,
        max_rows: int,
    ) -> SqlResult: ...

    def deep_link_resolve(
        self, principal: Principal, entity_type: str, entity_id: str
    ) -> dict[str, str]: ...

    def doc_corpus_search(
        self, principal: Principal, query: str, top_k: int = 5
    ) -> list[DocHit]: ...

    def write_intent_guide(
        self, principal: Principal, intent_text: str
    ) -> dict[str, Any]: ...


class ConnectorRegistry:
    def __init__(self) -> None:
        self._connectors: dict[str, ErpConnector] = {}

    def register(self, connector: ErpConnector) -> None:
        self._connectors[connector.connector_id] = connector

    def get(self, connector_id: str) -> ErpConnector:
        if connector_id not in self._connectors:
            raise KeyError(connector_id)
        return self._connectors[connector_id]

    def list_ids(self) -> list[str]:
        return sorted(self._connectors.keys())

    def list_meta(self) -> list[dict[str, Any]]:
        out = []
        for cid, c in self._connectors.items():
            out.append(
                {
                    "connector_id": cid,
                    "capabilities": sorted(c.capabilities),
                }
            )
        return out
