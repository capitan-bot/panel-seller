import asyncio, ipaddress, json, os, socket, tempfile
from asyncio.subprocess import PIPE, DEVNULL
import aiohttp

XRAY = "/opt/pgbot/speed/bin/xray"
PING_URL = "http://cp.cloudflare.com/generate_204"
PROC = SPEED = JOBS = None

def init():
    global PROC, SPEED, JOBS
    PROC = asyncio.Semaphore(3)    # حداکثر ۳ xray همزمان
    SPEED = asyncio.Semaphore(2)   # حداکثر ۲ تست سرعت همزمان
    JOBS = asyncio.Semaphore(2)    # حداکثر ۲ اشتراک همزمان

def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p

class Proxy:
    def __init__(self, out):
        self.out, self.p, self.path = out, None, None

    async def __aenter__(self):
        try:
            self.port = _free_port()
            cfg = {"log": {"loglevel": "none"},
                   "inbounds": [{"listen": "127.0.0.1", "port": self.port, "protocol": "socks",
                                 "settings": {"udp": False}}],
                   "outbounds": self.out if isinstance(self.out, list) else [self.out]}
            fd, self.path = tempfile.mkstemp(suffix=".json")
            with os.fdopen(fd, "w") as f:
                json.dump(cfg, f)
            self.p = await asyncio.create_subprocess_exec(XRAY, "run", "-c", self.path,
                                                          stdout=DEVNULL, stderr=DEVNULL)
            for _i in range(50):
                if self.p.returncode is not None:
                    raise RuntimeError("xray exited")
                try:
                    r, w = await asyncio.open_connection("127.0.0.1", self.port)
                    w.close()
                    return self
                except OSError:
                    await asyncio.sleep(0.1)
            raise RuntimeError("xray not ready")
        except BaseException:
            await self._close()
            raise

    async def _close(self):
        if self.p and self.p.returncode is None:
            try:
                self.p.kill()
            except ProcessLookupError:
                pass
            await self.p.wait()
        if self.path:
            try:
                os.unlink(self.path)
            except OSError:
                pass

    async def __aexit__(self, *a):
        await self._close()

async def _curl(port, url, t, *extra):
    p = await asyncio.create_subprocess_exec(
        "curl", "-s", "--socks5-hostname", f"127.0.0.1:{port}", "-m", str(t), *extra, url,
        stdout=PIPE, stderr=DEVNULL)
    o, _x = await p.communicate()
    return o.decode("utf-8", "ignore").strip()

async def delay(port):
    """برمی‌گرداند: (ping, jitter, loss)"""
    fmt = "%{http_code} %{time_total}"
    cold = None
    for _i in range(2):
        o = await _curl(port, PING_URL, 5, "-o", "/dev/null", "-w", fmt)
        c, _s, tt = o.partition(" ")
        if c == "204":
            cold = float(tt) * 1000
            break
    if cold is None:
        return None, None, 1.0
    N = 6
    extra = ["-w", fmt + "\n"]
    for _i in range(N - 1):
        extra += ["-o", "/dev/null", PING_URL]
    extra += ["-o", "/dev/null"]
    o = await _curl(port, PING_URL, 8, *extra)
    ok = []
    for l in o.splitlines():
        c, _s, tt = l.strip().partition(" ")
        if c == "204":
            ok.append(float(tt) * 1000)
    warm = ok[1:]
    loss = round(max(0, N - len(ok)) / N, 2)
    if not warm:
        return round(cold), None, loss
    jit = (sum(abs(warm[k] - warm[k - 1]) for k in range(1, len(warm))) / (len(warm) - 1)) if len(warm) > 1 else 0
    return round(min(warm)), round(jit), loss

async def exit_info(port):
    o = await _curl(port, "https://1.1.1.1/cdn-cgi/trace", 8)
    d = dict(l.split("=", 1) for l in o.splitlines() if "=" in l)
    return d.get("loc"), d.get("ip")

CF = [ipaddress.ip_network(n) for n in [
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
    "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
    "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22"]]

def _is_cf(ip):
    a = ipaddress.ip_address(ip)
    return any(a in n for n in CF)

def _resolve(host):
    try:
        return {i[4][0] for i in socket.getaddrinfo(host, None, socket.AF_INET)}
    except Exception:
        return set()

def entry_host(out):
    o = out[0] if isinstance(out, list) else out
    s = o.get("settings") or {}
    try:
        if o.get("protocol") == "wireguard":
            return s["peers"][0]["endpoint"].rsplit(":", 1)[0].strip("[]")
        for k in ("vnext", "servers"):
            if s.get(k):
                return s[k][0]["address"]
        return s.get("address")
    except Exception:
        return None

async def classify(it):
    host = entry_host(it["out"])
    ips = await asyncio.to_thread(_resolve, host) if host else set()
    it["entry_ips"] = sorted(ips)
    x = it.get("exit_ip")
    if not x or not ips:
        it["kind"] = None
    elif all(_is_cf(i) for i in ips):
        it["kind"] = "cdn"
    elif x in ips:
        it["kind"] = "direct"
        it["entry_country"] = it.get("country")
    else:
        it["kind"] = "tunnel"

async def geo(ips):
    out = {}
    ips = list(ips)[:100]
    if not ips:
        return out
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as s:
            async with s.post("http://ip-api.com/batch?fields=status,countryCode,query", json=ips) as r:
                for d in await r.json():
                    if d.get("status") == "success":
                        out[d["query"]] = d["countryCode"]
    except Exception:
        pass
    return out

async def mbps(port, mb=25):
    t = min(30, 6 + int(mb * 0.3))
    o = await _curl(port, f"https://speed.cloudflare.com/__down?bytes={int(mb * 1e6)}", t,
                    "-o", "/dev/null", "-w", "%{speed_download}")
    try:
        v = float(o) * 8 / 1e6
    except ValueError:
        return None
    return round(v, 1) if v > 0 else None

async def _exit(it, port):
    c, ip = await exit_info(port)
    if not ip:
        return False
    it["country"], it["exit_ip"] = c, ip
    await classify(it)
    return True

async def run_job(S, kind, idxs, mb=25):
    try:
        async with JOBS:
            S["state"] = "running"
            items = S["items"]
            for i in idxs:
                items[i]["busy"] = "queued"

            async def one(i):
                it = items[i]
                try:
                    if kind == "speed":
                        async with SPEED:
                            async with PROC:
                                it["busy"] = "speed"
                                async with Proxy(it["out"]) as px:
                                    it["mbps"] = await mbps(px.port, mb)
                                it["sdone"] = True
                    else:
                        async with PROC:
                            it["busy"] = kind
                            async with Proxy(it["out"]) as px:
                                if kind == "ping":
                                    it["ping"], it["jitter"], it["loss"] = await delay(px.port)
                                    it["alive"] = it["ping"] is not None
                                    if it["alive"]:
                                        it["tfail"] = not await _exit(it, px.port)
                                else:
                                    ok = await _exit(it, px.port)
                                    it["tfail"] = not ok
                                    if ok:
                                        it["alive"] = True
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if kind == "speed":
                        it["mbps"], it["sdone"] = None, True
                    elif kind == "ping":
                        it["alive"] = False
                    else:
                        it["tfail"] = True
                finally:
                    it["busy"] = None
                    S["job"]["done"] += 1

            await asyncio.gather(*(one(i) for i in idxs))
            if kind != "speed":
                todo = [items[i] for i in idxs if items[i].get("kind") == "tunnel"
                        and items[i].get("entry_ips") and not items[i].get("entry_country")]
                if todo:
                    gm = await geo({t["entry_ips"][0] for t in todo})
                    for t in todo:
                        t["entry_country"] = gm.get(t["entry_ips"][0])
            S.setdefault("done_kinds", []).append(kind)
    except asyncio.CancelledError:
        raise
    except Exception:
        pass
    finally:
        S["state"] = "idle"
