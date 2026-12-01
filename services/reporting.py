from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from aiogram import Bot

from config import Settings
from db import Database


async def build_report(db: Database, timezone_name: str, spot_id: int) -> str:
    report_time = datetime.now(ZoneInfo(timezone_name)).strftime("%d.%m.%Y %H:%M")
    spot = await db.get_spot(spot_id)
    spot_name = escape(spot["name"] if spot else f"Спот #{spot_id}")
    rows = await db.stoplist_grouped(spot_id)
    if not rows:
        return f"<b>SURF COFFEE · {spot_name}</b>\n<i>{report_time}</i>\n\n✅ <b>Стоп-лист пуст</b>"
    groups: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        groups[row["supplier"]].append(row["product"])
    lines = [f"<b>SURF COFFEE · {spot_name} · СТОП-ЛИСТ</b>", f"<i>{report_time}</i>"]
    for supplier, products in groups.items():
        lines.append(f"\n<b>{escape(supplier)}</b>")
        lines.extend(f"• {escape(product)}" for product in products)
    lines.append(f"\n<b>Всего позиций: {len(rows)}</b>")
    return "\n".join(lines)


async def send_daily_report(bot: Bot, db: Database, settings: Settings) -> None:
    for spot_id in await db.active_spot_ids():
        text = await build_report(db, settings.report_timezone, spot_id)
        recipients: set[int] = set(await db.employees_chat_ids(spot_id))
        recipients.update(int(m["telegram_id"]) for m in await db.spot_members(spot_id, role="manager", statuses=["approved"]))
        if settings.report_chat_id is not None:
            try:
                await bot.send_message(settings.report_chat_id, text, parse_mode="HTML")
            except Exception:
                pass
            continue
        for chat_id in recipients:
            try:
                await bot.send_message(chat_id, text, parse_mode="HTML")
            except Exception:
                continue
