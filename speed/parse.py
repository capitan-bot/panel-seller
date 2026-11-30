import asyncio, base64, ipaddress, json, os, socket
from urllib.parse import urlparse, parse_qs, unquote
import aiohttp

MAX = 120

def b64d(s):
    s = s.strip().replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4)).decode("utf-8", "ignore")

def _public(host):
    try:
        return all(ipaddress.ip_address(i[4][0]).is_global for i in socket.getaddrinfo(host, None))
    except Exception:
        return False

class Links(list):
    userinfo = None

def _userinfo(s):
    d = {}
    for p in s.split(";"):
        k, _s, v = p.strip().partition("=")
        try:
            d[k] = int(float(v))
        except ValueError:
            pass
    return d or None

UAS = ["v2rayNG/1.8.5", "Mozilla/5.0 (Linux; Android 13)", "curl/8.5.0"]

def _links(text):
    text = text.strip()
    if text[:1] in ("{", "["):
        try:
            j = json.loads(text)
        except Exception:
            return []
        j = j if isinstance(j, list) else [j]
        return [x for x in j if isinstance(x, dict) and x.get("outbounds")]
    if text[:1] == "<":
        return []
    if "://" not in text[:300]:
        try:
            text = b64d(text)
        except Exception:
            return []
    return [l.strip() for l in text.splitlines()
            if l.strip().startswith(("vless://", "vmess://", "trojan://", "ss://"))]

async def fetch_sub(url):
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("لینک اشتراک نامعتبره")
    allowed = [h for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h]
    if allowed and u.hostname not in allowed:
        raise ValueError("این دامنه مجاز نیست")
    if not await asyncio.to_thread(_public, u.hostname):
        raise ValueError("آدرس ساب مجاز نیست")
    last = 0
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
        for ua in UAS:
            async with s.get(url, headers={"User-Agent": ua, "Accept": "*/*"}, allow_redirects=False) as r:
                last = r.status
                if r.status != 200:
                    continue
                data = await r.content.read(3_000_000)
                ui = r.headers.get("Subscription-Userinfo", "")
            links = _links(data.decode("utf-8", "ignore"))
            if links:
                res = Links(links)
                res.userinfo = _userinfo(ui)
                return res
    if last != 200:
        raise ValueError(f"پنل جواب {last} داد")
    return []

def _q(q, k, d=""):
    return (q.get(k) or [d])[0]

def _stream(net, sec, q, addr):
    net = {"h2": "http", "splithttp": "xhttp", "": "tcp"}.get(net, net)
    path, host = _q(q, "path", "/"), _q(q, "host")
    ss = {"network": net, "security": sec if sec in ("tls", "reality") else "none"}
    if net == "tcp" and _q(q, "headerType") == "http":
        req = {"path": path.split(",")}
        if host:
            req["headers"] = {"Host": host.split(",")}
        ss["tcpSettings"] = {"header": {"type": "http", "request": req}}
    elif net == "ws":
        ss["wsSettings"] = {"path": path, "headers": {"Host": host} if host else {}}
    elif net == "grpc":
        ss["grpcSettings"] = {"serviceName": _q(q, "serviceName") or _q(q, "path", ""),
                              "multiMode": _q(q, "mode") == "multi"}
    elif net == "httpupgrade":
        ss["httpupgradeSettings"] = {"path": path, "host": host}
    elif net == "xhttp":
        x = {"path": path, "host": host, "mode": _q(q, "mode", "auto")}
        try:
            if _q(q, "extra"):
                x["extra"] = json.loads(_q(q, "extra"))
        except Exception:
            pass
        ss["xhttpSettings"] = x
    elif net == "http":
        ss["httpSettings"] = {"path": path, "host": [h for h in host.split(",") if h]}
    fp = _q(q, "fp")
    if sec == "tls":
        t = {"serverName": _q(q, "sni") or host or addr,
             "allowInsecure": _q(q, "allowInsecure") in ("1", "true") or _q(q, "insecure") in ("1", "true")}
        if fp:
            t["fingerprint"] = fp
        if _q(q, "alpn"):
            t["alpn"] = _q(q, "alpn").split(",")
        ss["tlsSettings"] = t
    elif sec == "reality":
        ss["realitySettings"] = {"serverName": _q(q, "sni"), "fingerprint": fp or "chrome",
                                 "publicKey": _q(q, "pbk"), "shortId": _q(q, "sid"),
                                 "spiderX": _q(q, "spx")}
    return ss

def _pack(name, proto, net, sec, out):
    out["tag"] = "proxy"
    return {"name": (name or proto)[:60], "proto": proto, "net": net, "sec": sec, "out": out}

def parse_link(line):
    try:
        if isinstance(line, dict):
            outs = line.get("outbounds") or []
            orig = next((o for o in outs if o.get("tag") == "proxy"), outs[0] if outs else None)
            if not orig or orig.get("protocol") in ("freedom", "blackhole", "dns"):
                return None
            main = json.loads(json.dumps(orig))
            main["tag"] = "proxy"
            main.pop("mux", None)
            rest = [o for o in outs if o is not orig]
            ss = main.get("streamSettings") or {}
            return {"name": (line.get("remarks") or main.get("protocol"))[:60],
                    "proto": main.get("protocol"), "net": ss.get("network", "tcp"),
                    "sec": ss.get("security", "none"), "out": [main] + rest}
        if line.startswith("vmess://"):
            j = json.loads(b64d(line[8:]))
            q = {k: [str(v)] for k, v in {
                "path": j.get("path", "/") or "/", "host": j.get("host", ""), "sni": j.get("sni", ""),
                "alpn": j.get("alpn", ""), "fp": j.get("fp", ""), "headerType": j.get("type", "none"),
                "serviceName": j.get("path", ""), "mode": j.get("type", "")}.items()}
            sec = "tls" if j.get("tls") == "tls" else "none"
            net = j.get("net", "tcp")
            out = {"protocol": "vmess", "settings": {"vnext": [{
                "address": j["add"], "port": int(j["port"]),
                "users": [{"id": j["id"], "alterId": int(j.get("aid", 0) or 0),
                           "security": j.get("scy") or "auto"}]}]},
                "streamSettings": _stream(net, sec, q, j["add"])}
            return _pack(j.get("ps"), "vmess", net, sec, out)
        if line.startswith("ss://"):
            body, _x, frag = line[5:].partition("#")
            body = body.split("?")[0]
            if "@" in body:
                cred, hp = body.rsplit("@", 1)
                cred = unquote(cred) if ":" in unquote(cred) else b64d(cred)
            else:
                cred, hp = b64d(body).rsplit("@", 1)
            method, pw = cred.split(":", 1)
            host, port = hp.rsplit(":", 1)
            out = {"protocol": "shadowsocks", "settings": {"servers": [{
                "address": host.strip("[]"), "port": int(port), "method": method, "password": pw}]}}
            return _pack(unquote(frag), "ss", "tcp", "none", out)
        u = urlparse(line)
        q = parse_qs(u.query)
        name = unquote(u.fragment)
        if u.scheme in ("vless", "trojan"):
            sec = _q(q, "security", "tls" if u.scheme == "trojan" else "none")
            net = _q(q, "type", "tcp")
            if u.scheme == "vless":
                user = {"id": unquote(u.username), "encryption": _q(q, "encryption", "none")}
                if _q(q, "flow"):
                    user["flow"] = _q(q, "flow")
                st = {"vnext": [{"address": u.hostname, "port": u.port, "users": [user]}]}
            else:
                st = {"servers": [{"address": u.hostname, "port": u.port, "password": unquote(u.username)}]}
            out = {"protocol": u.scheme, "settings": st, "streamSettings": _stream(net, sec, q, u.hostname)}
            return _pack(name, u.scheme, net, sec, out)
    except Exception:
        return None
    return None
