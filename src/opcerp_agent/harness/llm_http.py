"""Shared OpenAI-compatible chat.completions helpers."""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from opcerp_agent.config import Settings


def chat_completions_url(base_url: str) -> str:
    base = (base_url or "").rstrip("/")
    if not base:
        return ""
    if base.endswith("/v1"):
        return base + "/chat/completions"
    if "deepseek.com" in base and not base.endswith("/v1"):
        return base + "/v1/chat/completions"
    return base + "/chat/completions"


def resolve_chat_model(settings: Settings, *, prefer: str = "router") -> str:
    """prefer: router | planner | sql"""
    if prefer == "sql":
        return (settings.model_sql or settings.model_planner or settings.model_router or "").strip()
    if prefer == "planner":
        return (settings.model_planner or settings.model_router or settings.model_sql or "").strip()
    return (settings.model_router or settings.model_planner or settings.model_sql or "").strip()


def llm_ready(settings: Settings) -> bool:
    return bool(
        (settings.model_base_url or "").strip()
        and (settings.model_api_key or "").strip()
        and resolve_chat_model(settings)
    )


def parse_json_object(text: str) -> dict[str, Any] | None:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            return None
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def chat_completion(
    settings: Settings,
    *,
    model: str,
    system: str,
    user: str,
    temperature: float = 0.1,
    timeout: float = 20.0,
) -> str:
    url = chat_completions_url(settings.model_base_url)
    headers = {
        "Authorization": f"Bearer {settings.model_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    with httpx.Client(timeout=timeout) as client:
        r = client.post(url, headers=headers, json=payload)
        r.raise_for_status()
        body = r.json()
    return ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
