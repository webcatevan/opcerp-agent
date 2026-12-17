from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    default_connector_id: str = "mock"
    execution_engine: str = "agentscope"  # noop | simple | agentscope（未装 AS 时降级 simple）
    max_steps: int = 8
    max_retries_per_step: int = 2
    wall_clock_ms: int = 120_000
    max_tool_result_chars: int = 8_000
    sql_default_limit: int = 500
    sql_timeout_ms: int = 5_000
    # Text2SQL / 路由校验等大模型 HTTP 读超时（秒）
    model_timeout_s: float = 90.0
    session_ttl_hours: float = 24.0
    clarify_ttl_hours: float = 2.0
    rate_limit_qps: float = 2.0

    opcerp_base_url: str = "http://127.0.0.1:8000"
    opcerp_auth_mode: str = "bearer_passthrough"
    opcerp_readonly_dsn: str = ""
    opcerp_rag_roots: str = ""

    # Optional OpenAI-compatible endpoint for simple/agentscope planners
    model_planner: str = ""
    model_router: str = ""
    model_sql: str = ""
    model_synthesize: str = ""
    model_rag: str = ""
    model_api_key: str = ""
    model_base_url: str = ""
    # 规则路由后是否用大模型校验（工作流：rule → llm verify）
    route_llm_verify: bool = True

    # Runtime settings UI / API (separate from agent query auth)
    settings_auth_mode: str = "open"  # open | token
    settings_token: str = ""
    settings_readonly: bool = False
    settings_file: str = "data/settings.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
