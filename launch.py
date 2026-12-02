"""Starting, watching and typing into the agents' Claude Code processes.

Linked agents run interactive Claude Code inside tmux (its own server, `tmux -L agentboard`), so the board
can type into them and see when they wait for an answer. Used by server.py and bin/board.
"""
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

import boardlib as B
import hooklib as H
import skilllib as SK

SOCK = "agentboard"
BOARD_URL = "http://127.0.0.1:8766"  # the server sets its real address at start
PASTES = B.HOME / "data" / "pastes"
CLAUDE_JSON = Path.home() / ".claude.json"
_live = {"t": 0.0, "data": []}


def live_sessions():
    if time.time() - _live["t"] < 8:
        return _live["data"]
    try:
        out = subprocess.run(["claude", "agents", "--json"], capture_output=True, text=True, timeout=20).stdout
        data = json.loads(out or "[]")
    except Exception:
        data = _live["data"]
    _live.update(t=time.time(), data=data)
    return data


def live_ids():
    return {x.get("sessionId"): x for x in live_sessions()}


AUTOCOMPACT_RE = re.compile(r"^(auto|\d{3,4}[kK]|1[mM])$")
AGENT_NAME_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def split_list(text):
    return [x.strip() for x in re.split(r"[\n,]+", text or "") if x.strip()]


def paste_dir(aid):
    if not B.ID_RE.match(aid or ""):
        raise B.BoardError("Unknown agent.")
    d = PASTES / aid
    d.mkdir(parents=True, exist_ok=True)
    return d


def agent_args(s, aid):
    """Interactive Claude Code command line for an agent, built from its options."""
    n = B.nodes(s)[aid]
    o = n.get("opts") or {}
    model, _ = B.resolve(s, aid, "model")
    mode, _ = B.resolve(s, aid, "mode")
    effort, _ = B.resolve(s, aid, "effort")
    lean = o.get("lean", True)
    settings = dict(B.guard_settings())
    settings["hooks"] = H.settings(BOARD_URL)       # turn, question and streaming events for the board
    settings["showThinkingSummaries"] = True       # keep the thinking text in the session file (display only)
    if lean:
        settings.update(B.LEAN_SETTINGS)
    args = [shutil.which("claude") or "claude",
            "--model", B.MODEL_IDS.get(model, "claude-opus-5-5"),
            "--permission-mode", B.MODE_FLAGS.get(mode, "manual"),
            "--settings", json.dumps(settings),
            "--append-system-prompt", B.render_coord(s, aid),
            "--add-dir", str(paste_dir(aid))]
    if lean:
        # No global MCP servers, and none of the human's user-level skills, plugins or CLAUDE.md: about 9k tokens
        # less at every start. MCP servers can still be added with the MCP config option.
        args += ["--strict-mcp-config", "--setting-sources", "project,local"]
    skill_dir = SK.prepare_agent(s, aid)
    if skill_dir:
        args += ["--add-dir", str(skill_dir)]
    if effort in B.EFFORTS:
        args += ["--effort", effort]
    fb = o.get("fallback")
    if fb in B.MODEL_IDS and fb != model:
        args += ["--fallback-model", B.MODEL_IDS[fb]]
    ac = (o.get("autocompact") or "").strip()
    if ac and AUTOCOMPACT_RE.match(ac):
        args += ["--autocompact", ac.lower()]
    if o.get("agent") and AGENT_NAME_RE.match(o["agent"]):
        args += ["--agent", o["agent"]]
    if (o.get("mcpConfig") or "").strip():
        args += ["--mcp-config", os.path.expanduser(o["mcpConfig"].strip())]
    if o.get("restricted"):
        args += ["--restricted"]
    if o.get("chrome"):
        args += ["--chrome"]
    for d in split_list(o.get("addDirs")):
        args += ["--add-dir", os.path.expanduser(d)]
    args += ["--allowed-tools", (f"Bash({B.CLI}:*) " + (o.get("allowedTools") or "")).strip()]
    if (o.get("disallowedTools") or "").strip():
        args += ["--disallowed-tools", o["disallowedTools"].strip()]
    if o.get("remoteControl"):
        args += ["--remote-control", n.get("name") or aid]
    if resumable(n.get("sessionId")):
        args += ["--resume", n["sessionId"]]
    else:
        args += ["--name", n.get("name") or aid]
        if o.get("worktree"):
            args += ["--worktree"]
    return args


def resumable(sid):
    """True when Claude Code has a conversation saved under this id. A session that never got a message has none."""
    return bool(sid and SID_RE.match(sid) and any(B.PROJECTS.glob(f"*/{sid}.jsonl")))


def agent_cwd(n):
    cwd = os.path.expanduser(n.get("cwd") or "")
    if not cwd:
        raise B.BoardError("Set a project folder for this agent first.")
    if not os.path.isdir(cwd):
        raise B.BoardError(f"The project folder doesn't exist or isn't mounted: {cwd}")
    return cwd


def board_agent(aid):
    s = B.load_board()
    if not s or B.nodes(s).get(aid, {}).get("type") != "agent":
        raise B.BoardError("That agent isn't on the saved board yet.")
    return s, B.nodes(s)[aid]


# ---------- folders ----------
def trusted(path):
    """True when Claude Code's trust prompt was accepted for this folder or a folder above it."""
    try:
        projects = json.loads(CLAUDE_JSON.read_text()).get("projects") or {}
    except (OSError, ValueError):
        return False
    p = Path(path)
    for d in [p, *p.parents]:
        if (projects.get(str(d)) or {}).get("hasTrustDialogAccepted"):
            return True
    return False


def tmux(*args, sock=SOCK, **kw):
    cmd = ["tmux"] + (["-L", sock] if sock else []) + list(args)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=15, **kw)


def panes(sock):
    """pane pid -> (target, dead) for every pane on one tmux server."""
    try:
        out = tmux("list-panes", "-a", "-F", "#{pane_pid}\t#{session_name}\t#{pane_id}\t#{pane_dead}\t#{pane_dead_status}", sock=sock).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    res = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 4 and parts[0].isdigit():
            st = parts[4] if len(parts) > 4 and parts[4].lstrip("-").isdigit() else None
            res[int(parts[0])] = {"session": parts[1], "pane": parts[2], "dead": parts[3] == "1", "sock": sock,
                                  "pid": int(parts[0]), "status": int(st) if st is not None else None}
    return res


def board_procs():
    """Agent id -> pane info for the board's own tmux sessions. Exited ones are cleaned up."""
    res = {}
    for info in panes(SOCK).values():
        if not info["session"].startswith("board-"):
            continue
        if info["dead"]:
            import procs as P
            P.agent_died(info["session"][6:], info.get("status"), P._capture(info["session"], 120))
            tmux("kill-session", "-t", "=" + info["session"])
            continue
        res[info["session"][6:]] = info
    return res


def _ancestors(pid):
    seen = []
    while pid > 1 and len(seen) < 40:
        seen.append(pid)
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
            pid = int(stat.rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return seen


def pane_for_pid(pid, maps):
    for a in _ancestors(int(pid or 0)):
        for m in maps:
            if a in m:
                return m[a]
    return None


def live_with_panes():
    data = [dict(x) for x in live_sessions()]
    maps = [panes(SOCK), panes(None)]
    for x in data:
        p = pane_for_pid(x.get("pid"), maps)
        x["typable"] = bool(p and not p["dead"])
        if p and p["sock"] == SOCK and p["session"].startswith("board-"):
            x["boardAgent"] = p["session"][6:]
    return data


def target_for(aid, n):
    """Where text for this agent can be typed: its board session, or a tmux pane that runs its session."""
    procs = board_procs()
    if aid in procs:
        return procs[aid]
    sid = n.get("sessionId")
    live = live_ids().get(sid) if sid else None
    if live:
        p = pane_for_pid(live.get("pid"), [panes(SOCK), panes(None)])
        if p and not p["dead"]:
            return p
        raise B.BoardError("This session is open in a terminal the board can't type into. "
                           "Type there, or close it and press Link.")
    return None


def pane_input(target):
    """What sits in Claude Code's input box (between the last two rules), or None when the box isn't showing."""
    try:
        out = tmux("capture-pane", "-p", "-J", "-t", target["pane"], sock=target["sock"]).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = out.rstrip("\n").split("\n")
    rules = [i for i, line in enumerate(lines) if line.strip().startswith("─") and line.count("─") >= 10]
    if len(rules) < 2:
        return None
    body = " ".join(x.strip() for x in lines[rules[-2] + 1:rules[-1]]).strip()
    return body[1:].strip() if body.startswith("❯") else body


def paste(target, text, enter):
    before = pane_input(target) if enter else None
    buf = "board" + secrets.token_hex(4)
    tmux("load-buffer", "-b", buf, "-", sock=target["sock"], input=text)
    tmux("paste-buffer", "-p", "-d", "-b", buf, "-t", target["pane"], sock=target["sock"])
    if enter:
        time.sleep(0.5)
        tmux("send-keys", "-t", target["pane"], "Enter", sock=target["sock"])
        if before != "":
            return      # the box had the human's own typing in it (or isn't showing): don't press Enter on their text
        # Claude Code sometimes swallows that Enter (busy redrawing, a notice popping up): the text then just sits in
        # the box. Look, and press Enter again while our text is still there.
        head = " ".join(text.split())[:24]
        for _ in range(3):
            time.sleep(0.8)
            now = pane_input(target)
            if not now or not (head[:12] in now or "[Pasted text" in now):
                return
            tmux("send-keys", "-t", target["pane"], "Enter", sock=target["sock"])


# ---------- the agent-board skill ----------
SKILL_NAME = "agent-board"
SKILL_FILE = Path.home() / ".claude" / "skills" / SKILL_NAME / "SKILL.md"
SID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

_skills_told = set()


def with_skill(sid, text, aid=None):
    """Put the skill in front of the first message the board types into a session, so it loads once.
    Also remind the agent, once per session, of board skills it hasn't loaded yet."""
    if not text.strip() or text.lstrip().startswith("/"):
        return text
    if aid and sid and sid not in _skills_told:
        try:
            s = B.load_board() or {}
            missing = [x for x in sorted(SK.agent_skills(s, aid)) if x != SKILL_NAME and x not in SK.loaded_in(sid)]
        except Exception:
            missing = []
        _skills_told.add(sid)
        if missing:
            text += "\n\n[board] Before you go on, load your board skills with the Skill tool: " + ", ".join(missing) + "."
    return text


# ---------- agent keys of running processes ----------
def has_key(aid, info):
    """Whether the process the board runs for this agent holds its current key."""
    try:
        env = Path(f"/proc/{info['pid']}/environ").read_bytes().split(b"\0")
    except (OSError, KeyError):
        return True  # can't tell; don't nag
    token = next((e[len(b"BOARD_AGENT_TOKEN="):].decode() for e in env if e.startswith(b"BOARD_AGENT_TOKEN=")), "")
    return bool(token) and B.agent_for_token(token) == aid


def keyless():
    """Agents running in the board's terminals that were started without a working key."""
    return sorted(aid for aid, info in board_procs().items() if not has_key(aid, info))


def restart_agent(aid):
    """Stop the agent's process and start it again, keeping the conversation. It gets a new key."""
    if aid in board_procs():
        unlink_agent(aid)
        time.sleep(0.5)
    return link_agent(aid).replace("Linked.", "Restarted.")


def wait_ready(target, timeout=30):
    """Wait until Claude Code shows its input prompt."""
    end = time.time() + timeout
    while time.time() < end:
        out = tmux("capture-pane", "-p", "-t", target["pane"], sock=target["sock"]).stdout
        if any(line.lstrip().startswith("❯") for line in out.splitlines()):
            return True
        time.sleep(0.4)
    return False


def link_agent(aid, prompt=None):
    """Start the agent's Claude Code in a hidden terminal (tmux) so the board can type into it."""
    s, n = board_agent(aid)
    if aid in board_procs():
        return "Already linked."
    sid = n.get("sessionId")
    if sid and sid in live_ids():
        return "Linked to the session that's already open."
    cwd = agent_cwd(n)
    if not trusted(cwd):
        raise B.BoardError("Claude Code hasn't been allowed to work in this folder yet. "
                           "Open a terminal there once and accept the prompt (Properties shows a button).")
    B.write_coords(s)
    args = agent_args(s, aid)
    if not resumable(sid):
        sid = sid or str(uuid.uuid4())
        args += ["--session-id", sid]

        def remember(s2):
            n2 = B.nodes(s2).get(aid)
            if n2 is not None and not n2.get("sessionId"):
                n2["sessionId"] = sid
        B.update_board(remember)
    if prompt and prompt.strip():
        args.append(with_skill(sid, prompt, aid))
    name = "board-" + aid
    token = B.issue_token(aid)
    import procs as P
    cols, rows = P._size(aid)
    rows += P._chrome.get(aid, 5)
    P._applied.pop(name, None)
    p = tmux("new-session", "-d", "-s", name, "-x", str(cols), "-y", str(rows), "-c", cwd,
             "-e", f"BOARD_AGENT={aid}", "-e", f"BOARD_AGENT_TOKEN={token}", "-e", f"BOARD_URL={BOARD_URL}",
             "--", *args)
    if p.returncode != 0:
        B.revoke_token(aid)
        raise B.BoardError("Could not start the hidden terminal: " + (p.stderr.strip() or "tmux failed"))
    tmux("set-option", "-t", "=" + name, "remain-on-exit", "on")
    tmux("set-option", "-g", "status", "off")
    tmux("set-option", "-g", "mouse", "on")
    time.sleep(1.5)
    info = board_procs().get(aid)
    if not info:
        raise B.BoardError("Claude Code exited right after starting. Open the terminal to see why.")
    _live["t"] = 0
    import procs as P
    P.agent_started(aid)
    return "Linked. Claude Code is running in the background."


def compact_agent(aid):
    """Have Claude Code summarize the agent's conversation so far to free its context (/compact)."""
    s, n = board_agent(aid)
    if not n.get("sessionId"):
        raise B.BoardError("This agent has no conversation to compact yet.")
    target = target_for(aid, n)
    if not target:
        return link_agent(aid, prompt="/compact").replace("Linked.", "Started it to compact.")
    if pane_prompt(target):
        raise B.BoardError(f"{n.get('name') or 'This agent'} is waiting for an answer. Answer it first.")
    paste(target, "/compact", enter=True)
    _live["t"] = 0
    return "Compacting. Claude Code summarizes the conversation and keeps going from the summary."


def clear_agent(aid, resume=None):
    """Start the agent over with an empty context. Its properties stay; the old conversation is kept on disk.
    `resume` is typed in as the first message of the new session (the task is not repeated)."""
    s, n = board_agent(aid)
    old = n.get("sessionId")
    if not old:
        raise B.BoardError("This agent has no conversation to clear.")
    if old in live_ids() and aid not in board_procs():
        raise B.BoardError("This session is open in another terminal. Close it there first.")
    running = aid in board_procs()
    if running:
        unlink_agent(aid)
        time.sleep(0.5)

    def forget(s2):
        n2 = B.nodes(s2).get(aid)
        if n2 is not None and n2.get("sessionId") == old:
            n2["pastSessions"] = ([old] + [x for x in n2.get("pastSessions") or [] if x != old])[:30]
            n2["sessionId"] = ""
    B.update_board(forget)
    if running:
        link_agent(aid, prompt=resume)
        return "Cleared. It's running again with an empty context and the same settings."
    return "Cleared. Its next start begins with an empty context and the same settings."


def unlink_agent(aid):
    if aid not in board_procs():
        raise B.BoardError("This agent has no background process to stop.")
    import procs as P
    P.agent_stopped(aid)
    tmux("kill-session", "-t", "=board-" + aid)
    B.revoke_token(aid)
    H.forget(aid)
    _live["t"] = 0
    return "Stopped. The conversation is kept."


def send_to_agent(aid, text):
    if not text.strip():
        raise B.BoardError("The message is empty.")
    s, n = board_agent(aid)
    target = target_for(aid, n)
    if target:
        if pane_prompt(target):
            # Typing now would land in the question, and Enter could answer it.
            raise B.BoardError(f"{n.get('name') or 'This agent'} is waiting for your answer to a question. "
                               "Answer it in the Chat tab first.")
        paste(target, with_skill(n.get("sessionId"), text, aid), enter=True)
        return "Sent."
    return link_agent(aid, prompt=text).replace("Linked.", "Linked and sent.")


# ---------- questions Claude Code asks (permission prompts and other choices) ----------
OPT_RE = re.compile(r"^\s*(❯\s*)?(\d+)\.\s+(.*\S)\s*$")
FORM_HEAD = re.compile(r"^\s*[☐☒✔✓■□]\s")      # a Claude Code question's header tab, like "☐ IPS"
PREVIEW_RE = re.compile(r"\s*[│┌└├┐┘┤╭╮╰╯]")   # where a preview box beside the answers starts


def trust_prompt(tail):
    """Claude Code's "do you trust this folder?" dialog: its two answers aren't numbered, so they're picked with the arrow keys."""
    text = "\n".join(tail)
    if "Yes, I trust this folder" not in text or "Enter to confirm" not in text:
        return None
    opts, cur = [], 0
    for line in tail:
        m = re.match(r"^\s*(❯\s*)?(Yes, I trust this folder|No, exit)\s*$", line)
        if m:
            if m.group(1):
                cur = len(opts)
            opts.append({"n": len(opts) + 1, "label": m.group(2)})
    if len(opts) < 2:
        return None
    ask = next((ln.strip() for ln in tail if "Quick safety check" in ln), "Do you trust this folder?")
    where = next((nx.strip() for i, ln in enumerate(tail) if "Accessing workspace" in ln for nx in tail[i + 1:i + 4] if nx.strip()), "")
    return {"text": (ask + ("\n" + where if where else "")), "options": opts, "menu": True, "cur": cur}


FOOT_ENTER = re.compile(r"\bEnter to (\w+(?: \w+)?)", re.I)
FOOT_ESC = re.compile(r"\bEsc to (\w+(?: \w+)?)", re.I)


def dialog_prompt(tail):
    """Any other full-screen dialog Claude Code opens (setup offers, pickers): it ends with a footer like
    "Enter to continue · Esc to cancel". The board can't know its choices, so it offers those two keys."""
    lines = [ln for ln in tail if ln.strip()]
    foot = next((i for i in range(len(lines) - 1, max(-1, len(lines) - 3), -1)
                 if FOOT_ENTER.search(lines[i]) and FOOT_ESC.search(lines[i])), None)
    if foot is None:
        return None
    body = []
    for ln in reversed(lines[:foot]):
        if re.match(r"^\s*([▔─━═]{8,})", ln):
            break
        body.append(ln.strip().lstrip("│").strip())
    body.reverse()
    go, back = FOOT_ENTER.search(lines[foot]).group(1), FOOT_ESC.search(lines[foot]).group(1)
    # In a form, Enter only works on its "Continue" row: walk the cursor there first.
    enter = ["Enter"]
    rows = [re.sub(r"^\s*❯\s*", "", ln).strip() for ln in lines[:foot]]
    cur = next((i for i in range(foot - 1, -1, -1) if lines[i].lstrip().startswith("❯")), None)
    target = next((i for i in range(foot - 1, -1, -1) if rows[i].lower() == go.lower()), None)
    if cur is not None and target is not None and target != cur:
        enter = ["Down" if target > cur else "Up"] * abs(target - cur) + ["Enter"]
    return {"text": "\n".join(body[-16:]) + "\n\n(To change the settings in it, open the agent in a terminal from its details.)",
            "options": [{"n": 1, "label": go[:1].upper() + go[1:] + " (Enter)"}, {"n": 2, "label": back[:1].upper() + back[1:] + " (Esc)"}],
            "keys": {"1": enter, "2": ["Escape"]}}


def pane_prompt(target):
    """The question Claude Code shows in this pane, with its numbered answers, or None."""
    try:
        out = tmux("capture-pane", "-p", "-J", "-t", target["pane"], sock=target["sock"]).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    tail = out.rstrip("\n").split("\n")[-95:]
    chosen = [i for i, line in enumerate(tail) if (m := OPT_RE.match(line)) and m.group(1)]
    if not chosen:
        return trust_prompt(tail) or dialog_prompt(tail)
    # The block of lines around the highlighted answer. A long answer wraps onto indented lines that belong to it.
    lo = hi = chosen[-1]
    stop = re.compile(r"^\s*(─{8,}|╌{8,}|Esc to )")
    while lo > 0 and tail[lo - 1].strip() and not stop.match(tail[lo - 1]):
        lo -= 1
    while hi + 1 < len(tail) and tail[hi + 1].strip() and not stop.match(tail[hi + 1]):
        hi += 1
    block = tail[lo:hi + 1]
    first = next(k for k, line in enumerate(block) if OPT_RE.match(line))
    # A question with previews shows them in a box beside the answers: only the left column is the answer.
    preview = any(PREVIEW_RE.search(line) for line in block[first:])
    left = (lambda t: PREVIEW_RE.split(t, 1)[0].rstrip()) if preview else (lambda t: t)
    options, cur = [], 0
    for line in block[first:]:
        if m := OPT_RE.match(left(line)):
            options.append({"n": int(m.group(2)), "label": m.group(3)})
            if m.group(1):
                cur = len(options) - 1
        elif (more := left(line).strip()):
            options[-1]["label"] += " " + more
    start = lo + first
    if len(options) < 2:
        return None
    text = []
    for line in reversed(tail[:start]):
        if re.match(r"^\s*─{8,}", line):
            break
        if re.match(r"^\s*╌{8,}", line) or not line.strip():
            continue
        text.append(line.strip().lstrip("│").strip())
    text.reverse()
    out = {"text": "\n".join(text[-16:]), "options": options, "cur": cur}
    # Claude Code's own questions (AskUserQuestion) start with a checkbox header and end with a row to type your
    # own answer into: "Type something." until something is typed, then that text.
    # Questions with previews have no such row.
    form = bool(text and FORM_HEAD.match(text[0]))
    if form:        # number keys would be typed into the own-answer row when it has the cursor: use the arrows
        out["menu"] = True
    if (form and not preview) or options[-1]["label"].startswith("Type something"):
        options[-1]["free"] = True
        if options[-1]["label"].startswith("Type something"):
            options[-1]["label"] = "Type something"
    if preview:     # answered with arrow keys, then Enter
        out.update(menu=True)
    return out


def board_prompts():
    return {aid: p for aid, info in board_procs().items() if (p := pane_prompt(info))}


def pane_queued(target):
    """Messages typed while Claude Code was busy and still waiting their turn."""
    try:
        out = tmux("capture-pane", "-p", "-J", "-t", target["pane"], sock=target["sock"]).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    lines = out.rstrip("\n").split("\n")
    hint = [i for i, line in enumerate(lines) if "to send now" in line]
    if not hint:
        return []
    msgs, i = [], hint[-1] - 1
    while i >= 0 and lines[i].strip():
        line = lines[i].rstrip()
        if line.lstrip().startswith("❯"):
            msgs.append(line.lstrip()[1:].strip())
        elif msgs or not line.startswith("  "):
            break
        i -= 1
    return list(reversed(msgs))


MODE_LINES = [("auto mode on", "auto"), ("manual mode on", "ask"), ("accept edits on", "edit"),
              ("plan mode on", "read"), ("bypass permissions on", "deny"), ("don't ask on", "deny")]


def pane_mode(target):
    """The permission mode Claude Code is in right now, from its status line: it changes when the human picks
    'switch to auto mode' or presses Shift+Tab in the terminal. None when the line isn't showing."""
    try:
        out = tmux("capture-pane", "-p", "-t", target["pane"], sock=target["sock"]).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in reversed([x for x in out.rstrip().split("\n") if x.strip()][-4:]):
        low = line.lower()
        for text, mode in MODE_LINES:
            if text in low:
                return mode
    return None


_mode_hold = {}     # agent id -> time until which the board doesn't copy the live mode into the saved setting


def set_live_mode(aid, mode):
    """Switch a running agent's permission mode with Shift+Tab, which cycles ask, edits, plan, auto. Nothing is saved
    by Claude Code when it changes this way."""
    if mode not in ("ask", "edit", "read", "auto"):
        raise B.BoardError("Claude Code can't switch to that mode while it runs. It applies at the next start.")
    s, n = board_agent(aid)
    target = board_procs().get(aid)
    if not target:
        return None
    if pane_prompt(target):
        raise B.BoardError("Answer its question first, then change the mode.")
    _mode_hold[aid] = time.time() + 10
    for _ in range(6):
        if pane_mode(target) == mode:
            return f"{n.get('name') or aid} is in {B.MODE_NAMES.get(mode, mode).lower()} now."
        tmux("send-keys", "-t", target["pane"], "BTab", sock=target["sock"])
        time.sleep(0.5)
    if pane_mode(target) == mode:
        return f"{n.get('name') or aid} is in {B.MODE_NAMES.get(mode, mode).lower()} now."
    raise B.BoardError(f"Claude Code didn't reach that mode (it is in {pane_mode(target) or 'an unknown mode'}). "
                       "Auto mode needs to be available for this account. The setting applies at the next start.")


def board_modes():
    return {aid: m for aid, info in board_procs().items() if (m := pane_mode(info))}


def board_queued():
    return {aid: q for aid, info in board_procs().items() if (q := pane_queued(info))}


def send_now(aid):
    s, n = board_agent(aid)
    target = target_for(aid, n)
    if not target or not pane_queued(target):
        raise B.BoardError("Nothing is waiting to be sent.")
    if pane_prompt(target):
        raise B.BoardError("Answer the agent's question first.")
    # Claude Code's own shortcut: stop the current step and send the queued message now.
    tmux("send-keys", "-t", target["pane"], "C-x", "C-s", sock=target["sock"])
    return "Sent now. The agent stopped its current step to read it."


def answer_prompt(aid, number, note=""):
    s, n = board_agent(aid)
    target = target_for(aid, n)
    p = pane_prompt(target) if target else None
    if not p:
        raise B.BoardError("There's no question waiting any more.")
    if not isinstance(number, int) or number not in [o["n"] for o in p["options"]] or not 1 <= number <= 9:
        raise B.BoardError("That answer isn't one of the choices.")
    opt = next(o for o in p["options"] if o["n"] == number)
    if opt.get("free"):     # the row to type your own answer into: the note is the answer
        answer = " ".join((note or "").split())
        if not answer:
            raise B.BoardError("Write your answer in the note box, then pick “Type something”.")
        move = len(p["options"]) - 1 - p.get("cur", 0)
        keys = ["Down" if move > 0 else "Up"] * abs(move)
        if keys:
            tmux("send-keys", "-t", target["pane"], *keys, sock=target["sock"])
            time.sleep(0.2)
        # Clear whatever is typed there already, then type the answer and send it.
        if opt["label"] != "Type something":
            tmux("send-keys", "-t", target["pane"], "End", sock=target["sock"])
            tmux("send-keys", "-t", target["pane"], *["BSpace"] * (len(opt["label"]) + 4), sock=target["sock"])
        tmux("send-keys", "-t", target["pane"], "-l", answer, sock=target["sock"])
        time.sleep(0.3)
        tmux("send-keys", "-t", target["pane"], "Enter", sock=target["sock"])
        _live["t"] = 0
        return "Answered with your note."
    if p.get("keys"):       # a dialog the board only knows the footer keys of
        tmux("send-keys", "-t", target["pane"], *p["keys"][str(number)], sock=target["sock"])
    elif p.get("menu"):     # arrow keys, then Enter
        move = number - 1 - p.get("cur", 0)
        keys = ["Down" if move > 0 else "Up"] * abs(move) + ["Enter"]
        tmux("send-keys", "-t", target["pane"], *keys, sock=target["sock"])
    else:
        tmux("send-keys", "-t", target["pane"], str(number), sock=target["sock"])
    _live["t"] = 0
    if note.strip():
        # After the question closes, pass on what the human wrote, as a normal message.
        # A form with several questions stays open until all are answered, so wait for it (up to 15 minutes).
        def later():
            for _ in range(3000):
                time.sleep(0.3)
                if not pane_prompt(target):
                    time.sleep(0.4)
                    paste(target, note.strip(), enter=True)
                    return
        threading.Thread(target=later, daemon=True).start()
        return "Answered. Your note is sent once the question closes."
    return "Answered."


def flush_for(me, mode, resume="", cancel=False):
    """Queue (or cancel) a deferred clear or compact of yourself."""
    import flushlib as F
    if cancel:
        return F.cancel(me)
    return F.request(me, mode, resume, by=me)


def skill_for(me, path, on):
    """Give or take a library skill from yourself."""
    s = B.load_board() or {}
    if me not in B.nodes(s):
        raise B.BoardError(f"{me} isn't on the board.")
    path = (path or "").strip().strip("/")
    if on:
        SK._path(path)  # must be in the library
    changed = {}

    def upd(s2):
        n2 = B.nodes(s2).get(me)
        if n2 is None:
            return
        lst = [x for x in n2.get("skills") or [] if x != path]
        if on:
            lst.append(path)
        changed["v"] = lst != (n2.get("skills") or [])
        n2["skills"] = lst
        n2["skillsOff"] = [x for x in n2.get("skillsOff") or [] if x != path]
    s = B.update_board(upd)
    B.write_coords(s)
    if not changed.get("v"):
        return f"No change: you {'already had' if on else 'did not have'} {path}."
    return f"{'Gave you' if on else 'Took from you'} {path}. It applies the next time you start."
