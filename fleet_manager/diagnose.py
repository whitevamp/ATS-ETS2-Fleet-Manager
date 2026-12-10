"""Diagnose: one block of text with what a bug report needs - the app's version (git commit),
Python and Windows, the games and their versions, the profile folders found, the save tool,
the running games, and the last lines of each game's game.log.txt. Idea from ts-se-tool-next.

Personal details are taken out, so the block is safe to paste in a public issue: the Windows
user folder becomes ~ and the user name <user>, Steam account numbers become <steam id>,
and profile names (hex folder names) are not listed, only counted."""
import platform
import re
import sys
from pathlib import Path

from . import __version__, sii, storage

PROBLEM_LINES = 25     # the last warnings / errors from game.log.txt
TAIL_LINES = 10        # and its last lines (how the game stopped)


def _app_commit():
    """The git commit the app folder is on ('7987018'), or 'unknown' (a zip download)."""
    git = sii.APP_DIR / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref:"):
            ref = head.split(None, 1)[1]
            f = git / ref
            if f.is_file():
                return f.read_text(encoding="utf-8").strip()[:7]
            packed = (git / "packed-refs").read_text(encoding="utf-8")
            m = re.search(r"^([0-9a-f]{40}) " + re.escape(ref) + "$", packed, re.M)
            return m.group(1)[:7] if m else "unknown"
        return head[:7]
    except OSError:
        return "unknown"


def scrub(text):
    """Take the user folder, user name and Steam account numbers out of `text`."""
    home = str(Path.home())
    user = Path.home().name
    for h in {home, home.replace("\\", "/")}:
        text = re.sub(re.escape(h), "~", text, flags=re.I)
    if len(user) > 2:
        text = re.sub(r"(?<![\w])" + re.escape(user) + r"(?![\w])", "<user>", text, flags=re.I)
    text = re.sub(r"(userdata[\\/])\d+", r"\1<steam id>", text, flags=re.I)
    # a profile folder's name is the profile name in hex
    text = re.sub(r"(profiles[\\/])[0-9A-Fa-f]{4,}", r"\1<profile>", text)
    return text


def _log(game):
    """(the last warnings / errors, the last lines) of the game's game.log.txt."""
    f = storage._documents() / storage.GAMES[game]["title"] / "game.log.txt"
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None, None
    problems = [x for x in lines if "<ERROR>" in x or "<WARNING>" in x]
    return problems[-PROBLEM_LINES:], lines[-TAIL_LINES:]


def report():
    """The whole report as text, personal details taken out."""
    from . import mods
    out = ["ATS/ETS2 Fleet Manager - diagnose", "",
           f"App: version {__version__}, commit {_app_commit()}, folder {sii.APP_DIR}",
           f"Python {platform.python_version()} ({platform.architecture()[0]}), "
           f"{platform.system()} {platform.release()} ({platform.version()})",
           f"Save tool: {'found' if sii.DEFAULT_TOOL.is_file() else 'MISSING'} ({sii.DEFAULT_TOOL})",
           f"Documents: {storage._documents()}"]
    for d in storage._steam_dirs():
        out.append(f"Steam: {d}")
    for game, g in storage.GAMES.items():
        out += ["", f"== {g['title']}"]
        try:
            out.append(f"Version: {mods.game_version(game) or 'not found'}")
        except Exception as e:      # a report must never fail
            out.append(f"Version: error {e}")
        try:
            out.append(f"Running now: {'yes' if storage.game_running(game) else 'no'}")
            profs = storage.find_profiles(game)
            local = [p for p in profs if not p.cloud]
            cloud = [p for p in profs if p.cloud]
            out.append(f"Profiles: {len(local)} local, {len(cloud)} Steam Cloud")
            for folder in sorted({str(p.folder.parent) for p in profs}):
                out.append(f"  in {folder}")
        except Exception as e:
            out.append(f"Profiles: error {e}")
        problems, tail = _log(game)
        if problems is None:
            out.append("game.log.txt: none (the game hasn't run on this PC, or it's elsewhere)")
            continue
        out.append(f"game.log.txt, last {PROBLEM_LINES} warnings / errors ({len(problems)} shown):")
        out += ["  " + line for line in problems] or ["  (none)"]
        out.append(f"game.log.txt, last {TAIL_LINES} lines:")
        out += ["  " + line for line in tail]
    return scrub("\n".join(out))


if __name__ == "__main__":
    for stream in (sys.stdout,):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    print(report())
