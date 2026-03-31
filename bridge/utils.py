"""Utility functions for LMU Bridge V4"""

from __future__ import annotations

import math
import re


def normalize_id(name: str) -> str:
    """Convert a team/lineup name to a safe URL-compatible ID."""
    return re.sub(r'[^a-zA-Z0-9]+', '-', name).strip('-').lower()


def bytes_to_str(value: bytes | str, encoding: str = "utf-8") -> str:
    """Safely decode bytes to string, stripping null terminators."""
    if isinstance(value, (bytes, bytearray)):
        try:
            return value.split(b'\x00')[0].decode(encoding).strip()
        except Exception:
            return ""
    return str(value).strip()


def infnan_to_zero(value: float) -> float:
    """Return 0.0 if value is inf or nan, otherwise return value."""
    try:
        if math.isnan(value) or math.isinf(value):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def safe_int(value) -> int:
    """Safely convert a value (including bytes) to int."""
    if isinstance(value, (bytes, bytearray)):
        return int.from_bytes(value, "little")
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def speed_ms_to_kmh(vx: float, vy: float, vz: float) -> float:
    """Convert local velocity vector (m/s) to speed in km/h."""
    return math.sqrt(
        infnan_to_zero(vx) ** 2 +
        infnan_to_zero(vy) ** 2 +
        infnan_to_zero(vz) ** 2
    ) * 3.6
