#!/usr/bin/env python3
"""Sends what the board shows to its public read-only copy (BOARD_RELAY, e.g. https://board.example.com/read-only).

It reads the local board the way the browser does and, several times a second, sends what changed: terminal
screens (10 times a second), the live state and the board (every second, when they change), folder views,
agent transcripts and pictures shown by programs. The relay keeps the last seconds of it, and the public
page plays it back 2 s late.

    python3 readonly/publish.py          (or the user service board-publish.service)

Stop the service to stop publishing; the page then says the board is offline.
"""
import base64
import gzip
import hashlib
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import boardlib as B  # noqa: E402

LOCAL = "http://127.0.0.1:8766"
RELAY = os.environ.get("BOARD_RELAY", "")
PUSH_KEY_FILE = B.KEY_FILE.parent / "publish-key"
UA = "agent-board-publisher/1"
SCREEN_EVERY, LIVE_EVERY, DIR_EVERY, IMG_EVERY, PUSH_EVERY = 0.1, 1.0, 3.0, 5.0, 0.3
KEEP_MS = 10_000            # frames not sent yet are dropped after this long (the relay is away)

KEY = B.KEY_FILE.read_text().strip()
PUSH_KEY = PUSH_KEY_FILE.read_text().strip()

lock = threading.Lock()
frames, images = [], {}    # waiting to be sent: frames, and pictures by tag
board = {}                 # the board as last read
tvq = []                   # transcript snapshots from the long-poll thread
resync = threading.Event()  # the relay lost what it had (it restarted): send everything again
gen = [0]                   # goes up on each resync, so the transcript thread starts over too


def now_ms():
    return int(time.time() * 1000)


def local(path, timeout=10, raw=False):
    r = urllib.request.Request(LOCAL + path, headers={"Cookie": "board_key=" + KEY, "X-Board-Token": KEY})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        data = f.read()
    return data if raw else json.loads(data)


def progs(kind):
    return [n for n in (board.get("nodes") or {}).values() if n.get("type") == "program" and kind(n)]


def picture_cmd(n):
    # Same rule as the server's prog_image: `gio open pic.png` or `xdg-open pic.png`.
    import shlex
    try:
        w = shlex.split(n.get("cmd") or "")
    except ValueError:
        return False
    f = w[2] if len(w) == 3 and w[:2] == ["gio", "open"] else w[1] if len(w) == 2 and w[0] == "xdg-open" else ""
    return Path(f).suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".svg", ".ico"}


def transcripts():
    """Long-polls the transcripts of every agent with a session, as the browser does for the windows it shows."""
    cur, mine = {}, 0
    while True:
        if mine != gen[0]:
            cur, mine = {}, gen[0]
        try:
            agents = [n for n in (board.get("nodes") or {}).values() if n.get("type") == "agent" and n.get("sessionId")]
            if not agents:
                time.sleep(2)
                continue
            c = ",".join(f"{n['id']}|{cur[n['id']][0]}|{cur[n['id']][1]}|{cur[n['id']][2]}"
                         if n["id"] in cur and cur[n["id"]][0] == n["sessionId"] else f"{n['id']}|||" for n in agents)
            r = local("/api/transcripts?wait=5&c=" + urllib.parse.quote(c), timeout=30)
            got = {k: v for k, v in (r.get("t") or {}).items() if v}
            for aid, snap in got.items():
                cur[aid] = (snap.get("sid") or "", snap.get("ver", -1), snap.get("lv") or 0)
            if got:
                with lock:
                    tvq.append(got)
        except Exception:
            time.sleep(2)


def sampler():
    global board
    tags, live_sig, rev = {}, None, None
    dir_sig, img_tag = {}, {}
    t_live = t_dir = t_img = 0.0
    while True:
        t0 = time.time()
        f = {}
        if resync.is_set():
            tags, live_sig, rev, dir_sig, img_tag = {}, None, None, {}, {}
            t_live = t_dir = t_img = 0.0
            gen[0] += 1
            resync.clear()
        try:
            if t0 - t_live >= LIVE_EVERY:
                t_live = t0
                live = local("/api/live")
                sig = json.dumps(live, sort_keys=True)
                if sig != live_sig:
                    live_sig, f["live"] = sig, live
                if rev is None or live.get("rev") != rev:
                    board = local("/api/board")["board"]
                    rev = live.get("rev")
                    f["board"] = board
            have = ",".join(f"{k}:{v}" for k, v in tags.items())
            r = local("/api/screens?have=" + urllib.parse.quote(have))
            if r.get("screens"):
                f["screens"] = r["screens"]
            tags = {k: v for k, v in {**tags, **(r.get("tags") or {})}.items() if k in r.get("screens", {}) or k in r.get("same", [])}
            if t0 - t_dir >= DIR_EVERY:
                t_dir = t0
                for n in progs(lambda n: n.get("view") == "dir"):
                    try:
                        d = local("/api/dir?id=" + urllib.parse.quote(n["id"]))
                    except Exception:
                        continue
                    sig = json.dumps(d, sort_keys=True)
                    if dir_sig.get(n["id"]) != sig:
                        dir_sig[n["id"]] = sig
                        f.setdefault("dirs", {})[n["id"]] = d
            if t0 - t_img >= IMG_EVERY:
                t_img = t0
                for n in progs(lambda n: n.get("view") == "cmd" and picture_cmd(n)):
                    try:
                        data = local(f"/api/prog-image?id={urllib.parse.quote(n['id'])}&t={urllib.parse.quote(KEY)}", raw=True)
                    except Exception:
                        continue
                    tag = hashlib.sha1(data).hexdigest()[:20]
                    if img_tag.get(n["id"]) != tag:
                        img_tag[n["id"]] = tag
                        with lock:
                            images[tag] = data
                        f.setdefault("img", {})[n["id"]] = tag
        except Exception as e:
            print("local board:", e, flush=True)
            time.sleep(1)
        with lock:
            for got in tvq:
                f.setdefault("tv", {}).update(got)
            tvq.clear()
            if f:
                f["t"] = now_ms()
                frames.append(f)
        time.sleep(max(0.0, SCREEN_EVERY - (time.time() - t0)))


def pusher():
    last_ok = 0.0
    while True:
        time.sleep(PUSH_EVERY)
        with lock:
            cut = now_ms() - KEEP_MS
            while frames and frames[0]["t"] < cut:
                frames.pop(0)
            out, imgs = list(frames), dict(images)
        if not out and not imgs and time.time() - last_ok < 2:
            continue
        body = gzip.compress(json.dumps({"now": now_ms(), "frames": out,
                                         "images": {k: base64.b64encode(v).decode() for k, v in imgs.items()}}).encode())
        req = urllib.request.Request(RELAY, data=body, method="POST", headers={
            "Content-Type": "application/json", "Content-Encoding": "gzip", "X-Push-Key": PUSH_KEY, "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                if json.loads(r.read() or b"{}").get("full"):
                    resync.set()
            last_ok = time.time()
            with lock:
                del frames[:len(out)]       # those were sent; newer ones stay
                for k in imgs:
                    images.pop(k, None)
        except Exception as e:
            print("relay:", e, flush=True)
            time.sleep(2)


if __name__ == "__main__":
    if not RELAY:
        raise SystemExit("Set BOARD_RELAY to the relay's push URL, e.g. https://board.example.com/read-only/push")
    threading.Thread(target=transcripts, daemon=True).start()
    threading.Thread(target=pusher, daemon=True).start()
    sampler()
