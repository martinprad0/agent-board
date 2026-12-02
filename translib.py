"""Reads Claude Code's session file (JSONL) into a flat list of display items, incrementally.

Each item has an index `i` (its place in the conversation) and a version `v` (bumped when it is
created or changed, e.g. when a tool call receives its result), so a browser that already has
everything up to version V only receives what changed after it.
"""
import json
import re
import threading
import time

import hooklib as H
import usagelib as U

RESULT_MAX = 6000
TAIL = 120
_lock = threading.Lock()
_sessions = {}          # path -> Session
_NOISE = re.compile(r"<(system-reminder|local-command-caveat|command-message|command-args|ide_[a-z_]+)>.*?</\1>", re.S)
_CMD = re.compile(r"<command-name>(.*?)</command-name>", re.S)
_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_OUT = re.compile(r"<local-command-std(?:out|err)>(.*?)</local-command-std(?:out|err)>", re.S)


def _arg(name, inp):
    """One line that says what a tool call does."""
    inp = inp if isinstance(inp, dict) else {}
    for k in ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt", "skill", "notebook_path"):
        v = inp.get(k)
        if isinstance(v, str) and v:
            return v if len(v) < 600 else v[:600] + "…"
    for v in inp.values():
        if isinstance(v, str) and v:
            return v[:300]
    return ""


def _flat(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        out = []
        for b in c:
            if isinstance(b, dict):
                if b.get("type") == "text":
                    out.append(b.get("text") or "")
                elif b.get("type") == "image":
                    out.append("[image]")
        return "\n".join(out)
    return ""


class Session:
    def __init__(self, path):
        self.path = path
        self.reset()

    def reset(self):
        self.pos = 0
        self.items = []
        self.tools = {}      # tool_use id -> item index
        self.ver = 0
        self.size = 0
        self.model = None

    def add(self, **it):
        self.ver += 1
        it["i"] = len(self.items)
        it["v"] = self.ver
        self.items.append(it)
        return it

    def touch(self, it):
        self.ver += 1
        it["v"] = self.ver

    def sync(self):
        try:
            size = self.path.stat().st_size
        except OSError:
            return False
        if size < self.pos:
            self.reset()
        if size == self.pos:
            return False
        before = self.ver
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read(size - self.pos)
        end = data.rfind(b"\n")
        if end < 0:
            return False
        self.pos += end + 1
        for line in data[:end].split(b"\n"):
            try:
                self.line(json.loads(line))
            except (ValueError, TypeError):
                continue
        return self.ver != before

    def line(self, d):
        t = d.get("type")
        if d.get("isSidechain"):
            return
        ts = d.get("timestamp")
        if t == "assistant":
            m = d.get("message") or {}
            self.model = m.get("model") or self.model
            c = m.get("content")
            if isinstance(c, str):
                c = [{"type": "text", "text": c}]
            for b in c or []:
                k = b.get("type")
                if k == "text" and (b.get("text") or "").strip():
                    self.add(k="a", t=b["text"], ts=ts)
                elif k == "thinking" and (b.get("thinking") or "").strip():
                    self.add(k="th", t=b["thinking"], ts=ts)
                elif k == "tool_use":
                    inp = b.get("input") or {}
                    it = self.add(k="tool", name=b.get("name") or "Tool", arg=_arg(b.get("name"), inp), ts=ts, id=b.get("id"))
                    if b.get("name") in ("Edit", "MultiEdit"):
                        it["old"], it["new"] = str(inp.get("old_string") or "")[:1500], str(inp.get("new_string") or "")[:1500]
                    elif b.get("name") == "Write":
                        it["new"] = str(inp.get("content") or "")[:1500]
                    elif b.get("name") == "TodoWrite":
                        it["todos"] = [{"t": x.get("content"), "s": x.get("status")} for x in (inp.get("todos") or []) if isinstance(x, dict)]
                    if b.get("id"):
                        self.tools[b["id"]] = it["i"]
            return
        if t == "user":
            m = d.get("message") or {}
            c = m.get("content")
            if isinstance(c, list):
                for b in c:
                    if b.get("type") == "tool_result":
                        i = self.tools.get(b.get("tool_use_id"))
                        if i is not None:
                            it = self.items[i]
                            r = _flat(b.get("content"))
                            it["res"] = r[:RESULT_MAX] + ("\n… (%d more characters)" % (len(r) - RESULT_MAX) if len(r) > RESULT_MAX else "")
                            it["err"] = bool(b.get("is_error"))
                            self.touch(it)
                if any(b.get("type") == "tool_result" for b in c):
                    return
            text = _flat(c)
            if d.get("isMeta") or not text.strip():
                return
            out = _OUT.search(text)
            if out:
                body = out.group(1).strip()
                if body:
                    self.add(k="sys", t=body, ts=ts)
                return
            cmd = _CMD.search(text)
            if cmd:
                a = (_ARGS.search(text) or [None, ""])[1].strip()
                self.add(k="u", t=(cmd.group(1).strip() + (" " + a if a else "")), ts=ts, cmd=True)
                return
            text = _NOISE.sub("", text).strip()
            if text.startswith("[Request interrupted"):
                self.add(k="sys", t="Interrupted", ts=ts)
            elif text:
                self.add(k="u", t=text, ts=ts)
            return
        if t == "system":
            st = d.get("subtype")
            if st == "compact_boundary":
                self.add(k="sys", t="Conversation compacted", ts=ts)
            elif st == "turn_duration" and d.get("durationMs"):
                self.add(k="dur", ms=d["durationMs"], ts=ts)


def session(sid):
    path = U._path(sid)
    if not path:
        return None
    with _lock:
        s = _sessions.get(path)
        if s is None:
            if len(_sessions) > 12:
                _sessions.pop(next(iter(_sessions)))
            s = _sessions[path] = Session(path)
        s.sync()
        return s


def snapshot(aid, sid, since, n=TAIL):
    """What changed after version `since` (-1 for the first look: just the last `n` items), plus the reply
    that is still streaming in (from the hooks)."""
    s = session(sid)
    if not s:
        return None
    lv, live = H.live(aid)
    with _lock:
        base = {"sid": sid, "ver": s.ver, "total": len(s.items), "model": s.model, "lv": lv, "live": live}
        if since is None or since < 0:
            lo = max(0, len(s.items) - n)
            return {**base, "from": lo, "items": s.items[lo:], "reset": True}
        return {**base, "items": [x for x in s.items[-400:] if x["v"] > since]}


def before(sid, i, n=100):
    s = session(sid)
    if not s:
        return None
    with _lock:
        hi = max(0, min(i, len(s.items)))
        lo = max(0, hi - n)
        return {"from": lo, "items": s.items[lo:hi]}


NO_FILE = -2


def wait(cursors, timeout=20.0):
    """cursors: {agent id: (sid, ver, lv)}. Blocks until a session file or a streaming reply moved past what the
    browser has (or the timeout). Hook events wake it at once; file growth is noticed within 150 ms."""
    end = time.time() + timeout
    while True:
        out = {}
        for aid, (sid, ver, lv) in cursors.items():
            s = session(sid)
            if s is None:
                # No session file yet (a new agent before its first message): say so once, so the window
                # shows "No messages yet" instead of waiting. When the file appears its version differs.
                if ver != NO_FILE:
                    out[aid] = {"sid": sid, "ver": NO_FILE, "total": 0, "from": 0, "items": [], "reset": True,
                                "model": None, "lv": H.version(aid), "live": None}
                continue
            if s.ver != ver or H.version(aid) != lv:
                out[aid] = snapshot(aid, sid, ver)
        if out or time.time() >= end:
            return out
        H.wait_change(0.15)
