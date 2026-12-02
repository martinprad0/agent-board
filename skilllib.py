"""The board's skill library: a folder of symlinks to Claude Code skills, grouped in subfolders.

Agents and categories on the board list library paths in their "skills" field. When the board starts an
agent, its skills (its own plus its categories', minus the ones turned off) are linked into a folder of
its own that Claude Code reads through --add-dir, and the agent is told to load them.
"""
import json
import os
import re
from pathlib import Path

import boardlib as B

LIB = B.HOME / "skills"
META = B.HOME / "data" / "skills.json"
AGENT_DIRS = B.HOME / "data" / "agent-skills"
NAME_RE = re.compile(r"^[^/\0]{1,80}$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
LOAD_RE = re.compile(r"Base directory for this skill: (\S+?)(?:\\n|\"|\s|$)")
CMD_RE = re.compile(r"<command-name>/([A-Za-z0-9_.:-]+)</command-name>")
_loaded_cache = {}


# ---------- paths ----------
def _lib():
    LIB.mkdir(parents=True, exist_ok=True)
    return LIB


def _path(rel, must_exist=True):
    """Library path for a relative path like "web/deploy". Never leaves the library."""
    rel = (rel or "").strip().strip("/")
    parts = [p for p in rel.split("/") if p]
    if any(p in (".", "..") or not NAME_RE.match(p) for p in parts):
        raise B.BoardError("That isn't a path in the skill library.")
    p = _lib().joinpath(*parts) if parts else _lib()
    root = os.path.realpath(_lib())
    if not os.path.realpath(p.parent if parts else p).startswith(root):
        raise B.BoardError("That isn't a path in the skill library.")
    if must_exist and not (p.is_symlink() or p.exists()):
        raise B.BoardError("That skill or folder isn't in the library anymore.")
    return p


def _rel(p):
    return str(Path(p).relative_to(_lib()))


def _folder(rel):
    p = _path(rel)
    if p.is_symlink() or not p.is_dir():
        raise B.BoardError("That isn't a skill folder.")
    return p


def _free_name(folder, name):
    name = name.strip().replace("/", "-") or "Untitled"
    out, i = name, 2
    while (folder / out).exists() or (folder / out).is_symlink():
        out, i = f"{name} {i}", i + 1
    return out


def is_skill_dir(p):
    return (Path(p) / "SKILL.md").is_file()


def describe(target):
    """Name and description from a skill's SKILL.md front matter."""
    out = {"name": Path(target).name, "desc": ""}
    try:
        text = (Path(target) / "SKILL.md").read_text(errors="replace")[:4000]
    except OSError:
        return out
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            k, _, v = line.partition(":")
            if k.strip() == "description":
                out["desc"] = v.strip().strip('"\'')[:300]
    return out


# ---------- colors ----------
def _meta():
    try:
        return json.loads(META.read_text())
    except (OSError, ValueError):
        return {"colors": {}}


def _save_meta(m):
    META.parent.mkdir(parents=True, exist_ok=True)
    tmp = META.with_name(META.name + ".tmp")
    tmp.write_text(json.dumps(m, indent=1))
    os.replace(tmp, META)


def globals_():
    """Library paths every agent on the board gets."""
    return [g for g in (_meta().get("global") or []) if isinstance(g, str)]


def set_global(rel, on):
    rel = (rel or "").strip("/")
    _path(rel)
    m = _meta()
    g = [x for x in (m.get("global") or []) if x != rel]
    if on:
        g.append(rel)
    m["global"] = g
    _save_meta(m)


def set_color(rel, color):
    _path(rel)
    m = _meta()
    if color and HEX_RE.match(color):
        m.setdefault("colors", {})[rel.strip("/")] = color.lower()
    else:
        m.setdefault("colors", {}).pop(rel.strip("/"), None)
    _save_meta(m)


# ---------- listing ----------
def tree():
    meta = _meta()
    colors = meta.get("colors") or {}
    glob = set(meta.get("global") or [])

    def walk(folder):
        items = []
        for e in sorted(folder.iterdir(), key=lambda x: (not (x.is_dir() and not x.is_symlink()), x.name.lower())):
            if e.name.startswith("."):
                continue
            rel = _rel(e)
            if e.is_symlink():
                target = os.path.realpath(e)
                d = describe(target)
                items.append({"path": rel, "name": e.name, "kind": "skill", "target": target, "desc": d["desc"],
                              "ok": is_skill_dir(target), "color": colors.get(rel, ""), "global": rel in glob})
            elif e.is_dir():
                items.append({"path": rel, "name": e.name, "kind": "folder", "color": colors.get(rel, ""),
                              "global": rel in glob, "children": walk(e)})
        return items
    return walk(_lib())


def expand(paths):
    """Skill name -> skill folder for library paths (folders count as every skill inside them)."""
    out = {}

    def add(p):
        if p.is_symlink():
            t = os.path.realpath(p)
            if is_skill_dir(t):
                out.setdefault(p.name, t)
        elif p.is_dir():
            for c in sorted(p.iterdir()):
                add(c)
    for rel in paths:
        try:
            add(_path(rel))
        except B.BoardError:
            pass
    return out


def effective(s, aid):
    """Library paths an agent gets: its own, its categories' and the global ones, minus the ones turned off for it."""
    n = B.nodes(s).get(aid) or {}
    off = set(n.get("skillsOff") or [])
    out = []
    for rel in [r for src in [n] + B.ancestors(s, aid) for r in src.get("skills") or []] + globals_():
        if rel not in off and rel not in out:
            out.append(rel)
    return out


def agent_skills(s, aid):
    return expand(effective(s, aid))


def prepare_agent(s, aid):
    """Link the agent's skills into its own folder for --add-dir. Returns the folder, or None."""
    if not B.ID_RE.match(aid or ""):
        return None
    skills = agent_skills(s, aid)
    base = AGENT_DIRS / aid
    sk = base / ".claude" / "skills"
    if sk.is_dir():
        for e in sk.iterdir():
            if e.is_symlink():
                e.unlink()
    if not skills:
        return None
    sk.mkdir(parents=True, exist_ok=True)
    for name, target in skills.items():
        (sk / name).symlink_to(target)
    return base


# ---------- changes ----------
def _find_skills(src, depth=0):
    """Child skill folders and child folders that contain skills, for importing a folder of skills."""
    out = []
    try:
        entries = sorted(Path(src).iterdir())
    except OSError:
        return out
    for e in entries:
        if e.name.startswith(".") or not e.is_dir():
            continue
        if is_skill_dir(e):
            out.append(("skill", e))
        elif depth < 3:
            sub = _find_skills(e, depth + 1)
            if sub:
                out.append(("folder", e, sub))
    return out


def _import_found(folder, found):
    n = 0
    for f in found:
        if f[0] == "skill":
            (folder / _free_name(folder, f[1].name)).symlink_to(os.path.realpath(f[1]))
            n += 1
        else:
            sub = folder / _free_name(folder, f[1].name)
            sub.mkdir()
            n += _import_found(sub, f[2])
    return n


def import_path(src, into=""):
    """Add a skill (a folder with SKILL.md) or a folder of skills to the library. Nothing is copied:
    skills become symlinks, and a folder of skills becomes a library folder of symlinks."""
    folder = _folder(into)
    p = Path(os.path.expanduser((src or "").strip()))
    if p.name == "SKILL.md":
        p = p.parent
    if not p.is_dir():
        raise B.BoardError("That folder doesn't exist.")
    if os.path.realpath(p).startswith(os.path.realpath(_lib())):
        raise B.BoardError("That's already inside the skill library.")
    if is_skill_dir(p):
        name = _free_name(folder, p.name)
        (folder / name).symlink_to(os.path.realpath(p))
        return f"Imported the skill {name}."
    found = _find_skills(p)
    if not found:
        raise B.BoardError("No skills there. A skill is a folder with a SKILL.md file in it.")
    sub = folder / _free_name(folder, p.name)
    sub.mkdir()
    n = _import_found(sub, found)
    return f"Imported the folder {sub.name} with {n} skill{'s' if n != 1 else ''}."


def mkdir(into, name):
    folder = _folder(into)
    if not NAME_RE.match(name or "") or name.strip() in (".", ".."):
        raise B.BoardError("Give the folder a name.")
    new = folder / _free_name(folder, name)
    new.mkdir()
    return _rel(new)


def _rewrite_refs(old, new):
    """Point board items and colors at a moved path, or drop them when new is None."""
    def fix(lst):
        out = []
        for r in lst or []:
            if r == old or r.startswith(old + "/"):
                if new is None:
                    continue
                r = new + r[len(old):]
            if r not in out:
                out.append(r)
        return out

    m = _meta()
    cols = {}
    for k, v in (m.get("colors") or {}).items():
        if k == old or k.startswith(old + "/"):
            if new is not None:
                cols[new + k[len(old):]] = v
        else:
            cols[k] = v
    m["colors"] = cols
    m["global"] = fix(m.get("global"))
    _save_meta(m)

    def upd(s):
        for n in B.nodes(s).values():
            for key in ("skills", "skillsOff"):
                if n.get(key):
                    n[key] = fix(n[key])
    if B.load_board():
        B.update_board(upd)


def move(rel, into):
    src = _path(rel)
    if src == _lib():
        raise B.BoardError("Can't move the library itself.")
    folder = _folder(into)
    if folder == src.parent:
        return rel
    if not src.is_symlink() and (folder == src or src in folder.parents):
        raise B.BoardError("A folder can't go inside itself.")
    dest = folder / src.name
    if dest.exists() or dest.is_symlink():
        raise B.BoardError(f"There's already something called {src.name} in that folder.")
    os.rename(src, dest)
    new = _rel(dest)
    _rewrite_refs(rel.strip("/"), new)
    return new


def rename(rel, name):
    src = _path(rel)
    if src == _lib() or not NAME_RE.match(name or "") or name.strip() in (".", ".."):
        raise B.BoardError("Give it a name.")
    dest = src.parent / name.strip()
    if dest.exists() or dest.is_symlink():
        raise B.BoardError(f"There's already something called {name} there.")
    os.rename(src, dest)
    new = _rel(dest)
    _rewrite_refs(rel.strip("/"), new)
    return new


def remove(rel):
    """Remove a skill link or a library folder. The real skills are never touched."""
    p = _path(rel)
    if p == _lib():
        raise B.BoardError("Can't remove the library itself.")
    if p.is_symlink():
        p.unlink()
    else:
        for root, dirs, files in os.walk(p, topdown=False, followlinks=False):
            for f in files + dirs:
                fp = Path(root) / f
                if fp.is_symlink():
                    fp.unlink()
                elif fp.is_dir():
                    fp.rmdir()
                else:
                    raise B.BoardError(f"{fp.name} isn't a skill link, so the folder was left in place.")
        p.rmdir()
    _rewrite_refs(rel.strip("/"), None)


# ---------- what agents loaded ----------
def known_names():
    names = set(expand([e.name for e in _lib().iterdir()]) if _lib().exists() else [])
    for d in (Path.home() / ".claude" / "skills",):
        if d.is_dir():
            names |= {e.name for e in d.iterdir() if is_skill_dir(e)}
    return names


def loaded_in(sid):
    """Names of the skills a Claude Code session has loaded, read from its transcript."""
    if not sid or not re.match(r"^[0-9a-f-]{36}$", sid):
        return []
    paths = list(B.PROJECTS.glob(f"*/{sid}.jsonl"))
    if not paths:
        return []
    path = paths[0]
    try:
        mt = path.stat().st_mtime
    except OSError:
        return []
    hit = _loaded_cache.get(sid)
    if hit and hit[0] == mt:
        return hit[1]
    names, cmds = [], []
    try:
        with path.open(errors="replace") as f:
            for line in f:
                if '"type":"user"' not in line:
                    continue
                for m in LOAD_RE.finditer(line):
                    nm = Path(m.group(1).rstrip("\\")).name
                    if nm and nm not in names:
                        names.append(nm)
                for m in CMD_RE.finditer(line):
                    cmds.append(m.group(1))
    except OSError:
        return []
    known = known_names()
    for c in cmds:
        if c in known and c not in names:
            names.append(c)
    _loaded_cache[sid] = (mt, names)
    return names


def usage(s):
    out = []
    for a in B.agents(s):
        out.append({"id": a["id"], "name": a.get("name") or "Untitled",
                    "assigned": sorted(agent_skills(s, a["id"])),
                    "paths": effective(s, a["id"]),
                    "loaded": loaded_in(a.get("sessionId"))})
    return out
