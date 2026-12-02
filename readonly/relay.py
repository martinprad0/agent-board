#!/usr/bin/env python3
"""The public read-only copy of the agent board, on a small public server (e.g. board.example.com/read-only).

The board's computer pushes frames (what changed, several times a second) to /read-only/push with a secret key.
This keeps the last KEEP_MS of them on top of a base copy of everything older, and serves:

    /read-only/              the board page, in read-only mode
    /read-only/api/start     the base copy, the frames after it and the board's clock
    /read-only/api/frames    frames after ?after=<t>
    /read-only/img/<tag>     pictures shown by programs

Nothing here changes the board: the page can only look.
"""
import base64
import gzip
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
PORT = int(os.environ.get("RELAY_PORT", "8097"))
PUSH_KEY = (HERE / "push-key").read_text().strip()
KEEP_MS = 8000
TV_KEEP = 500
PAGE_CFG = {"readonly": True, "home": "~/agent-board", "cli": ""}
IMG_TYPES = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF8": "image/gif", b"RIFF": "image/webp",
             b"<svg": "image/svg+xml", b"<?xm": "image/svg+xml", b"BM": "image/bmp"}

lock = threading.Lock()
base = {"board": None, "live": {}, "screens": {}, "dirs": {}, "img": {}, "tv": {}}
base_t = 0
frames = []
images = {}            # tag -> bytes
seen = {"now": 0, "at": 0.0}


def board_now():
    """The board computer's clock, by its last push."""
    return int(seen["now"] + (time.time() - seen["at"]) * 1000) if seen["at"] else 0


def tv_merge(st, snap):
    if not st or snap.get("reset") or st.get("sid") != snap.get("sid"):
        st = {"items": {}, "from": snap.get("from") or 0}
    for k in ("sid", "ver", "total", "lv", "live"):
        st[k] = snap.get(k)
    for it in snap.get("items") or []:
        st["items"][it["i"]] = it
    if len(st["items"]) > TV_KEEP:
        keep = sorted(st["items"])[-TV_KEEP:]
        st["items"] = {k: st["items"][k] for k in keep}
        st["from"] = keep[0]
    return st


def merge(f):
    for k in ("board", "live"):
        if k in f:
            base[k] = f[k]
    for k in ("screens", "dirs", "img"):
        base[k].update(f.get(k) or {})
    for aid, snap in (f.get("tv") or {}).items():
        base["tv"][aid] = tv_merge(base["tv"].get(aid), snap)


def prune():
    global base_t
    cut = board_now() - KEEP_MS
    while frames and frames[0]["t"] <= cut:
        f = frames.pop(0)
        merge(f)
        base_t = f["t"]
    used = set(base["img"].values()) | {t for f in frames for t in (f.get("img") or {}).values()}
    for tag in [t for t in images if t not in used]:
        del images[tag]


def base_out():
    tv = {aid: {**{k: v for k, v in st.items() if k != "items"}, "items": [st["items"][i] for i in sorted(st["items"])]}
          for aid, st in base["tv"].items()}
    return {**base, "tv": tv}


class H(BaseHTTPRequestHandler):
    server_version = "board-relay"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, data, ctype="application/json", cache="no-store"):
        if isinstance(data, str):
            data = data.encode()
        gz = len(data) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or "") and not ctype.startswith("image/")
        if gz:
            data = gzip.compress(data, 5)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False, separators=(",", ":")))

    def _go(self, where):
        self.send_response(302)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ("/", "/read-only"):
            return self._go("/read-only/")
        if u.path == "/read-only/":
            html = (HERE / "board.html").read_text()
            head = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
                    '<meta name="robots" content="noindex"><title>Agent board · read-only</title>'
                    f'<script>window.BOARD={json.dumps(PAGE_CFG)}</script></head><body>')
            return self._send(200, head + html + "</body></html>", "text/html; charset=utf-8")
        if u.path == "/read-only/api/start":
            with lock:
                prune()
                return self._json(200, {"now": board_now(), "seen": seen["now"], "base": base_out(), "baseT": base_t,
                                        "frames": frames, "last": frames[-1]["t"] if frames else base_t})
        if u.path == "/read-only/api/frames":
            after = int(q.get("after") or 0)
            with lock:
                prune()
                if after < base_t:
                    return self._json(200, {"now": board_now(), "seen": seen["now"], "reset": True})
                return self._json(200, {"now": board_now(), "seen": seen["now"], "frames": [f for f in frames if f["t"] > after]})
        if u.path.startswith("/read-only/img/"):
            data = images.get(u.path.rsplit("/", 1)[1])
            if data is None:
                return self._json(404, {"error": "Not found"})
            ctype = next((v for k, v in IMG_TYPES.items() if data.startswith(k)), "application/octet-stream")
            return self._send(200, data, ctype, "public, max-age=86400, immutable")
        return self._json(404, {"error": "Not found"})

    def do_POST(self):
        if urlparse(self.path).path != "/read-only/push":
            return self._json(404, {"error": "Not found"})
        if not secrets.compare_digest(self.headers.get("X-Push-Key", ""), PUSH_KEY):
            return self._json(403, {"error": "Wrong key"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > 60_000_000:
            return self._json(413, {"error": "Too large"})
        raw = self.rfile.read(n)
        if self.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        d = json.loads(raw)
        with lock:
            for tag, b64 in (d.get("images") or {}).items():
                images[tag] = base64.b64decode(b64)
            last = frames[-1]["t"] if frames else base_t
            for f in d.get("frames") or []:
                if f.get("t", 0) > last:
                    frames.append(f)
                    last = f["t"]
            seen["now"], seen["at"] = int(d.get("now") or 0), time.time()
            prune()
            # After a restart this has nothing: ask for everything again.
            full = base["board"] is None and not any("board" in f for f in frames)
        return self._json(200, {"ok": True, "full": full})


if __name__ == "__main__":
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
