"""Core-side static SQL validation before connector execute."""
from __future__ import annotations

import re
from dataclasses import dataclass


_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|call|execute|"
    r"into\s+outfile|load_file|dblink|pg_read_file)\b",
    re.I,
)
_TABLE = re.compile(r"\b(vw_agent_\w+)\b", re.I)
_LIMIT = re.compile(r"\blimit\s+(\d+)\b", re.I)


@dataclass
class SqlValidationResult:
    ok: bool
    sql: str = ""
    error: str | None = None


def validate_readonly_sql(
    sql: str,
    *,
    allowed_tables: set[str],
    max_limit: int = 500,
) -> SqlValidationResult:
    raw = (sql or "").strip()
    if not raw:
        return SqlValidationResult(ok=False, error="empty sql")

    # strip trailing semicolon once; reject remaining semicolons (multi-statement)
    s = raw.rstrip().rstrip(";").strip()
    if ";" in s:
        return SqlValidationResult(ok=False, error="multi-statement forbidden")

    low = s.lower()
    if not (low.startswith("select") or low.startswith("with")):
        return SqlValidationResult(ok=False, error="only SELECT/WITH allowed")

    if _FORBIDDEN.search(s):
        return SqlValidationResult(ok=False, error="forbidden keyword")

    allowed_lower = {t.lower() for t in allowed_tables}
    for name in _TABLE.findall(s):
        if name.lower() not in allowed_lower:
            return SqlValidationResult(ok=False, error=f"table not allowed: {name}")

    m = _LIMIT.search(s)
    if not m:
        s = f"{s} LIMIT {max_limit}"
    else:
        n = int(m.group(1))
        if n > max_limit:
            s = _LIMIT.sub(f"LIMIT {max_limit}", s, count=1)

    return SqlValidationResult(ok=True, sql=s)
