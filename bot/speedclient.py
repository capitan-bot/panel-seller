import asyncio, json, re, urllib.error, urllib.request

API = "http://127.0.0.1:8795/api/session"
ENV = "/opt/pgbot/speed/.env"
_LINK = re.compile(r"https?://\S+")

def _secret():
    for l in open(ENV):
        if l.startswith("SPEED_SECRET="):
            return l.split("=", 1)[1].strip()
    return ""

def _post(sub):
    req = urllib.request.Request(API, data=json.dumps({"sub": sub}).encode(),
                                 headers={"Content-Type": "application/json", "X-Secret": _secret()})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except Exception:
            return {"ok": False, "error": "خطا در سرویس اسپید تست"}
    except Exception:
        return {"ok": False, "error": "سرویس اسپید تست در دسترس نیست"}

def extract_link(text):
    m = _LINK.search(text or "")
    return m.group(0).rstrip(").,،") if m else None

def bar(p, n=10):
    k = int(p * n)
    return "▰" * k + "▱" * (n - k)

async def build(sub, edit):
    """edit: تابع async که متن پیام تلگرام را ادیت می‌کند. خروجی: همان dict سرور."""
    task = asyncio.create_task(asyncio.to_thread(_post, sub))
    p, i = 0.0, 0
    while not task.done():
        p = min(0.9, p + (0.9 - p) * 0.3 + 0.02)
        try:
            await edit(f"⏳ در حال ساخت لینک اسپید تست{'.' * (i % 4)}\n\n{bar(p)} {int(p * 100)}٪")
        except Exception:
            pass
        i += 1
        await asyncio.wait({task}, timeout=1.0)
    res = await task
    if res.get("ok"):
        try:
            await edit(f"✅ لینک اسپید تست ساخته شد\n\n{bar(1)} ۱۰۰٪")
        except Exception:
            pass
    return res

import html

def sid_of(url):
    return url.rstrip("/").split("/")[-1].split("?")[0]

def _get(sid):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:8795/api/s/{sid}", timeout=10) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"gone": True} if e.code == 404 else None
    except Exception:
        return None

async def watch(sid, on_event, max_min=20):
    """هر ۳ ثانیه وضعیت را می‌خواند و برای هر تست تمام‌شده (ping / speed) یک‌بار on_event(kind, data) را صدا می‌زند."""
    loop = asyncio.get_running_loop()
    seen, end = set(), loop.time() + max_min * 60
    while loop.time() < end:
        d = await asyncio.to_thread(_get, sid)
        if d and d.get("gone"):
            return
        if d:
            for k in d.get("done_kinds", []):
                if k not in seen:
                    seen.add(k)
                    try:
                        await on_event(k, d)
                    except Exception:
                        pass
            if "speed" in seen:
                return
        await asyncio.sleep(3)

def summary(d):
    its = [i for i in d.get("items", []) if not i.get("info")]
    ok = [i for i in its if i.get("alive")]
    best = min((i for i in ok if i.get("ping") is not None), key=lambda i: i["ping"], default=None)
    tn = sum(1 for i in ok if i.get("kind") == "tunnel")
    dr = sum(1 for i in ok if i.get("kind") == "direct")
    sp = [i for i in its if i.get("sdone") and i.get("mbps")]
    fast = max(sp, key=lambda i: i["mbps"], default=None)
    L = [f"✅ سالم: {len(ok)} از {len(its)} لوکیشن"]
    if best:
        L.append(f"📶 کمترین پینگ: {html.escape(best['name'])} ({best['ping']}ms)")
    if tn or dr:
        L.append(f"🔀 تانل: {tn} · ✅ مستقیم: {dr}")
    if fast:
        L.append(f"⚡ بیشترین سرعت: {html.escape(fast['name'])} ({fast['mbps']} Mbps)")
    return "\n".join(L)
