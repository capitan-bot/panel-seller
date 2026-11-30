from __future__ import annotations
import json
import time
from . import config, db, ui
from .tg import Callback, Router

router = Router(guard=lambda ev: ev.from_user.id in config.ADMIN_IDS)

NAMES = {"primary": "🔵 آبی", "success": "🟢 سبز", "danger": "🔴 قرمز", "": "⚪ بدون رنگ همگانی"}
KEY = "style_backup"


async def _set(key: str, val: str) -> None:
    await db.run("INSERT INTO settings(key,value) VALUES(?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", key, val)


async def snapshot() -> None:
    """ذخیره‌ی وضعیت فعلی رنگ‌ها (همگانی + همه‌ی ردیف‌های ubtn)."""
    rows = await db.rows("SELECT key,title,emoji_id,style FROM ubtn")
    data = {"ts": int(time.time()), "global": ui.GSTYLE[0],
            "ubtn": [[r["key"], r["title"], r["emoji_id"], r["style"]] for r in rows]}
    await _set(KEY, json.dumps(data, ensure_ascii=False))


async def _load():
    r = await db.row("SELECT value FROM settings WHERE key=?", KEY)
    try:
        return json.loads(r["value"]) if r else None
    except ValueError:
        return None


async def restore() -> bool:
    d = await _load()
    if not d:
        return False
    await db.run("DELETE FROM ubtn")
    for k, t, e, s in d["ubtn"]:
        await db.run("INSERT INTO ubtn(key,title,emoji_id,style) VALUES(?,?,?,?)", k, t, e, s)
    await _set("global_style", d["global"])
    await ui.load_ov()
    return True


async def page(ev, note: str = "") -> None:
    cur = ui.GSTYLE[0]
    d = await _load()
    when = ""
    if d:
        when = "\n💾 بکاپ: " + time.strftime("%Y-%m-%d %H:%M", time.localtime(d["ts"]))
    text = (f"{note}🌈 <b>رنگ همه‌ی دکمه‌ها</b>\n\n"
            f"وضعیت فعلی: {NAMES.get(cur, cur)}{when}\n\n"
            "این رنگ روی همه‌ی دکمه‌هایی اعمال می‌شود که رنگ تکی ندارند.\n"
            "دکمه‌هایی که از «رنگ دکمه‌ها» رنگ جدا گرفته‌اند، همان رنگ خودشان را نگه می‌دارند.\n\n"
            "قبل از هر تغییر، وضعیت قبلی خودکار ذخیره می‌شود.")
    rows = [
        [ui.btn("🔵 آبی", "a:gs:primary"), ui.btn("🟢 سبز", "a:gs:success")],
        [ui.btn("🔴 قرمز", "a:gs:danger")],
        [ui.btn("⚪ حذف رنگ همگانی", "a:gs:none")],
        [ui.btn("💾 ذخیره‌ی وضعیت فعلی", "a:gs:save")],
    ]
    if d:
        rows.append([ui.btn("↩️ بازگشت به رنگ قبلی", "a:gs:undo")])
    rows.append([ui.btn("🔙 بازگشت", "a:gs:back")])
    await ui.show(ev, text, ui.kb(rows))


@router.callback("a:gs:")
async def gs_cb(c: Callback):
    v = c.data.split(":")[2]
    if v == "back":
        from . import uiadm
        return await uiadm.hub(c)
    if v == "page":
        return await page(c)
    if v == "save":
        await snapshot()
        return await page(c, "✅ وضعیت فعلی ذخیره شد.\n\n")
    if v == "undo":
        ok = await restore()
        return await page(c, "↩️ رنگ‌ها به حالت ذخیره‌شده برگشت.\n\n" if ok else "⚠️ بکاپی وجود ندارد.\n\n")
    if v in ("primary", "success", "danger", "none"):
        await snapshot()
        await _set("global_style", "" if v == "none" else v)
        await ui.load_ov()
    await page(c)
