import asyncio
import logging
import socket
from datetime import datetime
from zoneinfo import ZoneInfo

# SURFSTOCK_PYDANTIC_FAILFAST_COMPAT
from pydantic.types import FailFast as _PydanticFailFast

def _surfstock_failfast_hash(self):
    return hash(self.fail_fast)

_PydanticFailFast.__hash__ = _surfstock_failfast_hash

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import load_settings
from db import Database
from handlers import router
from services.reporting import send_daily_report


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    settings = load_settings()
    db = Database(settings.database_path, admin_id=settings.admin_id)
    await db.init()

    # Force IPv4: the host currently has no usable IPv6 route to Telegram API.
    session = AiohttpSession()
    session._connector_init["family"] = socket.AF_INET
    bot = Bot(
        settings.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    try:
        hour, minute = map(int, settings.report_time.split(":"))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except ValueError as exc:
        raise RuntimeError("REPORT_TIME должен быть в формате HH:MM, например 21:00") from exc

    scheduler = AsyncIOScheduler(timezone=ZoneInfo(settings.report_timezone))
    scheduler.add_job(
        send_daily_report,
        trigger="cron",
        hour=hour,
        minute=minute,
        args=[bot, db, settings],
        id="daily_stoplist_report",
        replace_existing=True,
    )
    scheduler.start()
    logging.info("Surf Stock Bot запущен. Администратор Telegram ID: %s. Ежедневный отчёт: %s (%s)", settings.admin_id, settings.report_time, settings.report_timezone)

    try:
        await dp.start_polling(bot, db=db, settings=settings)
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
