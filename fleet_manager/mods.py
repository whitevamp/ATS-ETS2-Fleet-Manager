"""Installed mods: which mod a part file comes from, and switching mods on for a profile.

Where things are:
- Local mods: Documents\\<game>\\mod\\ (a .scs / .zip file or a folder). active_mods key = its name
  without the extension ("ats_physics_fix").
- Workshop mods: <steam library>\\steamapps\\workshop\\content\\<appid>\\<item id>\\. Key =
  "mod_workshop_package." + the item id as 16 hex digits. An item can hold several builds (one per
  game update, picked by versions.sii); for finding a part any build will do.
- A profile's switched-on mods: profile.sii `active_mods[]` = "key|name", stored BOTTOM to TOP of
  the game's Mod Manager list: the game mounts them in this order and later ones override earlier
  ones, so the LAST entry is the top of the list and wins (a separator comes after its own mods).
- A save's info.sii `dependencies[]` = "mod|key|name" for every mod on when it was saved.
Archives: zip (most), SCS HashFS v1/v2 (see hashfs.py); locked ("AEM!") ones can't be read.
"""

import datetime
import re
import shutil
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from . import sii, storage
from .hashfs import HashFS, path_hash

WORKSHOP = "mod_workshop_package."


@dataclass
class Mod:
    key: str      # what active_mods / dependencies use before the "|"
    path: Path    # local: the .scs/.zip/folder; workshop: the item folder

    @property
    def workshop_id(self):
        return int(self.key[len(WORKSHOP):], 16) if self.key.startswith(WORKSHOP) else None


def workshop_key(item_id):
    return f"{WORKSHOP}{int(item_id):016X}"


def _libraries():
    """Every Steam library folder (steamapps\\libraryfolders.vdf lists the extra ones)."""
    out = []
    for steam in storage._steam_dirs():
        for lib in [steam] + [Path(p.replace("\\\\", "\\")) for p in _vdf_paths(steam)]:
            if lib.is_dir() and all(str(lib).lower() != str(x).lower() for x in out):
                out.append(lib)
    return out


def _vdf_paths(steam):
    for f in (steam / "steamapps" / "libraryfolders.vdf", steam / "config" / "libraryfolders.vdf"):
        try:
            return re.findall(r'"path"\s+"([^"]+)"', f.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return []


def installed_mods(game):
    """{key: Mod} for every local and Workshop mod of the game on this PC."""
    g = storage.GAMES[game]
    out = {}
    local = storage._documents() / g["title"] / "mod"
    if local.is_dir():
        for p in sorted(local.iterdir()):
            if p.is_dir() or p.suffix.lower() in (".scs", ".zip"):
                out.setdefault(p.stem if p.is_file() else p.name, Mod(p.stem if p.is_file() else p.name, p))
    for lib in _libraries():
        content = lib / "steamapps" / "workshop" / "content" / g["appid"]
        if content.is_dir():
            for d in sorted(content.iterdir()):
                if d.is_dir() and d.name.isdigit():
                    out.setdefault(workshop_key(d.name), Mod(workshop_key(d.name), d))
    return out


class _Pack:
    """One mod archive or folder: does it hold a file, read one."""

    def __init__(self, path):
        self.path, self.zip, self.fs, self.names, self.locked = path, None, None, None, False
        try:
            if path.is_dir():
                return
            with open(path, "rb") as f:
                magic = f.read(4)
            if magic == b"SCS#":
                self.fs = HashFS(path)
            elif zipfile.is_zipfile(path):
                self.zip = zipfile.ZipFile(path)
                self.names = {n.lower().strip("/"): n for n in self.zip.namelist()}
        except (OSError, ValueError, zipfile.BadZipFile):
            self.zip = self.fs = None

    def has(self, rel):
        rel = rel.strip("/")
        if self.path.is_dir():
            return (self.path / rel).is_file()
        if self.names is not None:
            return rel.lower() in self.names
        if self.fs is not None:
            return self.fs.exists(rel)
        return False

    def read(self, rel):
        rel = rel.strip("/")
        try:
            if self.path.is_dir():
                return (self.path / rel).read_bytes()
            if self.names is not None and rel.lower() in self.names:
                return self.zip.read(self.names[rel.lower()])
            if self.fs is not None and self.fs.exists(rel):
                return self.fs.read(rel)
        except RuntimeError:  # an encrypted (password) zip entry
            self.locked = True
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            pass
        return None

    def files(self):
        """{path hash: name or None} of every file in it (not folders). HashFS archives only know
        hashes - the name is looked up later, and only for files that matter."""
        out = {}
        if self.path.is_dir():
            for p in self.path.rglob("*"):
                if p.is_file():
                    n = p.relative_to(self.path).as_posix().lower()
                    out[path_hash(n)] = n
        elif self.zip is not None:
            for zi in self.zip.infolist():
                if not zi.is_dir():
                    n = zi.filename.lower().strip("/")
                    out[path_hash(n)] = n
        elif self.fs is not None:
            fs = self.fs
            for h, e in fs.entries.items():
                if not (e[1] if fs.v1 is not None else e[2]) & 1:
                    out[h] = None
        return out

    def read_hash(self, h, name=None):
        """A file's bytes by its path hash (or name), or None."""
        try:
            if self.fs is not None:
                return self.fs._raw(h)[0] if h in self.fs.entries else None
            if name is not None:
                return self.read(name)
        except (OSError, ValueError, KeyError, zlib.error):
            pass
        return None

    def walk_names(self, want, root=""):
        """Look up the names of these hashes in a HashFS archive's folder listings."""
        found, todo = {}, [root]
        while todo and len(found) < len(want):
            d = todo.pop()
            try:
                names = self.fs.listdir(d)
            except (KeyError, ValueError, OSError, NotADirectoryError):
                continue
            for n in names:
                p = (d + "/" if d else "") + n.lstrip("/")
                if n.startswith("/"):
                    todo.append(p)
                else:
                    h = path_hash(p)
                    if h in want:
                        found[h] = p.lower()
        return found

    def close(self):
        for x in (self.zip, self.fs):
            if x is not None:
                try:
                    (x.close if x is self.zip else x.f.close)()
                except OSError:
                    pass


def _packs(mod):
    """The archives/folders that make up a mod (a Workshop item: each build in it)."""
    p = mod.path
    if p.is_file() or not mod.key.startswith(WORKSHOP):
        return [_Pack(p)]
    out = []
    for c in sorted(p.iterdir()):
        if c.is_dir() or c.suffix.lower() in (".scs", ".zip"):
            out.append(_Pack(c))
    return out


def mod_name(mod):
    """display_name from the mod's manifest.sii (any build), else its key."""
    for pack in _packs(mod):
        try:
            data = pack.read("manifest.sii")
            if data:
                m = re.search(rb'display_name\s*:\s*"([^"]*)"', data)
                if m:
                    return m.group(1).decode("utf-8", "replace")
        finally:
            pack.close()
    return mod.key


def find_mods(game, paths, prefer=(), installed=None):
    """Which installed mods hold these part files. Mods in `prefer` (keys) are searched first.
    Returns ({key: [paths]}, [paths no installed mod has])."""
    installed = installed if installed is not None else installed_mods(game)
    left = {p.strip("/"): p for p in paths}
    order = [k for k in prefer if k in installed] + [k for k in installed if k not in set(prefer)]
    found = {}
    for key in order:
        if not left:
            break
        for pack in _packs(installed[key]):
            try:
                for rel in [r for r in left if pack.has(r)]:
                    found.setdefault(key, []).append(left.pop(rel))
            finally:
                pack.close()
    return found, list(left.values())


# ------------------------------------------------------------------ a profile's mod list
def deps_of(save):
    """{key: 'key|name'} of the mods in the save's info.sii dependencies (raw text, as saved)."""
    out = {}
    if save.info_doc is not None:
        for u in save.info_doc.units.values():
            for d in u.get_array("dependencies"):
                d = d.strip('"')
                if d.startswith("mod|"):
                    entry = d[4:]
                    out[entry.split("|", 1)[0]] = entry
    return out


def profile_dir(save):
    """The profile folder of a save slot (<profile>/save/<slot>), or None for a loose folder."""
    slot = Path(save.slot_dir)
    return slot.parent.parent if slot.parent.name.lower() == "save" else None


def _read_profile(folder, tool=None):
    text, _ = sii.read_text(folder / "profile.sii", tool)
    doc, _ = sii.parse(text, "profile.sii")
    return doc, doc.one("user_profile")


def active_mods(folder, tool=None):
    """['key|name', ...] switched on in the profile, as stored: bottom of the game's list first,
    the last one is the top (wins). [] if unreadable."""
    try:
        _, u = _read_profile(Path(folder), tool)
    except Exception:
        return []
    return [v.strip('"') for v in u.get_array("active_mods")]


def queue(save, entries):
    """Switch these mods ('key|name') on for the save's profile when the save is written; add
    them to the save's own mod list (info.sii) now. Returns the entries queued."""
    pending = getattr(save, "mods_pending", None)
    if pending is None:
        pending = save.mods_pending = {}
    have = deps_of(save)
    for entry in entries:
        key = entry.split("|", 1)[0]
        pending.setdefault(key, entry)
        if key not in have and save.info_doc is not None:
            u = next(iter(save.info_doc.units.values()))
            deps = u.get_array("dependencies")
            u.set_array("dependencies", deps + [f'"mod|{entry}"'])
    return list(entries)


def _profile_backup_dir(game, folder):
    try:
        name = bytes.fromhex(folder.name).decode("utf-8")
    except ValueError:
        name = folder.name
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
    return storage.BACKUP_DIR / game / safe / "_profile"


def _backup_profile(game, folder):
    """Copy profile.sii as it is now to backups/<game>/<profile>/_profile/<time>/."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = _profile_backup_dir(game, Path(folder)) / stamp
    n = 1
    while dest.exists():  # two saves within one second
        n += 1
        dest = dest.with_name(f"{stamp}-{n}")
    dest.mkdir(parents=True)
    shutil.copy2(folder / "profile.sii", dest / "profile.sii")
    (dest / "ORIGINAL_LOCATION.txt").write_text(str(folder / "profile.sii"), encoding="utf-8")
    return dest


def flush(save):
    """On Write save: put the queued mods at the top of the profile's mod list = the END of
    active_mods (profile.sii is backed up first, written as plain text).
    Returns (entries added, backup folder) or None."""
    pending = getattr(save, "mods_pending", None)
    if not pending:
        return None
    folder = profile_dir(save)
    if folder is None or not (folder / "profile.sii").is_file():
        save.mods_pending = {}
        return None
    doc, u = _read_profile(folder, save.tool)
    current = u.get_array("active_mods")
    on = {v.strip('"').split("|", 1)[0] for v in current}
    new = [e for k, e in pending.items() if k not in on]
    dest = None
    if new:
        dest = _backup_profile(save.game, folder)
        u.set_array("active_mods", current + [f'"{e}"' for e in new])
        sii.write_text_atomic(folder / "profile.sii", doc.text())
    save.mods_pending = {}
    return new, dest


def unescape(name):
    """'HUD t\\xc3\\xaate' (as the game writes names) -> 'HUD tête'."""
    if "\\x" not in name:
        return name
    raw = re.sub(rb"\\x([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]), name.encode("utf-8"))
    return raw.decode("utf-8", "replace")


def entry(key, name):
    """An active_mods entry 'key|name' the way the game writes it: no '|' in the name, non-ASCII
    and quote/backslash as \\xNN bytes. A name read from a profile is already in that form."""
    if re.search(r"\\x[0-9a-fA-F]{2}", name):
        return f"{key}|{name}"
    name = name.replace("|", "")
    out = "".join(c if 32 <= ord(c) < 127 and c not in '"\\' else
                  "".join(f"\\x{b:02x}" for b in c.encode("utf-8")) for c in name)
    return f"{key}|{out}"


def save_active(game, folder, entries, tool=None):
    """Write the profile's mod list: entries = ['key|name', ...] as stored (bottom of the game's
    list first, the last one = top, wins). profile.sii is backed up first and written as plain
    text (the game reads that). Returns the backup folder."""
    folder = Path(folder)
    doc, u = _read_profile(folder, tool)
    dest = _backup_profile(game, folder)
    u.set_array("active_mods", [f'"{e}"' for e in entries])
    sii.write_text_atomic(folder / "profile.sii", doc.text())
    return dest


def profile_backups(game, folder):
    """Backups of this profile's profile.sii, newest first."""
    d = _profile_backup_dir(game, Path(folder))
    if not d.is_dir():
        return []
    return sorted((b for b in d.iterdir() if (b / "profile.sii").is_file()), key=lambda b: b.name, reverse=True)


def restore_profile(game, backup, folder):
    """Put a backed-up profile.sii back (the one there now is backed up first)."""
    folder = Path(folder)
    _backup_profile(game, folder)
    shutil.copy2(Path(backup) / "profile.sii", folder / "profile.sii")


# ------------------------------------------------------------------ details for the Mods tab
def game_version(game):
    """The installed game's version ("1.62.3.3"): the game's own version.scs, else game.log.txt."""
    title = storage.GAMES[game]["title"]
    for lib in _libraries():
        f = lib / "steamapps" / "common" / title / "version.scs"
        if f.is_file():
            try:
                with HashFS(f) as fs:
                    m = re.search(rb'version:\s*"([^"]+)"', fs.read("version.sii"))
                    if m:
                        return m.group(1).decode()
            except (OSError, ValueError, KeyError):
                pass
    try:
        log = (storage._documents() / title / "game.log.txt").read_text(encoding="utf-8", errors="replace")
        m = re.search(r'g_game_version "([^"]+)"', log)
        if m:
            return m.group(1)
    except OSError:
        pass
    return None


def read_versions(text):
    """versions.sii -> [{'package', 'compatible': [patterns], 'informational'}] in file order."""
    out = []
    for m in re.finditer(r"package_version_info\s*:\s*[\w.]+\s*\{(.*?)\}", text, re.S):
        body = m.group(1)
        name = re.search(r'package_name\s*:\s*"([^"]*)"', body)
        out.append({"package": name.group(1) if name else "",
                    "compatible": re.findall(r'compatible_versions\[\d*\]\s*:\s*"([^"]*)"', body),
                    "informational": bool(re.search(r"informational\s*:\s*true", body))})
    return out


def _fits(version, patterns):
    """Does game version "1.53.3.14" match one of patterns like "1.53.*"? Mod authors also write
    "1.36.X*" (X = any) and ranges like "1.44-1.49" (compared by major.minor)."""
    from fnmatch import fnmatch

    def mm(v):   # "1.49.2" -> (1, 49)
        nums = re.findall(r"\d+", v)
        return tuple(int(n) for n in nums[:2]) if len(nums) >= 2 else None
    for p in patterns:
        p = p.strip()
        if "-" in p:
            lo, _, hi = p.partition("-")
            if mm(lo) and mm(hi) and mm(version) and mm(lo) <= mm(version) <= mm(hi):
                return True
            continue
        p = re.sub(r"[xX]", "*", p)
        if fnmatch(version, p) or version == p:
            return True
    return False


def wrong_version(info):
    """True for a mod made for other game versions (Mods tab: Show 'Fits this game version')."""
    return "game version" in info.problem


def pick_build(builds, version):
    """The build the game loads for this game version: the first whose compatible_versions match,
    else the first with none listed (the 'any newer version' one)."""
    from fnmatch import fnmatch
    if version:
        for b in builds:
            if _fits(version, b["compatible"]):
                return b
    return next((b for b in builds if not b["compatible"]), None)


@dataclass
class ModInfo:
    key: str
    path: Path
    source: str                  # "Workshop" / "Local"
    name: str = ""
    author: str = ""
    version: str = ""
    categories: tuple = ()
    description: str = ""
    icon: bytes = None           # the icon file's bytes (jpg/png)
    build: str = ""              # Workshop: the build the game loads ("161_content"), "" = only one
    builds: int = 1
    marker: bool = False         # a separator: only manifest / icon / description, no game content
    problem: str = ""            # "locked", "not for this game version", "unreadable", ...
    content: str = ""            # the group its files point to (only read when categories don't say)
    vehicles: tuple = ()         # paint jobs: the trucks/trailers they are for (from the file paths)
    tags: tuple = ()             # Steam Workshop tags (only with the Steam name lookup on)
    local_name: str = ""         # the name found on this PC, when the Steam title replaced it
    installed: float = 0.0       # when it was installed on this PC (its file/folder was created), epoch

    @property
    def workshop_id(self):
        return int(self.key[len(WORKSHOP):], 16) if self.key.startswith(WORKSHOP) else None


_SIDE_FILES = ("manifest.sii", "versions.sii", "readme.txt")


def _top_level(pack):
    """Names in the archive/folder root (folders end with '/'), or None if unreadable."""
    try:
        if pack.path.is_dir():
            return [c.name + ("/" if c.is_dir() else "") for c in pack.path.iterdir()]
        if pack.names is not None:
            return sorted({n.split("/", 1)[0] + ("/" if "/" in n.strip("/") else "") for n in pack.names})
        if pack.fs is not None:
            return [n[1:] + "/" if n.startswith("/") else n for n in pack.fs.listdir("")]
    except (OSError, ValueError, KeyError):
        pass
    return None


def _def_files(pack, root="def", limit=6000):
    """Paths under def/ (or `root`) in the archive/folder: lower case, '/', folders end with '/'."""
    out = []
    try:
        if pack.path.is_dir():
            base = pack.path / root
            if base.is_dir():
                for p in base.rglob("*"):
                    out.append(root + "/" + p.relative_to(base).as_posix().lower() + ("/" if p.is_dir() else ""))
                    if len(out) >= limit:
                        break
        elif pack.names is not None:  # all names are in memory already: no limit needed
            out = [n for n in pack.names if n.startswith(root + "/")]
        elif pack.fs is not None:
            todo = [root]
            while todo and len(out) < limit:
                d = todo.pop(0)  # folder by folder, top levels first
                try:
                    names = pack.fs.listdir(d)
                except (KeyError, ValueError, OSError, NotADirectoryError):
                    continue  # a folder the archive doesn't list
                for n in names:
                    if n.startswith("/"):
                        todo.append(d + "/" + n[1:])
                        out.append((d + "/" + n[1:]).lower() + "/")
                    else:
                        out.append((d + "/" + n).lower())
    except (OSError, ValueError):
        pass
    return out


_PAINT_PATH = re.compile(r"def/vehicle/(?:truck|trailer_owned|trailer)/([^/]+)/paint_job/")


def content_group(top, defs, game_vehicles=()):
    """(group, vehicles) from what a mod's files are: the second opinion when its manifest has no
    category. top = names in its root, defs = paths under def/, game_vehicles = trucks/trailers the game
    itself has (a mod that only adds parts or engines to those is tuning, not a new truck).
    vehicles = the trucks/trailers its paint jobs are for, else the ones it adds parts to (for a
    stand-in name)."""
    group = _content_kind(top, defs, game_vehicles)[0]
    veh = {m.group(1) for d in defs for m in [_PAINT_PATH.match(d)] if m}
    if not veh:
        veh = {m.group(1) for d in defs
               for m in [re.match(r"def/vehicle/(?:truck|trailer_owned)/([^/]+)/accessory/", d)] if m}
    return group, tuple(sorted(veh))


def _content_kind(top, defs, game_vehicles):
    top = {n.lower().rstrip("/") for n in top or ()}
    paint = sorted({m.group(1) for d in defs for m in [_PAINT_PATH.match(d)] if m})
    rest = [d for d in defs if "/paint_job/" not in d]

    def any_(pat):
        return any(re.search(pat, d) for d in rest)
    if "map" in top or any_(r"^def/world/|^def/city/|^def/country/"):
        return "map", ()
    parts = {}  # vehicle folder -> which main parts the mod defines for it
    for d in rest:
        m = re.match(r"def/vehicle/(truck|trailer_owned)/([^/]+)/(cabin|chassis|engine|body)/", d)
        if m:
            parts.setdefault((m.group(1), m.group(2)), set()).add(m.group(3))

    def new(kind, need, whole):  # a vehicle the game doesn't have (without the list: a whole one)
        return any(k == kind and (f"{kind}/{name}" not in game_vehicles and v & need if game_vehicles
                                  else whole <= v) for (k, name), v in parts.items())
    if new("truck", {"cabin"}, {"cabin", "chassis", "engine"}):  # a new truck brings its own cabin
        return "truck", ()
    if any_(r"^def/vehicle/trailer_defs/") or new("trailer_owned", {"chassis", "body"}, {"chassis", "body"}):
        return "trailer", ()
    if any_(r"^def/cargo/"):
        return "cargo", ()
    if any_(r"^def/(?:weather|climate)|^def/env_data"):
        return "graphics", ()
    if any_(r"^def/vehicle/(?:addon_hookups|addon_hookup_storage)|/accessory/|/(?:engine|transmission)/"):
        return "tuning", ()  # before physics (engine packs carry physics files) and AI traffic (AI copies)
    if any_(r"^def/vehicle/physics|^def/vehicle/truck/[^/]+/physics"):
        return "physics", ()
    if any_(r"^def/vehicle/(?:ai|traffic)|^def/traffic"):
        return "ai_traffic", ()
    if paint:
        return "paint", tuple(paint)
    if "sound" in top or any_(r"^def/sound"):
        return "sound", ()
    if "ui" in top or any_(r"^def/ui/"):
        return "ui", ()
    if "prefab" in top or "model" in top or "model2" in top:
        return "models", ()
    return "", ()


def game_vehicles(game):
    """The trucks and owned trailers the installed game has (def.scs and its DLC archives):
    {'truck/scania.r', 'trailer_owned/scs.box', ...}."""
    out = set()
    for lib in _libraries():
        d = lib / "steamapps" / "common" / storage.GAMES[game]["title"]
        if not d.is_dir():
            continue
        for f in [d / "def.scs"] + sorted(d.glob("dlc_*.scs")):
            try:
                with HashFS(f) as fs:
                    for kind in ("truck", "trailer_owned"):
                        if fs.exists(f"def/vehicle/{kind}"):
                            out |= {f"{kind}/{x[1:].lower()}" for x in fs.listdir(f"def/vehicle/{kind}")
                                    if x.startswith("/")}
            except (OSError, ValueError, KeyError, NotADirectoryError):
                pass
        if out:
            break
    return frozenset(out)


def mod_info(mod, version=None, game_vehicles=()):
    """Name, author, icon, description, the build the game loads, separator or not."""
    info = ModInfo(mod.key, mod.path, "Workshop" if mod.key.startswith(WORKSHOP) else "Local",
                   name=mod.key)
    target = mod.path
    if mod.path.is_dir() and mod.key.startswith(WORKSHOP):
        vfile = mod.path / "versions.sii"
        if vfile.is_file():
            builds = read_versions(vfile.read_text(encoding="utf-8", errors="replace"))
            info.builds = len(builds)
            b = pick_build(builds, version)
            if b is None:
                info.problem = "no build for this game version"
                b = builds[0] if builds else None
            elif b["informational"]:
                info.problem = "not for this game version (information only)"
            if b:
                info.build = b["package"]
                cand = [c for c in mod.path.iterdir() if c.stem == b["package"] or c.name == b["package"]]
                target = cand[0] if cand else mod.path
        else:
            packs = [c for c in mod.path.iterdir() if c.is_dir() or c.suffix.lower() in (".scs", ".zip")]
            if not (mod.path / "manifest.sii").is_file() and len(packs) == 1:
                target = packs[0]
    pack = _Pack(target)
    try:
        if not target.is_dir() and pack.zip is None and pack.fs is None:
            with open(target, "rb") as f:
                info.problem = "locked - can't be read" if f.read(4) == b"AEM!" else "can't be read"
            return info
        man = pack.read("manifest.sii")
        icon_name, desc_name = None, None
        if man:
            t = man.decode("utf-8", "replace")

            def field(k):
                m = re.search(k + r'\s*:\s*"([^"]*)"', t)
                return m.group(1) if m else ""
            info.name = field("display_name") or mod.key
            info.author = field("author")
            info.version = field("package_version")
            info.categories = tuple(re.findall(r'category\[\d*\]\s*:\s*"([^"]*)"', t))
            # a mod without versions.sii may list the game versions it was made for in its manifest
            compat = re.findall(r'compatible_versions\[\d*\]\s*:\s*"([^"]*)"', t)
            if compat and version and not info.problem and not _fits(version, compat):
                info.problem = "made for other game versions (" + ", ".join(compat[:3]) + ")"
            icon_name, desc_name = field("icon") or None, field("description_file") or None
        icon_name = icon_name or "mod_icon.jpg"
        desc_name = desc_name or "mod_description.txt"
        info.icon = pack.read(icon_name)
        d = pack.read(desc_name)
        if d:
            info.description = d.decode("utf-8", "replace").lstrip("\ufeff").strip()
        if pack.locked and not man:
            info.problem = "locked - can't be read"
        top = _top_level(pack)
        if top is not None:
            extra = [n for n in top if n.lower() not in _SIDE_FILES
                     and n.lower() not in (icon_name.lower(), desc_name.lower())]
            info.marker = bool(man) and not info.problem and not any(n.endswith("/") for n in extra) \
                and not any(n.lower().endswith((".scs", ".zip")) for n in extra)
            vague = set(info.categories) <= {"other"}  # the manifest doesn't say what it is
            if not info.marker and (vague or info.name == mod.key):  # ...or has no name
                defs = _def_files(pack)
                if not defs and "base/" in top:  # multi-DLC layout: base/def, dlc_*/def
                    defs = [d[5:] for d in _def_files(pack, root="base/def")]
                group, info.vehicles = content_group(top, defs, game_vehicles)
                if vague:
                    info.content = group
    finally:
        pack.close()
    return info


_MARKUP = re.compile(r"\[/?(?:[a-z][a-z0-9_]*|#[0-9a-fA-F]{6,8})(?:=[^\]]*)?\]")  # game tags are lower case: [CHEAT] stays


def plain_description(text):
    """A mod description without the game's markup tags ([orange], [normal], [b], [img=...])."""
    return _MARKUP.sub("", text or "").strip()


_BOILERPLATE = re.compile(r"(?i)mods\.?\s*studio|created (?:with|using)|made (?:with|by)|www\.|https?:|"
                          r"supported (?:trucks|trailers)|do n[oa]t (?:re)?distribute|tested on|visit my|"
                          r"^\W*$|^(?:v(?:ersion)?\s*)?[\d.]+$|^changelog|^description\b|^(?:autor|author|credits?)\b")


_NAME_LABEL = {"paint": "Paint job", "tuning": "Parts", "interior": "Interior", "truck": "Truck",
               "trailer": "Trailer"}


def description_title(text):
    """A stand-in name from a description: its first line that isn't markup or tool/author
    boilerplate ('This mod was created using Mods Studio 2', links, 'Do not distribute')."""
    for line in plain_description(text).splitlines():
        line = line.strip(" \t-=*#:|")
        if len(line) < 3 or _BOILERPLATE.search(line):
            continue
        if len(line) > 60:  # a long first sentence: cut at a word
            line = line[:57].rsplit(" ", 1)[0].rstrip(" ,.;:-(") + "..."
        return line
    return ""


def known_names(game):
    """{key: name} the game wrote into any profile's mod list or save's mod list on this PC.
    Workshop mods often have no display_name in their manifest - the game shows the Workshop
    title, and these lists are the only local copy of it."""
    out = {}

    def take(entries):
        for e in entries:
            e = e.strip('"')
            if e.startswith("mod|"):
                e = e[4:]
            if "|" in e:
                k, name = e.split("|", 1)
                if name and name != k:
                    out.setdefault(k, unescape(name))
    try:  # the game logs the Workshop name of every active mod
        log = (storage._documents() / storage.GAMES[game]["title"] / "game.log.txt").read_text(
            encoding="utf-8", errors="replace")
        for wid, name in re.findall(r"Active workshop mod ID (\d+) \(name: (.*?), version: ", log):
            out.setdefault(workshop_key(wid), name)
    except OSError:
        pass
    for prof in storage.find_profiles(game):
        take(active_mods(prof.folder))
        for slot in prof.slots()[:3]:
            info = slot / "info.sii"
            if info.is_file():
                try:
                    text, _ = sii.read_text(info)
                    take(re.findall(r'dependencies\[\d+\]\s*:\s*"([^"]*)"', text))
                except Exception:
                    pass
    return out


def install_time(path):
    """When a mod arrived on this PC: its folder/file's creation time (Windows keeps it when Steam
    updates the files inside; Steam's own 'timetouched' is reset on every check, so it's no use)."""
    try:
        st = Path(path).stat()
    except OSError:
        return 0.0
    return float(getattr(st, "st_birthtime", st.st_ctime))


def all_mod_info(game, installed=None):
    """{key: ModInfo} for every installed mod of the game."""
    installed = installed if installed is not None else installed_mods(game)
    version = game_version(game)
    vehicles = game_vehicles(game)
    names = known_names(game)
    out = {}
    for key, mod in installed.items():
        try:
            info = mod_info(mod, version, vehicles)
        except Exception as e:  # one broken mod must not hide the others
            info = ModInfo(key, mod.path, "Workshop" if key.startswith(WORKSHOP) else "Local",
                           name=key, problem=f"unreadable ({e})")
        if info.workshop_id and names.get(key):  # the game shows the Workshop title
            info.name = names[key]
        if info.name == key:  # no display_name: the game's own name for it, else a stand-in
            info.name = (names.get(key) or description_title(info.description)
                         or (f"{'Paint job' if 'paint_job' in info.categories else _NAME_LABEL.get(mod_group(info), 'Mod')}"
                             f" - {', '.join(info.vehicles[:3])}"
                             + (" ..." if len(info.vehicles) > 3 else "") if info.vehicles else "")
                         or (f"Workshop item {info.workshop_id}" if info.workshop_id else key))
        info.installed = install_time(mod.path)
        out[key] = info
    apply_steam_names(out)
    return out


# ------------------------------------------------------------------ names from the Steam Workshop
# Opt-in (a checkbox in the Mods tab). Asks Steam's public GetPublishedFileDetails service for the
# title and tags of Workshop items: sends only the item numbers, no account, no key. Each item is
# asked once; the answers are kept in steam_names.json next to the app.
STEAM_FILE = sii.APP_DIR / "steam_names.json"
STEAM_URL = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
_TAG_GROUP = [  # Workshop tags (as seen on this PC's mods) -> group, checked in this order
    ("maps", "map"), ("ai traffic", "ai_traffic"), ("weather setups", "graphics"), ("graphics", "graphics"),
    ("physics", "physics"), ("sounds", "sound"), ("voice navigation", "sound"), ("ui", "ui"),
    ("interiors", "interior"), ("cargoes", "cargo"), ("trucks", "truck"), ("paintjobs", "paint"),
    ("trailers", "trailer"), ("truck parts", "tuning"), ("cabin accessories", "tuning"),
    ("other accessories", "tuning"), ("light bars", "tuning"), ("lamps", "tuning"), ("beacons", "tuning"),
    ("engines", "tuning"), ("transmissions", "tuning"), ("chassis", "tuning"), ("cabins", "tuning"),
    ("rims", "tuning"), ("tyres", "tuning"), ("exhausts", "tuning"), ("models", "models"),
    ("game economy", "other")]


SETTINGS_FILE = sii.APP_DIR / "settings.json"


def setting(name, default=None):
    """A remembered app setting (settings.json next to the app), e.g. 'mods_newest_first'."""
    import json
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data.get(name, default) if isinstance(data, dict) else default
    except (OSError, ValueError):
        return default


def set_setting(name, value):
    import json
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data[name] = value
    SETTINGS_FILE.write_text(json.dumps(data, indent=1), encoding="utf-8")


def steam_settings():
    """{'on': bool, 'items': {'<id>': {'title': str, 'tags': [..]}}} from steam_names.json."""
    import json
    try:
        data = json.loads(STEAM_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("on", False)
            data.setdefault("items", {})
            return data
    except (OSError, ValueError):
        pass
    return {"on": False, "items": {}}


def _save_steam(data):
    import json
    STEAM_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def set_steam_lookup(on):
    data = steam_settings()
    data["on"] = bool(on)
    _save_steam(data)


def steam_todo(infos):
    """Workshop item numbers in `infos` that Steam hasn't been asked about yet."""
    done = steam_settings()["items"]
    return sorted({str(i.workshop_id) for i in infos.values() if i.workshop_id and str(i.workshop_id) not in done})


def fetch_steam_names(ids, timeout=20):
    """Ask Steam for these Workshop items (the only network use in the app). Keeps every answer,
    'gone' ones too (removed / private), so each is asked once. Returns how many came back with a
    title. Raises OSError when Steam can't be reached."""
    import json
    import urllib.parse
    import urllib.request
    ids = [str(i) for i in ids]
    got = {}
    for start in range(0, len(ids), 100):
        part = ids[start:start + 100]
        form = {"itemcount": len(part)}
        form.update({f"publishedfileids[{n}]": x for n, x in enumerate(part)})
        req = urllib.request.Request(STEAM_URL, data=urllib.parse.urlencode(form).encode(),
                                     headers={"User-Agent": "FleetManager"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                answer = json.loads(r.read().decode("utf-8", "replace"))
        except ValueError as e:
            raise OSError(f"Steam sent something unexpected ({e})") from e
        for d in answer.get("response", {}).get("publishedfiledetails", []):
            fid = str(d.get("publishedfileid", ""))
            if fid in part:
                title = (d.get("title") or "").strip() if d.get("result") == 1 else ""
                got[fid] = {"title": title, "tags": [t.get("tag", "") for t in d.get("tags", []) if t.get("tag")]}
    data = steam_settings()
    data["items"].update(got)
    _save_steam(data)
    return sum(1 for v in got.values() if v["title"])


def apply_steam_names(infos):
    """Use the Steam Workshop titles (and tags) already fetched - only while the lookup is on.
    The name found on this PC is kept in info.local_name."""
    data = steam_settings()
    if not data["on"]:
        return 0
    n = 0
    for info in infos.values():
        item = data["items"].get(str(info.workshop_id)) if info.workshop_id else None
        if not item:
            continue
        info.tags = tuple(item.get("tags", ()))
        if item.get("title") and item["title"] != info.name:
            if not info.local_name:
                info.local_name = info.name
            info.name = item["title"]
            n += 1
    return n


def load_target(info):
    """The folder/archive the game actually loads for a mod (a Workshop item: the build it picks)."""
    p = info.path
    if p.is_dir() and info.build:
        cand = [c for c in p.iterdir() if c.stem == info.build or c.name == info.build]
        if cand:
            return cand[0]
    if p.is_dir() and not (p / "manifest.sii").is_file():
        cand = [c for c in p.iterdir() if c.is_dir() or c.suffix.lower() in (".scs", ".zip")]
        if len(cand) == 1:
            return cand[0]
    return p


# ------------------------------------------------------------------ mods that replace the same files
# Two mods that hold the same file path: the game uses the copy from the mod higher in the list.
# Not counted: files in the mod's root (manifest, icon, description), automat/ (generated material
# files named after their content), and files that are byte-for-byte the same in both mods.
CACHE_DIR = sii.APP_DIR / "cache"
FILE_KINDS = [  # (prefix, what it changes) - first match
    ("def/", "settings (def)"), ("map/", "map"), ("sound/", "sounds"), ("ui/", "UI"),
    ("material/ui/", "UI images"), ("vehicle/", "models / textures"), ("model", "models / textures"),
    ("prefab", "models / textures"), ("material/", "textures"), ("unit/", "settings (def)")]


def file_kind(name):
    for pre, kind in FILE_KINDS:
        if name and name.startswith(pre):
            return kind
    return "other files"


def _file_cache(game):
    import pickle
    try:
        with open(CACHE_DIR / f"mod_files_{game}.pickle", "rb") as f:
            data = pickle.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError, EOFError, pickle.UnpicklingError, AttributeError, ImportError):
        return {}


def _save_file_cache(game, data):
    import pickle
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with open(CACHE_DIR / f"mod_files_{game}.pickle", "wb") as f:
            pickle.dump(data, f, protocol=pickle.HIGHEST_PROTOCOL)
    except OSError:
        pass  # no cache: next time is just slower


def _stamp(path):
    try:
        st = path.stat()
        return (str(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def mod_file_list(info, pack):
    """{hash: name or None} of the files that count for clashes (see above)."""
    files = pack.files()
    top = _top_level(pack) or []
    for n in top:  # root files
        if not n.endswith("/"):
            files.pop(path_hash(n.lower()), None)
    for h, n in list(files.items()):
        if n is not None and ("/" not in n or n.startswith("automat/")):
            del files[h]
    if pack.fs is not None and "automat/" in top:  # names unknown: walk the automat folders
        try:
            for sub in pack.fs.listdir("automat"):
                if sub.startswith("/"):
                    for n in pack.fs.listdir("automat/" + sub[1:]):
                        files.pop(path_hash(f"automat/{sub[1:]}/{n}"), None)
        except (KeyError, ValueError, OSError, NotADirectoryError):
            pass
    return files


def find_clashes(items, infos, game=None, progress=None):
    """Files that two or more of the mods that are on (`items`, entries top first) both hold.
    Returns {(key_a, key_b): [file names]} with key_a/key_b in no order (who wins depends on the
    list order at the time: see clash_winner). progress(i, n, name) is called per mod."""
    keys = [e.split("|", 1)[0] for e in items]
    keys = [k for k in keys if k in infos and not infos[k].marker and not infos[k].problem.startswith("locked")]
    cache = _file_cache(game) if game else {}
    changed = False
    lists, targets = {}, {}
    for n, k in enumerate(keys):
        info = infos[k]
        if progress:
            progress(n, len(keys), info.name)
        target = load_target(info)
        targets[k] = target
        stamp = _stamp(target)
        hit = cache.get(k)
        if hit and stamp and hit[0] == stamp:
            lists[k] = hit[1]
            continue
        pack = _Pack(target)
        try:
            lists[k] = mod_file_list(info, pack)
        finally:
            pack.close()
        if stamp:
            cache[k] = (stamp, lists[k])
            changed = True
    if game and changed:
        _save_file_cache(game, cache)
    owners = {}
    for k in keys:
        for h in lists[k]:
            owners.setdefault(h, []).append(k)
    shared = {h: ks for h, ks in owners.items() if len(ks) > 1}
    if not shared:
        return {}
    # drop files that are the same in every mod that has them; look up missing names
    packs = {k: _Pack(targets[k]) for k in {k for ks in shared.values() for k in ks}}
    try:
        names = {}
        for h, ks in shared.items():
            names[h] = next((lists[k][h] for k in ks if lists[k].get(h)), None)
        for k, pack in packs.items():
            want = {h for h, ks in shared.items() if k in ks and names[h] is None}
            if want and pack.fs is not None:
                for h, n in pack.walk_names(want).items():
                    names[h] = names[h] or n
        out = {}
        for h, ks in shared.items():
            datas = [packs[k].read_hash(h, lists[k].get(h) or names[h]) for k in ks]
            if all(d is not None for d in datas) and len(set(datas)) == 1:
                continue  # the same file in each: no matter who wins
            for i, a in enumerate(ks):
                for b in ks[i + 1:]:
                    out.setdefault((a, b), []).append(names[h] or f"(a file, hash {h:016x})")
    finally:
        for p in packs.values():
            p.close()
    for v in out.values():
        v.sort()
    return out


def clash_winner(items, a, b):
    """Which of two mods the game takes a shared file from: the one higher in the list."""
    keys = [e.split("|", 1)[0] for e in items]
    return a if keys.index(a) < keys.index(b) else b


def clashes_of(key, clashes):
    """[(other key, files)] for one mod."""
    out = []
    for (a, b), files in clashes.items():
        if key in (a, b):
            out.append((b if a == key else a, files))
    return sorted(out, key=lambda x: -len(x[1]))


def tag_group(tags):
    """The group the Workshop tags point to, or None."""
    low = {t.lower() for t in tags or ()}
    for tag, g in _TAG_GROUP:
        if tag in low:
            return g
    return None


# ------------------------------------------------------------------ moving rows in a mod list
def section_of(markers, i):
    """[start, end) of a separator's section: it + the mods under it down to the next separator."""
    j = i + 1
    while j < len(markers) and not markers[j]:
        j += 1
    return i, j


def move_in_list(items, i, where, markers, sections=True):
    """Move row i of a mod list (top first) 'up' / 'down' / 'top' / 'bottom'. Returns a new list.
    markers[j]: row j is a separator. A normal mod moves one row (into or out of a section).
    With sections=True a separator takes its section along: Up jumps over the section above,
    Down over the section below. Where there is no section to swap with - loose mods above it,
    or its section already runs to the end of the list (e.g. the only separator that is on) -
    the separator row moves on its own, one row: mods join or leave its section, but no mod
    ever changes place."""
    L = list(items)
    n = len(L)
    if sections and markers[i]:
        a, b = section_of(markers, i)
    else:
        a, b = i, i + 1
    if b == n and b - a > 1 and where in ("down", "bottom"):
        a, b = i, i + 1  # nothing below the section: move the separator row by itself
    if b - a > 1 and where == "top" and not any(markers[:a]):
        a, b = i, i + 1  # only loose mods above: the separator row alone goes over them
    block, rest = L[a:b], L[:a] + L[b:]
    if where == "top":
        return block + rest
    if where == "bottom":
        return rest + block
    if where == "up":
        if a == 0:
            return L
        k = a - 1
        if sections and markers[i]:
            while k >= 0 and not markers[k]:
                k -= 1
            if k < 0:  # a loose mod above (no section): the separator row alone steps over it,
                # so that mod joins its section and no mod changes place
                return L[:a - 1] + [L[a], L[a - 1]] + L[a + 1:]
        return L[:k] + block + L[k:a] + L[b:]
    # down
    if b >= n:
        return L
    if sections and markers[i] and markers[b]:
        nb, ne = section_of(markers, b)
    else:
        nb, ne = b, b + 1
    return L[:a] + L[nb:ne] + block + L[ne:]


# ------------------------------------------------------------------ suggested load order
# Groups top (wins) to bottom - the usual community order. A mod's group comes from its manifest
# categories (the "biggest" one wins: a truck mod that also lists tuning parts is a truck mod),
# else from words in its name. A separator's group comes from words in its name.
GROUPS = ["backgrounds", "ui", "graphics", "sound", "physics", "ai_traffic", "interior", "tuning",
          "paint", "truck", "trailer", "cargo", "other", "models", "map"]
GROUP_TITLES = {"backgrounds": "Backgrounds / loading screens", "ui": "UI", "graphics": "Graphics & weather",
                "sound": "Sounds", "physics": "Physics", "ai_traffic": "AI traffic", "interior": "Interiors",
                "tuning": "Tuning parts", "paint": "Paint jobs / skins", "truck": "Trucks", "trailer": "Trailers",
                "cargo": "Cargo", "other": "Other", "models": "Models / yards", "map": "Maps"}
_CATEGORY_GROUP = [  # checked in this order: the first category found decides
    ("map", "map"), ("truck", "truck"), ("trailer", "trailer"), ("cargo_pack", "cargo"),
    ("graphics", "graphics"), ("weather_setup", "graphics"), ("sound", "sound"), ("physics", "physics"),
    ("ai_traffic", "ai_traffic"), ("movers", "ai_traffic"), ("walker", "ai_traffic"),
    ("interior", "interior"), ("interiors", "interior"), ("tuning_parts", "tuning"), ("paint_job", "paint"),
    ("ui", "ui"), ("models", "models"), ("prefabs", "models"), ("other", "other")]
_WORD_GROUP = [  # for separators, and mods without categories
    (r"loading|background", "backgrounds"), (r"\blights\b|light ?bars?|beacon|mounting", "tuning"),
    (r"weather|lighting|rain|sky|reshade", "graphics"),
    (r"\bui\b|\bhud\b|\bgps\b|navigat|dashboard", "ui"), (r"graphic", "graphics"), (r"sound", "sound"),
    (r"physic", "physics"), (r"traffic", "ai_traffic"), (r"interior", "interior"),
    (r"tuning|accessor|\bparts?\b", "tuning"), (r"skin|paint|livery", "paint"), (r"trailer", "trailer"),
    (r"cargo", "cargo"), (r"truck", "truck"), (r"model|texture|yard|prefab", "models"),
    (r"\bmaps?\b|\broads?\b|expansion", "map"), (r"other|misc", "other")]
_FIX = re.compile(r"(?i)\bfix|\bpatch|add-?on\b|compat|tweak")
_HINT = re.compile(r"(?i)\b(?:load(?:ed)?|place[ds]?|put)\b[^.\n]{0,20}?\b(above|below|over|under|before|after)\b"
                   r"\s+([^.\n()\]]{2,50})")
_HINT_GENERIC = {"any", "other", "all", "every", "supported", "last", "most", "mods", "others"}
_HINT_SKIP = {"the", "mod", "this", "your", "list", "load", "order", "manager", "in", "of", "a"}


def mod_group(info):
    """Which group a mod (or separator) sorts into."""
    if not info.marker and getattr(info, "content", ""):  # no category: its files decide
        return info.content
    if not info.marker and set(info.categories) <= {"other"} and tag_group(getattr(info, "tags", ())):
        return tag_group(info.tags)  # third opinion: the Steam Workshop tags
    if info.marker or not info.categories:
        text = info.name.lower()
        for pat, g in _WORD_GROUP:
            if re.search(pat, text):
                return g
        return None if info.marker else "other"
    cats = set(info.categories)
    if re.search(r"(?i)loading|background", info.name) and cats & {"ui", "other"}:
        return "backgrounds"
    for cat, g in _CATEGORY_GROUP:
        if cat in cats:
            return g
    return "other"


def _rank(info):
    g = mod_group(info) or "other"
    return GROUPS.index(g) - (0.5 if _FIX.search(info.name) else 0)  # a fix loads above what it fixes


def _hints(infos, keys):
    """[(key, 'above'|'below', target key)] from 'load above the Mustang mod' in names/descriptions,
    only where the words name exactly one other active mod."""
    out = []
    for k in keys:
        info = infos.get(k)
        if info is None:
            continue
        for m in _HINT.finditer(info.name + "\n" + (info.description or "")):
            where, target = m.group(1).lower(), m.group(2).lower()
            words = [w for w in re.findall(r"[a-z0-9]+", target) if w not in _HINT_SKIP and len(w) >= 3]
            if not words or set(words) & _HINT_GENERIC or " or " in target:
                continue
            hits = [o for o in keys if o != k and o in infos and all(w in infos[o].name.lower() for w in words)]
            if len(hits) >= 1 and len({mod_group(infos[h]) for h in hits}) == 1:
                for h in hits:
                    out.append((k, "above" if where in ("above", "over", "before") else "below", h))
    return out


def missing_markers(items, infos):
    """{group: separator key} - installed separators that are off, for groups that have mods on
    but no separator on (the first installed one per group, by name)."""
    keys = [e.split("|", 1)[0] for e in items]
    on_groups = {mod_group(infos[k]) for k in keys if k in infos and infos[k].marker}
    need = {mod_group(infos[k]) for k in keys if k in infos and not infos[k].marker} - on_groups
    out = {}
    for k in sorted(infos, key=lambda k: infos[k].name.lower()):
        info = infos[k]
        if info.marker and k not in keys and not info.problem:
            g = mod_group(info)
            if g in need and g not in out:
                out[g] = k
    return out


def suggest_order(items, infos, add_markers=()):
    """A suggested order for a mod list (entries top first). Separators keep the user's order;
    each mod goes under the separator of its group (or the one closest in the group order if
    there is none), mods under a separator of unknown kind stay there, mods not installed go to
    the bottom. Without separators the whole list is sorted by group. Within a group the user's
    order is kept; fixes/patches go above the rest of their group; 'load above X' hints are
    followed. add_markers: separator keys to switch on as well (from missing_markers); each goes
    in before the first separator of a later group. Returns (new list, report)."""
    items = list(items)
    keys = [e.split("|", 1)[0] for e in items]
    added = []
    for m in sorted((m for m in add_markers if m in infos and m not in keys),
                    key=lambda m: GROUPS.index(mod_group(infos[m]) or "other")):
        r = GROUPS.index(mod_group(infos[m]) or "other")
        at = next((i for i, k in enumerate(keys) if k in infos and infos[k].marker and mod_group(infos[k])
                   and GROUPS.index(mod_group(infos[k])) > r), None)
        if at is None:  # after the last separator's section = the end of the installed mods
            at = len(keys)
        e = entry(m, infos[m].name)
        items.insert(at, e)
        keys.insert(at, m)
        added.append(infos[m].name)
    by_key = dict(zip(keys, items))
    pos = {k: i for i, k in enumerate(keys)}
    missing = [k for k in keys if k not in infos]
    markers = [k for k in keys if k in infos and infos[k].marker]
    mods_ = [k for k in keys if k in infos and not infos[k].marker]
    report = {"groups": {}, "unmatched": {}, "hints": [], "markers": len(markers), "added_markers": added}
    for k in mods_:
        g = mod_group(infos[k])
        report["groups"][g] = report["groups"].get(g, 0) + 1
    if not markers:
        order = sorted(mods_, key=lambda k: (_rank(infos[k]), pos[k]))
    else:
        mgroup = {s: mod_group(infos[s]) for s in markers}
        current = {}  # the separator each mod sits under now
        last = None
        for k in keys:
            if k in mgroup:
                last = k
            else:
                current[k] = last
        sections = {s: [] for s in markers}
        loose = []
        for k in mods_:
            g = mod_group(infos[k])
            here = current.get(k)
            if here is not None and mgroup[here] is None:
                sections[here].append(k)  # the user's own kind of section: leave it there
                continue
            same = [s for s in markers if mgroup[s] == g]
            if same:
                sections[same[0]].append(k)
                continue
            anchors = [s for s in markers if mgroup[s]]
            if not anchors:
                loose.append(k)
                continue
            r = GROUPS.index(g)
            # the closest group; on a tie the one further down (interiors -> tuning parts, not AI traffic)
            best = min(anchors, key=lambda s: (abs(GROUPS.index(mgroup[s]) - r), -GROUPS.index(mgroup[s])))
            sections[best].append(k)
            report["unmatched"].setdefault(g, {}).setdefault(infos[best].name, 0)
            report["unmatched"][g][infos[best].name] += 1
        order = sorted(loose, key=lambda k: (_rank(infos[k]), pos[k]))
        for s in markers:
            order.append(s)
            order += sorted(sections[s], key=lambda k: (_rank(infos[k]), pos[k]))
    # 'load above X': move the mod right above the highest of its targets (or below the lowest)
    for k, where, target in _hints(infos, mods_):
        if k not in order or target not in order:
            continue
        i, t = order.index(k), order.index(target)
        if where == "above" and i > t:
            order.remove(k)
            order.insert(order.index(target), k)
            report["hints"].append(f"{infos[k].name} above {infos[target].name}")
        elif where == "below" and i < t:
            order.remove(k)
            order.insert(order.index(target) + 1, k)
            report["hints"].append(f"{infos[k].name} below {infos[target].name}")
    order += missing
    new = [by_key[k] for k in order]
    report["moved"] = sum(1 for a, b in zip(items, new) if a != b) - len(added)
    return new, report


# ------------------------------------------------------------------------- mods a copy needs
def copy_needs(save, source, units, installed=None, unknown=None):
    """What copying `units` (from `source`, or None = inside this save) needs from mods: None when
    nothing, else {'paths': part files this save may not have, 'found': {key: [paths]}, 'missing':
    [paths in no installed mod], 'entries': {key: 'key|name'}, 'on': keys already on (or queued)
    in this profile, 'queued': keys queued by this app, 'profile': profile folder or None}.
    A copy inside this save is checked too: the vehicle may carry a part from a mod that is switched
    off now (the game then refunds it as a "Missing MOD").
    From another save, parts this save's own vehicles already use count too (its mod may be off
    now); one of those that no installed mod has is left out - this save uses it fine (most likely
    a DLC part the game's part list lacks)."""
    from . import fleet
    src = source or save
    unk = unknown if unknown is not None else fleet.unknown_parts(src, save, units, every=True)
    if not unk:
        return None
    game = save.game
    if installed is None:
        installed = installed_mods(game)
    src_deps, my_deps = deps_of(src), deps_of(save)
    prefer = [k for k in src_deps if k not in my_deps] + list(src_deps)
    found, missing = find_mods(game, list(unk), prefer, installed)
    if source is not None and missing:
        used = fleet._used_paths(save)
        missing = [p for p in missing if p not in used]
        unk = {p: v for p, v in unk.items() if p not in used or any(p in ps for ps in found.values())}
        if not unk:
            return None
    entries = {k: src_deps.get(k) or f"{k}|{mod_name(installed[k])}" for k in found}
    prof = profile_dir(save)
    on = {e.split("|", 1)[0] for e in (active_mods(prof, save.tool) if prof else [])}
    queued = set(getattr(save, "mods_pending", None) or {})
    return {"paths": unk, "found": found, "missing": missing, "entries": entries,
            "on": (on | queued) & set(found), "queued": queued - on, "profile": prof}


def copy_off(need):
    """Keys of the mods a copy needs that are not on in this profile."""
    return [k for k in need["found"] if k not in need["on"]] if need else []


def copy_lines(save, source, need):
    """Preview / warning text for copy_needs: which mods the copies need, which are on. [] when
    there is nothing to say (this save's own vehicles with their mods on)."""
    from . import fleet
    if not need:
        return []
    off = copy_off(need)
    if not source and not off and not need["missing"]:
        return []
    out = ["MODS: these use parts from mods:"]
    for k, paths in need["found"].items():
        name = need["entries"][k].split("|", 1)[-1]
        state = ("switched on for this profile when you press Write save" if k in need["queued"]
                 else "on in this profile" if k in need["on"]
                 else "NO LONGER on in this profile (it was when this vehicle was set up)" if not source
                 else "NOT on in this profile")
        out.append(f"   {name}   ({len(paths)} part(s)) - {state}")
    if need["missing"]:
        folders = fleet.mod_folders(need["missing"])
        out.append(f"   {len(need['missing'])} part(s) are in no mod installed on this PC: "
                   + ", ".join(f"{k} ({n})" for k, n in folders[:6]) + (" ..." if len(folders) > 6 else ""))
        extra = fleet.mods_missing(source, save) if source else []
        if extra:
            out.append("   The other save also used: " + ", ".join(extra[:6])
                       + (f" and {len(extra) - 6} more" if len(extra) > 6 else ""))
    if off and need["profile"]:
        out.append("   Copying offers to switch them on for this profile (done when you press Write save).")
    elif off:
        out.append("   This save isn't in a profile folder, so switch them on in the game's Mod Manager.")
    return out
