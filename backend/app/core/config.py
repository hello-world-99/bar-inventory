from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://bar:bar@db:5432/bar"
    jwt_secret: str = Field(min_length=32)
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    # Secure cookies need HTTPS (localhost is exempt in browsers). Set false only for plain-HTTP LAN use.
    cookie_secure: bool = True

    initial_admin_username: str | None = None
    initial_admin_password: str | None = None

    # Failed logins per (client IP, username).
    login_max_attempts: int = 10
    login_window_seconds: int = 300
    # Failed logins per username from any address (stops brute force spread over many IPs).
    login_user_max_attempts: int = 30
    login_user_window_seconds: int = 900
    # Failed logins per client IP over all usernames (one password tried against many names; audit, reply 374 F1).
    login_ip_max_attempts: int = 50
    login_ip_window_seconds: int = 900

    # USD -> KRW rate source (app/services/fx.py): free, no key, HTTPS. Change it here if it ever moves.
    rate_url: str = "https://api.frankfurter.dev/v1/latest?base=USD&symbols=KRW"
    # The daily background fetch. Off by default: currency is hidden for now (owner, reply 69); RATE_AUTO_UPDATE=true
    # brings it back together with the UI.
    rate_auto_update: bool = False

    # Set on a machine the app has moved away from (README, "Two copies"): its database is an old copy, so the
    # backend must not serve it. `python -m app.cli guard` (first step of the container) stops the start.
    moved_to: str = ""

    # What the backup service last found (backup/pgtool.sh, `health`): backup.env + problem.txt, mounted read-only.
    backup_status_dir: str = "/status"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
