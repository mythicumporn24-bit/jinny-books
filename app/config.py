"""Settings, read from environment variables (see .env.example)."""
import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _bool(v: str | None, default: bool = False) -> bool:
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'data' / 'books.db'}"))
    files_dir: Path = field(default_factory=lambda: Path(os.getenv("FILES_DIR", str(BASE_DIR / "data" / "files"))))
    secret_key: str = field(default_factory=lambda: os.getenv("SECRET_KEY", "dev-secret-change-me"))
    # Render sets RENDER_EXTERNAL_URL automatically, so BASE_URL is optional there
    base_url: str = field(default_factory=lambda: (os.getenv("BASE_URL") or os.getenv("RENDER_EXTERNAL_URL")
                                                   or "http://localhost:8000").rstrip("/"))
    timezone: str = field(default_factory=lambda: os.getenv("TZ_NAME", "Asia/Bangkok"))
    # LINE Messaging API
    line_channel_secret: str = field(default_factory=lambda: os.getenv("LINE_CHANNEL_SECRET", ""))
    line_channel_token: str = field(default_factory=lambda: os.getenv("LINE_CHANNEL_ACCESS_TOKEN", ""))
    # One-time token used to create the owner account on first start
    owner_setup_token: str = field(default_factory=lambda: os.getenv("OWNER_SETUP_TOKEN", ""))
    # Optional Claude add-on
    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    claude_model: str = field(default_factory=lambda: os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"))
    bot_name_th: str = field(default_factory=lambda: os.getenv("BOT_NAME_TH", "จินนี่"))
    bot_name_en: str = field(default_factory=lambda: os.getenv("BOT_NAME_EN", "Jinny"))
    enable_scheduler: bool = field(default_factory=lambda: _bool(os.getenv("ENABLE_SCHEDULER"), True))
    # Hours for the Monday reports (Bangkok time)
    weekly_report_hour: int = field(default_factory=lambda: int(os.getenv("WEEKLY_REPORT_HOUR", "9")))

    @property
    def ai_enabled(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def line_enabled(self) -> bool:
        return bool(self.line_channel_secret and self.line_channel_token)


settings = Settings()
