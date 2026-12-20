"""The backup service's last health check, for the Settings page (owner, reply 436).

`pgtool health` (the healthcheck of the `backup` container, every 10 minutes, and after each dump) writes two files
into a folder the backend mounts read-only:
  backup.env   key=value, whole numbers only, times in epoch seconds
  problem.txt  why it is unhealthy, plain text, at most 500 bytes; empty when healthy
Anything unexpected in backup.env means "unavailable", never a guess.
"""

import os
import time

from app.core.config import get_settings

# docker-compose.yml, backup healthcheck `interval: 10m`. Three missed checks = the service is not reporting.
# If that interval changes, change this too.
HEALTHCHECK_INTERVAL_S = 600
STALE_AFTER_S = 3 * HEALTHCHECK_INTERVAL_S

BASE_KEYS = {"checked_at", "healthy", "r2"}
R2_KEYS = {"used_bytes", "cap_bytes", "warn_bytes", "forecast_bytes", "counted_at"}
MAX_FILE = 4096
UNAVAILABLE = {"available": False}


def _parse(text: str) -> dict[str, int] | None:
    values: dict[str, int] = {}
    for line in text.splitlines():
        if not line:
            continue
        key, sep, raw = line.partition("=")
        if not sep or key not in BASE_KEYS | R2_KEYS or key in values:
            return None
        if not (raw.isascii() and raw.isdigit()) or len(raw) > 15:
            return None
        values[key] = int(raw)
    if not BASE_KEYS <= values.keys() or values["healthy"] > 1 or values["r2"] > 1:
        return None
    r2_present = R2_KEYS & values.keys()
    if r2_present and (r2_present != R2_KEYS or values["r2"] != 1):
        return None  # all of them or none (bucket not counted yet), and only with a bucket
    return values


def read_status(now: float | None = None) -> dict:
    folder = get_settings().backup_status_dir
    try:
        with open(os.path.join(folder, "backup.env"), "rb") as f:
            raw = f.read(MAX_FILE + 1)
    except OSError:
        return UNAVAILABLE
    if len(raw) > MAX_FILE:
        return UNAVAILABLE
    values = _parse(raw.decode("ascii", errors="replace"))
    if values is None:
        return UNAVAILABLE
    try:
        with open(os.path.join(folder, "problem.txt"), "rb") as f:
            problem = f.read(1000).decode("utf-8", errors="replace").strip()
    except OSError:
        problem = ""
    now = time.time() if now is None else now
    r2 = None
    if values["r2"]:
        r2 = {k: values.get(k) for k in sorted(R2_KEYS)}  # all None while the bucket has not been counted yet
    return {
        "available": True,
        "stale": now - values["checked_at"] > STALE_AFTER_S,
        "checked_at": values["checked_at"],
        "healthy": bool(values["healthy"]),
        "problem": problem or None,
        "r2_configured": bool(values["r2"]),
        "r2": r2,
    }
