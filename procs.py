"""The process layer: what is running, for agents and Programs alike.

Every process the board runs lives in its own tmux session on the board's tmux server (agents as `board-<id>`,
Programs as `prog-<id>`). Each one is in one of three states:

  on          the process is alive
  terminated  it ended without the human asking (crashed, finished, or vanished, e.g. after a reboot).
              Its exit code and last output are kept until the human acknowledges it or starts it again.
  off         stopped on purpose, or never started

Next to the state there are facts: exit code, when it started and ended, restart count, and for Programs an optional
health probe (a badge that is separate from the state: alive is not the same as healthy).

`data/runtime.json` remembers what the board last wanted (`want`: it was started and not stopped), which is how
"terminated" is told apart from "off" even when the tmux session is gone. `poll()` reconciles it every few seconds.
"""
import getpass
import json
import os
import re
import shlex
import socket
import subprocess
import threading
import time
import unicodedata
import urllib.request

import boardlib as B
import launch as L

RT = B.HOME / "data" / "runtime.json"
PREFIX = "prog-"
LOG_KEEP = 4000          # characters of last output kept after a process is gone
RESTARTS = ("never", "on-failure", "always")
_lock = threading.RLock()
_health = {}             # program id -> (checked at, "healthy" | "unhealthy" | "")
_cache = {"t": 0.0, "data": {}}


# ---------- runtime file ----------
def _load():
    try:
        return json.loads(RT.read_text())
    except (OSError, ValueError):
        return {}


def _save(d):
    RT.parent.mkdir(parents=True, exist_ok=True)
    tmp = RT.with_name(RT.name + ".tmp")
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False))
    os.replace(tmp, RT)


def _update(pid, **kw):
    with _lock:
        d = _load()
        d.setdefault(pid, {}).update(kw)
        _save(d)
        return d[pid]


def forget(pid):
    with _lock:
        d = _load()
        if d.pop(pid, None) is not None:
            _save(d)


# ---------- agents report in from launch.py ----------
def agent_started(aid):
    _update(aid, want=True, started=time.time(), ended=None, exit=None, lost=False, log="")


def agent_stopped(aid):
    _update(aid, want=False, ended=time.time(), exit=None, lost=False)


def agent_died(aid, status, log=""):
    """The agent's Claude Code exited by itself."""
    _update(aid, want=True, ended=time.time(), exit=status, log=log[-LOG_KEEP:], dead=True)


# ---------- tmux ----------
def _sessions():
    """session name -> {dead, status} for the board's tmux server."""
    try:
        out = L.tmux("list-panes", "-a", "-F", "#{session_name}\t#{pane_dead}\t#{pane_dead_status}\t#{pane_current_command}\t#{pane_current_path}").stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    res = {}
    for line in out.splitlines():
        parts = line.split("\t", 4)
        if len(parts) >= 2:
            res[parts[0]] = {"dead": parts[1] == "1", "status": int(parts[2]) if len(parts) > 2 and parts[2].lstrip("-").isdigit() else None,
                             "cmd": parts[3] if len(parts) > 3 else "", "path": parts[4] if len(parts) > 4 else ""}
    return res


def _capture(session, lines=200):
    try:
        out = L.tmux("capture-pane", "-p", "-J", "-S", f"-{lines}", "-t", "=" + session + ":").stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return "\n".join(out.rstrip("\n").split("\n")[-lines:])


# ---------- states ----------
def _program(pid):
    s = B.load_board() or {}
    n = B.nodes(s).get(pid)
    if not n or n.get("type") != "program":
        raise B.BoardError(f"{pid} is not a program on the board.")
    return s, n


def compute(s=None):
    """id -> {state, exit, since, ended, restarts, health, lost, kind} for every agent and program."""
    s = s or B.load_board() or {}
    sess = _sessions()
    rt = _load()
    procs = L.board_procs()
    out = {}
    for nid, n in B.nodes(s).items():
        kind = n.get("type")
        if kind not in ("agent", "program"):
            continue
        r = rt.get(nid) or {}
        ext = (sess or {}).get(PREFIX + nid) if kind == "program" else None
        if kind == "agent":
            alive = nid in procs
            gone = bool(r.get("want"))
        else:
            alive = bool(ext and not ext["dead"])
            gone = bool(r.get("want") and (ext is not None or r.get("dead") or r.get("lost") or (sess is not None and not ext)))
        state = "on" if alive else "terminated" if gone else "off"
        code = ext["status"] if ext and ext["dead"] else r.get("exit")
        out[nid] = {"kind": kind, "state": state, "exit": code if state == "terminated" else None,
                    "since": r.get("started") if state == "on" else r.get("ended"),
                    "restarts": r.get("restarts", 0), "lost": state == "terminated" and ext is None and kind == "program",
                    "health": _health.get(nid, (0, ""))[1] if state == "on" else ""}
        if kind == "program" and alive and not (n.get("cmd") or "").strip() and ext.get("path"):
            # A terminal: the folder its shell is in, so the board's Folder and Directory view follow it.
            out[nid]["dir"] = ext["path"]
    _cache.update(t=time.time(), data=out)
    return out


def states(s=None, max_age=2.0):
    if time.time() - _cache["t"] < max_age and _cache["data"]:
        return _cache["data"]
    return compute(s)


# ---------- program control ----------
DEFAULT_SIZE = (120, 40)


def _size(nid):
    sz = _load().get(nid, {}).get("size")
    return tuple(sz) if isinstance(sz, list) and len(sz) == 2 else DEFAULT_SIZE


_chrome = {}     # agent id -> rows Claude Code uses below its conversation (input box and status lines)
_applied = {}    # tmux session -> (columns, rows) last set


def _apply(nid, kind, sess):
    """Make the tmux terminal as big as the window on the board needs. An agent's terminal also holds Claude Code's
    input box, which the board hides, so it gets that many rows more than the window shows."""
    cols, rows = _size(nid)
    if kind == "agent":
        rows += _chrome.get(nid, 5)
    name = (PREFIX if kind == "program" else "board-") + nid
    if name in sess and _applied.get(name) != (cols, rows):
        L.tmux("resize-window", "-t", "=" + name + ":", "-x", str(cols), "-y", str(rows))
        _applied[name] = (cols, rows)


def resize(sizes):
    """Give each terminal the size its window on the board has: {id: [columns, rows]}. A terminal that isn't running
    only has its size remembered for the next start."""
    s = B.load_board() or {}
    sess = _sessions() or {}
    for nid, v in (sizes or {}).items():
        n = B.nodes(s).get(nid)
        try:
            cols, rows = int(v[0]), int(v[1])
        except (TypeError, ValueError, IndexError):
            continue
        if not n or n.get("type") not in ("agent", "program"):
            continue
        cols, rows = max(10, min(cols, 500)), max(3, min(rows, 200))
        if _load().get(nid, {}).get("size") != [cols, rows]:
            _update(nid, size=[cols, rows])
        _apply(nid, n["type"], sess)


def scroll(aid, ticks):
    """Scroll an agent's Claude Code like a mouse wheel over its screen: negative ticks go up, positive go down.
    Claude Code keeps its own scroll position, so the wheel events are sent to its terminal."""
    s = B.load_board() or {}
    if B.nodes(s).get(aid, {}).get("type") != "agent" or "board-" + aid not in (_sessions() or {}):
        return
    ticks = max(-30, min(30, int(ticks)))
    if not ticks:
        return
    code = 64 if ticks < 0 else 65
    L.tmux("send-keys", "-t", "=board-" + aid + ":", "-l", f"\x1b[<{code};10;5M" * abs(ticks))


def prompt_text(cwd):
    """What a shell prompt would look like here: user@host ~/folder $ """
    home = os.path.expanduser("~")
    shown = "~" + cwd[len(home):] if cwd == home or cwd.startswith(home + "/") else cwd
    return f"{getpass.getuser()}@{socket.gethostname().split('.')[0]} {shown} $ "


def _script(cmd, cwd):
    """The command as it would look typed into a terminal: prompt and command, its output, then a fresh prompt.
    The exit code is the command's own."""
    return (f"P={shlex.quote(prompt_text(cwd))}; C={shlex.quote(cmd)}\n"
            'printf \'%s%s\\n\' "$P" "$C"\neval "$C"\nec=$?\nprintf \'%s\' "$P"\nexit $ec')



def cwd_of(s, n):
    """Where a program runs: its own folder, else the folder of the nearest category around it that has one, else home."""
    nodes = B.nodes(s)
    cur, seen = n, set()
    while cur and cur.get("id") not in seen:
        seen.add(cur.get("id"))
        if (cur.get("cwd") or "").strip():
            return os.path.expanduser(cur["cwd"].strip())
        cur = nodes.get(cur.get("parent") or "")
    return os.path.expanduser("~")


def start(pid, cwd=None):
    s, n = _program(pid)
    cmd = (n.get("cmd") or "").strip()
    cwd = cwd or cwd_of(s, n)
    if not os.path.isdir(cwd):
        raise B.BoardError(f"The folder doesn't exist or isn't mounted: {cwd}")
    if states(s, 0).get(pid, {}).get("state") == "on":
        return "Already running."
    name = PREFIX + pid
    L.tmux("kill-session", "-t", "=" + name)
    # remain-on-exit is set in the same tmux call, or a command that exits at once would take its session with it
    cols, rows = _size(pid)
    _applied.pop(name, None)
    # A program without a command is a terminal: an interactive shell you type into from its window.
    run = ["bash", "-lc", _script(cmd, cwd)] if cmd else ["bash", "-l"]
    p = L.tmux("new-session", "-d", "-s", name, "-x", str(cols), "-y", str(rows), "-c", cwd, "--", *run,
               ";", "set-option", "-t", name, "remain-on-exit", "on")
    if p.returncode != 0:
        raise B.BoardError("Could not start it: " + (p.stderr.strip() or "tmux failed"))
    L.tmux("set-option", "-g", "history-limit", "5000")
    _health.pop(pid, None)
    _update(pid, want=True, started=time.time(), ended=None, exit=None, dead=False, log="", lost=False, screen="")
    _cache["t"] = 0
    return f"Started {n.get('name') or pid}."


def stop(pid, wait=3.0):
    s, n = _program(pid)
    name = PREFIX + pid
    _update(pid, want=False)
    sess = _sessions() or {}
    if name in sess and not sess[name]["dead"]:
        L.tmux("send-keys", "-t", "=" + name + ":", "C-c")
        end = time.time() + wait
        while time.time() < end and not (_sessions() or {}).get(name, {"dead": True})["dead"]:
            time.sleep(0.25)
    L.tmux("kill-session", "-t", "=" + name)
    _update(pid, ended=time.time(), exit=None, dead=False, lost=False)
    _cache["t"] = 0
    return f"Stopped {n.get('name') or pid}."


def _pane_pid(name):
    try:
        out = L.tmux("display-message", "-p", "-t", "=" + name + ":", "#{pane_dead} #{pane_pid}").stdout.split()
        return int(out[1]) if out and out[0] == "0" else None
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return None


def _descendants(pid):
    kids = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                ppid = int(open(f"/proc/{d}/stat").read().rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue
            kids.setdefault(ppid, []).append(int(d))
    out, todo = [], [pid]
    while todo:
        for c in kids.get(todo.pop(), []):
            out.append(c)
            todo.append(c)
    return out


def _kill(pids):
    for p in pids:
        try:
            os.kill(p, 9)
        except OSError:
            pass


def _running(pid):
    s, n = _program(pid)
    name = PREFIX + pid
    pp = _pane_pid(name)
    if not pp:
        raise B.BoardError(f"{n.get('name') or pid} isn't running.")
    return n, name, pp


def stop_if_idle(pid):
    """Stop a program whose terminal is only waiting at its prompt (nothing runs in it). Says whether it did."""
    s, n = _program(pid)
    name = PREFIX + pid
    try:
        dead, _, cmd = L.tmux("display-message", "-p", "-t", "=" + name + ":", "#{pane_dead} #{pane_current_command}").stdout.strip().partition(" ")
    except (OSError, subprocess.TimeoutExpired):
        return "not running"
    if dead != "0" or name not in (_sessions() or {}):
        return "not running"
    if cmd not in SHELLS:
        return "busy"
    stop(pid, wait=1.0)
    return "stopped"


def interrupt(pid):
    n, name, _ = _running(pid)
    L.tmux("send-keys", "-t", "=" + name + ":", "C-c")
    _cache["t"] = 0
    return f"Sent Ctrl+C to {n.get('name') or pid}."


def kill_job(pid):
    """Force-kill what runs inside the program's shell; the shell itself stays."""
    n, name, pp = _running(pid)
    kids = _descendants(pp)
    if not kids:
        return "Nothing is running inside it."
    _kill(kids)
    _cache["t"] = 0
    return f"Killed {len(kids)} process{'es' if len(kids) != 1 else ''} in {n.get('name') or pid}."


def kill(pid):
    """Force-kill everything the program runs. It is off afterwards, as after Stop."""
    n, name, pp = _running(pid)
    _update(pid, want=False)
    _kill(_descendants(pp) + [pp])
    L.tmux("kill-session", "-t", "=" + name)
    _update(pid, ended=time.time(), exit=None, dead=False, lost=False)
    _cache["t"] = 0
    return f"Killed {n.get('name') or pid}. It is off."


def restart(pid):
    stop(pid, wait=2.0)
    return start(pid).replace("Started", "Restarted")


def ack(pid):
    """Accept a terminated program: it becomes off."""
    s, n = _program(pid)
    if states(s, 0).get(pid, {}).get("state") != "terminated":
        return "It isn't terminated."
    L.tmux("kill-session", "-t", "=" + PREFIX + pid)
    _update(pid, want=False, dead=False, lost=False)
    _cache["t"] = 0
    return "Acknowledged. It is off."


KEY_RE = re.compile(r"^(?:[CMS]-){0,3}(?:Enter|BSpace|Tab|BTab|Escape|Up|Down|Left|Right|Home|End|PPage|NPage|DC|IC|Space|F[1-9]|F1[0-2]|[!-~])$")


def send_keys(pid, items):
    """Type into a running program, as from a keyboard: items are {"text": "..."} (typed as is), {"key": "C-c"}
    (a tmux key name) or {"paste": "..."} (pasted like a terminal does: bracketed when the program asked for it, so a
    shell doesn't run pasted lines one by one), sent in order."""
    s, n = _program(pid)
    name = PREFIX + pid
    e = (_sessions() or {}).get(name)
    if not e or e["dead"]:
        raise B.BoardError(f"{n.get('name') or pid} isn't running. Run it first.")
    keys = []

    def flush():
        if keys:
            L.tmux("send-keys", "-t", "=" + name + ":", *keys)
            keys.clear()
    for it in (items or [])[:500]:
        if not isinstance(it, dict):
            continue
        if isinstance(it.get("text"), str) and it["text"]:
            flush()
            L.tmux("send-keys", "-t", "=" + name + ":", "-l", it["text"][:20000])
        elif isinstance(it.get("paste"), str) and it["paste"]:
            flush()
            buf = "board-paste-" + pid
            L.tmux("set-buffer", "-b", buf, "--", it["paste"][:200000])
            L.tmux("paste-buffer", "-p", "-d", "-b", buf, "-t", "=" + name + ":")
        elif isinstance(it.get("key"), str) and KEY_RE.match(it["key"]):
            keys.append(it["key"])
    flush()


def current_dir(s, n):
    """The folder a program is in now: its shell's working folder while it runs, else where it would start."""
    name = PREFIX + n["id"]
    try:
        out = L.tmux("display-message", "-p", "-t", "=" + name + ":", "#{pane_dead} #{pane_current_path}").stdout.strip()
        dead, _, path = out.partition(" ")
        if dead == "0" and path and os.path.isdir(path):
            return path
    except (OSError, subprocess.TimeoutExpired):
        pass
    return cwd_of(s, n)


SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh"}


def cd(pid, path):
    """Change a program's shell to this folder, as if you typed cd. Only when its shell is waiting at the prompt:
    a program busy with something else is left alone. Says whether it changed and whether it is running."""
    s, n = _program(pid)
    p = os.path.abspath(os.path.expanduser(path or ""))
    if not os.path.isdir(p):
        raise B.BoardError(f"Not a folder: {p}")
    name = PREFIX + pid
    try:
        dead, _, cmd = L.tmux("display-message", "-p", "-t", "=" + name + ":", "#{pane_dead} #{pane_current_command}").stdout.strip().partition(" ")
    except (OSError, subprocess.TimeoutExpired):
        dead, cmd = "1", ""
    if dead != "0" or name not in (_sessions() or {}):
        return {"cd": False, "running": False}
    if cmd not in SHELLS:
        return {"cd": False, "running": True}
    L.tmux("send-keys", "-t", "=" + name + ":", "C-a", "C-k")
    L.tmux("send-keys", "-t", "=" + name + ":", "-l", "cd -- " + shlex.quote(p))
    L.tmux("send-keys", "-t", "=" + name + ":", "Enter")
    return {"cd": True, "running": True}


def listing(pid, path=""):
    """A folder's contents for a program's Directory view: its current folder unless a path is given."""
    s, n = _program(pid)
    here = current_dir(s, n)
    p = os.path.abspath(os.path.expanduser(path)) if path else here
    if not os.path.isdir(p):
        raise B.BoardError(f"Not a folder: {p}")
    items = []
    try:
        with os.scandir(p) as it:
            for i, e in enumerate(it):
                if i >= 3000:
                    break
                try:
                    isdir = e.is_dir()
                    st = e.stat(follow_symlinks=True)
                    size, mtime = (0 if isdir else st.st_size), st.st_mtime
                except OSError:
                    isdir, size, mtime = False, 0, 0
                items.append({"name": e.name, "dir": isdir, "size": size, "mtime": mtime, "link": e.is_symlink(),
                              "exec": not isdir and os.access(e.path, os.X_OK),
                              "broken": e.is_symlink() and not os.path.exists(e.path)})
    except PermissionError:
        raise B.BoardError(f"No permission to open {p}")
    items.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    return {"path": p, "here": here, "home": os.path.expanduser("~"), "parent": os.path.dirname(p) if p != "/" else "", "items": items}


def logs(nid, lines=80):
    """The last lines of a program's or agent's output."""
    s = B.load_board() or {}
    n = B.nodes(s).get(nid)
    if not n or n.get("type") not in ("agent", "program"):
        raise B.BoardError(f"{nid} is not an agent or program on the board.")
    lines = max(1, min(int(lines or 80), 1000))
    session = (PREFIX if n["type"] == "program" else "board-") + nid
    if session in (_sessions() or {}):
        text = _capture(session, lines)
    else:
        text = "\n".join((_load().get(nid, {}).get("log") or "").split("\n")[-lines:])
    return text or "(no output)"


def _capture_ansi(session, lines):
    try:
        out = L.tmux("capture-pane", "-p", "-e", "-J", "-S", f"-{lines}", "-t", "=" + session + ":").stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    rows = [r for r in out.split("\n") if not r.startswith("Pane is dead")]
    while rows and not rows[-1].strip():
        rows.pop()
    return rows


RULE = re.compile(r"^─{20,}")
ESC = re.compile(r"\x1b\[[0-9;:]*[A-Za-z]")


def _agent_rows(session):
    """An agent's screen as Claude Code draws it, from just after the last message the human sent, without the
    input box and the status lines under it."""
    rows = _capture_ansi(session, 400)
    plain = [ESC.sub("", r) for r in rows]
    rules = [i for i, r in enumerate(plain) if RULE.match(r.lstrip())]
    end = rules[-2] if len(rules) >= 2 else len(rows)
    spacer = 1 if end >= 1 and not plain[end - 1].strip() else 0     # the empty row Claude Code leaves above its input box
    # Measured only while the input box shows (its "❯" row right under the rule): a question or a dialog in its
    # place has other heights, and measuring it made the terminal grow and shrink back and forth for ever.
    if len(rules) >= 2 and end + 1 < len(plain) and plain[end + 1].lstrip().startswith("❯"):
        _chrome[session[len("board-"):]] = max(2, min(len(rows) - end + spacer, 12))
    rows, plain = rows[:end - spacer], plain[:end - spacer]
    start = 0
    if not any("Jump to bottom" in p for p in plain):   # that line shows when Claude Code is scrolled up: then show its view as it is
        for i in range(len(plain) - 1, -1, -1):
            if plain[i].startswith("❯ "):
                start = i + 1
                break
        else:
            # nothing sent yet: skip the banner
            start = next((i + 1 for i, r in enumerate(plain) if "Claude Code v" in r), 0)
            start = min(start + 3, len(rows)) if start else 0
    keep = [r for r, p in zip(rows[start:], plain[start:]) if "tmux detected" not in p]
    while keep and not ESC.sub("", keep[-1]).strip():
        keep.pop()
    while keep and not ESC.sub("", keep[0]).strip():
        keep.pop(0)
    return keep


CURSOR = "\ue000"      # marks where a program's cursor is; the board draws it there


def _mark(row, col):
    """The row with CURSOR put before the character at screen column col (wide characters take two columns)."""
    out, cells, i = [], 0, 0
    while i < len(row):
        m = ESC.match(row, i)
        if m:
            out.append(m.group()); i = m.end(); continue
        if cells >= col:
            break
        ch = row[i]
        out.append(ch); i += 1
        cells += 2 if unicodedata.east_asian_width(ch) in "WF" else 0 if unicodedata.combining(ch) else 1
    if cells < col:
        out.append(" " * (col - cells))
    return "".join(out) + CURSOR + row[i:]


def _prog_rows(session, lines):
    """A program's history and screen, with its cursor marked when the program shows one."""
    try:
        info = L.tmux("display-message", "-p", "-t", "=" + session + ":",
                      "#{pane_dead} #{history_size} #{pane_height} #{cursor_x} #{cursor_y} #{cursor_flag} #{pane_in_mode}").stdout.split()
        dead, hist, height, cx, cy, flag, mode = (int(x) for x in info)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return _capture_ansi(session, lines)
    if dead or not flag or mode:
        return _capture_ansi(session, lines)
    def cap(*rng):
        try:
            return L.tmux("capture-pane", "-p", "-e", "-t", "=" + session + ":", *rng).stdout.rstrip("\n").split("\n")
        except (OSError, subprocess.TimeoutExpired):
            return []
    old = cap("-J", "-S", f"-{min(hist, lines)}", "-E", "-1") if hist else []
    rows = cap("-S", "0", "-E", str(height - 1))
    rows += [""] * (height - len(rows))
    if 0 <= cy < len(rows):
        rows[cy] = _mark(rows[cy], cx)
    rows = old + rows
    while rows and not ESC.sub("", rows[-1]).strip() and CURSOR not in rows[-1]:
        rows.pop()
    return rows[-lines:]


PROG_LINES = 2000    # how far back a program's terminal can be scrolled on the board


def screens(s=None, lines=300, ids=None):
    """id -> the screen text (with colour codes) of every Program and running agent, for the windows on the board.
    With `ids`, only those (the browser's fast refresh of the terminals it is showing)."""
    s = s or B.load_board() or {}
    sess = _sessions() or {}
    rt = _load()
    out = {}
    for p in B.programs(s):
        pid = p["id"]
        if ids is not None and pid not in ids:
            continue
        if PREFIX + pid in sess:
            out[pid] = "\n".join(_prog_rows(PREFIX + pid, PROG_LINES)[-PROG_LINES:])
        else:
            out[pid] = rt.get(pid, {}).get("screen") or ""
    for a in B.agents(s):
        if ids is not None and a["id"] not in ids:
            continue
        if "board-" + a["id"] in sess:
            before = _chrome.get(a["id"])
            out[a["id"]] = "\n".join(_agent_rows("board-" + a["id"])[-lines:])
            if _chrome.get(a["id"]) != before:
                _apply(a["id"], "agent", sess)
    return out


# ---------- health ----------
def _probe(spec):
    """True when the probe passes. `spec` is an http(s) URL, `tcp:host:port`, or a bare port number."""
    spec = (spec or "").strip()
    try:
        if spec.startswith(("http://", "https://")):
            with urllib.request.urlopen(spec, timeout=4) as r:
                return r.status < 500
        if spec.startswith("tcp:"):
            host, port = spec[4:].rsplit(":", 1)
        elif spec.isdigit():
            host, port = "127.0.0.1", spec
        else:
            return None
        with socket.create_connection((host, int(port)), timeout=3):
            return True
    except Exception:
        return False


# ---------- watcher ----------
def poll(s=None, now=None):
    """Reconcile runtime state with tmux; apply restart policies; run health probes. Returns the states."""
    s = s or B.load_board() or {}
    now = now or time.time()
    sess = _sessions()
    procs = L.board_procs()
    todo = []
    with _lock:
        rt = _load()
        before = json.dumps(rt, sort_keys=True)
        # Agents: anything the board sees running is wanted; remember it.
        for aid in procs:
            r = rt.setdefault(aid, {})
            if not r.get("want") or r.get("dead"):
                r.update(want=True, started=r.get("started") or now, dead=False)
        for p in B.programs(s):
            pid = p["id"]
            r = rt.setdefault(pid, {})
            e = (sess or {}).get(PREFIX + pid)
            if sess is None:
                continue
            if r.get("want") and not r.get("dead") and not r.get("lost"):
                if e and e["dead"]:
                    r.update(dead=True, ended=now, exit=e["status"], log=_capture(PREFIX + pid, 120)[-LOG_KEEP:],
                             screen="\n".join(_capture_ansi(PREFIX + pid, 300))[-12000:])
                elif not e:
                    r.update(lost=True, ended=now)
            if r.get("want") and (r.get("dead") or r.get("lost")):
                pol = p.get("restart") or "never"
                failed = r.get("exit") != 0
                recent = [t for t in r.get("tries", []) if now - t < 300]
                if (pol == "always" or (pol == "on-failure" and failed)) and len(recent) < 5 \
                        and now - (r.get("ended") or 0) >= 2 + 3 * len(recent):
                    r["tries"] = recent + [now]
                    r["restarts"] = r.get("restarts", 0) + 1
                    todo.append(pid)
        if json.dumps(rt, sort_keys=True) != before:
            _save(rt)
    for pid in todo:
        try:
            start(pid)
        except B.BoardError as err:
            print("program restart:", pid, err, flush=True)
    for p in B.programs(s):
        pid = p["id"]
        e = (sess or {}).get(PREFIX + pid)
        if e and not e["dead"] and (p.get("health") or "").strip() and now - _health.get(pid, (0, ""))[0] >= 10:
            ok = _probe(p["health"])
            _health[pid] = (now, "" if ok is None else "healthy" if ok else "unhealthy")
    return compute(s)


META = "_meta"      # runtime.json entry for the board itself (not a program)


def _boot_id():
    try:
        return open("/proc/sys/kernel/random/boot_id").read().strip()
    except OSError:
        return ""


def note_dirs(s=None):
    """Remember the folder each running terminal is in, so it reopens there after a reboot."""
    s = s or B.load_board() or {}
    sess = _sessions() or {}
    for p in B.programs(s):
        if (p.get("cmd") or "").strip() or PREFIX + p["id"] not in sess or sess[PREFIX + p["id"]]["dead"]:
            continue
        try:
            path = L.tmux("display-message", "-p", "-t", "=" + PREFIX + p["id"] + ":", "#{pane_current_path}").stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            continue
        if path and os.path.isdir(path) and _load().get(p["id"], {}).get("lastdir") != path:
            _update(p["id"], lastdir=path)


def restore_after_boot():
    """After the computer restarts, start again the programs that were on when it went down: terminals in the folder
    they were last in. Runs once per boot; the first time it only remembers this boot."""
    boot = _boot_id()
    if not boot:
        return []
    with _lock:
        rt = _load()
        before = (rt.get(META) or {}).get("boot")
        rt.setdefault(META, {})["boot"] = boot
        _save(rt)
    if not before or before == boot:
        return []
    s = B.load_board() or {}
    sess = _sessions() or {}
    done = []
    for p in B.programs(s):
        r = rt.get(p["id"]) or {}
        if not r.get("want") or r.get("dead") or PREFIX + p["id"] in sess:
            continue
        last = r.get("lastdir") if not (p.get("cmd") or "").strip() else None
        try:
            start(p["id"], cwd=last if last and os.path.isdir(last) else None)
            done.append(p["id"])
        except B.BoardError as err:
            print("restore after reboot:", p["id"], err, flush=True)
    if done:
        print(f"Restored {len(done)} program(s) after the reboot.", flush=True)
    return done


def watch():
    try:
        restore_after_boot()
    except Exception as e:
        print("restore after reboot:", e, flush=True)
    tick = 0
    while True:
        tick += 1
        if tick % 5 == 0:
            try:
                note_dirs()
            except Exception as e:
                print("terminal folders:", e, flush=True)
        try:
            poll()
        except Exception as e:  # keep watching whatever happens
            print("process watcher:", e, flush=True)
        time.sleep(3)
