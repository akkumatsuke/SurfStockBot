from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_id: int
    database_path: str
    report_time: str
    report_timezone: str
    report_chat_id: int | None


def load_settings() -> Settings:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token == "PASTE_TELEGRAM_BOT_TOKEN_HERE":
        raise RuntimeError("Заполни BOT_TOKEN в файле .env")

    # MANAGER_ID is accepted as a migration alias so existing installations
    # can upgrade without changing the environment file immediately.
    admin_raw = os.getenv("ADMIN_ID", "").strip() or os.getenv("MANAGER_ID", "").strip() or "0"
    if not admin_raw.isdigit():
        raise RuntimeError("ADMIN_ID должен содержать числовой Telegram ID администратора")

    report_chat_raw = os.getenv("REPORT_CHAT_ID", "").strip()
    report_chat_id = int(report_chat_raw) if report_chat_raw else None
    db_path = os.getenv("DATABASE_PATH", "data/surf_stock.sqlite3").strip()
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    return Settings(
        bot_token=token,
        admin_id=int(admin_raw),
        database_path=db_path,
        report_time=os.getenv("REPORT_TIME", "21:00").strip(),
        report_timezone=os.getenv("REPORT_TIMEZONE", "Europe/Moscow").strip(),
        report_chat_id=report_chat_id,
    )
