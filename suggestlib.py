"""What Claude Code's prompt suggests while you type: /commands (built in, yours, the project's, skills) and @files."""
import os
import re
from pathlib import Path

import boardlib as B
import skilllib as SK

BUILTIN = [
    ("add-dir", "Add a working directory"), ("agents", "Manage subagents"), ("btw", "Ask a side question without changing the conversation"),
    ("clear", "Start over with an empty context"), ("compact", "Summarize the conversation to free context"), ("config", "Open settings"),
    ("context", "Show what fills the context"), ("copy", "Copy the last reply"), ("cost", "Show token use and cost"),
    ("diff", "View the changes of this session"), ("doctor", "Check the Claude Code installation"), ("effort", "Set the reasoning effort"),
    ("exit", "Leave Claude Code"), ("export", "Export the conversation"), ("help", "Show help and commands"),
    ("hooks", "Show configured hooks"), ("init", "Create a CLAUDE.md for this project"), ("mcp", "Manage MCP servers"),
    ("memory", "Edit memory files"), ("model", "Switch the model"), ("permissions", "Manage allow and deny rules"),
    ("plan", "Enter plan mode"), ("pr-comments", "Get comments from a pull request"), ("rename", "Rename this session"),
    ("resume", "Resume another conversation"), ("review", "Review a pull request"), ("rewind", "Go back to an earlier point"),
    ("security-review", "Review the pending changes for security issues"), ("skills", "List available skills"),
    ("status", "Show version, model and account"), ("todos", "List the current todos"), ("usage", "Show plan usage"),
]
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".cache", ".next", "target"}


def _desc(path):
    try:
        text = Path(path).read_text(errors="replace")[:3000]
    except OSError:
        return ""
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            k, _, v = line.partition(":")
            if k.strip() == "description":
                return v.strip().strip("\"'")[:160]
    body = text[m.end():] if m else text
    return next((ln.strip().lstrip("# ")[:160] for ln in body.splitlines() if ln.strip()), "")


def _commands(folder, tag):
    out = []
    if not folder.is_dir():
        return out
    for p in sorted(folder.rglob("*.md")):
        rel = p.relative_to(folder).with_suffix("")
        out.append({"name": ":".join(rel.parts), "desc": _desc(p), "tag": tag})
    return out


def _skills(folder, tag):
    out = []
    if folder.is_dir():
        for p in sorted(folder.iterdir()):
            if SK.is_skill_dir(p):
                out.append({"name": p.name, "desc": SK.describe(p)["desc"], "tag": tag})
    return out


def slash(s, aid, cwd):
    n = B.nodes(s).get(aid) or {}
    lean = (n.get("opts") or {}).get("lean") is not False
    items = [{"name": a, "desc": b, "tag": "built in"} for a, b in BUILTIN]
    home = Path.home() / ".claude"
    if cwd:
        items += _commands(Path(cwd) / ".claude" / "commands", "project") + _skills(Path(cwd) / ".claude" / "skills", "project")
    if not lean:
        items += _commands(home / "commands", "yours") + _skills(home / "skills", "skill")
    items += [{"name": k, "desc": SK.describe(v)["desc"], "tag": "board skill"} for k, v in sorted(SK.agent_skills(s, aid).items())]
    seen, out = set(), []
    for it in items:
        if it["name"] not in seen:
            seen.add(it["name"])
            out.append(it)
    return out


def files(cwd, q, limit=40):
    """Files and folders under the agent's project folder for what comes after @."""
    root = os.path.realpath(os.path.expanduser(cwd))
    q = q.lstrip("/") if not q.startswith("~") else q
    if "/" in q:
        d, _, tail = q.rpartition("/")
        base = os.path.realpath(os.path.join(root, d))
        if base != root and not base.startswith(root + os.sep):
            return []
        try:
            names = sorted(os.listdir(base), key=lambda x: (not os.path.isdir(os.path.join(base, x)), x.lower()))
        except OSError:
            return []
        out = []
        for x in names:
            if x.lower().startswith(tail.lower()) and (tail.startswith(".") or not x.startswith(".")) and x not in SKIP:
                full = os.path.join(base, x)
                out.append(os.path.relpath(full, root) + ("/" if os.path.isdir(full) else ""))
            if len(out) >= limit:
                break
        return out
    low = q.lower()
    hits, seen = [], 0
    for dirpath, dirs, fs in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x not in SKIP and not x.startswith("."))
        depth = os.path.relpath(dirpath, root).count(os.sep) + (0 if dirpath == root else 1)
        if depth > 5:
            dirs[:] = []
        for x in dirs + sorted(fs):
            if x.startswith("."):
                continue
            seen += 1
            pos = x.lower().find(low) if low else 0
            if pos >= 0:
                full = os.path.join(dirpath, x)
                hits.append((pos, depth, os.path.relpath(full, root) + ("/" if os.path.isdir(full) else "")))
        if seen > 20000:
            break
    hits.sort(key=lambda h: (h[0], h[1], h[2].lower()))
    return [h[2] for h in hits[:limit]]
