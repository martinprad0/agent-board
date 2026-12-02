"""Rules: "when this happens, do that", run by the server so they work while the browser is closed.

  when  program-state   a Program starts, ends, fails (exit code not 0) or is stopped
        program-output  a new line in a Program's output matches a pattern
        agent-event     an agent finishes a turn, starts one, needs you, or fails
        agent-message   an agent's reply matches a pattern
        every           every N minutes
  then  program   start, stop or restart a Program
        agent     start (link) or stop (terminate) an agent
        send      type a message into a running agent (it can use {match} {line} {text} {source} {rule})
        notify    write to the rules log and send a desktop notification

Only the lines that matched are passed on, never whole screens, so a rule costs the agent almost nothing.
"""
import json
import re
import shutil
import subprocess
import threading
import time

import boardlib as B
import hooklib as H
import launch as L
import procs as P

FILE = B.DATA.with_name("rules.json")
_lock = threading.RLock()
_log = []                       # newest last: {t, rule, name, why, results}
_fires = []                     # times of recent runs, for the global brake
MAX_PER_MIN = 20
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07")
WHEN = ("program-state", "program-output", "agent-event", "agent-message", "every")
STATES = ("started", "ended", "failed", "stopped")
EVENTS = ("finished", "started", "needs-you", "failed")
_prev = {}                      # program id -> state
_seen = {}                      # program id -> lines seen last time
_every = {}                     # rule id -> last time an "every" rule ran
_started = time.time()


def load():
    try:
        d = json.loads(FILE.read_text())
        return d.get("rules") if isinstance(d.get("rules"), list) else []
    except (OSError, ValueError):
        return []


def _save(rules):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"rules": rules}, indent=1))
    tmp.replace(FILE)


def _s(v, n=300):
    return str(v or "").strip()[:n]


def clean(r, board=None):
    """One rule as the browser sent it, checked and reduced to the fields that matter."""
    nodes = B.nodes(board or B.load_board() or {})
    w = r.get("when") or {}
    t = w.get("type")
    if t not in WHEN:
        raise B.BoardError("Pick what should trigger the rule.")
    when = {"type": t, "target": _s(w.get("target"), 40)}
    if t in ("program-state", "program-output") and nodes.get(when["target"], {}).get("type") != "program":
        raise B.BoardError("Pick a Program for the trigger.")
    if t in ("agent-event", "agent-message") and when["target"] and nodes.get(when["target"], {}).get("type") != "agent":
        raise B.BoardError("Pick an agent for the trigger, or any agent.")
    if t == "program-state":
        when["state"] = w.get("state") if w.get("state") in STATES else "ended"
    if t == "agent-event":
        when["event"] = w.get("event") if w.get("event") in EVENTS else "finished"
    if t in ("program-output", "agent-message"):
        when["match"] = _s(w.get("match"), 300)
        if not when["match"]:
            raise B.BoardError("Write the text or pattern to look for.")
        try:
            re.compile(when["match"], re.I)
        except re.error as e:
            raise B.BoardError(f"That pattern isn't valid: {e}.")
    if t == "every":
        try:
            when["minutes"] = max(1, min(int(w.get("minutes") or 60), 10080))
        except (TypeError, ValueError):
            when["minutes"] = 60
    then = []
    for a in (r.get("then") or [])[:6]:
        k, tg = a.get("type"), _s(a.get("target"), 40)
        if k == "program":
            if nodes.get(tg, {}).get("type") != "program":
                raise B.BoardError("Pick a Program for the action.")
            then.append({"type": k, "op": a.get("op") if a.get("op") in ("start", "stop", "restart") else "restart", "target": tg})
        elif k == "agent":
            if nodes.get(tg, {}).get("type") != "agent":
                raise B.BoardError("Pick an agent for the action.")
            then.append({"type": k, "op": a.get("op") if a.get("op") in ("start", "stop") else "start", "target": tg})
        elif k == "send":
            if nodes.get(tg, {}).get("type") != "agent":
                raise B.BoardError("Pick the agent that should receive the message.")
            if not _s(a.get("text"), 2000):
                raise B.BoardError("Write the message to send.")
            then.append({"type": k, "target": tg, "text": _s(a.get("text"), 2000)})
        elif k == "notify":
            then.append({"type": k, "text": _s(a.get("text"), 300)})
        else:
            raise B.BoardError("Pick what the rule should do.")
    if not then:
        raise B.BoardError("Add at least one action.")
    try:
        cool = max(0, min(int(r.get("cooldown", 60)), 86400))
    except (TypeError, ValueError):
        cool = 60
    out = {"id": re.sub(r"[^a-z0-9]", "", str(r.get("id") or "").lower())[:12] or "r" + format(int(time.time() * 1000) % 36 ** 6, "x"),
           "name": _s(r.get("name"), 80) or "Untitled rule", "on": bool(r.get("on", True)), "when": when, "then": then, "cooldown": cool}
    for k in ("runs", "last"):
        if isinstance(r.get(k), (int, float)):
            out[k] = r[k]
    return out


def replace(rules):
    """Save the whole list from the browser, keeping the run counts of rules that still exist."""
    board = B.load_board() or {}
    with _lock:
        old = {x["id"]: x for x in load()}
        out, seen = [], set()
        for r in rules or []:
            c = clean(r, board)
            while c["id"] in seen:
                c["id"] += "x"
            seen.add(c["id"])
            if c["id"] in old:
                c["runs"], c["last"] = old[c["id"]].get("runs", 0), old[c["id"]].get("last", 0)
            out.append(c)
        _save(out)
        return out


def log():
    with _lock:
        return list(_log[-60:])


# ---------- running a rule ----------
def _fill(text, ctx, rule):
    for k, v in (("{match}", ctx.get("match", "")), ("{line}", ctx.get("line", "")), ("{text}", ctx.get("text", "")),
                 ("{source}", ctx.get("source", "")), ("{rule}", rule["name"])):
        text = text.replace(k, str(v))
    return text


def _notify(text):
    exe = shutil.which("notify-send")
    if exe:
        try:
            subprocess.Popen([exe, "-a", "Agent board", "Agent board", text[:200]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


def _do(act, ctx, rule):
    k = act["type"]
    if k == "program":
        return {"start": P.start, "stop": P.stop, "restart": P.restart}[act["op"]](act["target"])
    if k == "agent":
        return L.link_agent(act["target"]) if act["op"] == "start" else L.unlink_agent(act["target"])
    if k == "send":
        if act["target"] not in L.board_procs():
            return "Skipped: that agent isn't running."
        return L.send_to_agent(act["target"], _fill(act["text"], ctx, rule))
    if k == "notify":
        text = _fill(act["text"], ctx, rule) or f"{rule['name']} ran."
        _notify(text)
        return "Notified: " + text[:120]
    return ""


def fire(rule, ctx, force=False):
    """Run a rule's actions now (respecting its switch, cooldown and the global brake unless forced)."""
    now = time.time()
    with _lock:
        if not force:
            if not rule.get("on") or now - (rule.get("last") or 0) < rule.get("cooldown", 60):
                return False
            _fires[:] = [t for t in _fires if now - t < 60]
            if len(_fires) >= MAX_PER_MIN:
                _note(rule, ctx, ["Skipped: too many rules ran in the last minute."])
                return False
        _fires.append(now)
        rule["last"] = now
        rule["runs"] = rule.get("runs", 0) + 1
        stored = load()
        for r in stored:
            if r["id"] == rule["id"]:
                r["last"], r["runs"] = rule["last"], rule["runs"]
        _save(stored)
    threading.Thread(target=_run, args=(rule, ctx), daemon=True).start()
    return True


def _run(rule, ctx):
    results = []
    for act in rule["then"]:
        try:
            results.append(_do(act, ctx, rule) or "Done.")
        except B.BoardError as e:
            results.append(f"Failed: {e}")
        except Exception as e:      # never let one action stop the rest
            results.append(f"Failed: {e}")
    _note(rule, ctx, results)


def _note(rule, ctx, results):
    why = ctx.get("line") or ctx.get("text") or ctx.get("why") or ""
    with _lock:
        _log.append({"t": time.time(), "rule": rule["id"], "name": rule["name"], "why": str(why)[:160], "results": results})
        del _log[:-100]


# ---------- triggers ----------
def on_event(aid, kind, data):
    """An agent hook event (from hooklib)."""
    s = B.load_board() or {}
    src = B.name_of(s, aid) if aid in B.nodes(s) else aid
    for r in load():
        w = r["when"]
        if not r.get("on") or w["type"] not in ("agent-event", "agent-message") or w["target"] not in ("", aid):
            continue
        ctx = {"source": src, "text": data.get("text", ""), "why": f"{src} {kind}"}
        if w["type"] == "agent-event":
            if w["event"] != kind:
                continue
        else:
            if kind != "message":
                continue
            m = re.search(w["match"], data.get("text") or "", re.I)
            if not m:
                continue
            ctx["match"] = m.group(0)
            ctx["line"] = next((ln for ln in (data.get("text") or "").split("\n") if m.group(0) in ln), m.group(0))[:300]
        fire(r, ctx)


def _new_lines(old, new):
    """The lines of `new` that were not on screen before (the screen scrolls, so match the overlap)."""
    if not old:
        return new
    for i in range(len(old)):
        tail = old[i:]
        if new[:len(tail)] == tail:
            return new[len(tail):]
    return new


def _state_word(st):
    return {"on": "started", "off": "stopped"}.get(st["state"]) or ("failed" if st.get("exit") not in (0, None) else "ended")


def tick():
    rules = [r for r in load() if r.get("on")]
    if not rules:
        _prev.clear(); _seen.clear()
        return
    s = B.load_board() or {}
    nodes = B.nodes(s)
    now = time.time()
    need = {r["when"]["target"] for r in rules if r["when"]["type"] == "program-state"}
    sts = P.states(s) if need else {}
    for pid in need:
        st = sts.get(pid)
        if not st:
            continue
        cur = st["state"]
        was = _prev.get(pid)
        _prev[pid] = cur
        if was is None or was == cur:
            continue
        word = _state_word(st)
        for r in rules:
            w = r["when"]
            ok = w["type"] == "program-state" and w["target"] == pid and (w["state"] == word or (w["state"] == "ended" and word == "failed"))
            if ok:
                fire(r, {"source": B.name_of(s, pid), "why": f"{B.name_of(s, pid)} {word}", "text": f"{B.name_of(s, pid)} {word}"})
    watch = {r["when"]["target"] for r in rules if r["when"]["type"] == "program-output"}
    sess = P._sessions() or {}
    for pid in watch:
        if nodes.get(pid, {}).get("type") != "program" or P.PREFIX + pid not in sess:
            _seen.pop(pid, None)
            continue
        rows = [ANSI.sub("", x).rstrip() for x in P._capture_ansi(P.PREFIX + pid, 200)]
        while rows and not rows[-1]:
            rows.pop()
        old = _seen.get(pid)
        _seen[pid] = rows
        if old is None:
            continue
        for line in _new_lines(old, rows):
            for r in rules:
                w = r["when"]
                if w["type"] == "program-output" and w["target"] == pid and line.strip():
                    m = re.search(w["match"], line, re.I)
                    if m:
                        fire(r, {"source": B.name_of(s, pid), "line": line.strip()[:300], "match": m.group(0), "text": line.strip()[:300]})
    for r in rules:
        w = r["when"]
        if w["type"] == "every":
            last = _every.setdefault(r["id"], _started)
            if now - last >= w["minutes"] * 60:
                _every[r["id"]] = now
                fire(r, {"source": "schedule", "why": f"every {w['minutes']} min", "text": ""})


def watch():
    H._listeners.append(on_event)
    while True:
        try:
            tick()
        except Exception as e:      # keep watching whatever happens
            print("rules:", e, flush=True)
        time.sleep(2)
