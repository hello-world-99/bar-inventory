"""Errors of the page in the browser, written to the backend log (agent-room replies 385-386).

A render error without an error boundary leaves a white page and no trace on the server; now the page sends what
broke, and `docker compose logs backend | grep client_error` shows it.

Open without sign-in (the page may break before or after it), so (reviewer, reply 386):
  K1  one log line of JSON per report: newlines in a message cannot draw fake log entries; limits per address and
      overall; the answer is always 204, whatever came in;
  K2  only the path, without query or hash; the user is taken by the server from a valid access token, never from
      the body; nothing else of the request is kept.
"""

import json
import logging
import sys

from fastapi import APIRouter, Request, Response

from app.core.ratelimit import SlidingWindowLimiter
from app.core.security import decode_token

router = APIRouter(tags=["client-errors"])

MAX_BODY = 8 * 1024
FIELDS = {"kind": 16, "message": 1000, "stack": 4000, "component_stack": 2000, "path": 300, "build": 64}

per_address = SlidingWindowLimiter(20, 600)
overall = SlidingWindowLimiter(200, 600)

log = logging.getLogger("app.client_error")
if not log.handlers:
    _h = logging.StreamHandler(sys.stderr)
    _h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False


async def _body(request: Request) -> bytes | None:
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY):
        return None
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BODY:
            return None
    return data


def _user_id(request: Request) -> int | None:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    payload = decode_token(auth[7:].strip(), "access")
    try:
        return int(payload["sub"]) if payload else None
    except (KeyError, TypeError, ValueError):
        return None


@router.post("/client-errors", status_code=204, include_in_schema=False)
async def client_error(request: Request) -> Response:
    done = Response(status_code=204)
    ip = request.client.host if request.client else "unknown"
    if per_address.is_blocked(ip) or overall.is_blocked("all"):
        return done
    data = await _body(request)
    if data is None:
        return done
    try:
        raw = json.loads(data)
    except (ValueError, RecursionError):  # deep nesting ([[[...]]]) is RecursionError, not ValueError (reply 389, M1)
        return done
    if not isinstance(raw, dict):
        return done
    per_address.hit(ip)
    overall.hit("all")

    entry: dict[str, object] = {}
    for name, limit in FIELDS.items():
        v = raw.get(name)
        if isinstance(v, str):
            entry[name] = v[:limit]
    path = str(entry.get("path", ""))
    entry["path"] = path.split("?", 1)[0].split("#", 1)[0]
    entry["user_id"] = _user_id(request)
    entry["ip"] = ip
    log.info("client_error %s", json.dumps(entry, ensure_ascii=True, sort_keys=True))
    return done
