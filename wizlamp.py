#!/usr/bin/env python3
"""WiZ lamp web UI - tek dosya, sifir bagimlilik (python3 stdlib).

Yerel UDP 38899 (unsigned setPilot) + kucuk bir HTTP/JSON API + mobil arayuz.
Erisim: tailnet + token (cookie/query/header).
"""
import json, os, secrets, socket, subprocess, sys, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

PORT = int(os.environ.get("WIZ_PORT", "8099"))
SUBNET = os.environ.get("WIZ_SUBNET", "")
STATIC_IPS = [x.strip() for x in os.environ.get("WIZ_IPS", "").split(",") if x.strip()]
UDP_PORT = 38899

CFG_DIR = os.path.expanduser("~/.config/wizlamp")
os.makedirs(CFG_DIR, exist_ok=True)
TOKEN_FILE = os.path.join(CFG_DIR, "token")
NAMES_FILE = os.path.join(CFG_DIR, "names.json")
SCHED_FILE = os.path.join(CFG_DIR, "schedules.json")


def _token():
    env = os.environ.get("WIZ_TOKEN", "")
    if env:
        return env
    if os.path.exists(TOKEN_FILE):
        return open(TOKEN_FILE).read().strip()
    t = secrets.token_urlsafe(16)
    with open(TOKEN_FILE, "w") as f:
        f.write(t)
    os.chmod(TOKEN_FILE, 0o600)
    return t


TOKEN = _token()


def _load(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def _save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


NAMES = _load(NAMES_FILE, {})
SCHEDULES = _load(SCHED_FILE, [])

_cache = {"at": 0.0, "devices": {}, "scanning": False}
_lock = threading.Lock()


def _prefix():
    if SUBNET:
        return SUBNET
    try:
        out = subprocess.run(["ip", "-4", "-brief", "addr"], capture_output=True, text=True, timeout=3).stdout
        for line in out.splitlines():
            for tok in line.split():
                if "/" in tok and tok.split("/")[0].count(".") == 3:
                    ip = tok.split("/")[0]
                    if ip.startswith(("127.", "100.", "172.1")):
                        continue
                    return ip.rsplit(".", 1)[0] + "."
    except Exception:
        pass
    return "192.168.0."


def udp(ip, method, params=None, timeout=1.0):
    msg = json.dumps({"method": method, "params": params or {}}).encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(msg, (ip, UDP_PORT))
        data, _ = s.recvfrom(8192)
        return json.loads(data.decode("utf-8", "ignore"))
    except Exception:
        return None
    finally:
        s.close()


def scan(prefix=None, timeout=1.5):
    prefix = prefix or _prefix()
    msg = json.dumps({"method": "getSystemConfig", "params": {}}).encode()
    found = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.5)
    stop = threading.Event()

    def listen():
        while not stop.is_set():
            try:
                d, a = s.recvfrom(8192)
                found[a[0]] = json.loads(d.decode("utf-8", "ignore"))
            except Exception:
                continue

    threading.Thread(target=listen, daemon=True).start()
    for ip in (STATIC_IPS or [prefix + str(i) for i in range(1, 255)]):
        try:
            s.sendto(msg, (ip, UDP_PORT))
        except Exception:
            pass
        time.sleep(0.004)
    time.sleep(timeout)
    stop.set()
    s.close()
    return found


def devices(force=False):
    """Cache'ten doner; bayatsa arka planda tarama baslatir (HTTP istegi beklemez).
    Negatif sonuc da cache'lenir -> tarama firtinasi olmaz."""
    if force:
        _scan_into_cache()          # kilit devices() tarafinda tutulmaz (deadlock yok)
        return _cache["devices"]
    with _lock:
        fresh = _cache["at"] > 0 and time.time() - _cache["at"] < 30
        if fresh:
            return _cache["devices"]
        if not _cache["scanning"]:
            _cache["scanning"] = True
            threading.Thread(target=_scan_into_cache, daemon=True).start()
        return _cache["devices"]


def _scan_into_cache():
    try:
        out = {}
        for ip, cfg in scan().items():
            r = (cfg or {}).get("result") or {}
            out[ip] = {"ip": ip, "mac": r.get("mac", ""), "module": r.get("moduleName", ""),
                       "fw": r.get("fwVersion", ""), "homeId": r.get("homeId"),
                       "name": NAMES.get(ip) or NAMES.get(r.get("mac", ""), "")}
        with _lock:
            _cache["devices"], _cache["at"] = out, time.time()
    except Exception as e:
        sys.stderr.write("scan error: %s\n" % e)
        with _lock:
            _cache["at"] = time.time()
    finally:
        with _lock:
            _cache["scanning"] = False



SCENES = [
    (1, "Ocean"), (2, "Romance"), (3, "Sunset"), (4, "Party"), (5, "Fireplace"),
    (6, "Cozy"), (7, "Forest"), (8, "Pastel"), (9, "Wake up"), (10, "Bedtime"),
    (11, "Warm white"), (12, "Daylight"), (13, "Cool white"), (14, "Night light"),
    (15, "Focus"), (16, "Relax"), (17, "True colors"), (18, "TV time"),
    (20, "Spring"), (21, "Summer"), (22, "Fall"), (23, "Winter"), (24, "Deepdive"),
    (25, "Jungle"), (26, "Mojito"), (27, "Club"), (28, "Christmas"), (29, "Halloween"),
    (30, "Candlelight"), (31, "Golden white"), (32, "Pulse"), (33, "Steampunk"),
    (34, "Diwali"), (35, "White"),
]
DYNAMIC = {1, 2, 3, 4, 5, 6, 7, 8, 9, 14, 15, 16, 17, 18, 20, 21, 22, 23, 24, 25, 26, 27,
           28, 29, 30, 32, 33, 34}
PILOT_KEYS = {"state", "dimming", "temp", "r", "g", "b", "c", "w", "sceneId", "speed",
              "ratio", "dim2warm", "gradient"}
CFG_METHODS = {"setUserConfig", "setSystemConfig", "setFavs", "setDevInfo"}
READ_METHODS = {"getPilot", "getSystemConfig", "getModelConfig", "getUserConfig",
                "getPower", "getFavs", "getTime", "getMac"}


def state_of(ip):
    def q(method):
        return udp(ip, method, timeout=0.8)
    st = q("getPilot")
    pw = q("getPower")
    res = (st or {}).get("result") or {}
    d = {"ip": ip, "online": bool(st), **res}
    if pw and (pw.get("result") or {}).get("power") is not None:
        d["power"] = pw["result"]["power"]
    d["name"] = (devices().get(ip) or {}).get("name", "")
    return d


def states(ips):
    """Ampulleri paralel sorgular (yavas/uzak ampul tum listeyi bekletmesin)."""
    out = [None] * len(ips)
    def work(i, ip):
        try:
            out[i] = state_of(ip)
        except Exception:
            out[i] = {"ip": ip, "online": False}
    ts = [threading.Thread(target=work, args=(i, ip), daemon=True) for i, ip in enumerate(ips)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=2.5)
    return [d if d else {"ip": ips[i], "online": False} for i, d in enumerate(out)]


def apply(ips, params):
    p = {k: v for k, v in (params or {}).items() if k in PILOT_KEYS and v is not None}
    if not p:
        return {"error": "empty parameters"}
    out = {}
    for ip in ips:
        q = dict(p)
        if "state" not in q:
            # firmware kapaliyken diger alanlari yok sayiyor -> mevcut state'i ekle
            cur = udp(ip, "getPilot", timeout=0.8)
            q["state"] = ((cur or {}).get("result") or {}).get("state", True)
        r = udp(ip, "setPilot", q)
        out[ip] = bool(r and (r.get("result") or {}).get("success"))
    return {"ok": all(out.values()), "result": out, "sent": p}


def device_info(ip):
    info = {}
    for m in ("getSystemConfig", "getModelConfig", "getUserConfig", "getFavs",
              "getPower", "getTime", "getPilot"):
        r = udp(ip, m)
        info[m] = (r or {}).get("result") if r and "result" in r else (r or {}).get("error")
    return info


def cfg_write(ip, method, params):
    if method not in CFG_METHODS:
        return {"error": "method not allowed"}
    r = udp(ip, method, params or {})
    return {"ok": bool(r and (r.get("result") or {}).get("success") is not False), "raw": r}



def scheduler_loop():
    """Sunucu tarafinda zamanlama: ampulun kendi zamanlayicisi yok, bulut gerekmesin."""
    last = ""
    while True:
        try:
            now = datetime.now()
            stamp = now.strftime("%Y-%m-%d %H:%M")
            if stamp != last:
                last = stamp
                hhmm, wd = now.strftime("%H:%M"), now.weekday()  # 0 = Monday, as in the page
                for s in SCHEDULES:
                    if not s.get("enabled", True) or s.get("at") != hhmm:
                        continue
                    days = s.get("days") or []
                    if days and wd not in days:
                        continue
                    ips = s.get("ips") or list(devices().keys())
                    apply(ips, s.get("params") or {})
        except Exception as e:
            sys.stderr.write("scheduler: %s\n" % e)
        time.sleep(20)


class H(BaseHTTPRequestHandler):
    server_version = "wizlamp/2.0"

    def log_message(self, fmt, *a):
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % a))

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _auth_token(self):
        q = parse_qs(urlparse(self.path).query)
        if q.get("t", [""])[0] == TOKEN:
            return True
        if self.headers.get("X-Token") == TOKEN:
            return True
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "wiz" and v == TOKEN:
                return True
        return False

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        q = parse_qs(u.query)
        if path in ("/", "/index.html"):
            # token'i URL'den al ama yonlendirme yapma; tarayici http'de Secure cookie saklamaz
            extra = []
            if q.get("t", [""])[0] == TOKEN:
                secure = " Secure;" if (self.headers.get("X-Forwarded-Proto", "").lower() == "https") else ""
                extra = [("Set-Cookie", "wiz=%s; Path=/; Max-Age=31536000; HttpOnly;%s SameSite=Lax" % (TOKEN, secure))]
            return self._send(200, PAGE, "text/html; charset=utf-8", extra=extra)
        if not self._auth_token():
            return self._send(401, {"error": "token required", "hint": "/?t=<token>"})
        if path == "/api/devices":
            return self._send(200, {"devices": list(devices().values()),
                                    "scenes": SCENES, "dynamic": sorted(DYNAMIC)})
        if path == "/api/state":
            ips = q.get("ips", [""])[0]
            ips = [x for x in ips.split(",") if x] or list(devices().keys())
            return self._send(200, {"devices": states(ips), "ts": int(time.time())})
        if path == "/api/info":
            return self._send(200, device_info(q.get("ip", [""])[0]))
        if path == "/api/schedules":
            return self._send(200, {"schedules": SCHEDULES, "now": datetime.now().isoformat(timespec="seconds")})
        if path == "/api/rescan":
            devices(force=True)
            return self._send(200, {"devices": list(devices().values())})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._auth_token():
            return self._send(401, {"error": "token required"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._send(400, {"error": "json"})
        if path == "/api/set":
            ips = body.get("ips") or ([body["ip"]] if body.get("ip") else [])
            return self._send(200, apply([i for i in ips if i], body.get("params")))
        if path == "/api/config":
            return self._send(200, cfg_write(body.get("ip", ""), body.get("method", ""), body.get("params")))
        if path == "/api/names":
            global NAMES
            NAMES = {**(NAMES or {}), **(body.get("names") or {})}
            _save(NAMES_FILE, NAMES)
            _cache["at"] = 0.0
            return self._send(200, {"names": NAMES})
        if path == "/api/schedules":
            global SCHEDULES
            SCHEDULES = body.get("schedules") or []
            _save(SCHED_FILE, SCHEDULES)
            return self._send(200, {"schedules": SCHEDULES})
        return self._send(404, {"error": "not found"})


def _bind_hosts():
    hosts = [h.strip() for h in os.environ.get("WIZ_BIND", "").split(",") if h.strip()]
    if hosts:
        return hosts
    out = ["127.0.0.1"]
    try:
        r = subprocess.run(["ip", "-4", "-brief", "addr", "show", "tailscale0"],
                           capture_output=True, text=True, timeout=3).stdout
        for tok in r.split():
            if "/" in tok and tok.split("/")[0].count(".") == 3:
                out.append(tok.split("/")[0])
                break
    except Exception:
        pass
    return out


def main():
    dv = devices(force=True)
    print("lamps found: %s" % (", ".join(dv) or "none"), file=sys.stderr)
    threading.Thread(target=scheduler_loop, daemon=True).start()
    hosts = _bind_hosts()
    servers = []
    for h in hosts:
        try:
            srv = ThreadingHTTPServer((h, PORT), H)
        except OSError as e:
            print("could not bind %s:%d: %s" % (h, PORT, e), file=sys.stderr)
            continue
        servers.append(srv)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("listening on: %s  token=%s" % (", ".join("%s:%d" % (h, PORT) for h in hosts), TOKEN), file=sys.stderr)
    while True:
        time.sleep(3600)



PAGE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "page.html"), encoding="utf-8").read()


if __name__ == "__main__":
    main()
