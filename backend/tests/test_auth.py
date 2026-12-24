from app.models import Role
from tests.conftest import auth_headers, make_user


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_login_me_and_refresh(client, admin):
    r = client.post("/api/v1/auth/login", json={"username": "ADMIN", "password": "password123"})
    assert r.status_code == 200
    token = r.json()["access_token"]
    assert "refresh_token" in r.cookies
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["username"] == "admin" and me["role"] == "admin"
    assert "manage_users" in me["permissions"]

    r2 = client.post("/api/v1/auth/refresh")
    assert r2.status_code == 200 and r2.json()["access_token"]


def test_refresh_cookie_flags(client, admin):
    r = client.post("/api/v1/auth/login", json={"username": "admin", "password": "password123"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/v1/auth" in cookie


def test_wrong_password_and_unknown_user(client, admin):
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "ghost", "password": "nope"}).status_code == 401


def test_inactive_user_cannot_login(client, db):
    make_user(db, "gone", Role.staff, active=False)
    assert client.post("/api/v1/auth/login", json={"username": "gone", "password": "password123"}).status_code == 401


def test_login_rate_limit(client, admin):
    for _ in range(10):
        client.post("/api/v1/auth/login", json={"username": "admin", "password": "bad"})
    r = client.post("/api/v1/auth/login", json={"username": "admin", "password": "password123"})
    assert r.status_code == 429


def test_requires_auth(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_staff_cannot_manage_users_or_settings(client, staff_h):
    assert client.get("/api/v1/users", headers=staff_h).status_code == 403
    assert client.patch("/api/v1/settings", json={"currency": "KRW"}, headers=staff_h).status_code == 403
    assert client.get("/api/v1/settings", headers=staff_h).status_code == 200


def test_manager_is_almost_an_admin_but_not_users_or_settings(client, db, admin, manager, manager_h):
    """Owner, reply 110: a manager can do everything except users and settings, and cannot make anyone an admin."""
    me = client.get("/api/v1/auth/me", headers=manager_h).json()
    assert me["role"] == "manager"
    assert {"manual_write_off", "reverse_document", "manage_catalog", "backdate", "inventory_review"} <= set(me["permissions"])
    assert not {"manage_users", "manage_settings"} & set(me["permissions"])
    assert client.get("/api/v1/users", headers=manager_h).status_code == 403
    assert client.post("/api/v1/users", json={"username": "eve", "password": "password123", "role": "admin"}, headers=manager_h).status_code == 403
    assert client.patch(f"/api/v1/users/{manager.id}", json={"role": "admin"}, headers=manager_h).status_code == 403
    assert client.patch("/api/v1/settings", json={"currency": "KRW"}, headers=manager_h).status_code == 403
    assert client.get("/api/v1/settings", headers=manager_h).status_code == 200
    db.refresh(manager)
    assert manager.role == Role.manager


def test_a_manager_does_not_count_as_the_last_admin(client, db, admin, admin_h, manager):
    assert client.patch(f"/api/v1/users/{admin.id}", json={"role": "manager"}, headers=admin_h).status_code == 409
    other = make_user(db, "admin2", Role.admin)
    other_h = auth_headers(client, "admin2")
    # an admin may make a staff member a manager and back
    assert client.patch(f"/api/v1/users/{manager.id}", json={"role": "staff"}, headers=other_h).status_code == 200
    assert client.patch(f"/api/v1/users/{manager.id}", json={"role": "manager"}, headers=other_h).status_code == 200


def test_admin_creates_user_and_deactivation_revokes_tokens(client, admin_h):
    r = client.post(
        "/api/v1/users",
        json={"username": "bob", "password": "password123", "role": "staff"},
        headers=admin_h,
    )
    assert r.status_code == 201
    bob_id = r.json()["id"]
    assert client.post("/api/v1/users", json={"username": "BOB", "password": "password123"}, headers=admin_h).status_code == 409

    bob_h = auth_headers(client, "bob")
    assert client.get("/api/v1/auth/me", headers=bob_h).status_code == 200
    assert client.patch(f"/api/v1/users/{bob_id}", json={"is_active": False}, headers=admin_h).status_code == 200
    assert client.get("/api/v1/auth/me", headers=bob_h).status_code == 401


def test_cannot_remove_last_admin_or_self(client, db, admin, admin_h):
    assert client.patch(f"/api/v1/users/{admin.id}", json={"is_active": False}, headers=admin_h).status_code == 409
    assert client.patch(f"/api/v1/users/{admin.id}", json={"role": "staff"}, headers=admin_h).status_code == 409
    other = make_user(db, "admin2", Role.admin)
    # demoting another admin is allowed while one active admin remains
    assert client.patch(f"/api/v1/users/{other.id}", json={"role": "staff"}, headers=admin_h).status_code == 200


def test_admin_cannot_reset_own_password_via_users_endpoint(client, admin, admin_h):
    r = client.patch(f"/api/v1/users/{admin.id}", json={"password": "newpassword1"}, headers=admin_h)
    assert r.status_code == 400
    assert client.get("/api/v1/auth/me", headers=admin_h).status_code == 200


def test_currency_decimals_follow_the_currency(client, admin_h):
    # KRW 0 / USD 2 (reply 33): a client cannot set them on its own
    r = client.patch("/api/v1/settings", json={"currency_decimals": 3}, headers=admin_h)
    assert r.status_code == 200 and r.json()["currency_decimals"] == 0


def test_change_password_revokes_other_sessions(client, admin):
    h1 = auth_headers(client, "admin")
    r = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "password123", "new_password": "newpassword1"},
        headers=h1,
    )
    assert r.status_code == 200
    assert client.get("/api/v1/auth/me", headers=h1).status_code == 401
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=h2).status_code == 200


def test_settings_update_validation(client, admin_h):
    assert client.patch("/api/v1/settings", json={"timezone": "Mars/Base"}, headers=admin_h).status_code == 422
    r = client.patch(
        "/api/v1/settings",
        json={"currency": "KRW", "currency_decimals": 0, "timezone": "Asia/Seoul", "blind_count": True},
        headers=admin_h,
    )
    assert r.status_code == 200 and r.json()["currency"] == "KRW" and r.json()["blind_count"] is True



def test_settings_have_no_venue_name(client, admin_h):
    """Owner, reply 424: no venue name at all. A page from before still sends one: ignored, the save works."""
    assert "venue_name" not in client.get("/api/v1/settings", headers=admin_h).json()
    r = client.patch("/api/v1/settings", json={"venue_name": "CINDER", "timezone": "Asia/Seoul"}, headers=admin_h)
    assert r.status_code == 200, r.text
    assert "venue_name" not in r.json() and r.json()["timezone"] == "Asia/Seoul"


def test_change_password_guesses_are_rate_limited(client, admin_h):
    bad = {"current_password": "wrong-password", "new_password": "another-pass-1"}
    codes = [client.post("/api/v1/auth/change-password", json=bad, headers=admin_h).status_code for _ in range(11)]
    assert codes == [400] * 10 + [429]


def test_roles_matrix_admin_only(client, admin_h, manager_h, staff_h):
    """The admin's Help page switches to another role's guide with these (owner, reply 532; reviewer, 533)."""
    from app.core.permissions import ROLE_PERMISSIONS

    r = client.get("/api/v1/auth/roles", headers=admin_h)
    assert r.status_code == 200
    assert r.json() == {role.value: sorted(p.value for p in perms) for role, perms in ROLE_PERMISSIONS.items()}
    assert set(r.json()) == {"admin", "manager", "staff"}
    assert "hours_own" not in r.json()["admin"] and "manage_users" not in r.json()["manager"]
    assert client.get("/api/v1/auth/roles", headers=manager_h).status_code == 403
    assert client.get("/api/v1/auth/roles", headers=staff_h).status_code == 403
    assert client.get("/api/v1/auth/roles").status_code == 401
