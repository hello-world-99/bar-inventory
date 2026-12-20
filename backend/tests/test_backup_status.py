"""Settings → Backups: the status the backup service leaves in BACKUP_STATUS_DIR (owner, reply 436; reviewer, 438)."""

import time

import pytest

from app.core.config import get_settings
from app.services import backup_status

URL = "/api/v1/settings/backup-status"
R2 = "used_bytes=180000000\ncap_bytes=8000000000\nwarn_bytes=5000000000\nforecast_bytes=157800000\ncounted_at={t}\n"


@pytest.fixture
def status_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "backup_status_dir", str(tmp_path))
    return tmp_path


def write(d, env: str, problem: str = "") -> None:
    (d / "backup.env").write_text(env, encoding="utf-8")
    (d / "problem.txt").write_text(problem, encoding="utf-8")


def test_no_status_file(client, admin_h, status_dir):
    assert client.get(URL, headers=admin_h).json() == {
        "available": False, "stale": False, "checked_at": None, "healthy": None, "problem": None,
        "r2_configured": None, "r2": None,
    }


def test_vps_with_r2_healthy(client, admin_h, status_dir):
    now = int(time.time())
    write(status_dir, f"checked_at={now}\nhealthy=1\nr2=1\n" + R2.format(t=now - 60))
    body = client.get(URL, headers=admin_h).json()
    assert body["available"] and not body["stale"] and body["healthy"] and body["r2_configured"]
    assert body["problem"] is None
    assert body["r2"] == {"used_bytes": 180000000, "cap_bytes": 8000000000, "warn_bytes": 5000000000,
                          "forecast_bytes": 157800000, "counted_at": now - 60}


def test_pc_without_r2(client, admin_h, status_dir):
    write(status_dir, f"checked_at={int(time.time())}\nhealthy=1\nr2=0\n")
    body = client.get(URL, headers=admin_h).json()
    assert body["available"] and body["r2_configured"] is False and body["r2"] is None


def test_r2_not_counted_yet(client, admin_h, status_dir):
    write(status_dir, f"checked_at={int(time.time())}\nhealthy=0\nr2=1\n", "no successful offsite copy in the last 90 minutes\n")
    body = client.get(URL, headers=admin_h).json()
    assert body["r2_configured"] and body["r2"]["used_bytes"] is None and body["healthy"] is False


def test_problem_text_arrives_as_text(client, admin_h, status_dir):
    problem = 'offsite copy failing since:\n2026-12-20 17:43:13 KST\nFailed: "https://***.r2.cloudflarestorage.com"\tdenied\n'
    write(status_dir, f"checked_at={int(time.time())}\nhealthy=0\nr2=1\n", problem)
    body = client.get(URL, headers=admin_h).json()
    assert body["healthy"] is False
    assert body["problem"] == problem.strip()


def test_not_valid_utf8_problem_is_replaced_not_an_error(client, admin_h, status_dir):
    write(status_dir, f"checked_at={int(time.time())}\nhealthy=0\nr2=0\n")
    (status_dir / "problem.txt").write_bytes(b"bad \xff byte")
    assert client.get(URL, headers=admin_h).json()["problem"] == "bad \ufffd byte"


def test_stale_after_three_healthcheck_intervals(client, admin_h, status_dir):
    write(status_dir, f"checked_at={int(time.time()) - backup_status.STALE_AFTER_S - 5}\nhealthy=1\nr2=0\n")
    assert client.get(URL, headers=admin_h).json()["stale"] is True
    write(status_dir, f"checked_at={int(time.time()) - backup_status.STALE_AFTER_S + 60}\nhealthy=1\nr2=0\n")
    assert client.get(URL, headers=admin_h).json()["stale"] is False


@pytest.mark.parametrize("env", [
    "",  # empty
    "checked_at=1\nhealthy=1\n",  # r2 missing
    "checked_at=1\nhealthy=2\nr2=0\n",  # not 0/1
    "checked_at=-1\nhealthy=1\nr2=0\n",  # not a whole number
    "checked_at=1.5\nhealthy=1\nr2=0\n",
    "checked_at=1\nhealthy=1\nr2=0\nsecret=1\n",  # unknown key
    "checked_at=1\nchecked_at=2\nhealthy=1\nr2=0\n",  # twice
    "checked_at=1\nhealthy=1\nr2=0\nused_bytes=5\ncap_bytes=1\nwarn_bytes=1\nforecast_bytes=1\ncounted_at=1\n",  # no bucket
    "checked_at=1\nhealthy=1\nr2=1\nused_bytes=5\n",  # only part of the R2 numbers
    "checked_at=1\nhealthy=1\nr2=1\nused_bytes=1234567890123456\ncap_bytes=1\nwarn_bytes=1\nforecast_bytes=1\ncounted_at=1\n",
    "checked_at=١\nhealthy=1\nr2=0\n",  # a digit, but not ASCII
    "garbage",
])
def test_anything_unexpected_is_unavailable(client, admin_h, status_dir, env):
    write(status_dir, env)
    assert client.get(URL, headers=admin_h).json()["available"] is False


def test_oversized_file_is_unavailable(client, admin_h, status_dir):
    write(status_dir, f"checked_at={int(time.time())}\nhealthy=1\nr2=0\n" + "\n" * 5000)
    assert client.get(URL, headers=admin_h).json()["available"] is False


def test_only_with_manage_settings(client, manager_h, staff_h, status_dir):
    write(status_dir, f"checked_at={int(time.time())}\nhealthy=1\nr2=0\n")
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers=manager_h).status_code == 403  # manager has no manage_settings (reply 110)
    assert client.get(URL, headers=staff_h).status_code == 403
