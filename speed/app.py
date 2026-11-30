import asyncio, ipaddress, os, secrets, time
from urllib.parse import urlparse
from aiohttp import web
import parse, tester

SECRET = os.environ["SPEED_SECRET"]
PUBLIC = os.environ.get("PUBLIC_URL", "https://speed.aligater.ir")
HERE = os.path.dirname(os.path.abspath(__file__))
SESS, HITS = {}, {}
MIN_BYTES = 500 * 1048576
NC = {"Cache-Control": "no-cache"}
FIELDS = ("name", "proto", "net", "sec", "info", "busy", "alive", "tfail", "ping", "jitter", "loss",
          "country", "kind", "entry_country", "mbps", "sdone")

def view(S):
    return {"state": S["state"], "job": S["job"], "host": S["host"], "auto": S.get("auto", False), "done_kinds": S.get("done_kinds", []),
            "remaining_mb": (S["remaining"] // 1048576) if S.get("remaining") is not None else None,
            "items": [{k: i[k] for k in FIELDS} for i in S["items"]]}

def is_info(out):
    h = tester.entry_host(out)
    try:
        return not ipaddress.ip_address(str(h).strip("[]")).is_global
    except ValueError:
        return False

async def make(sub, auto=False):
    sub = sub.strip()[:2000]
    if len(SESS) >= 30:
        return {"ok": False, "error": "سرور شلوغه، چند دقیقه بعد امتحان کن"}, 429
    try:
        lines = await parse.fetch_sub(sub)
    except Exception as e:
        return {"ok": False, "error": str(e) or "خواندن ساب ناموفق بود"}, 400
    ui = getattr(lines, "userinfo", None)
    remaining = None
    if ui:
        exp = ui.get("expire") or 0
        if exp and exp < time.time():
            return {"ok": False, "error": "این اشتراک منقضی شده"}, 400
        tot = ui.get("total") or 0
        if tot:
            remaining = max(0, tot - ui.get("upload", 0) - ui.get("download", 0))
            if remaining < MIN_BYTES:
                return {"ok": False, "error": f"حجم باقی‌مانده‌ی اشتراک {remaining // 1048576} مگابایت است؛ برای اسپید تست حداقل ۵۰۰ مگابایت لازم است"}, 400
    items, bad = [], 0
    for l in lines[:parse.MAX]:
        c = parse.parse_link(l)
        if c:
            c.update(info=is_info(c["out"]), busy=None, alive=None, tfail=False, ping=None, jitter=None,
                     loss=None, country=None, exit_ip=None, kind=None, entry_ips=[], entry_country=None,
                     mbps=None, sdone=False)
            items.append(c)
        else:
            bad += 1
    if not items:
        return {"ok": False, "error": "کانفیگ قابل‌تستی داخل اشتراک نبود"}, 400
    sid = secrets.token_urlsafe(12)
    SESS[sid] = {"ts": time.time(), "state": "idle", "job": None, "items": items,
                 "host": urlparse(sub).hostname or "", "task": None, "auto": auto, "remaining": remaining}
    url = f"{PUBLIC}/{sid}"
    return {"ok": True, "id": sid, "url": url, "count": len(items), "bad": bad}, 200

async def create(req):  # فقط برای ربات (کلید مخفی، از داخل سرور)
    if not secrets.compare_digest(req.headers.get("X-Secret", ""), SECRET):
        raise web.HTTPUnauthorized()
    d = await req.json()
    res, st = await make(str(d.get("sub", "")), auto=True)
    return web.json_response(res, status=st)

async def start(req):  # فرم عمومی سایت
    ip = req.headers.get("X-Forwarded-For", "").split(",")[-1].strip() or str(req.remote)
    now = time.time()
    h = [t for t in HITS.get(ip, []) if now - t < 600]
    if len(h) >= 8:
        return web.json_response({"ok": False, "error": "تعداد درخواست زیاده، چند دقیقه بعد امتحان کن"}, status=429)
    h.append(now)
    HITS[ip] = h
    try:
        d = await req.json()
    except Exception:
        return web.json_response({"ok": False, "error": "درخواست نامعتبر"}, status=400)
    res, st = await make(str(d.get("sub", "")))
    return web.json_response(res, status=st)

async def state(req):
    S = SESS.get(req.match_info["id"])
    if not S:
        raise web.HTTPNotFound()
    S["ts"] = time.time()
    return web.json_response(view(S), headers={"Cache-Control": "no-store"})

async def run_job(req):
    S = SESS.get(req.match_info["id"])
    if not S:
        raise web.HTTPNotFound()
    if S["state"] != "idle":
        return web.json_response({"ok": False, "error": "یک تست در حال اجراست"}, status=409)
    try:
        d = await req.json()
    except Exception:
        d = {}
    kind = d.get("kind")
    if kind not in ("ping", "tunnel", "speed"):
        return web.json_response({"ok": False, "error": "نوع تست نامعتبر"}, status=400)
    n = len(S["items"])
    try:
        idx = sorted({int(i) for i in (d.get("idx") or []) if 0 <= int(i) < n})
        mb = max(5, min(100, int(d.get("mb") or 25)))
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": "درخواست نامعتبر"}, status=400)
    idx = [i for i in (idx or range(n)) if not S["items"][i]["info"]]
    if not idx:
        return web.json_response({"ok": False, "error": "کانفیگی برای تست نیست"}, status=400)
    rem = S.get("remaining")
    if kind == "speed" and rem is not None:
        need = len(idx) * mb * 1048576
        if need > rem - 50 * 1048576:
            mx = max(0, (rem - 50 * 1048576) // (mb * 1048576))
            return web.json_response({"ok": False, "error": f"حجم باقی‌مانده کافی نیست؛ با {mb} مگابایت حداکثر {mx} کانفیگ را می‌توانی تست کنی"}, status=400)
        S["remaining"] = max(0, rem - need)
    S["state"] = "queued"
    S["job"] = {"kind": kind, "total": len(idx), "done": 0}
    S["ts"] = time.time()
    S["task"] = asyncio.create_task(tester.run_job(S, kind, idx, mb))
    return web.json_response({"ok": True})

async def page(req):
    return web.FileResponse(os.path.join(HERE, "web", "index.html"), headers=NC)

async def home(req):
    return web.FileResponse(os.path.join(HERE, "web", "home.html"), headers=NC)

async def gc():
    while True:
        await asyncio.sleep(60)
        now = time.time()
        for k, S in list(SESS.items()):
            if now - S["ts"] > 3600:
                if S.get("task"):
                    S["task"].cancel()
                del SESS[k]
        for ip in list(HITS):
            if all(now - t >= 600 for t in HITS[ip]):
                del HITS[ip]

async def on_start(app):
    tester.init()
    app["gc"] = asyncio.create_task(gc())

app = web.Application()
app.on_startup.append(on_start)
app.add_routes([web.get("/", home), web.post("/api/session", create), web.post("/api/start", start),
                web.get("/api/s/{id}", state), web.post("/api/s/{id}/run", run_job), web.get("/t/{id}", page),
                web.get(r"/{id:[A-Za-z0-9_-]{16}}", page)])
web.run_app(app, host="127.0.0.1", port=8795)
