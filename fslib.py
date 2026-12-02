"""File operations for a program's Directory view, like a file manager's: copy, move, rename, new folder or file,
move to trash and restore (so they can be undone), and the facts Properties shows.

Nothing is ever overwritten: a name that is taken gets " (copy)", " (copy 2)", … like Nautilus does. Trashed items
go to the desktop's trash following the freedesktop spec, so they show in Files' Trash and can be put back.
"""
import base64
import grp
import time
import urllib.request
import mimetypes
import os
import pwd
import shutil
import stat
import subprocess
import urllib.parse
from datetime import datetime
from pathlib import Path

import boardlib as B

TRASH = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "Trash"
MAX = 200          # items in one operation


def _path(p):
    if not isinstance(p, str) or not p.strip():
        raise B.BoardError("No path given.")
    return os.path.abspath(os.path.expanduser(p))


def _paths(ps):
    if not isinstance(ps, list) or not ps:
        raise B.BoardError("Nothing chosen.")
    return [_path(p) for p in ps[:MAX]]


def _dir(p):
    p = _path(p)
    if not os.path.isdir(p):
        raise B.BoardError(f"Not a folder: {p}")
    return p


def _split(name, is_dir):
    if is_dir or name.startswith(".") and name.count(".") == 1:
        return name, ""
    stem, ext = os.path.splitext(name)
    if stem.endswith(".tar"):
        stem, ext = stem[:-4], ".tar" + ext
    return stem, ext


def free_name(folder, name, is_dir=False, label="copy"):
    target = os.path.join(folder, name)
    if not os.path.lexists(target):
        return target
    stem, ext = _split(name, is_dir)
    for i in range(1, 10000):
        cand = os.path.join(folder, f"{stem} ({label}{'' if i == 1 else ' ' + str(i)}){ext}")
        if not os.path.lexists(cand):
            return cand
    raise B.BoardError("Couldn't find a free name.")


def _inside(child, parent):
    return child == parent or child.startswith(parent.rstrip("/") + "/")


def copy(srcs, dest):
    dest, made = _dir(dest), []
    for src in _paths(srcs):
        if not os.path.lexists(src):
            raise B.BoardError(f"It isn't there any more: {src}")
        isdir = os.path.isdir(src) and not os.path.islink(src)
        if isdir and _inside(dest, src):
            raise B.BoardError("A folder can't be copied into itself.")
        target = free_name(dest, os.path.basename(src), isdir)
        if isdir:
            shutil.copytree(src, target, symlinks=True)
        else:
            shutil.copy2(src, target, follow_symlinks=False)
        made.append(target)
    return {"made": made}


def renames(pairs):
    """Move each [from, to]; the target must be free. Used for moves, renames, and undoing them."""
    done = []
    for a, b in (pairs or [])[:MAX]:
        a, b = _path(a), _path(b)
        if not os.path.lexists(a):
            raise B.BoardError(f"It isn't there any more: {a}")
        if os.path.lexists(b):
            raise B.BoardError(f"Something is already there: {b}")
        if os.path.isdir(a) and _inside(b, a):
            raise B.BoardError("A folder can't be moved into itself.")
        shutil.move(a, b)
        done.append([a, b])
    return {"pairs": done}


def move(srcs, dest):
    dest, pairs = _dir(dest), []
    for src in _paths(srcs):
        if os.path.dirname(src) == dest:
            continue
        pairs.append([src, free_name(dest, os.path.basename(src), os.path.isdir(src))])
    return renames(pairs)


def rename(path, name):
    p = _path(path)
    name = (name or "").strip()
    if not name or "/" in name or name in (".", "..") or "\0" in name:
        raise B.BoardError("That name can't be used.")
    target = os.path.join(os.path.dirname(p), name)
    if target == p:
        return {"pairs": []}
    return renames([[p, target]])


def create(folder, kind):
    folder = _dir(folder)
    base = "Untitled Folder" if kind == "folder" else "Untitled Document"
    target = os.path.join(folder, base)
    i = 2
    while os.path.lexists(target):
        target = os.path.join(folder, f"{base} {i}")
        i += 1
    if kind == "folder":
        os.mkdir(target)
    else:
        open(target, "x").close()
    return {"made": [target]}


def trash(paths):
    """Move to the trash. Each item says where it went so restore() can bring it back."""
    items = []
    for p in _paths(paths):
        if not os.path.lexists(p):
            continue
        (TRASH / "files").mkdir(parents=True, exist_ok=True)
        (TRASH / "info").mkdir(parents=True, exist_ok=True)
        if os.lstat(p).st_dev != os.stat(TRASH).st_dev:
            # Another drive has its own trash; the desktop knows where. That one can't be undone from here.
            r = subprocess.run(["gio", "trash", p], capture_output=True, text=True, timeout=60)
            if r.returncode:
                raise B.BoardError(f"Couldn't move it to the trash: {r.stderr.strip() or p}")
            items.append({"orig": p, "trashed": None})
            continue
        name = os.path.basename(p)
        stem, ext = _split(name, os.path.isdir(p))
        key, i = name, 2
        while True:
            try:
                fd = os.open(TRASH / "info" / (key + ".trashinfo"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                break
            except FileExistsError:
                key, i = f"{stem}.{i}{ext}", i + 1
        with os.fdopen(fd, "w") as f:
            f.write(f"[Trash Info]\nPath={urllib.parse.quote(p)}\nDeletionDate={datetime.now().strftime('%Y-%m-%dT%H:%M:%S')}\n")
        os.rename(p, TRASH / "files" / key)
        items.append({"orig": p, "trashed": str(TRASH / "files" / key)})
    return {"items": items}


def restore(items):
    back = []
    for it in (items or [])[:MAX]:
        src = it.get("trashed")
        if not src:
            raise B.BoardError("That was trashed on another drive. Restore it from Trash in Files.")
        src, orig = _path(src), _path(it.get("orig"))
        if not _inside(src, str(TRASH / "files")) or not os.path.lexists(src):
            raise B.BoardError(f"It isn't in the trash any more: {os.path.basename(orig)}")
        target = orig if not os.path.lexists(orig) else free_name(os.path.dirname(orig), os.path.basename(orig), os.path.isdir(src), "restored")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.move(src, target)
        try:
            (TRASH / "info" / (os.path.basename(src) + ".trashinfo")).unlink()
        except OSError:
            pass
        back.append(target)
    return {"made": back}


def info(path):
    """What Properties shows."""
    p = _path(path)
    st = os.lstat(p)
    isdir = stat.S_ISDIR(os.stat(p).st_mode) if os.path.exists(p) else False
    out = {"path": p, "name": os.path.basename(p) or p, "dir": isdir, "link": os.readlink(p) if stat.S_ISLNK(st.st_mode) else "",
           "size": 0 if isdir else st.st_size, "mtime": st.st_mtime, "mode": stat.filemode(st.st_mode),
           "exec": not isdir and os.access(p, os.X_OK)}
    try:
        out["owner"] = pwd.getpwuid(st.st_uid).pw_name + ":" + grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        out["owner"] = f"{st.st_uid}:{st.st_gid}"
    if isdir:
        try:
            out["count"] = len(os.listdir(p))
        except OSError:
            out["count"] = None
    else:
        out["type"] = mimetypes.guess_type(p)[0] or ""
    return out


def stat_many(paths):
    out = []
    for p in _paths(paths):
        out.append({"path": p, "exists": os.path.exists(p), "dir": os.path.isdir(p), "exec": os.path.isfile(p) and os.access(p, os.X_OK)})
    return {"items": out}


def numbered_name(folder, name):
    """Nautilus's names for something dropped or pasted: Pasted Image.png, Pasted Image (2).png, …"""
    stem, ext = _split(name, False)
    for i in range(1, 10000):
        cand = os.path.join(folder, name if i == 1 else f"{stem} ({i}){ext}")
        if not os.path.lexists(cand):
            return cand
    raise B.BoardError("Couldn't find a free name.")


PIC_EXT = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp", "image/avif": ".avif",
           "image/bmp": ".bmp", "image/svg+xml": ".svg", "image/x-icon": ".ico", "image/vnd.microsoft.icon": ".ico"}
MAX_BYTES = 40_000_000


def write(dest, files):
    """Files whose contents came from the browser (it didn't say where they are): [{name, data, numbered}]."""
    dest, made = _dir(dest), []
    for f in (files or [])[:MAX]:
        name = os.path.basename((f.get("name") or "").strip()) or "Dropped File"
        if name in (".", "..") or "\0" in name:
            raise B.BoardError("That name can't be used.")
        raw = base64.b64decode(f.get("data") or "", validate=True)
        target = numbered_name(dest, name) if f.get("numbered") else free_name(dest, name)
        with open(target, "xb") as out:
            out.write(raw)
        made.append(target)
    return {"made": made}


def fetch(url, dest, name="Dropped Image"):
    """A picture dragged from a web page that came only as its address: download it."""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        raise B.BoardError("Only web addresses can be fetched.")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) agent-board"})
    with urllib.request.urlopen(req, timeout=20) as r:
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        raw = r.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise B.BoardError("The picture is larger than 40 MB.")
    if not ctype.startswith("image/"):
        raise B.BoardError("That isn't a picture.")
    ext = PIC_EXT.get(ctype) or (os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()[:6] or ".img")
    target = numbered_name(_dir(dest), name + ext)
    with open(target, "xb") as out:
        out.write(raw)
    return {"made": [target]}


SKIP = {".cache", ".var", "node_modules", ".git", ".npm", ".cargo", ".rustup", ".mozilla", "__pycache__", ".venv", "venv"}
SKIP_PATHS = {".local/share/Trash", ".local/share/containers", ".local/share/flatpak", ".local/share/Steam"}


def _portal_paths():
    # Files shared with sandboxed apps (the Flatpak Firefox among them) are listed with their real place.
    try:
        r = subprocess.run(["flatpak", "documents", "--columns=origin"], capture_output=True, text=True, timeout=5)
        return [l.strip() for l in r.stdout.splitlines() if l.startswith("/") and not l.startswith("/run/")]
    except (OSError, subprocess.SubprocessError):
        return []


def find(items, budget=8.0):
    """Where files dropped from Files are (Firefox from Flathub only gives their contents): by name, size and date,
    in the document portal's list first, then the home folder. An item is found only when one file fits."""
    home, end = str(Path.home()), time.time() + budget
    want = [{"name": os.path.basename(i.get("name") or ""), "size": i.get("size"), "mtime": i.get("mtime")} for i in (items or [])[:MAX]]
    hits = [[] for _ in want]

    def check(p):
        b = os.path.basename(p)
        for k, w in enumerate(want):
            if b != w["name"] or p in hits[k]:
                continue
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or w["size"] is not None and st.st_size != w["size"]:
                continue
            if w["mtime"] and abs(st.st_mtime * 1000 - w["mtime"]) > 2000:
                continue
            hits[k].append(p)

    for p in _portal_paths():
        check(p)
    done = all(hits)
    seen, roots = set(), [os.path.join(home, d) for d in ("Desktop", "Documents", "Downloads", "Pictures")] + [home]
    for root in roots if not done else []:
        for top, ds, fs in os.walk(root):
            if top in seen:
                ds[:] = []
                continue
            seen.add(top)
            rel = os.path.relpath(top, home)
            ds[:] = [d for d in ds if d not in SKIP and os.path.join(rel, d).lstrip("./") not in SKIP_PATHS]
            for f in fs:
                if any(f == w["name"] for w in want):
                    check(os.path.join(top, f))
            if time.time() > end:
                break
        if time.time() > end:
            break
    return {"paths": [h[0] if len(h) == 1 else None for h in hits]}


def run(op, b):
    if op == "copy":
        return copy(b.get("paths"), b.get("dest"))
    if op == "move":
        return move(b.get("paths"), b.get("dest"))
    if op == "renames":
        return renames(b.get("pairs"))
    if op == "rename":
        return rename(b.get("path"), b.get("name"))
    if op in ("folder", "file"):
        return create(b.get("dest"), op)
    if op == "trash":
        return trash(b.get("paths"))
    if op == "restore":
        return restore(b.get("items"))
    if op == "info":
        return info(b.get("path"))
    if op == "write":
        return write(b.get("dest"), b.get("files"))
    if op == "fetch":
        return fetch(b.get("url"), b.get("dest"))
    if op == "find":
        return find(b.get("items"))
    if op == "stat":
        return stat_many(b.get("paths"))
    raise B.BoardError("Unknown file operation.")
