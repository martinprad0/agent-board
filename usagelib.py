"""Token use read from Claude Code's transcripts, for the board's context colors and usage meters.

- context(sid): how many tokens the session's context holds now (from its latest reply).
- usage(s): use in the last 5 hours and 7 days, split by board agent, plus the plan's own percentages
  when Claude Code reported them (its status line gets them; bin/statusline saves them for the board).
"""
import json
import re
import time
from datetime import datetime

import boardlib as B

USAGE_DIR = B.HOME / "data" / "usage"
SID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
WEEK, FIVE_H = 7 * 86400, 5 * 3600
# Dollars per million tokens: input, output, cache read. Cache writes cost 1.25x input.
PRICES = {"fable": (10, 50, 0.25), "mythos": (10, 50, 0.25), "opus": (4, 20, 0.2), "sonnet": (2, 10, 0.2),
          "haiku": (0.1, 0.5, 0.01)}
_ctx_cache = {}
_model_cache = {}
_file_cache = {}
_usage_cache = {"t": 0.0, "key": None, "data": None}


def _ts(v):
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def _path(sid):
    if not sid or not SID_RE.match(sid):
        return None
    hits = list(B.PROJECTS.glob(f"*/{sid}.jsonl"))
    return hits[0] if hits else None


def context(sid):
    """Tokens in the session's context after its latest reply (input, cache read and cache write)."""
    path = _path(sid)
    if not path:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    hit = _ctx_cache.get(sid)
    if hit and hit[0] == (st.st_mtime, st.st_size):
        return hit[1]
    val = None
    mdl = None
    try:
        with path.open("rb") as f:
            f.seek(max(0, st.st_size - 3_000_000))
            for line in f:
                if b'"type":"assistant"' not in line or b'"usage"' not in line:
                    if b'"compact_boundary"' in line or b'"subtype":"compact' in line:
                        val = 0
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("isSidechain"):
                    continue
                u = (d.get("message") or {}).get("usage") or {}
                total = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                if total:
                    val = total
                    mdl = (d.get("message") or {}).get("model") or mdl
    except OSError:
        return None
    _ctx_cache[sid] = ((st.st_mtime, st.st_size), val)
    _model_cache[sid] = mdl
    return val


def model(sid):
    """The model id of the session's latest reply, or None."""
    context(sid)
    return _model_cache.get(sid)


def _cost(model, u):
    m = (model or "").lower()
    p = next((v for k, v in PRICES.items() if k in m), PRICES["opus"])
    inp = (u.get("input_tokens") or 0) + 1.25 * (u.get("cache_creation_input_tokens") or 0)
    return (inp * p[0] + (u.get("output_tokens") or 0) * p[1] + (u.get("cache_read_input_tokens") or 0) * p[2]) / 1e6


def _file_entries(path):
    """[(time, dollars)] for the replies in one transcript, each reply counted once."""
    try:
        st = path.stat()
    except OSError:
        return []
    key = (st.st_mtime, st.st_size)
    hit = _file_cache.get(path)
    if hit and hit[0] == key:
        return hit[1]
    seen, out = set(), []
    try:
        with path.open("rb") as f:
            for line in f:
                if b'"type":"assistant"' not in line or b'"usage"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                msg = d.get("message") or {}
                mid = msg.get("id") or d.get("requestId") or d.get("uuid")
                if mid in seen:
                    continue
                seen.add(mid)
                t = _ts(d.get("timestamp"))
                if t:
                    out.append((t, _cost(msg.get("model"), msg.get("usage") or {})))
    except OSError:
        return []
    _file_cache[path] = (key, out)
    return out


def _plan(now=None):
    """The plan percentages the board agents' status lines saved: for each window, the freshest save that has it.
    Claude Code sometimes leaves a window out (an agent that has not used it yet), so one save is not enough.
    A window whose reset time has passed counts as 0% until a save says otherwise."""
    now = now or time.time()
    saves = []
    try:
        files = list(USAGE_DIR.glob("*.json"))
    except OSError:
        files = []
    for f in files:
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and isinstance(d.get("rate_limits"), dict):
            saves.append(d)
    if not saves:
        return None
    saves.sort(key=lambda d: d.get("t", 0), reverse=True)

    def pick(k):
        for d in saves:
            v = d["rate_limits"].get(k) or {}
            pct = v.get("used_percentage")
            if not isinstance(pct, (int, float)):
                continue
            r = v.get("resets_at")
            rs = r / (1000 if r > 1e12 else 1) if isinstance(r, (int, float)) else None
            if rs is not None and rs <= now:
                return {"pct": 0.0, "resets": None}
            return {"pct": float(pct), "resets": r}
        return None
    return {"t": saves[0].get("t"), "five": pick("five_hour"), "week": pick("seven_day")}


def usage(s):
    now = time.time()
    agents = [a for a in B.agents(s)]
    key = json.dumps([[a["id"], a.get("sessionId"), a.get("pastSessions")] for a in agents])
    if _usage_cache["data"] and now - _usage_cache["t"] < 3 and _usage_cache["key"] == key:
        return _usage_cache["data"]
    owner = {}
    for a in agents:
        for sid in [a.get("sessionId")] + list(a.get("pastSessions") or []):
            if sid:
                owner[sid] = a["id"]
    per = {a["id"]: [0.0, 0.0] for a in agents}
    total = [0.0, 0.0]
    files = list(B.PROJECTS.glob("*/*.jsonl")) + list(B.PROJECTS.glob("*/*/subagents/*.jsonl"))
    for path in files:
        try:
            if path.stat().st_mtime < now - WEEK:
                continue
        except OSError:
            continue
        sid = path.stem if path.parent.name != "subagents" else path.parent.parent.name
        aid = owner.get(sid)
        for t, c in _file_entries(path):
            if t < now - WEEK:
                continue
            total[1] += c
            if aid:
                per[aid][1] += c
            if t >= now - FIVE_H:
                total[0] += c
                if aid:
                    per[aid][0] += c
    data = {"five": {"total": round(total[0], 4), "agents": {k: round(v[0], 4) for k, v in per.items() if v[0]}},
            "week": {"total": round(total[1], 4), "agents": {k: round(v[1], 4) for k, v in per.items() if v[1]}},
            "plan": _plan(), "t": now}
    _usage_cache.update(t=now, key=key, data=data)
    return data
