#!/usr/bin/env python3
"""Agent board server.

Serves board.html at http://127.0.0.1:8766 plus a small local API: board state, Claude Code
session history, transcripts, sending a message to a session, and opening a terminal.

Run:  python3 server.py [--port 8766]
"""
import argparse
import base64
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import time
import zlib
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def _user_path():
    """Started by systemd (after a reboot) the server gets a bare PATH without ~/.local/bin, so `claude` isn't found
    and no agent can start. Take PATH from a login shell, like a terminal has, and make sure the user's bin folders are on it."""
    path = os.environ.get("PATH", "")
    try:
        out = subprocess.run(["bash", "-lc", 'printf %s "$PATH"'], capture_output=True, text=True, timeout=5,
                             stdin=subprocess.DEVNULL).stdout.strip()
        if out:
            path = out
    except (OSError, subprocess.TimeoutExpired):
        pass
    parts = path.split(os.pathsep)
    for d in (Path.home() / "bin", Path.home() / ".local" / "bin"):
        if d.is_dir() and str(d) not in parts:
            parts.insert(0, str(d))
    os.environ["PATH"] = os.pathsep.join(p for p in parts if p)


_user_path()

import boardlib as B  # noqa: E402  (after PATH is fixed)
import flushlib as F
import fslib as FS
import launch as L
import procs as P
import skilllib as SK
import hooklib as H
import ruleslib as R
import translib as T
import suggestlib as SG
import usagelib as U
from launch import (board_agent, board_procs, link_agent, live_ids, paste, paste_dir, target_for,
                    trusted, unlink_agent, wait_ready)

KEY_FILE = B.KEY_FILE


IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
               ".avif": "image/avif", ".bmp": "image/bmp", ".svg": "image/svg+xml", ".ico": "image/x-icon"}


def prog_image(n):
    """The picture a program's command opens (`gio open pic.png`, `xdg-open pic.png`), or None."""
    if n.get("type") != "program":
        return None
    try:
        w = shlex.split(n.get("cmd") or "")
    except ValueError:
        return None
    f = w[2] if len(w) == 3 and w[:2] == ["gio", "open"] else w[1] if len(w) == 2 and w[0] == "xdg-open" else ""
    if not f or Path(f).suffix.lower() not in IMAGE_TYPES:
        return None
    p = Path(os.path.expanduser(n.get("cwd") or "~")) / os.path.expanduser(f)
    try:
        return p if p.is_file() and p.stat().st_size <= 40_000_000 else None
    except OSError:
        return None


def load_key():
    """The login key. Kept outside the board folder, readable only by you, and denied to agents."""
    try:
        k = KEY_FILE.read_text().strip()
        if len(k) >= 32:
            return k
    except OSError:
        pass
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    k = secrets.token_urlsafe(32)
    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(k + "\n")
    return k


TOKEN = load_key()
PORT = 8766
SID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SNAPS = {}  # board revision -> board as the browser last saw it, for merging saves
_sess_cache = {}
_tr_cache = {}
CMD_RE = re.compile(r"^<command-message>[^<]*</command-message>\s*<command-name>/([^<]+)</command-name>"
                    r"(?:\s*<command-args>(.*)</command-args>)?\s*$", re.S)
SKIP_PREFIXES = ("<local-command", "<command-", "<system-reminder", "<task-notification", "Caveat:")


# ---------- Claude Code data ----------
def _user_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def session_info(path):
    st = path.stat()
    key = (st.st_mtime, st.st_size)
    hit = _sess_cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    info = {"id": path.stem, "cwd": None, "title": None, "first": None, "cost": None,
            "prompts": 0, "updated": st.st_mtime, "created": None}
    with path.open("rb") as f:
        for line in f:
            if b'"type":"ai-title"' in line or b'"type":"custom-title"' in line:
                try:
                    d = json.loads(line)
                    info["title"] = d.get("customTitle") or d.get("aiTitle") or info["title"]
                except ValueError:
                    pass
            elif b'"type":"cost-state"' in line:
                try:
                    info["cost"] = json.loads(line).get("totalCostUSD")
                except ValueError:
                    pass
            elif b'"type":"user"' in line and b'"tool_result"' not in line:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("type") != "user" or d.get("isSidechain"):
                    continue
                info["cwd"] = info["cwd"] or d.get("cwd")
                if info["created"] is None and d.get("timestamp"):
                    try:
                        info["created"] = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        pass
                t = _user_text((d.get("message") or {}).get("content")).strip()
                if t and not t.startswith(SKIP_PREFIXES):
                    info["prompts"] += 1
                    info["first"] = info["first"] or t[:300]
    _sess_cache[path] = (key, info)
    return info


def sessions_list():
    out = []
    for p in B.PROJECTS.glob("*/*.jsonl"):
        try:
            i = session_info(p)
        except OSError:
            continue
        if i["prompts"]:
            out.append(dict(i, created=i["created"] or i["updated"]))
    out.sort(key=lambda i: i["updated"], reverse=True)
    return out


def session_path(sid):
    if not SID_RE.match(sid or ""):
        raise B.BoardError("Bad session id.")
    hits = list(B.PROJECTS.glob(f"*/{sid}.jsonl"))
    if not hits:
        raise B.BoardError("Session not found.")
    return hits[0]


def transcript(sid, limit=150):
    path = session_path(sid)
    st = path.stat()
    key = (st.st_mtime, st.st_size)
    hit = _tr_cache.get(sid)
    if hit and hit[0] == key:
        return hit[1]
    msgs = []

    def add(role, text, ts):
        if msgs and msgs[-1]["role"] == role and role in ("assistant", "tool"):
            sep = ", " if role == "tool" else "\n\n"
            msgs[-1]["text"] += sep + text
        else:
            msgs.append({"role": role, "text": text, "ts": ts})

    with path.open("rb") as f:
        for line in f:
            if b'"type":"user"' not in line and b'"type":"assistant"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("isSidechain") or d.get("type") not in ("user", "assistant"):
                continue
            c = (d.get("message") or {}).get("content")
            try:
                ts = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
            except (KeyError, ValueError, AttributeError):
                ts = None
            if d["type"] == "user":
                if d.get("isMeta"):
                    continue  # skill bodies and other text Claude Code adds on its own
                tur = d.get("toolUseResult")
                if isinstance(tur, dict) and isinstance(tur.get("answers"), dict):
                    # The human's answers to a question the agent asked (AskUserQuestion).
                    for a in tur["answers"].values():
                        if str(a).strip():
                            msgs.append({"role": "user", "text": str(a).strip(), "ts": ts})
                    continue
                t = _user_text(c).strip()
                cmd = CMD_RE.match(t)
                if cmd:
                    # A slash command: show what was typed after it (the board loads its skill this way).
                    add("tool", "/" + cmd.group(1), ts)
                    t = cmd.group(2).strip()
                if t and not t.startswith(SKIP_PREFIXES):
                    msgs.append({"role": "user", "text": t, "ts": ts})
            elif isinstance(c, list):
                for b in c:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "text" and b.get("text", "").strip():
                        add("assistant", b["text"].strip(), ts)
                    elif b.get("type") == "tool_use":
                        name = b.get("name", "tool")
                        if name == "Skill" and isinstance(b.get("input"), dict) and b["input"].get("skill"):
                            name = f"Skill ({b['input']['skill']})"
                        add("tool", name, ts)
    msgs = msgs[-limit:]
    _tr_cache[sid] = (key, msgs)
    return msgs


def last_replies(s):
    """Agent id -> its session's latest reply, for the agent windows."""
    out = {}
    for aid, n in B.nodes(s or {}).items():
        sid = n.get("sessionId")
        if n.get("type") != "agent" or not sid or not SID_RE.match(sid):
            continue
        try:
            msgs = transcript(sid)
        except (B.BoardError, OSError):
            continue
        for m in reversed(msgs):
            if m["role"] == "assistant":
                out[aid] = {"text": m["text"][-600:], "ts": m.get("ts")}
                break
    return out


def contexts(s):
    """Agent id -> tokens in its session's context now."""
    out = {}
    for aid, n in B.nodes(s or {}).items():
        if n.get("type") == "agent" and n.get("sessionId"):
            v = U.context(n["sessionId"])
            if v is not None:
                out[aid] = v
    return out


def prompts_now(running):
    """Questions waiting for the human. The terminal gives the numbered answers; Claude Code's hooks say what is
    asked, so a question that the screen reader can't parse still shows up."""
    ps = L.board_prompts()
    for aid, h in H.snapshot().items():
        p = h.get("pending")
        if not p or aid not in running:
            continue
        if p["kind"] == "question":
            text = "\n\n".join(q["question"] + ("  (pick several)" if q["multi"] else "") + "".join(
                f"\n  • {o['label']}" + (f" — {o['description']}" if o["description"] else "") for o in q["options"]) for q in p["questions"])
        else:
            text = p["text"]
        if aid in ps:
            if p["kind"] == "question" and text:
                ps[aid]["text"] = text
            ps[aid]["kind"] = p["kind"]
        elif time.time() - p["since"] > 1.5:
            ps[aid] = {"text": text, "options": [], "kind": p["kind"]}
    return ps


def models(s):
    """Agent id -> the model its session answered with last, by name."""
    names = {v: k for k, v in B.MODEL_IDS.items()}
    out = {}
    for aid, n in B.nodes(s or {}).items():
        if n.get("type") == "agent" and n.get("sessionId"):
            m = U.model(n["sessionId"])
            if m:
                out[aid] = next((names[k] for k in names if m.startswith(k)), m)
    return out


def statuses(s):
    """Agent id -> the status text it published with `board status` (first lines)."""
    out = {}
    for n in B.agents(s):
        txt = B.get_status(n["id"])
        if txt:
            out[n["id"]] = txt.split("\n\n", 1)[-1].strip()[:600]
    return out


def skill_list(s, me):
    """The skill library for the agent API: paths, names, folders, which are global, and what `me` has."""
    out = []

    def walk(items, depth):
        for it in items:
            out.append({"path": it["path"], "kind": it["kind"], "global": it.get("global", False),
                        "desc": it.get("desc", ""), "depth": depth})
            walk(it.get("children") or [], depth + 1)
    walk(SK.tree(), 0)
    return {"library": out, "global": SK.globals_(), "yours": SK.effective(s, me),
            "loaded": sorted(SK.agent_skills(s, me))}


# ---------- launching ----------
def folder_info(path):
    p = os.path.expanduser((path or "").strip())
    if not p:
        return {"path": "", "exists": False}
    info = {"path": p, "exists": os.path.exists(p), "dir": os.path.isdir(p)}
    if info["dir"]:
        info.update(read=os.access(p, os.R_OK | os.X_OK), write=os.access(p, os.W_OK), trusted=trusted(p))
    return info


def pick_folder(start):
    try:
        p = subprocess.run([str(B.HOME / "bin" / "pick-folder"), os.path.expanduser(start or "~")],
                           capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None
    if p.returncode != 0:
        if p.stderr.strip():
            raise B.BoardError("The folder chooser failed: " + p.stderr.strip()[-300:])
        return None
    return p.stdout.strip() or None


def save_paste(aid, mime, data_b64, name=""):
    if name:
        # A file dropped on a message box whose path the browser didn't give: keep a copy under its own name.
        safe = re.sub(r"[^\w.\- ]+", "_", os.path.basename(name)).strip(" .") or "file"
        raw = base64.b64decode(data_b64 or "", validate=True)
        if len(raw) > 15_000_000:
            raise B.BoardError("The file is larger than 15 MB. Drop it from a folder the browser gives the path of, or type its path.")
        d = paste_dir(aid) / f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"
        d.mkdir(parents=True, exist_ok=True)
        f = d / safe[:120]
        f.write_bytes(raw)
        return str(f)
    ext = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}.get(mime)
    if not ext:
        raise B.BoardError("Only PNG, JPEG, GIF and WebP images can be pasted.")
    raw = base64.b64decode(data_b64 or "", validate=True)
    if not raw or len(raw) > 15_000_000:
        raise B.BoardError("The image is empty or larger than 15 MB.")
    f = paste_dir(aid) / f"{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}.{ext}"
    f.write_bytes(raw)
    return str(f)


# ---------- linked processes (Claude Code running inside tmux) ----------
DESKTOP_VARS = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION")


def desktop_env():
    """The environment with the desktop session's display settings. The board's service can start before the
    desktop does, so they are asked from systemd each time a window is opened."""
    env = dict(os.environ)
    try:
        out = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            k, _, v = line.partition("=")
            if k in DESKTOP_VARS and v:
                env[k] = v
    except (OSError, subprocess.TimeoutExpired):
        pass
    return env


def open_terminal(cwd, shell_cmd):
    term = shutil.which("ptyxis")
    if not term:
        raise B.BoardError("No supported terminal found (looked for Ptyxis).")
    subprocess.Popen([term, "--new-window", "-d", cwd, "--", "bash", "-lc", shell_cmd], env=desktop_env(),
                     start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_path(path):
    """Open a file or folder with the desktop's default app, like double-clicking it in the file manager."""
    p = os.path.abspath(os.path.expanduser(path or ""))
    if not path or not os.path.exists(p):
        raise B.BoardError(f"It isn't there any more: {p}")
    opener = shutil.which("gio") and ["gio", "open"] or shutil.which("xdg-open") and ["xdg-open"]
    if not opener:
        raise B.BoardError("No way to open files found (looked for gio and xdg-open).")
    subprocess.Popen([*opener, p], env=desktop_env(), start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return f"Opening {os.path.basename(p) or p}."


def show_in_files(path):
    """Open Files with this item selected."""
    p = os.path.abspath(os.path.expanduser(path or ""))
    if not os.path.lexists(p):
        raise B.BoardError(f"It isn't there any more: {p}")
    r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1", "--object-path",
                        "/org/freedesktop/FileManager1", "--method", "org.freedesktop.FileManager1.ShowItems",
                        "['" + Path(p).as_uri().replace("'", "%27") + "']", ""], capture_output=True, text=True, timeout=10, env=desktop_env())
    if r.returncode:
        return open_path(os.path.dirname(p))
    return f"Showing {os.path.basename(p)} in Files."


def terminal_for_agent(aid, text=""):
    """Show the agent's linked process in a terminal window, starting it first if needed."""
    s, n = board_agent(aid)
    target = target_for(aid, n)
    if not target:
        link_agent(aid)
        target = board_procs().get(aid)
        if not target:
            raise B.BoardError("Claude Code exited right after starting.")
    sockflag = f"-L {shlex.quote(target['sock'])} " if target["sock"] else ""
    open_terminal(os.path.expanduser(n.get("cwd") or "~"),
                  f"exec tmux {sockflag}attach -t {shlex.quote('=' + target['session'])}")
    if text.strip():
        def later():
            if wait_ready(target):
                paste(target, text, enter=False)
        threading.Thread(target=later, daemon=True).start()
    return "Opening the agent's terminal."


def terminal_for_session(sid):
    path = session_path(sid)
    if sid in live_ids():
        raise B.BoardError("This session is already open in Claude Code.")
    cwd = session_info(path)["cwd"] or str(Path.home())
    if not os.path.isdir(cwd):
        raise B.BoardError(f"The session's folder doesn't exist or isn't mounted: {cwd}")
    open_terminal(cwd, f"claude --resume {shlex.quote(sid)}; exec bash")


def trust_terminal(path):
    info = folder_info(path)
    if not info.get("dir"):
        raise B.BoardError("That folder doesn't exist.")
    open_terminal(info["path"], "echo 'Accept the prompt, then type /exit.'; claude; exec bash")


# ---------- merging board saves ----------
def remember(s):
    if s and s.get("rev") is not None:
        SNAPS[s["rev"]] = json.loads(json.dumps(s))
        for r in sorted(SNAPS)[:-60]:
            SNAPS.pop(r, None)


def _merge_obj(base, mine, theirs):
    """Field by field: the browser's change wins; otherwise keep what the agents changed."""
    base = base or {}
    out = {}
    for k in set(mine) | set(theirs):
        b, m, t = base.get(k), mine.get(k), theirs.get(k)
        if k in mine and (m != b or k not in theirs):
            out[k] = m
        elif k in theirs:
            out[k] = t
    return out


def _merge_map(base, mine, theirs, keep_new_theirs):
    out = {}
    for k in list(mine) + [k for k in theirs if k not in mine]:
        b, m, t = base.get(k) if base else None, mine.get(k), theirs.get(k)
        if m is not None and t is not None:
            out[k] = _merge_obj(b, m, t)
        elif m is not None:
            if b is None or m != b:
                out[k] = m  # added in the browser, or edited there after an agent removed it
        elif t is not None:
            if b is None and keep_new_theirs(t):
                out[k] = t  # added by an agent; the browser never saw it
    return out


def merge_boards(base, mine, theirs):
    tn = theirs.get("nodes") or {}
    node_ok = lambda x: bool(base)   # without the browser's starting point, nothing new is brought in
    base = base or {}
    nodes = _merge_map(base.get("nodes") or {}, mine.get("nodes") or {}, tn, node_ok)
    order = [i for i in mine.get("order") or [] if i in nodes]
    for i in (theirs.get("order") or []) + list(nodes):
        if i in nodes and i not in order:
            order.append(i)
    out = dict(mine)
    out.update(board=_merge_obj(base.get("board"), mine.get("board") or {}, theirs.get("board") or {}),
               nodes=nodes, order=order, rev=theirs.get("rev"))
    return out


# ---------- HTTP ----------
# ---------- agent API: what an agent may do about itself ----------
def agent_api(me, method, path, q, body):
    s = B.load_board() or {}
    if B.nodes(s).get(me, {}).get("type") != "agent":
        raise B.BoardError("You're not on the board any more.")
    name = B.name_of(s, me)
    route = (method, path[len("/agent-api"):])
    if route == ("POST", "/hook"):
        return H.handle(me, body)
    if route == ("GET", "/me"):
        return {"id": me, "name": name, "coordination": B.render_coord(s, me)}
    if route == ("POST", "/status"):
        B.set_status(me, str(body.get("text") or "")[:5000])
        return {"ok": True, "message": "Status published."}
    if route == ("GET", "/skills"):
        return skill_list(s, me)
    if route == ("POST", "/skill"):
        return {"ok": True, "message": L.skill_for(me, body.get("path"), bool(body.get("on", True)))}
    if route == ("POST", "/flush"):
        return {"ok": True, "message": L.flush_for(me, body.get("mode") or "", str(body.get("resume") or ""), bool(body.get("cancel")))}
    if route == ("GET", "/usage"):
        u = U.usage(s)
        ctx = contexts(s).get(me)
        return {"plan": u["plan"], "fiveHourUSD": u["five"]["total"], "weekUSD": u["week"]["total"],
                "agents": [{"id": me, "name": name, "context": ctx,
                            "fiveHourUSD": u["five"]["agents"].get(me, 0), "weekUSD": u["week"]["agents"].get(me, 0)}]}
    raise B.BoardError(f"No such agent API call: {method} {path}")


LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Agent board</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{font:15px/1.5 system-ui,sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f4f1;color:#1d211e}
@media (prefers-color-scheme:dark){body{background:#151816;color:#e6e8e3}}
main{max-width:440px;padding:24px}code{font-size:13px}</style></head><body><main>
<h1 style="font-size:18px">Agent board</h1>
<p>This browser isn't signed in. Open the link the server printed when it started (it ends in <code>?key=…</code>), or run:</p>
<p><code>python3 server.py --link</code></p></main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "AgentBoard"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def _host_ok(self):
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _cookie_ok(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "board_key" and secrets.compare_digest(v, TOKEN):
                return True
        return False

    def _authed(self):
        return (self._host_ok() and self._cookie_ok()
                and secrets.compare_digest(self.headers.get("X-Board-Token", ""), TOKEN))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 60_000_000:
            raise B.BoardError("Request too large.")
        return json.loads(self.rfile.read(n) or b"{}")

    def _image(self, q):
        # A program whose command opens a picture shows it in its Command view. <img> can't send the token header,
        # so it comes in the address (with the login cookie, as for every request).
        if not (self._cookie_ok() and secrets.compare_digest(q.get("t", ""), TOKEN)):
            return self._json(403, {"error": "Missing or wrong token. Reload the page."})
        path = prog_image(B.nodes(B.load_board() or {}).get(q.get("id") or "") or {})
        if not path:
            return self._json(404, {"error": "Not a picture"})
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", IMAGE_TYPES[path.suffix.lower()])
        self.send_header("Cache-Control", "private, max-age=30")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _page(self):
        html = (B.HOME / "board.html").read_text()
        cfg = {"live": True, "token": TOKEN, "home": str(B.HOME).replace(str(Path.home()), "~", 1),
               "cli": str(B.CLI)}
        head = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
                f'<script>window.BOARD={json.dumps(cfg)}</script></head><body>')
        self._send(200, head + html + "</body></html>", "text/html; charset=utf-8")

    def _route(self, method):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if not self._host_ok():
            return self._json(403, {"error": "Open the board at http://127.0.0.1:%d" % PORT})
        if method == "GET" and u.path in ("/", "/index.html"):
            if q.get("key") and secrets.compare_digest(q["key"], TOKEN):
                self.send_response(303)
                self.send_header("Set-Cookie", f"board_key={TOKEN}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000")
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            if not self._cookie_ok():
                return self._send(401, LOGIN_PAGE, "text/html; charset=utf-8")
            return self._page()
        if u.path.startswith("/agent-api/"):
            auth = self.headers.get("Authorization", "")
            me = B.agent_for_token(auth[7:].strip()) if auth.startswith("Bearer ") else None
            if not me:
                return self._json(401, {"error": "Unknown agent key. Only agents the board started can use this API; "
                                                  "ask the human to Link you again."})
            try:
                body = self._body() if method == "POST" else {}
                return self._json(200, agent_api(me, method, u.path, q, body))
            except B.BoardError as e:
                return self._json(400, {"error": str(e)})
            except (ValueError, KeyError, TypeError) as e:
                return self._json(400, {"error": f"Bad request: {e}"})
        if method == "GET" and u.path == "/api/prog-image":
            return self._image(q)
        if not u.path.startswith("/api/"):
            return self._json(404, {"error": "Not found"})
        if not self._authed():
            return self._json(403, {"error": "Missing or wrong token. Reload the page."})
        try:
            return self._api(method, u.path, q)
        except B.BoardError as e:
            return self._json(400, {"error": str(e)})
        except (ValueError, KeyError) as e:
            return self._json(400, {"error": f"Bad request: {e}"})

    def _api(self, method, path, q):
        if method == "GET" and path == "/api/board":
            s = B.load_board()
            remember(s)
            return self._json(200, {"board": s})
        if method == "PUT" and path == "/api/board":
            mine = self._body().get("board")
            if not isinstance(mine, dict) or not isinstance(mine.get("nodes"), dict):
                raise B.BoardError("Board data is missing.")
            sent = json.dumps(mine, sort_keys=True)
            with B.board_lock():
                cur = B.load_board()
                if cur and cur.get("rev") != mine.get("rev"):
                    # Agents changed the board since this browser loaded it: keep both sets of changes.
                    mine = merge_boards(SNAPS.get(mine.get("rev")), mine, cur)
                changed = json.dumps({**mine, "rev": None}, sort_keys=True) != json.dumps({**json.loads(sent), "rev": None}, sort_keys=True)
                B.save_board(mine)
            remember(mine)
            B.write_coords(mine)
            return self._json(200, {"ok": True, "rev": mine["rev"], "board": mine if changed else None})
        if method == "GET" and path == "/api/sessions":
            return self._json(200, {"sessions": sessions_list()})
        if method == "POST" and path == "/api/agent-mode":
            b = self._body()
            return self._json(200, {"ok": True, "message": L.set_live_mode(b.get("agent"), b.get("mode")) or "Saved."})
        if method == "POST" and path == "/api/scroll":
            b = self._body()
            P.scroll(str(b.get("id") or ""), int(b.get("ticks") or 0))
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/resize":
            P.resize(self._body().get("sizes") or {})
            return self._json(200, {"ok": True})
        if method == "GET" and path == "/api/transcripts":
            # One long-poll for every agent window: "id|sid|ver|lv,..." in, only what changed out.
            nodes = B.nodes(B.load_board() or {})
            cur = {}
            for part in (q.get("c") or "").split(","):
                aid, sid, ver, lv = (part.split("|") + ["", "", "", ""])[:4]
                n = nodes.get(aid)
                if n and n.get("type") == "agent" and n.get("sessionId"):
                    now = n["sessionId"]
                    ok = sid == now and ver.lstrip("-").isdigit()
                    cur[aid] = (now, int(ver) if ok else -1, int(lv) if lv.isdigit() else -1)
            return self._json(200, {"t": T.wait(cur, min(25.0, float(q.get("wait") or 0)))})
        if method == "GET" and path == "/api/transcript-before":
            n = B.nodes(B.load_board() or {}).get(q.get("id") or "") or {}
            r = T.before(n.get("sessionId"), int(q.get("i") or 0)) if n.get("sessionId") else None
            return self._json(200, r or {"from": 0, "items": []})
        if method == "GET" and path == "/api/screens":
            ids = {x for x in (q.get("ids") or "").split(",") if x} if "ids" in q else None
            # `have` lists id:tag of the screens the browser already shows; those come back only as `same`.
            have = dict(x.split(":", 1) for x in (q.get("have") or "").split(",") if ":" in x)
            out, tags, same = {}, {}, []
            for k, v in P.screens(B.load_board() or {}, ids=ids).items():
                tag = format(zlib.crc32(v.encode("utf-8", "replace")), "x")
                if have.get(k) == tag:
                    same.append(k)
                else:
                    out[k], tags[k] = v, tag
            return self._json(200, {"screens": out, "tags": tags, "same": same})
        if method == "GET" and path == "/api/live":
            s = B.load_board() or {}
            procs_now = set(board_procs())
            live = L.live_with_panes()
            H.settle({x["boardAgent"] for x in live if x.get("boardAgent") and x.get("status") and x["status"] != "busy"})
            return self._json(200, {"live": live, "linked": sorted(procs_now),
                                    "prompts": prompts_now(procs_now), "queued": L.board_queued(), "modes": L.board_modes(), "models": models(s),
                                    "lasts": last_replies(s), "nokey": L.keyless(), "rev": s.get("rev", 0),
                                    "ctx": contexts(s), "pstates": P.states(s), "statuses": statuses(s), "hooks": {k: v for k, v in H.snapshot().items() if k in procs_now}, "rlog": R.log()[-5:]})
        if method == "GET" and path == "/api/rules":
            return self._json(200, {"rules": R.load(), "log": R.log()})
        if method == "PUT" and path == "/api/rules":
            return self._json(200, {"ok": True, "rules": R.replace(self._body().get("rules"))})
        if method == "POST" and path == "/api/rules/test":
            rule = next((r for r in R.load() if r["id"] == self._body().get("id")), None)
            if not rule:
                raise B.BoardError("Save the rule first, then test it.")
            R.fire(rule, {"source": "test", "why": "test run", "text": "test", "line": "test", "match": "test"}, force=True)
            return self._json(200, {"ok": True, "message": "Ran the rule's actions."})
        if method == "GET" and path == "/api/usage":
            return self._json(200, U.usage(B.load_board() or {}))
        if method == "POST" and path == "/api/compact":
            return self._json(200, {"ok": True, "message": L.compact_agent(self._body().get("agent"))})
        if method == "POST" and path == "/api/clear":
            return self._json(200, {"ok": True, "message": L.clear_agent(self._body().get("agent"))})
        if method == "POST" and path == "/api/flush":
            b = self._body()
            if b.get("cancel"):
                return self._json(200, {"ok": True, "message": F.cancel(b.get("agent"))})
            return self._json(200, {"ok": True, "message": F.request(b.get("agent"), b.get("mode"), str(b.get("resume") or ""))})
        if method == "GET" and path == "/api/flush":
            return self._json(200, {"pending": F.pending()})
        if method == "POST" and path == "/api/send-now":
            return self._json(200, {"ok": True, "message": L.send_now(self._body().get("agent"))})
        if method == "POST" and path == "/api/answer":
            b = self._body()
            return self._json(200, {"ok": True, "message": L.answer_prompt(b.get("agent"), b.get("option"), b.get("note") or "")})
        if method == "GET" and path == "/api/suggest":
            s = B.load_board() or {}
            n = B.nodes(s).get(q.get("agent") or "") or {}
            if n.get("type") != "agent":
                return self._json(200, {"items": []})
            cwd = os.path.expanduser(n.get("cwd") or "")
            cwd = cwd if os.path.isdir(cwd) else ""
            if q.get("kind") == "file":
                return self._json(200, {"items": SG.files(cwd, q.get("q") or "") if cwd else []})
            return self._json(200, {"items": SG.slash(s, n["id"], cwd)})
        if method == "GET" and path == "/api/folder":
            return self._json(200, folder_info(q.get("path")))
        if method == "POST" and path == "/api/pick-folder":
            return self._json(200, {"path": pick_folder(self._body().get("start"))})
        if method == "POST" and path == "/api/trust-terminal":
            trust_terminal(self._body().get("path"))
            return self._json(200, {"ok": True, "message": "Opening a terminal in that folder."})
        if method == "POST" and path == "/api/paste":
            b = self._body()
            return self._json(200, {"path": save_paste(b.get("agent"), b.get("type"), b.get("data"), b.get("name") or "")})
        if method == "POST" and path == "/api/link":
            b = self._body()
            if b.get("restart"):
                return self._json(200, {"ok": True, "message": L.restart_agent(b.get("agent"))})
            return self._json(200, {"ok": True, "message": link_agent(b.get("agent"))})
        if method == "POST" and path == "/api/unlink":
            return self._json(200, {"ok": True, "message": unlink_agent(self._body().get("agent"))})
        if method == "GET" and path == "/api/transcript":
            return self._json(200, {"messages": transcript(q.get("id"))})
        if method == "GET" and path == "/api/coord":
            s, _ = board_agent(q.get("agent"))
            return self._json(200, {"text": B.render_coord(s, q["agent"])})
        if method == "POST" and path == "/api/program":
            b = self._body()
            act = b.get("action")
            fn = {"start": P.start, "stop": P.stop, "restart": P.restart, "ack": P.ack, "interrupt": P.interrupt,
                  "killjob": P.kill_job, "kill": P.kill, "stopidle": P.stop_if_idle}.get(act)
            if not fn:
                raise B.BoardError("action must be start, stop, restart, ack, interrupt, killjob or kill.")
            return self._json(200, {"ok": True, "message": fn(b.get("id") or ""), "states": P.compute()})
        if method == "POST" and path == "/api/keys":
            b = self._body()
            P.send_keys(b.get("id") or "", b.get("items") or [])
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/prog-cd":
            b = self._body()
            return self._json(200, P.cd(b.get("id") or "", b.get("path") or ""))
        if method == "POST" and path == "/api/fs":
            b = self._body()
            if b.get("op") == "terminal":
                open_terminal(FS._dir(b.get("path")), "exec bash -l")
                return self._json(200, {"message": "Opening a terminal there."})
            if b.get("op") == "show":
                return self._json(200, {"message": show_in_files(b.get("path") or "")})
            try:
                return self._json(200, FS.run(b.get("op"), b))
            except OSError as e:
                raise B.BoardError(f"{e.strerror or e}: {e.filename or ''}".strip(": "))
        if method == "GET" and path == "/api/dir":
            return self._json(200, P.listing(q.get("id") or "", q.get("path") or ""))
        if method == "POST" and path == "/api/open-path":
            return self._json(200, {"ok": True, "message": open_path(self._body().get("path") or "")})
        if method == "GET" and path == "/api/logs":
            return self._json(200, {"text": P.logs(q.get("id") or "", int(q.get("lines") or 120))})
        if method == "POST" and path == "/api/send":
            b = self._body()
            return self._json(200, {"ok": True, "message": L.send_to_agent(b.get("agent"), b.get("text") or "")})
        if method == "POST" and path == "/api/terminal":
            b = self._body()
            if b.get("agent"):
                msg = terminal_for_agent(b["agent"], b.get("text") or "")
            else:
                terminal_for_session(b.get("session"))
                msg = "Opening Claude Code in a new terminal."
            return self._json(200, {"ok": True, "message": msg})
        if path.startswith("/api/skills"):
            return self._skills(method, path, q)
        return self._json(404, {"error": "Not found"})

    def _skills(self, method, path, q):
        """The skill library: list, import, organize, color, and which agents use what."""
        if method == "GET" and path == "/api/skills":
            return self._json(200, {"tree": SK.tree(), "root": str(SK.LIB)})
        if method == "GET" and path == "/api/skills/usage":
            return self._json(200, {"agents": SK.usage(B.load_board() or {})})
        b = self._body() if method == "POST" else {}
        if method == "POST" and path == "/api/skills/import":
            src = b.get("path")
            if b.get("pick"):
                src = pick_folder(b.get("start") or "~/.claude/skills")
                if not src:
                    return self._json(200, {"ok": True, "message": ""})
            return self._json(200, {"ok": True, "message": SK.import_path(src, b.get("into") or "")})
        if method == "POST" and path == "/api/skills/mkdir":
            return self._json(200, {"ok": True, "path": SK.mkdir(b.get("into") or "", b.get("name") or "")})
        if method == "POST" and path == "/api/skills/move":
            return self._json(200, {"ok": True, "path": SK.move(b.get("path"), b.get("into") or "")})
        if method == "POST" and path == "/api/skills/rename":
            return self._json(200, {"ok": True, "path": SK.rename(b.get("path"), b.get("name") or "")})
        if method == "POST" and path == "/api/skills/global":
            SK.set_global(b.get("path"), bool(b.get("on")))
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/skills/color":
            SK.set_color(b.get("path"), b.get("color") or "")
            return self._json(200, {"ok": True})
        if method == "POST" and path == "/api/skills/remove":
            SK.remove(b.get("path"))
            return self._json(200, {"ok": True})
        return self._json(404, {"error": "Not found"})

    def do_GET(self):
        self._route("GET")

    def do_PUT(self):
        self._route("PUT")

    def do_POST(self):
        self._route("POST")


def restart_on_change():
    """Restart the server when its code changes, so updates apply without stopping it by hand."""
    files = [B.HOME / f for f in ("server.py", "launch.py", "boardlib.py", "skilllib.py", "usagelib.py", "flushlib.py", "procs.py", "translib.py", "hooklib.py", "ruleslib.py", "suggestlib.py", "fslib.py")]
    seen = {f: f.stat().st_mtime for f in files}
    while True:
        time.sleep(2)
        try:
            now = {f: f.stat().st_mtime for f in files}
        except OSError:
            continue
        if now != seen:
            time.sleep(1)  # let the editor finish writing
            bad = None
            for f in files:
                try:
                    compile(f.read_text(), f.name, "exec")
                except SyntaxError as e:
                    bad = f"{f.name} ({e})"
            if bad:
                print(f"Not restarting: {bad} has an error.", flush=True)
                seen = now
                continue
            # Importing everything in a throwaway process catches broken imports before the server is replaced.
            chk = subprocess.run([sys.executable, "-B", "-c", "import server"], cwd=str(B.HOME), capture_output=True, text=True)
            if chk.returncode != 0:
                print("Not restarting: the code doesn't import:", chk.stderr.strip().splitlines()[-1:], flush=True)
                seen = now
                continue
            print("Code changed, restarting.", flush=True)
            os.execv(sys.executable, [sys.executable, "-B", str(B.HOME / "server.py")] + sys.argv[1:])


def main():
    global PORT
    ap = argparse.ArgumentParser(description="Agent board server")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--link", action="store_true", help="print the sign-in link and exit")
    a = ap.parse_args()
    PORT = a.port
    if a.link:
        print(f"http://127.0.0.1:{PORT}/?key={TOKEN}")
        return
    s = B.load_board()
    if s and "edges" in s:
        s = B.update_board(lambda s2: s2.pop("edges", None))
    if s:
        B.write_coords(s)
    L.BOARD_URL = f"http://127.0.0.1:{PORT}"
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Agent board: http://127.0.0.1:{PORT}  (Ctrl+C to stop)", flush=True)
    print(f"First time in a browser? Open http://127.0.0.1:{PORT}/?key={TOKEN}", flush=True)
    threading.Thread(target=restart_on_change, daemon=True).start()
    threading.Thread(target=F.watch, daemon=True).start()
    threading.Thread(target=P.watch, daemon=True).start()
    threading.Thread(target=R.watch, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
