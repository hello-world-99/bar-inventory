"""MOVED_TO (README, "Two copies"): after the move to the VPS the old copy on the PC must not start."""

import os
import subprocess
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_guard(moved_to: str | None, **extra: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "MOVED_TO"}
    if moved_to is not None:
        env["MOVED_TO"] = moved_to
    env.update(extra)
    return subprocess.run(
        [sys.executable, "-m", "app.cli", "guard"], cwd=BACKEND_DIR, env=env, capture_output=True, text=True
    )


def test_guard_passes_without_moved_to() -> None:
    assert run_guard(None).returncode == 0
    assert run_guard("").returncode == 0
    assert run_guard("   ").returncode == 0


def test_guard_stops_the_start_when_moved() -> None:
    r = run_guard("https://cinderbar.app")
    assert r.returncode == 1
    assert "https://cinderbar.app" in r.stderr
    assert "old copy" in r.stderr


def test_container_runs_the_guard_before_anything_else() -> None:
    with open(os.path.join(BACKEND_DIR, "Dockerfile"), encoding="utf-8") as f:
        cmd = [line for line in f if line.startswith("CMD ")][-1]
    # before the migrations: a moved copy must not even upgrade its old database
    assert cmd.index("python -m app.cli guard &&") < cmd.index("alembic upgrade head")


def test_guard_refuses_the_example_secrets() -> None:
    """Audit, reply 374 F2: .env.example is public; a JWT secret left at it lets anyone sign an admin token."""
    r = run_guard(None, JWT_SECRET="change-me-to-a-long-random-string-at-least-32-chars")
    assert r.returncode == 1 and "JWT_SECRET" in r.stderr
    r = run_guard(None, DATABASE_URL="postgresql+psycopg://bar:change-me-db-password@db:5432/bar")
    assert r.returncode == 1 and "POSTGRES_PASSWORD" in r.stderr
    # the guard matches what .env.example really says
    root = os.path.dirname(BACKEND_DIR)
    example = os.path.join(root, ".env.example")
    if os.path.exists(example):  # not inside the backend image
        with open(example, encoding="utf-8") as f:
            text = f.read()
        assert "JWT_SECRET=change-me-to-a-long-random-string-at-least-32-chars" in text
        assert "POSTGRES_PASSWORD=change-me-db-password" in text
