from __future__ import annotations

import json
import logging
import time
from typing import Any

logger = logging.getLogger("opcerp_agent.audit")


def audit_event(**fields: Any) -> None:
    payload = {"timestamp": time.time(), **fields}
    # Never log secrets
    for k in list(payload.keys()):
        if "token" in k.lower() or "authorization" in k.lower() or "dsn" in k.lower():
            payload[k] = "***"
    logger.info(json.dumps(payload, ensure_ascii=False, default=str))
