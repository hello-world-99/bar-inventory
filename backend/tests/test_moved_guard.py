"""MOVED_TO (README, "Two copies"): after the move to the VPS the old copy on the PC must not start."""

import os
import subprocess
import sys

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_guard(moved_to: str | None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "MOVED_TO"}
    if moved_to is not None:
        env["MOVED_TO"] = moved_to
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
