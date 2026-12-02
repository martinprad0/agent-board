"""What Claude Code tells the board through its hooks, kept in memory per agent.

Hooks are the official way to learn what an agent is doing without reading its screen: when a turn starts
and ends, when it needs a permission or an answer (with the exact tool, command or question), and the
text of each reply as it streams. Claude Code posts them to /agent-api/hook with the agent's own key.
"""
import threading
import time


EVENTS = ["UserPromptSubmit", "Stop", "StopFailure", "PermissionRequest", "PostToolUse", "PostToolUseFailure",
          "PermissionDenied", "Notification", "MessageDisplay", "SessionEnd"]
ASK_TOOLS = "AskUserQuestion|ExitPlanMode"
_lock = threading.Lock()
_cond = threading.Condition(_lock)
_agents = {}            # agent id -> state
_listeners = []         # callables(aid, kind, data) told about each event (the rules engine)


def settings(url):
    """The `hooks` block for an agent's --settings: every event goes to the board over HTTP."""
    hook = {"type": "http", "url": url.rstrip("/") + "/agent-api/hook", "timeout": 5,
            "headers": {"Authorization": "Bearer $BOARD_AGENT_TOKEN"}, "allowedEnvVars": ["BOARD_AGENT_TOKEN"]}
    out = {e: [{"hooks": [hook]}] for e in EVENTS}
    out["PreToolUse"] = [{"matcher": ASK_TOOLS, "hooks": [hook]}]
    return out


def _st(aid):
    return _agents.setdefault(aid, {"turn": None, "since": 0, "pending": None, "live": None, "lv": 0, "events": []})


def _bump(a):
    a["lv"] += 1
    _cond.notify_all()


def _brief(tool, inp):
    inp = inp if isinstance(inp, dict) else {}
    for k in ("command", "file_path", "path", "pattern", "url", "query", "description", "plan"):
        v = inp.get(k)
        if isinstance(v, str) and v:
            return v.strip().split("\n")[0][:200]
    return ""


def _pending(tool, inp, now):
    """What the human is being asked, in plain terms."""
    inp = inp if isinstance(inp, dict) else {}
    if tool == "AskUserQuestion":
        qs = [{"question": str(q.get("question") or ""), "header": str(q.get("header") or ""), "multi": bool(q.get("multiSelect")),
               "options": [{"label": str(o.get("label") or ""), "description": str(o.get("description") or "")}
                           for o in (q.get("options") or []) if isinstance(o, dict)]}
              for q in (inp.get("questions") or []) if isinstance(q, dict)]
        return {"kind": "question", "tool": tool, "questions": qs, "since": now,
                "text": "\n".join(q["question"] for q in qs)}
    if tool == "ExitPlanMode":
        return {"kind": "plan", "tool": tool, "text": str(inp.get("plan") or "")[:4000], "since": now}
    return {"kind": "permission", "tool": tool, "text": f"{tool}: {_brief(tool, inp)}", "since": now}


LATE = 3.0     # seconds after a turn ends in which stray events still belong to that turn


def _reopen(a, now):
    """A tool or streaming event means a turn is running, unless it is a straggler from the turn that just ended:
    hooks arrive as separate HTTP calls, so the last message can land just after Stop."""
    if a["turn"] == "working" or (a["turn"] == "idle" and now - a["since"] < LATE):
        return
    a.update(turn="working", since=now)


def handle(aid, d):
    """Take one hook event from agent `aid`. Returns the (empty) answer for Claude Code."""
    ev = d.get("hook_event_name")
    now = time.time()
    kind, data = None, {}
    with _cond:
        a = _st(aid)
        if ev == "UserPromptSubmit":
            a.update(turn="working", since=now, pending=None, live=None)
            kind, data = "started", {"text": str(d.get("prompt") or "")[:2000]}
        elif ev in ("Stop", "StopFailure"):
            a.update(turn="idle", since=now, pending=None)
            kind, data = ("failed" if ev == "StopFailure" else "finished"), {"text": (a.get("last") or "")[:4000]}
            if a.get("live") and not a["live"].get("final"):
                a["live"] = None
        elif ev == "PermissionRequest":
            a["pending"] = _pending(d.get("tool_name"), d.get("tool_input"), now)
            kind, data = "needs-you", dict(a["pending"])
        elif ev == "PreToolUse":     # only sent for questions and plans
            a["pending"] = _pending(d.get("tool_name"), d.get("tool_input"), now)
            kind, data = "needs-you", dict(a["pending"])
        elif ev in ("PostToolUse", "PostToolUseFailure", "PermissionDenied"):
            a["pending"] = None
            _reopen(a, now)
            kind, data = "tool", {"tool": d.get("tool_name"), "text": _brief(d.get("tool_name"), d.get("tool_input")), "failed": ev != "PostToolUse"}
        elif ev == "Notification":
            kind, data = "notice", {"type": d.get("notification_type"), "text": str(d.get("message") or "")}
        elif ev == "MessageDisplay":
            live = a.get("live")
            if not live or live.get("id") != d.get("message_id"):
                live = a["live"] = {"id": d.get("message_id"), "text": "", "final": False}
            live["text"] += str(d.get("delta") or "")
            if not d.get("final"):
                _reopen(a, now)
            if d.get("final"):
                live["final"] = True
                a["last"] = live["text"]
                kind, data = "message", {"text": live["text"][:6000]}
                threading.Timer(1.5, _drop_live, (aid, live["id"])).start()
        elif ev == "SessionEnd":
            a.update(turn=None, pending=None, live=None)
            kind, data = "ended", {}
        a["seen"] = now
        if kind:
            a["events"] = (a["events"] + [{"t": now, "kind": kind, "text": str(data.get("text") or data.get("tool") or "")[:160]}])[-40:]
        _bump(a)
    if kind:
        for fn in list(_listeners):
            try:
                fn(aid, kind, data)
            except Exception as e:      # a broken rule must never break the agent's hooks
                print("hook listener:", e, flush=True)
    return {}


def _drop_live(aid, mid):
    with _cond:
        a = _agents.get(aid)
        if a and a.get("live") and a["live"].get("id") == mid:
            a["live"] = None
            _bump(a)


def forget(aid):
    """The agent stopped: nothing it said about itself is true any more."""
    with _cond:
        if aid in _agents:
            _agents[aid].update(turn=None, pending=None, live=None)
            _bump(_agents[aid])


def settle(idle_ids, quiet=15.0):
    """Claude Code says these agents are idle. Trust it over a 'working' turn that has heard nothing for a while
    (a lost Stop hook), so the board never shows a finished agent as working."""
    now = time.time()
    with _cond:
        for aid in idle_ids:
            a = _agents.get(aid)
            if a and a["turn"] == "working" and not a["pending"] and now - a.get("seen", a["since"]) > quiet:
                a.update(turn="idle", since=now, live=None)
                _bump(a)


def snapshot():
    """Per agent: turn ('working' or 'idle'), what it waits on, for the browser."""
    with _lock:
        return {aid: {"turn": a["turn"], "since": a["since"], "pending": a["pending"]}
                for aid, a in _agents.items() if a["turn"] or a["pending"]}


def live(aid):
    with _lock:
        a = _agents.get(aid)
        if not a:
            return 0, None
        lv = a.get("live")
        return a["lv"], ({"id": lv["id"], "text": lv["text"]} if lv else None)


def version(aid):
    with _lock:
        a = _agents.get(aid)
        return a["lv"] if a else 0


def wait_change(timeout):
    with _cond:
        _cond.wait(timeout)


def recent(aid, n=20):
    with _lock:
        a = _agents.get(aid)
        return list(a["events"][-n:]) if a else []
