"""Shared logic for the agent board: board state, authority, coordination files and status.

Used by server.py (the web board) and bin/board (the command agents run).
"""
import fcntl
import hashlib
import hmac
import json
import os
import secrets
from contextlib import contextmanager
import re
from datetime import datetime
from pathlib import Path

HOME = Path(__file__).resolve().parent
DATA = HOME / "data" / "board.json"
COORD = HOME / "coord"
STATUS = COORD / "status"
CLI = HOME / "bin" / "board"
PROJECTS = Path.home() / ".claude" / "projects"
KEY_FILE = Path(os.environ.get("AGENT_BOARD_KEY_FILE") or Path.home() / ".config" / "agent-board" / "key")

MODEL_IDS = {"Opus 5.5": "claude-opus-5-5", "Sonnet 5.5": "claude-sonnet-5-5",
             "Haiku 5.5": "claude-haiku-5-5", "Fable 5.1": "claude-fable-5-1"}
MODE_FLAGS = {"ask": "manual", "edit": "acceptEdits", "auto": "auto", "read": "plan", "deny": "dontAsk"}
MODE_NAMES = {"ask": "Ask before changes", "edit": "Edit files freely", "auto": "Auto mode", "read": "Plan only",
              "deny": "Never ask (deny anything that would prompt)"}
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


class BoardError(Exception):
    pass


# ---------- state ----------
def load_board():
    try:
        return json.loads(DATA.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


@contextmanager
def board_lock():
    """One writer at a time across the server and the agents' board command."""
    DATA.parent.mkdir(parents=True, exist_ok=True)
    with open(DATA.parent / ".board.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def save_board(state):
    """Write the board with a revision number one above the saved one. Call inside board_lock()."""
    DATA.parent.mkdir(parents=True, exist_ok=True)
    cur = load_board() or {}
    state["rev"] = max(int(cur.get("rev") or 0), int(state.get("rev") or 0)) + 1
    tmp = DATA.with_name(DATA.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=1, ensure_ascii=False))
    os.replace(tmp, DATA)


def update_board(fn):
    """Load, change with fn(state), save. Returns the saved state."""
    with board_lock():
        s = load_board()
        if not s:
            raise BoardError("No board saved yet. Open the board once so it saves.")
        fn(s)
        save_board(s)
        return s


def nodes(s):
    return s.get("nodes") or {}


def children(s, pid):
    return [n for n in nodes(s).values() if n.get("parent") == pid]


def ancestors(s, nid):
    out, p = [], nodes(s)[nid].get("parent")
    while p and p in nodes(s):
        out.append(nodes(s)[p])
        p = nodes(s)[p].get("parent")
    return out


def name_of(s, nid):
    n = nodes(s).get(nid)
    return (n.get("name") or "Untitled") if n else nid


def resolve(s, nid, key):
    """Effective model or mode for a node, and where it came from."""
    n = nodes(s)[nid]
    v = n.get(key) if n.get("type") == "agent" else (n.get("preset") or {}).get(key)
    if v and v != "inherit":
        return v, None
    for a in ancestors(s, nid):
        v = (a.get("preset") or {}).get(key)
        if v and v != "inherit":
            return v, a.get("name")
    b = s.get("board") or {}
    defaults = {"model": b.get("defaultModel", "Opus 5.5"), "mode": b.get("defaultMode", "ask"),
                "effort": b.get("defaultEffort", "default")}
    return defaults[key], "board default"


def agents(s):
    return [n for n in nodes(s).values() if n.get("type") == "agent"]


def programs(s):
    return [n for n in nodes(s).values() if n.get("type") == "program"]


# ---------- agent keys ----------
# Each agent the board starts gets its own key for the agent API (in $BOARD_AGENT_TOKEN).
# Only a hash is stored, next to the human's key, in a folder agents may not read.
TOKENS = KEY_FILE.parent / "agents.json"


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _tokens():
    try:
        return json.loads(TOKENS.read_text())
    except (OSError, ValueError):
        return {}


def _save_tokens(data):
    TOKENS.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = TOKENS.with_name(TOKENS.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, TOKENS)


def issue_token(aid):
    """A new key for this agent. Any older key it had stops working."""
    _check_id(aid)
    token = secrets.token_urlsafe(32)
    with board_lock():
        data = _tokens()
        data[aid] = _hash(token)
        _save_tokens(data)
    return token


def revoke_token(aid):
    with board_lock():
        data = _tokens()
        if data.pop(aid, None):
            _save_tokens(data)


def agent_for_token(token):
    if not token or len(token) < 20:
        return None
    h = _hash(token)
    for aid, stored in _tokens().items():
        if hmac.compare_digest(stored, h):
            return aid
    return None


# ---------- coordination files ----------
def _where(s, nid):
    chain = [a.get("name") or "Untitled" for a in reversed(ancestors(s, nid))]
    return " › ".join(["Board"] + chain)


def render_coord(s, aid):
    """The text added to an agent's system prompt. Kept short: every agent pays for it on every turn."""
    n = nodes(s)[aid]
    model, _ = resolve(s, aid, "model")
    mode, _ = resolve(s, aid, "mode")
    effort, _ = resolve(s, aid, "effort")
    cli = str(CLI)
    L = [f"# Agent board: {n.get('name') or aid}",
         f"You are agent `{aid}` on the human's board ({(s.get('board') or {}).get('name') or 'board'}), "
         f"in {_where(s, aid)}. The human watches you there and sends you instructions; "
         "agents do not message each other.",
         f"- Model and access: {model}{', effort ' + effort if effort in EFFORTS else ''}, {MODE_NAMES.get(mode, mode)}",
         f"- Project folder: {n.get('cwd') or 'not set'}"]
    desc = [f"{a.get('name')}: {a.get('desc')}" for a in reversed(ancestors(s, aid)) if a.get("desc")]
    if desc:
        L.append("- Categories: " + "; ".join(desc))
    L += ["", "## Commands (run each as its own plain command: no pipes, variables or $(...), or it asks the human)",
          f"- `{cli} status \"text\"`: publish what you are doing or what you need. The human reads it on the board. Keep it current.",
          f"- `{cli} flush --clear|--compact [--then \"next step\"]`: free your context once your turn ends. "
          "A clear forgets everything except what `--then` says, so put the next step there; then end your turn.",
          f"- `{cli} usage`: your context size and spend."]

    L += ["", "Never edit the board's files or call its API with curl. Destructive or public actions need the human's approval.", ""]
    import skilllib
    sk = {k: v for k, v in skilllib.agent_skills(s, aid).items() if k != "agent-board"}
    if sk:
        L += ["## Skills from the board (load with the Skill tool when needed)"]
        for name, target in sorted(sk.items()):
            d = skilllib.describe(target)["desc"]
            L.append(f"- `{name}`" + (f": {d[:120]}" if d else ""))
        L.append("")
    extra = ((n.get("opts") or {}).get("appendPrompt") or "").strip()
    if extra:
        L += ["## Extra instructions from the human", extra, ""]
    return "\n".join(L)


def write_coords(s):
    COORD.mkdir(parents=True, exist_ok=True)
    keep = set()
    for a in agents(s):
        if not ID_RE.match(a.get("id", "")):
            continue
        path = COORD / f"{a['id']}.md"
        text = render_coord(s, a["id"])
        if not path.exists() or path.read_text() != text:
            path.write_text(text)
        keep.add(path.name)
    for p in COORD.glob("*.md"):
        if p.name not in keep:
            p.unlink()



def _check_id(x):
    if not ID_RE.match(x or ""):
        raise BoardError(f"Bad id: {x!r}")


# ---------- status ----------
def set_status(aid, text):
    _check_id(aid)
    STATUS.mkdir(parents=True, exist_ok=True)
    (STATUS / f"{aid}.md").write_text(f"Updated: {datetime.now().isoformat(timespec='seconds')}\n\n{text.strip()}\n")


def get_status(aid):
    _check_id(aid)
    p = STATUS / f"{aid}.md"
    return p.read_text() if p.exists() else None


def guard_settings():
    """Extra deny rules for agents launched by the board: no reading transcripts or keys, no editing the board."""
    deny = [f"Read(/{PROJECTS}/**)", f"Read(/{KEY_FILE.parent}/**)"]
    for d in (DATA.parent, COORD, HOME / "skills", HOME / "bin"):
        deny.append(f"Edit(/{d}/**)")
    return {"permissions": {"deny": deny},
            "statusLine": {"type": "command", "command": str(HOME / "bin" / "statusline")}}


# What the human's own settings.json carries that the terminal view depends on. Lean starts skip that file
# (--setting-sources project,local), so these are passed again.
LEAN_SETTINGS = {"tui": "fullscreen", "theme": "dark"}
