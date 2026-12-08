"""Purchase record: which vehicles this tool added, and whether they were paid for.

Keeps Free mode from turning into a money printer: a truck/trailer added for free sells for
nothing; one bought in Charge mode sells for what the game pays (the price without the paint
job, less km and wear). Vehicles bought in the game itself aren't in the record and sell the same way.

Vehicles are found by license plate (per game + profile): the game renames the save's
_nameless unit ids every time it saves, but keeps plates, and every copy this tool makes gets
its own plate. Records are only stored once the save is written (storage.write_save calls
flush), so changes that are thrown away never count.

The record is a SQLite file next to the backups (purchases.sqlite) - Python's own sqlite3.
"""

import datetime
import sqlite3

from . import sii

DB_PATH = sii.APP_DIR / "purchases.sqlite"


def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("""CREATE TABLE IF NOT EXISTS purchases (
                       game TEXT NOT NULL, profile TEXT NOT NULL, plate TEXT NOT NULL,
                       kind TEXT, mode TEXT NOT NULL, paid INTEGER NOT NULL,
                       added TEXT, PRIMARY KEY (game, profile, plate))""")
    return con


def profile_key(save):
    """The profile folder name (the same for every save slot of one profile)."""
    parts = save.slot_dir.parts
    return parts[-3] if len(parts) >= 3 else str(save.slot_dir)


def plate_of(save, unit):
    v = save.doc[unit].get("license_plate", '""') if unit in save.doc else '""'
    return v.strip('"')


def _pending(save):
    if not hasattr(save, "ledger_pending"):
        save.ledger_pending = []
    return save.ledger_pending


def note_bought(save, unit, kind, charged, paid):
    """Remember a vehicle the tool just added (kept in memory until the save is written)."""
    plate = plate_of(save, unit)
    if plate:
        _pending(save).append(("add", plate, kind, "charge" if charged else "free", paid if charged else 0))


def note_sold(save, plate):
    if plate:
        _pending(save).append(("del", plate, None, None, None))


def lookup(save):
    """{plate: (mode, paid)} for this game + profile, including changes not written yet."""
    out = {}
    try:
        with _connect() as con:
            for plate, mode, paid in con.execute(
                    "SELECT plate, mode, paid FROM purchases WHERE game=? AND profile=?",
                    (save.game, profile_key(save))):
                out[plate] = (mode, paid)
    except sqlite3.Error:
        pass  # no record readable: everything sells as the game would sell it
    for op, plate, kind, mode, paid in _pending(save):
        if op == "add":
            out[plate] = (mode, paid)
        else:
            out.pop(plate, None)
    return out


def flush(save):
    """Store the pending records (called after the save file was written)."""
    ops = _pending(save)
    if not ops:
        return
    now = datetime.datetime.now().isoformat(timespec="seconds")
    key = (save.game, profile_key(save))
    with _connect() as con:
        for op, plate, kind, mode, paid in ops:
            if op == "add":
                con.execute("INSERT OR REPLACE INTO purchases VALUES (?,?,?,?,?,?,?)",
                            key + (plate, kind, mode, paid, now))
            else:
                con.execute("DELETE FROM purchases WHERE game=? AND profile=? AND plate=?", key + (plate,))
    con.close()
    ops.clear()
