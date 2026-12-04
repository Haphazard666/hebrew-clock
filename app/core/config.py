from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    port: int = 8765
    display_lag: int = 8
    # Defaults to the project root (parent of app/); override with FONT_DIR env var.
    font_dir: Path = Field(default_factory=lambda: Path(__file__).parent.parent.parent)
    gtag_id: str | None = None  # set GTAG_ID env var to enable Google Analytics
    # Trusted proxy IP list for X-Forwarded-Proto. Set FORWARDED_ALLOW_IPS to a
    # comma-separated CIDR/IP list (e.g. "10.0.0.0/8,127.0.0.1") to restrict which
    # upstream proxies are trusted. Default "*" suits PaaS deployments (Render,
    # Heroku) where proxy IPs are not predictable; tighten in self-hosted setups.
    forwarded_allow_ips: str = "*"

    # ── Haphazard panels (layout B, /config) ──
    timezone: str = "Asia/Jerusalem"
    # Where panels.json lives (mount a volume here in Docker)
    config_dir: Path = Path("/data")
    # Basic login for /config and /api/panels. If no password is set, those
    # pages refuse to work rather than run open.
    admin_user: str = "admin"
    admin_password: str | None = None
    # Data sources. Empty = use sample data (phase 1).
    ha_url: str | None = None       # e.g. http://100.64.0.x:8123
    ha_token: str | None = None     # read-only HA user, long-lived token
    kuma_url: str | None = None     # Uptime Kuma base URL
    kuma_status_slug: str | None = None
    # Google Tasks (read only). OAuth "Desktop app" client + a refresh token
    # from `python -m app.tools.google_auth`. All three live in .env only.
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_refresh_token: str | None = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
