"""Errors of the page in the browser go to the backend log (replies 385-386, K1/K2)."""

import json
import logging

import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.main import app

URL = "/api/v1/client-errors"


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@pytest.fixture
def lines():
    logger = logging.getLogger("app.client_error")
    logger.disabled = False  # alembic's fileConfig (the migration tests) disables loggers that exist already
    h = _Collect()
    logger.addHandler(h)
    yield lambda: list(h.messages)
    logger.removeHandler(h)


def _entry(line: str) -> dict:
    assert line.startswith("client_error ")
    return json.loads(line[len("client_error "):])


def test_one_json_line_even_with_newlines_and_no_query(client, lines):
    r = client.post(URL, json={"kind": "render", "message": "boom\nINFO: fake entry", "stack": "a\nb",
                               "path": "/shopping?tab=week&token=x#frag", "build": "index-abc.js"})
    assert r.status_code == 204
    [line] = lines()
    assert "\n" not in line
    e = _entry(line)
    assert e["message"] == "boom\nINFO: fake entry" and e["path"] == "/shopping" and e["user_id"] is None


def test_the_user_comes_from_the_token_not_the_body(client, admin, admin_h, lines):
    client.post(URL, json={"kind": "error", "message": "x", "user_id": 999, "path": "/"}, headers=admin_h)
    assert _entry(lines()[-1])["user_id"] == admin.id
    client.post(URL, json={"kind": "error", "message": "y"}, headers={"Authorization": "Bearer not-a-token"})
    assert _entry(lines()[-1])["user_id"] is None


def test_always_204_and_nothing_logged_for_junk(client, lines):
    for body in [b"not json", b"[1,2]", b"x" * 9000, b'{"message": ' + b'"a"' + b"}"]:
        r = client.post(URL, content=body, headers={"Content-Type": "application/json"})
        assert r.status_code == 204
    assert len(lines()) == 1  # only the last one, a valid object
    r = client.post(URL, json={"message": "m" * 5000, "stack": "s" * 3000})
    assert r.status_code == 204 and len(_entry(lines()[-1])["message"]) == 1000


def test_deep_nesting_is_204_not_500(client, lines):
    """Reply 389, M1: json.loads raises RecursionError on deep nesting; it is junk like any other."""
    for body in ["[" * 5000 + "]" * 5000, '{"a":' * 3000 + "1" + "}" * 3000]:
        r = client.post(URL, content=body[:8000], headers={"Content-Type": "application/json"})
        assert r.status_code == 204
    r = client.post(URL, content="[" * 4000 + "]" * 4000, headers={"Content-Type": "application/json"})
    assert r.status_code == 204
    assert lines() == []


def test_limits_per_address_and_overall(lines):
    with TestClient(ProxyHeadersMiddleware(app, trusted_hosts="*")) as c:
        for _ in range(25):
            assert c.post(URL, json={"message": "a"}, headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 204
        assert len(lines()) == 20  # per address: 20 in 10 minutes
        for i in range(250):
            c.post(URL, json={"message": "b"}, headers={"X-Forwarded-For": f"10.9.{i // 200}.{i % 200 + 1}"})
        assert len(lines()) == 200  # overall: 200 in 10 minutes
