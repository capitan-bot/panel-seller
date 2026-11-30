"""اسپید تست اشتراک داخل «مدیریت سرویس»: دکمه -> گرفتن لینک ساب -> نوار متحرک -> لینک شخصی -> اطلاع‌رسانی."""
from __future__ import annotations

import asyncio
import logging
import time
from urllib.parse import urlparse

from . import speedclient as sc
from .manage import get_panel
from .panel import get_pg
from .progress import Progress, bar
from .tg import Callback, Router, TgError
from .ui import WAIT, btn, h, kb, show, waiting, xbtn

router = Router()
log = logging.getLogger(__name__)

STRICT_HOST = True      # لینک باید از همان پنل سرویس باشد؛ اگه ساب‌هات دامنه‌ی جدا دارن False کن
COOLDOWN = 20           # ثانیه بین دو ساخت لینک برای هر کاربر
LAST: dict[int, float] = {}
TASKS: set = set()
LABELS = ["خواندن لینک اشتراک", "بررسی حجم و اعتبار", "خواندن کانفیگ‌ها", "ساخت لینک شخصی", "آماده‌سازی نهایی"]


class _M:
    """آداپتور: Progress فقط edit_text می‌خواهد."""
    def __init__(self, bot, chat, mid):
        self.bot, self.chat, self.mid = bot, chat, mid

    async def edit_text(self, text, markup=None):
        try:
            await self.bot.edit_message(self.chat, self.mid, text, markup)
        except TgError:
            raise
        except Exception as e:
            raise TgError(str(e))


class SpeedProgress(Progress):
    err = None

    def _text(self, done: bool = False) -> str:
        if done:
            if self.err:
                return f"⚠️ <b>ساخت لینک اسپید تست ناموفق بود</b>\n\n{h(self.err)}"
            return f"✅ <b>لینک اسپید تست ساخته شد</b>\n\n<blockquote>{bar(100)}  <b>۱۰۰٪</b></blockquote>"
        return super()._text(False)


def _mid(r):
    if isinstance(r, dict):
        return r.get("message_id") or (r.get("result") or {}).get("message_id")
    return getattr(r, "message_id", None)


async def _edit(bot, chat, mid, text, markup=None) -> bool:
    try:
        await bot.edit_message(chat, mid, text, markup)
        return True
    except TgError as e:
        return "not modified" in str(e)
    except Exception:
        return False


async def _watch(bot, chat, sid, url, i) -> None:
    mk = kb([[xbtn("📊 دیدن نتایج", style="success", url=url)], [btn("🔙 بازگشت", f"m:m:{i}")]])

    async def on_event(kind, d):
        if kind == "ping":
            t = ("✅ <b>تست پینگ و تانل تموم شد</b>\n\n" + sc.summary(d) +
                 "\n\nبرای دیدن جزئیات همه‌ی لوکیشن‌ها و گرفتن اسپید تست روی کانفیگ‌های دلخواه، نتیجه را باز کن.")
        elif kind == "speed":
            t = "✅ <b>اسپید تست هم تموم شد</b>\n\n" + sc.summary(d)
        else:
            return
        await bot.send_message(chat, t, mk)

    try:
        await sc.watch(sid, on_event)
    except Exception:
        log.exception("speed watch failed")


@router.callback("sp:")
async def spcb(c: Callback):
    p = c.data.split(":")
    uid = c.from_user.id
    x = await get_panel(uid, int(p[2]))
    if not x:
        return await c.answer("پنل پیدا نشد.", show_alert=True)
    i = x["id"]
    if p[1] == "s":
        WAIT[uid] = ("sp_link", i)
        return await show(
            c, "⚡ <b>اسپید تست</b>\n\nیکی از لینک‌های اشتراک (ساب) کاربرانی که با این پنل ساخته‌ای را بفرست.\n\n"
               "📌 حجم باقی‌مانده‌ی اشتراک باید حداقل ۵۰۰ مگابایت باشد.\n"
               "⚠️ اسپید تست از حجم همان اشتراک مصرف می‌کند.\n"
               "🔒 پیام لینک بعد از ارسال پاک می‌شود. برای لغو /start را بزن.",
            kb([[btn("🔙 بازگشت", f"m:m:{i}", style="danger")]]))
    await c.answer()


@router.message(waiting("sp_"))
async def spwait(m):
    uid = m.from_user.id
    kind, i = WAIT[uid]
    x = await get_panel(uid, i)
    if not x:
        WAIT.pop(uid, None)
        return await m.answer("پنل پیدا نشد.")
    link = sc.extract_link(m.text)
    if not link:
        return await m.answer("لینک اشتراک معتبر نیست؛ باید با http شروع شود. دوباره بفرست یا /start را بزن.")
    try:
        await m.delete()
    except Exception:
        pass
    left = COOLDOWN - (time.time() - LAST.get(uid, 0))
    if left > 0:
        return await m.answer(f"⏳ {int(left) + 1} ثانیه صبر کن و دوباره لینک را بفرست.")
    if STRICT_HOST:
        try:
            base = (await get_pg(x["server_id"])).base
        except Exception:
            base = ""
        bh = (urlparse(base).hostname or "") if base else ""
        if bh and (urlparse(link).hostname or "").lower() != bh.lower():
            return await m.answer(f"⚠️ لینک باید از پنل همین سرویس باشد (<code>{h(bh)}</code>). دوباره بفرست یا /start را بزن.")
    WAIT.pop(uid, None)
    LAST[uid] = time.time()
    chat = m.chat_id
    r = await m.bot.send_message(chat, f"⏳ <b>در حال ساخت لینک اسپید تست</b>\n\n<blockquote>{bar(0)}  <b>۰٪</b></blockquote>")
    mid = _mid(r)
    if mid:
        async with SpeedProgress(_M(m.bot, chat, mid), title="در حال ساخت لینک اسپید تست", labels=LABELS) as pr:
            res = await asyncio.to_thread(sc._post, link)
            if not res.get("ok"):
                pr.err = res.get("error") or "خطای نامشخص"
    else:
        res = await asyncio.to_thread(sc._post, link)
    if res.get("ok"):
        url = res["url"]
        text = (f"✅ <b>لینک اسپید تست ساخته شد</b>\n\n🔗 {res['count']} کانفیگ خوانده شد و پینگ و تانل همه‌ی لوکیشن‌ها "
                "همین الان در حال تست است؛ وقتی تمام شد همین‌جا خبرت می‌کنم.\n\n"
                "📌 داخل سایت می‌توانی هر کانفیگ را انتخاب و اسپید تست بگیری. اسپید تست از حجم اشتراک مصرف می‌کند.")
        markup = kb([[xbtn("📊 دیدن نتیجه", style="success", url=url)], [btn("🔙 بازگشت", f"m:m:{i}")]])
        t = asyncio.create_task(_watch(m.bot, chat, sc.sid_of(url), url, i))
        TASKS.add(t)
        t.add_done_callback(TASKS.discard)
    else:
        text = f"⚠️ <b>ساخت لینک اسپید تست ناموفق بود</b>\n\n{h(res.get('error') or 'خطای نامشخص')}"
        markup = kb([[btn("⚡ تلاش دوباره", f"sp:s:{i}", style="primary")],
                     [btn("🔙 بازگشت", f"m:m:{i}", style="danger")]])
    if not (mid and await _edit(m.bot, chat, mid, text, markup)):
        await m.bot.send_message(chat, text, markup)
