from __future__ import annotations
from . import db, ui

REPO_URL = "https://github.com/capitan-bot/panel-seller"
BOT_VERSION = "1.3.0"
MINIAPP_VERSION = "1.3.0"
DEFAULT_TEXT = "این ربات کاملاً رایگان است و توسط تیم کاپیتان ساخته شده است."
BUG_TEXT = "اگر در عملکرد ربات با باگ یا مشکلی مواجه شدید، از طریق گیت هاب یا گروه کاپیتان اطلاع رسانی کنید"


async def banner() -> str:
    r = await db.row("SELECT value FROM settings WHERE key='about_text'")
    txt = ui.h(r["value"] if r and r["value"] else DEFAULT_TEXT)
    return ("💎 | Version Bot: %s\n"
            "📌 | Version Mini App: %s\n"
            "<blockquote>🔹 | %s</blockquote>\n\n"
            "<blockquote>🐞 | %s</blockquote>\n\n"
            "<blockquote><a href=\"%s\">لینک گیت هاب</a></blockquote>\n\n"
            % (BOT_VERSION, MINIAPP_VERSION, txt, ui.h(BUG_TEXT), REPO_URL))
