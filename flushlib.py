"""Deferred context flushes: compact or clear an agent once it is idle, then wake it with a resume prompt.

Why deferred: an agent that clears or compacts itself mid-turn would be killed (clear) or left with nothing to do
afterwards (compact). So the request is only recorded (data/flush.json, so server restarts don't lose it). A watcher
thread runs it when the agent's turn is over, then types a resume prompt into the fresh or compacted session.

Requests come from the agent itself, a supervisor with control, the human, or the auto trigger (an agent's context
passed its `flushAt` threshold, in opts or the board's default).
"""
import json
import os
import re
import sys
import threading
import time

import boardlib as B
import launch as L
import usagelib as U

FILE = B.HOME / "data" / "flush.json"
_lock = threading.RLock()
_busy = set()          # agents whose flush is running right now
QUIET_SECS = 5         # the transcript must have been still this long
STABLE_POLLS = 2       # consecutive idle polls before acting

COMPACT_HINT = ("Keep: your task and who you report to, decisions made and why, open work and what is next, "
                "files you changed. Drop raw command output.")
# Claude Code's spinner line while it works, e.g. "✻ Photosynthesizing… (5m 25s · ↓ 2.2k tokens)"
SPINNER = re.compile(r"…\s*\(\d+\s*[smh]")


# ---------- state ----------
def _load():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {}


def _save(d):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_name(FILE.name + ".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False))
    os.replace(tmp, FILE)


def pending():
    with _lock:
        return _load()


def request(aid, mode, resume="", by="human", reason=""):
    """Record a flush for `aid`. Replaces an earlier request. Returns a message."""
    if mode not in ("clear", "compact"):
        raise B.BoardError("mode must be clear or compact.")
    s, n = L.board_agent(aid)
    if not n.get("sessionId"):
        raise B.BoardError(f"{n.get('name') or aid} has no conversation to {mode} yet.")
    if len(resume) > 4000:
        raise B.BoardError("Keep the resume prompt under 4000 characters.")
    with _lock:
        d = _load()
        d[aid] = {"mode": mode, "resume": resume.strip(), "by": by, "reason": reason, "at": time.time()}
        _save(d)
    return (f"Queued: {n.get('name') or aid} will be {'cleared' if mode == 'clear' else 'compacted'} as soon as its "
            "current turn ends, and then gets a resume prompt. "
            + ("End your turn now." if by == aid else ""))


def cancel(aid):
    with _lock:
        d = _load()
        had = d.pop(aid, None)
        _save(d)
    return "Cancelled." if had else "Nothing was queued."


# ---------- idle detection ----------
def _pane(target):
    out = L.tmux("capture-pane", "-p", "-J", "-t", target["pane"], sock=target["sock"]).stdout
    return out.rstrip("\n").split("\n")


def pane_busy(target):
    """True while Claude Code shows its working spinner (or a tool that is still running) above the input box."""
    try:
        lines = _pane(target)
    except Exception:
        return True
    # Only look above the input box: the last two ─ rules bracket it, plus the status lines below.
    rules = [i for i, l in enumerate(lines) if re.match(r"^─{20,}", l.lstrip())]
    above = lines[:rules[-2]] if len(rules) >= 2 else lines
    return any(SPINNER.search(l) for l in above[-6:]) or any("esc to interrupt" in l for l in above[-6:])


def transcript_quiet(sid):
    p = U._path(sid)
    if not p:
        return True
    try:
        return time.time() - p.stat().st_mtime >= QUIET_SECS
    except OSError:
        return True


def is_idle(aid, n, target):
    return (not L.pane_prompt(target) and not L.pane_queued(target) and not pane_busy(target)
            and transcript_quiet(n.get("sessionId")))


def wait_idle(aid, timeout, after=0.0):
    """Wait until the agent's pane has been idle for STABLE_POLLS polls in a row."""
    end, ok = time.time() + timeout, 0
    time.sleep(after)
    while time.time() < end:
        try:
            s, n = L.board_agent(aid)
            target = L.board_procs().get(aid)
        except B.BoardError:
            return False
        if not target:
            return False
        ok = ok + 1 if is_idle(aid, n, target) else 0
        if ok >= STABLE_POLLS:
            return True
        time.sleep(1.5)
    return False


# ---------- doing it ----------
def _resume_text(mode, req, aid):
    """What to type after the flush: only an explicit --then. An idle Claude Code session costs no tokens, and the
    human's next instruction wakes it."""
    return req.get("resume") or ""


def run(aid, req):
    """Carry out one flush. The agent is idle. Runs in the watcher thread."""
    mode = req["mode"]
    resume = _resume_text(mode, req, aid)
    s, n = L.board_agent(aid)
    name = n.get("name") or aid
    if mode == "clear":
        L.clear_agent(aid, resume=resume)
        return f"cleared {name}"
    target = L.board_procs().get(aid)
    if not target:
        raise B.BoardError("not running")
    L.paste(target, f"/compact {COMPACT_HINT}", enter=True)
    L._live["t"] = 0
    # Compaction takes a while and the pane looks idle for a moment before it starts: give it a head start.
    if not wait_idle(aid, timeout=300, after=4):
        raise B.BoardError("compaction didn't finish in 5 minutes; resume prompt not sent")
    target = L.board_procs().get(aid)
    if target and resume:
        s, n = L.board_agent(aid)
        L.paste(target, L.with_skill(n.get("sessionId"), resume, aid), enter=True)
    return f"compacted {name}"


def _log(msg):
    print("flush:", msg, file=sys.stderr, flush=True)


def _go(aid, req):
    _busy.add(aid)
    try:
        _log(run(aid, req))
    except Exception as e:
        _log(f"{aid}: {e}")
    finally:
        _busy.discard(aid)


def auto_limit(s, aid):
    """Tokens above which this agent is flushed automatically; 0 means never."""
    n = B.nodes(s)[aid]
    for v in ((n.get("opts") or {}).get("flushAt"), (s.get("board") or {}).get("flushAt")):
        try:
            v = int(v)
        except (TypeError, ValueError):
            continue
        if v:
            return v * 1000 if v < 10000 else v
    return 0


def auto_mode(s, aid):
    n = B.nodes(s)[aid]
    return (n.get("opts") or {}).get("flushMode") or (s.get("board") or {}).get("flushMode") or "compact"


def idle_limit(s, aid):
    """Seconds an agent may sit unused before the board stops its process to free memory; 0 means never.
    The agent's own setting wins, then the board's, then 2 hours."""
    n = B.nodes(s)[aid]
    for v in ((n.get("opts") or {}).get("idleStop"), (s.get("board") or {}).get("idleStop")):
        if v in (None, ""):
            continue
        try:
            return int(float(v) * 3600)
        except (TypeError, ValueError):
            continue
    return 2 * 3600


def _stop_idle(s, procs, pending):
    """Stop agents that have had no use and no answer for their idle limit. The conversation is kept; Resume brings it back."""
    import procs as P
    rt = P._load()
    for aid, n in B.nodes(s).items():
        if n.get("type") != "agent" or aid not in procs or aid in pending or aid in _busy:
            continue
        limit = idle_limit(s, aid)
        if not limit:
            continue
        last = rt.get(aid, {}).get("started") or 0
        p = U._path(n.get("sessionId"))
        try:
            last = max(last, p.stat().st_mtime) if p else last
        except OSError:
            pass
        if time.time() - last < limit or not is_idle(aid, n, procs[aid]):
            continue
        try:
            L.unlink_agent(aid)
            _log(f"stopped {n.get('name') or aid}: unused for {limit // 3600}h")
        except B.BoardError:
            pass


_mode_seen = {}


def _sync_modes(s, procs):
    """Properties show what the agent is really doing: when its mode changed in the terminal (Shift+Tab, 'switch to auto
    mode'), the saved setting follows once the new mode has shown for two checks in a row."""
    for aid, target in procs.items():
        n = B.nodes(s).get(aid)
        if not n or time.time() < L._mode_hold.get(aid, 0):
            _mode_seen.pop(aid, None)
            continue
        live = L.pane_mode(target)
        eff = B.resolve(s, aid, "mode")[0]
        if not live or live == eff or eff == "deny":
            _mode_seen.pop(aid, None)
            continue
        seen = _mode_seen.get(aid)
        _mode_seen[aid] = (live, (seen[1] + 1) if seen and seen[0] == live else 1)
        if _mode_seen[aid][1] >= 2:
            _mode_seen.pop(aid, None)
            def upd(s2, aid=aid, live=live):
                n2 = B.nodes(s2).get(aid)
                if n2 is not None:
                    n2["mode"] = live
            B.update_board(upd)
            _log(f"{aid}: mode is {live} in the terminal; setting updated")


def watch():
    seen_idle = {}
    while True:
        try:
            _tick(seen_idle)
        except Exception as e:
            _log(f"watcher: {e}")
        time.sleep(3)


def _tick(seen_idle):
    """One pass: queue auto flushes, then start any queued flush whose agent has been idle long enough."""
    s = B.load_board() or {}
    procs = L.board_procs()
    with _lock:
        d = _load()
        for aid, n in B.nodes(s).items():
            if n.get("type") != "agent" or aid in d or aid in _busy or aid not in procs:
                continue
            limit = auto_limit(s, aid)
            ctx = U.context(n.get("sessionId")) if limit else None
            if limit and ctx and ctx >= limit:
                d[aid] = {"mode": auto_mode(s, aid), "resume": "", "by": "board", "at": time.time(),
                          "reason": f"context {ctx // 1000}k passed the {limit // 1000}k limit"}
                _log(f"auto {d[aid]['mode']} queued for {aid}: {d[aid]['reason']}")
        _save(d)
    _stop_idle(s, procs, d)
    _sync_modes(s, procs)
    for aid in [a for a in seen_idle if a not in d]:
        del seen_idle[aid]
    for aid, req in d.items():
        if aid in _busy:
            continue
        n = B.nodes(s).get(aid)
        if not n:
            cancel(aid)
            continue
        target = procs.get(aid)
        if not target:
            if req["mode"] == "clear":
                cancel(aid)
                threading.Thread(target=_go, args=(aid, req), daemon=True).start()
            continue
        seen_idle[aid] = seen_idle.get(aid, 0) + 1 if is_idle(aid, n, target) else 0
        if seen_idle[aid] >= STABLE_POLLS:
            cancel(aid)
            seen_idle.pop(aid, None)
            threading.Thread(target=_go, args=(aid, req), daemon=True).start()
