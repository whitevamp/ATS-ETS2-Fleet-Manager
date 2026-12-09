"""The player's own career: money, experience and level, skills, ADR classes and coach skills,
plus three quick fixes (pay off loans, refuel, clear cargo damage).

All of it lives on the save's economy unit (skills, experience_points, bus_experience_points)
and bank unit (money_account, loans). Skill limits are the game's def/skill_data.sii: the five
truck skills 0-6, the six coach skills (Coaches DLC, ETS2) 0-3. ADR is a bit mask of the six
hazard classes (bit 0 = class 1 ... bit 5 = class 8). The game gives one skill point per level
but doesn't check the skills against the level, so any mix loads.
"""

from . import bank
from .savegame import part_info

# save field, the game's name (locale skill_*_title)
TRUCK_SKILLS = [("long_dist", "Long Distance"), ("heavy", "High Value Cargo"),
                ("fragile", "Fragile Cargo"), ("urgent", "Just-In-Time Delivery"),
                ("mechanical", "Ecodriving")]
TRUCK_MAX = 6
# (class number, the game's name), in bit order
ADR_CLASSES = [(1, "Explosives"), (2, "Gases"), (3, "Flammable liquids"), (4, "Flammable solids"),
               (6, "Toxic and infectious substances"), (8, "Corrosive substances")]
ADR_ALL = (1 << len(ADR_CLASSES)) - 1
COACH_SKILLS = [("long_duty", "Longer Duties"), ("tight_schedule", "Demanding Timetables"),
                ("satisfaction_decrease", "Premium Service"), ("low_acceleration", "Cushioned Journey"),
                ("satisfaction_increase", "Passenger Favourite"), ("ecodriving", "Ecodriving (coach)")]
COACH_MAX = 3


def _int(unit, key):
    try:
        return int(unit.get(key, "0") or 0)
    except ValueError:
        return 0


# ------------------------------------------------------------------ levels
def level_table(game, kind="truck"):
    """{"xp": [XP to go from level i to i+1, ...], "names": [[from level, rank name], ...]} or
    None (kind "bus": only ETS2 has a coach table)."""
    return part_info(game).get("_levels", {}).get(kind)


def level_of(xp, table):
    """(level, XP into this level, XP this level needs) - level 0 at 0 XP; past the table every
    level needs the last entry's XP (as the game does)."""
    steps = table["xp"]
    level, left = 0, max(0, int(xp))
    for need in steps:
        if left < need:
            return level, left, need
        left -= need
        level += 1
    last = steps[-1]
    return level + left // last, left % last, last


def xp_for_level(level, table):
    """The XP a player has on reaching `level` (0 XP into it)."""
    steps = table["xp"]
    level = max(0, int(level))
    if level <= len(steps):
        return sum(steps[:level])
    return sum(steps) + (level - len(steps)) * steps[-1]


def rank_name(level, table):
    """'Newbie', 'Legend', ... - the rank the game shows for this level."""
    name = ""
    for start, n in table.get("names", []):
        if level >= start:
            name = n
    return name


# ------------------------------------------------------------------ reading
def has_coach(save):
    """Coach skills are in the save (game 1.62+) and the game has coach levels (ETS2)."""
    return (save.economy.get("long_duty") is not None
            and save.economy.get("bus_experience_points") is not None
            and level_table(save.game, "bus") is not None)


def career(save):
    """What the Career page shows: {"money", "xp", "skills": {field: 0-6}, "adr": mask,
    "bus_xp" (None without coaches), "coach": {field: 0-3}}."""
    e = save.economy
    out = {"money": save.money, "xp": _int(e, "experience_points"),
           "skills": {f: max(0, min(TRUCK_MAX, _int(e, f))) for f, _ in TRUCK_SKILLS},
           "adr": _int(e, "adr") & ADR_ALL, "bus_xp": None, "coach": {}}
    if has_coach(save):
        out["bus_xp"] = _int(e, "bus_experience_points")
        out["coach"] = {f: max(0, min(COACH_MAX, _int(e, f))) for f, _ in COACH_SKILLS}
    return out


def points_used(c):
    """Skill points spent on truck skills (each ADR class is one point)."""
    return sum(c["skills"].values()) + bin(c["adr"]).count("1")


# ------------------------------------------------------------------ writing
def apply(save, new):
    """Write the fields of `new` (same shape as career(), any subset) that differ from the save.
    Returns the changes in plain words."""
    e, old, out = save.economy, career(save), []
    g = save.game
    if "money" in new and int(new["money"]) != old["money"]:
        save.bank.set("money_account", str(max(0, int(new["money"]))))
        out.append(f"money {old['money']:,} -> {int(new['money']):,}")
    for key, field, kind in (("xp", "experience_points", "truck"), ("bus_xp", "bus_experience_points", "bus")):
        if new.get(key) is not None and old[key] is not None and int(new[key]) != old[key]:
            v = max(0, int(new[key]))
            e.set(field, str(v))
            t = level_table(g, kind)
            lv = f" (level {level_of(old[key], t)[0]} -> {level_of(v, t)[0]})" if t else ""
            out.append(f"{'coach ' if kind == 'bus' else ''}XP {old[key]:,} -> {v:,}{lv}")
    for key, skills, top in (("skills", TRUCK_SKILLS, TRUCK_MAX), ("coach", COACH_SKILLS, COACH_MAX)):
        for field, name in skills:
            if field in new.get(key, {}) and field in old[key]:
                v = max(0, min(top, int(new[key][field])))
                if v != old[key][field]:
                    e.set(field, str(v))
                    out.append(f"{name} {old[key][field]} -> {v}")
    if "adr" in new and (int(new["adr"]) & ADR_ALL) != old["adr"]:
        v = int(new["adr"]) & ADR_ALL
        e.set("adr", str(v))
        out.append(f"ADR classes {bin(old['adr']).count('1')} -> {bin(v).count('1')}")
    return out


# ------------------------------------------------------------------ quick fixes
def pay_off_loans(save, charge):
    """Remove every bank loan. In Charge mode the money still owed comes off the bank balance
    (refused with ValueError if the balance doesn't cover it). Returns (loans, amount owed)."""
    names = save.bank.get_array("loans")
    owed = bank.owed(save)
    if not names:
        return 0, 0
    if charge:
        if save.money < owed:
            raise ValueError(f"the loans still owe {owed:,} but the bank has {save.money:,}")
        save.bank.set("money_account", str(save.money - owed))
    save.bank.set_array("loans", [])
    save.doc.remove_many([n for n in names if n in save.doc])
    return len(names), owed


def _owned_vehicles(save):
    pl = save.player
    names = set(pl.get_array("trucks")) | set(pl.get_array("buses")) | set(pl.get_array("cars"))
    names |= save._yours()
    return [save.doc[n] for n in names if n in save.doc and save.doc[n].type == "vehicle"]


def needs_fuel(save):
    """Your trucks, buses and cars whose tank isn't full."""
    from .fleet import _hexf      # reads "1" and hex floats like &3f09fe12
    return [u for u in _owned_vehicles(save)
            if u.get("fuel_relative") is not None and _hexf(u.get("fuel_relative")) < 0.999]


def refuel(save):
    """Fill every tank of your trucks, buses and cars. Returns how many were filled."""
    units = needs_fuel(save)
    for u in units:
        u.set("fuel_relative", "1")
    return len(units)


def damaged_cargo(save):
    """Trailers carrying damaged cargo."""
    from .fleet import _hexf
    return [u for u in save.doc.of_type("trailer") if _hexf(u.get("cargo_damage", "0")) > 0]


def clear_cargo_damage(save):
    """Set the cargo damage of every trailer to 0. Returns how many trailers had some."""
    units = damaged_cargo(save)
    for u in units:
        u.set("cargo_damage", "0")
    return len(units)
