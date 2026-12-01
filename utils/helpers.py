"""Shared parsing and validation helpers for form and JSON inputs."""

import math
import re
from typing import Any, Mapping


def parse_float(source: Mapping[str, Any] | None, key: str, default: float | None = None) -> float | None:
    """Safely parse a finite float from a form or dict mapping."""
    if source is None:
        return default
    raw = source.get(key)
    if raw is None:
        return default
    if isinstance(raw, bool):
        return default
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else default
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return default
        try:
            val = float(text)
            return val if math.isfinite(val) else default
        except ValueError:
            return default
    return default


def parse_int(source: Mapping[str, Any] | None, key: str, default: int | None = None) -> int | None:
    """Safely parse an integer from a form or dict mapping."""
    if source is None:
        return default
    raw = source.get(key)
    if raw is None:
        return default
    if isinstance(raw, bool):
        return default
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw) if math.isfinite(raw) else default
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return default
        try:
            return int(text)
        except ValueError:
            return default
    return default


# Backwards-compatible aliases
_flt = parse_float
_int = parse_int


def extract_indexed_rows(form: Mapping[str, Any], prefix: str = "name_") -> list[int]:
    """Return sorted numeric suffixes for dynamic form fields like name_0, name_2."""
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)$")
    indices = []
    for key in form.keys():
        match = pattern.match(key)
        if match:
            indices.append(int(match.group(1)))
    return sorted(indices)
