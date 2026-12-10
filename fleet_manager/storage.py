"""Finding games/profiles/save slots, backups, and writing the edited save."""

import datetime
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import sii

GAMES = {
    "ETS2": {"title": "Euro Truck Simulator 2", "appid": "227300", "exe": "eurotrucks2.exe"},
    "ATS": {"title": "American Truck Simulator", "appid": "270880", "exe": "amtrucks.exe"},
}
BACKUP_DIR = sii.APP_DIR / "backups"


def _documents():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            return Path(os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0]))
    except OSError:
        return Path.home() / "Documents"


def _steam_dirs():
    dirs = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            dirs.append(Path(winreg.QueryValueEx(k, "SteamPath")[0]))
    except OSError:
        pass
    for d in (r"C:\SteamApps", r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"):
        dirs.append(Path(d))
    seen, out = set(), []
    for d in dirs:
        key = str(d).lower().replace("/", "\\")
        if key not in seen and d.is_dir():
            seen.add(key)
            out.append(d)
    return out


@dataclass
class Profile:
    game: str
    folder: Path
    cloud: bool

    @property
    def name(self):
        try:
            return bytes.fromhex(self.folder.name).decode("utf-8")
        except ValueError:
            return self.folder.name

    def slots(self):
        save = self.folder / "save"
        if not save.is_dir():
            return []
        found = [d for d in save.iterdir() if d.is_dir() and (d / "game.sii").is_file()]
        return sorted(found, key=lambda d: (d / "game.sii").stat().st_mtime, reverse=True)


def profile_name_of(slot_dir):
    """The profile name for a save slot folder (<profile>/save/<slot>), or None if the folder
    isn't inside a profile (e.g. a copy opened with 'Open a save folder')."""
    slot_dir = Path(slot_dir)
    if slot_dir.parent.name.lower() != "save":
        return None
    return Profile("", slot_dir.parent.parent, False).name


def find_profiles(game):
    g = GAMES[game]
    out = []
    local = _documents() / g["title"] / "profiles"
    if local.is_dir():
        out += [Profile(game, p, False) for p in local.iterdir() if (p / "save").is_dir()]
    for steam in _steam_dirs():
        ud = steam / "userdata"
        if ud.is_dir():
            for user in ud.iterdir():
                remote = user / g["appid"] / "remote" / "profiles"
                if remote.is_dir():
                    out += [Profile(game, p, True) for p in remote.iterdir() if (p / "save").is_dir()]
    return out


def installed_games():
    return [g for g in GAMES if find_profiles(g)]


def slot_label(slot):
    """Save name from info.sii (if readable) + time of the save."""
    when, name = slot_info(slot)
    return f"{slot.name:<16} {when:%Y-%m-%d %H:%M}  {name}"


def slot_info(slot):
    """(time of the save, save name from info.sii or "")."""
    when = datetime.datetime.fromtimestamp((slot / "game.sii").stat().st_mtime)
    name = ""
    info = slot / "info.sii"
    if info.is_file():
        try:
            text, _ = sii.read_text(info)
            doc, _ = sii.parse(text, "info")
            name = next(iter(doc.units.values())).get("name", "").strip('"')
        except Exception:
            pass
    return when, name


def game_running(game):
    exe = GAMES[game]["exe"]
    try:
        res = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe}", "/NH"],
                             capture_output=True, text=True, timeout=15)
        return exe.lower() in res.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


def _backup_folder(save):
    parts = list(save.slot_dir.parts)
    profile = parts[-3] if len(parts) >= 3 else "save"
    try:
        profile = bytes.fromhex(profile).decode("utf-8")
    except ValueError:
        pass
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in profile)
    return BACKUP_DIR / save.game / safe / save.slot_dir.name


def backup(save):
    """Copy the slot's original files (as the game wrote them) to backups/<game>/<profile>/<slot>/<time>/."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = _backup_folder(save) / stamp
    dest.mkdir(parents=True, exist_ok=False)
    for f in save.slot_dir.iterdir():
        if f.is_file() and not f.name.endswith(".tmp"):
            shutil.copy2(f, dest / f.name)
    (dest / "ORIGINAL_LOCATION.txt").write_text(str(save.slot_dir), encoding="utf-8")
    return dest


def list_backups(save):
    folder = _backup_folder(save)
    if not folder.is_dir():
        return []
    return sorted((d for d in folder.iterdir() if d.is_dir()), reverse=True)


def restore(backup_dir, slot_dir):
    for f in Path(backup_dir).iterdir():
        if f.is_file() and f.name != "ORIGINAL_LOCATION.txt":
            shutil.copy2(f, Path(slot_dir) / f.name)


def is_cloud(slot_dir):
    """A Steam Cloud save (...\\Steam\\userdata\\<id>\\<appid>\\remote\\profiles\\...)."""
    parts = [p.lower() for p in Path(slot_dir).parts]
    return "userdata" in parts and "remote" in parts


def save_name(save):
    """The name the game's load menu shows for this slot (its info.sii name, or Autosave / the number)."""
    if save.info_doc is not None:
        name = next(iter(save.info_doc.units.values())).get("name", "").strip('"')
        if name and not name.startswith("@@"):     # "@@noname_save_game@@": an unnamed save
            return name
    n = save.slot_dir.name
    return "Autosave" if n.lower().startswith("autosave") else f"Save {n}"


def write_new_slot(save, name=None):
    """Write the edited save into a NEW slot of the same profile (the next free number), named
    `name` (default "<this slot's name> (edited)"); the original slot is left as it is. From here
    on `save` is that new slot, so a later Write save goes there too. Local profiles only: on
    Steam Cloud the game lists only saves it wrote itself (tested by Leon Larsson's
    truck-save-editor). Returns the new folder; raises ValueError / OSError."""
    if is_cloud(save.slot_dir):
        raise ValueError("Write as new save doesn't work with Steam Cloud saves (the game only lists "
                         "cloud saves it wrote itself). It needs a profile with Steam Cloud sync turned off "
                         "(in the game: edit the profile, Connectivity, untick Steam cloud synchronisation)")
    if save.info_doc is None:
        raise ValueError("this slot has no info.sii to name the new save with")
    saves = save.slot_dir.parent
    nums = [int(p.name) for p in saves.iterdir() if p.is_dir() and p.name.isdigit()]
    new = saves / str(max(nums, default=0) + 1)
    new.mkdir()
    old = save.slot_dir
    name = (name or f"{save_name(save)} (edited)").replace('"', "'")
    try:
        for f in old.iterdir():       # its pictures and anything else; the save is written below
            if f.is_file() and f.name not in ("game.sii", "info.sii") and not f.name.endswith(".tmp"):
                shutil.copy2(f, new / f.name)
        next(iter(save.info_doc.units.values())).set("name", f'"{name}"')
        save.slot_dir, save.path = new, new / "game.sii"
        save.info_text = None         # info.sii must be written in the new slot
        write_save(save)
        if not (new / "info.sii").is_file():
            sii.write_text_atomic(new / "info.sii", save.info_doc.text())
        text, _ = sii.read_text(new / "game.sii", None)    # read it back before calling it saved
        if text != save.doc.text():
            raise OSError("the new slot didn't read back as written")
    except Exception:
        save.slot_dir, save.path = old, old / "game.sii"
        shutil.rmtree(new, ignore_errors=True)   # a half-written slot isn't left for the game
        raise
    save.info_text = save.info_doc.text()
    if isinstance(getattr(save, "info", None), dict):
        save.info["name"] = name
    return new


def write_save(save):
    """Write the edited save over the slot's game.sii (plain text; the game reads it as is)."""
    out = save.slot_dir / "game.sii"
    from . import career
    # the game's screens this career has earned (Skills, Truck Manager...) come off its locked list
    save.screens_unlocked = career.unlock_earned_screens(save)
    save.sync_info()
    sii.write_text_atomic(out, save.doc.text())
    if save.info_dirty():  # keep the save-list summary in step
        sii.write_text_atomic(save.slot_dir / "info.sii", save.info_doc.text())
        save.info_text = save.info_doc.text()
    from . import ledger
    try:
        ledger.flush(save)  # the purchase record only counts what was really written
    except Exception as e:  # never let the record stop a save that is already written
        print(f"purchase record not updated: {e}")
    from . import mods
    save.mods_written = None
    try:  # mods queued by Copy from save: switch them on in the profile (profile.sii backed up)
        save.mods_written = mods.flush(save)
    except Exception as e:  # the save itself is written; say so instead of failing
        save.mods_written = e
    return out
