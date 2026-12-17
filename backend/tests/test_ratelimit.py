"""Login brute-force protection, including spoofed X-Forwarded-For (reply 6, K1/K3)."""

from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.core.ratelimit import SlidingWindowLimiter
from app.main import app


def _proxied_client() -> TestClient:
    # Same trust setup as production (uvicorn --proxy-headers --forwarded-allow-ips='*').
    return TestClient(ProxyHeadersMiddleware(app, trusted_hosts="*"))


def _login(c: TestClient, ip: str, password: str, username: str = "admin") -> int:
    r = c.post("/api/v1/auth/login", json={"username": username, "password": password},
               headers={"X-Forwarded-For": ip})
    return r.status_code


def test_spoofed_forwarded_for_cannot_bypass_username_limit(admin):
    """Even if every request claims a different client IP, the per-username limit still stops each address after
    its first failure once the name has 30 failures in the window."""
    with _proxied_client() as c:
        codes = [_login(c, f"10.0.{i // 250}.{i % 250 + 1}", "wrong") for i in range(30)]
        assert codes == [401] * 30
        # a new address gets its one try, then is stopped - even with the right password
        assert _login(c, "10.1.0.1", "wrong") == 401
        assert _login(c, "10.1.0.1", "password123") == 429
        # an address that already failed for the name is stopped too
        assert _login(c, "10.0.0.1", "password123") == 429


def test_others_failures_do_not_lock_out_the_real_user(admin):
    """Reviewer, reply 375 R1: failures from other addresses must not keep the owner of the name out."""
    with _proxied_client() as c:
        for i in range(31):
            _login(c, f"10.2.0.{i + 1}", "wrong")
        assert _login(c, "10.2.0.1", "wrong") == 429  # an attacker's address that failed: stopped
        assert _login(c, "198.51.100.5", "password123") == 200  # a clean address with the right password: in
        # the clean address that now fails is stopped by the per-username limit from then on
        assert _login(c, "198.51.100.6", "wrong") == 401
        assert _login(c, "198.51.100.6", "password123") == 429


def test_past_the_username_limit_an_address_gets_one_try_per_window(admin, monkeypatch):
    """Reviewer, reply 377 N1: "this address failed for this name" lasts the username window (15 min), not the
    5 min of the per-address limit - otherwise every address of a botnet would get a try every 5 minutes."""
    now = [1000.0]
    monkeypatch.setattr("app.core.ratelimit.time.monotonic", lambda: now[0])
    with _proxied_client() as c:
        for i in range(30):
            _login(c, f"10.3.0.{i + 1}", "wrong")
        assert _login(c, "10.3.1.1", "wrong") == 401  # A: its one try
        now[0] += 6 * 60
        assert _login(c, "10.3.1.1", "wrong") == 429  # 6 min later: still out (login_limiter forgot it, this did not)
        now[0] += 10 * 60
        assert _login(c, "10.3.1.1", "password123") == 200  # 16 min: the window is over, it may try again


def test_one_address_trying_many_usernames_is_stopped(admin):
    """Audit, reply 374 F1: one password tried against many names from one address."""
    with _proxied_client() as c:
        codes = [_login(c, "203.0.113.50", "wrong", f"user{i}") for i in range(50)]
        assert codes == [401] * 50
        assert _login(c, "203.0.113.50", "password123") == 429  # this address is out, even for a real name
        assert _login(c, "203.0.113.51", "password123") == 200  # others are not


def test_per_ip_limit_with_forwarded_for(admin):
    with _proxied_client() as c:
        h = {"X-Forwarded-For": "203.0.113.7"}
        for _ in range(10):
            assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "x"}, headers=h).status_code == 401
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "x"}, headers=h).status_code == 429
        # another address is not affected by the per-IP limit
        ok = c.post("/api/v1/auth/login", json={"username": "admin", "password": "password123"},
                    headers={"X-Forwarded-For": "203.0.113.8"})
        assert ok.status_code == 200


def test_limiter_drops_idle_keys_and_caps_size(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.core.ratelimit.time.monotonic", lambda: now[0])
    lim = SlidingWindowLimiter(max_events=3, window_seconds=10, max_keys=100)

    for i in range(500):
        lim.hit(f"k{i}")
    assert len(lim) <= 100

    assert not lim.is_blocked("never-seen")
    assert "never-seen" not in lim._events  # reads do not create keys

    now[0] += 11
    lim.is_blocked("k499")
    assert "k499" not in lim._events  # expired key removed on access


def test_limiter_blocks_after_max_events(monkeypatch):
    now = [0.0]
    monkeypatch.setattr("app.core.ratelimit.time.monotonic", lambda: now[0])
    lim = SlidingWindowLimiter(max_events=2, window_seconds=10)
    lim.hit("a")
    lim.hit("a")
    assert lim.is_blocked("a")
    now[0] = 10.5
    assert not lim.is_blocked("a")
