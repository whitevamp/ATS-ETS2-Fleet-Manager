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


# ------------------------------------------------------------------ your day
# Tiredness: player.driving_time and time_since_mandatory_break (minutes); a sleep brings both
# back to 0. The police record: economy.police_offence_log, with detailed_history_entries[]
# (police_offence_log_entry units) and per-kind offence_total_counts[] / offence_total_fines[].
# Fines were paid when given, so clearing the record doesn't touch the bank. The clock:
# economy.game_time in minutes (0 = Monday 00:00), copied to info.sii's "time"; it only moves
# forward, as in the game. HQ: player.hq_city, one of the cities you own a garage in.
DAY = 1440
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
CLOCK_CHOICES = [("Morning", 8), ("Noon", 12), ("Evening", 18), ("Night", 22)]


def tired_minutes(save):
    """Minutes driven since the last sleep (the bigger of the two counters)."""
    return max(_int(save.player, "driving_time"), _int(save.player, "time_since_mandatory_break"))


def rest(save):
    """Rested, as after a sleep. Returns True if anything changed."""
    changed = False
    for f in ("driving_time", "time_since_mandatory_break"):
        if save.player.get(f) is not None and _int(save.player, f):
            save.player.set(f, "0")
            changed = True
    return changed


def _police_log(save):
    log = save.economy.get("police_offence_log")
    return save.doc[log] if log and log in save.doc else None


def offences(save):
    """(offences on the record, their fines in total)."""
    log = _police_log(save)
    if log is None:
        return 0, 0
    n = sum(int(v or 0) for v in log.get_array("offence_total_counts") if str(v).lstrip("-").isdigit())
    n = max(n, len(log.get_array("detailed_history_entries")))
    fines = sum(int(v or 0) for v in log.get_array("offence_total_fines") if str(v).lstrip("-").isdigit())
    return n, fines


def clear_record(save):
    """Clear the police record (the bank is left alone). Returns the offences cleared."""
    log = _police_log(save)
    n, _ = offences(save)
    if log is None or not n:
        return 0
    entries = log.get_array("detailed_history_entries")
    log.set_array("detailed_history_entries", [])
    save.doc.remove_many([e for e in entries if e in save.doc])
    for f in ("offence_total_counts", "offence_total_fines"):
        log.set_array(f, ["0"] * len(log.get_array(f)))
    return n


def clock(save):
    """(day number from 1, weekday name, 'HH:MM')."""
    t = _int(save.economy, "game_time")
    return t // DAY + 1, WEEKDAYS[(t // DAY) % 7], f"{t % DAY // 60:02d}:{t % 60:02d}"


def on_job(save):
    return any((save.player.get(k) or "null") != "null"
               for k in ("current_job", "current_bus_job", "current_car_job"))


def skip_to(save, hour):
    """Move the clock forward to the next `hour`:00. Returns the minutes skipped."""
    now = _int(save.economy, "game_time")
    then = now - now % DAY + max(0, min(23, int(hour))) * 60
    if then <= now:
        then += DAY
    save.economy.set("game_time", str(then))
    return then - now


# In every save looked at (13 profiles, both games) the HQ is the garage holding the player's
# seat (driver_player in its drivers[]) with the player's truck in the same slot of vehicles[].
# So moving the HQ moves that seat and truck to an empty slot (no truck, no driver) there.
def _seat(save):
    """(garage unit name, slot) of the player's seat, or (None, -1)."""
    for g in save.garages():
        if g.player_slot >= 0:
            return g.name, g.player_slot
    return None, -1


def _empty_slot(save, garage):
    u = save.doc[garage]
    v, d = u.get_array("vehicles"), u.get_array("drivers")
    return next((i for i in range(min(len(v), len(d))) if v[i] == "null" and d[i] == "null"), -1)


def hq_choices(save):
    """{city: why not (or "")} for every garage you own, except the current HQ."""
    hq = save.player.get("hq_city")
    out = {}
    for g in save.garages():
        if g.owned and g.city != hq:
            out[g.city] = "" if _empty_slot(save, g.name) >= 0 else "no empty slot (no truck, no driver)"
    return out


def set_hq(save, city):
    """Make `city` the headquarters: your seat and your truck move into an empty slot there."""
    why = hq_choices(save).get(city)
    if why is None:
        raise ValueError(f"you don't own a garage in {city}" if save.player.get("hq_city") != city
                         else f"{city} is already your headquarters")
    if why:
        raise ValueError(why)
    src, slot = _seat(save)
    dst = "garage." + city
    i = _empty_slot(save, dst)
    if src is not None:
        su, du = save.doc[src], save.doc[dst]
        sv, sd = su.get_array("vehicles"), su.get_array("drivers")
        dv, dd = du.get_array("vehicles"), du.get_array("drivers")
        dv[i], dd[i] = sv[slot], sd[slot]
        sv[slot], sd[slot] = "null", "null"
        su.set_array("vehicles", sv)
        su.set_array("drivers", sd)
        du.set_array("vehicles", dv)
        du.set_array("drivers", dd)
    save.player.set("hq_city", city)
    return True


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


# How full Refuel fills a tank. The game takes more than full: 150% was tested in game by Leon
# Larsson's truck-save-editor (about 1.5 tanks of range); more than that is untested, so not offered.
FUEL_LEVELS = (("Full (100%)", 1.0), ("150% (extra range)", 1.5))


def needs_fuel(save, level=1.0):
    """Your trucks, buses and cars whose tank is below `level` (1 = full)."""
    from .fleet import _hexf      # reads "1" and hex floats like &3f09fe12
    return [u for u in _owned_vehicles(save)
            if u.get("fuel_relative") is not None and _hexf(u.get("fuel_relative")) < level - 0.001]


def refuel(save, level=1.0):
    """Fill every tank of your trucks, buses and cars to `level` (1 = full, 1.5 = 150%).
    Tanks already above it are left alone. Returns how many were filled."""
    if level not in dict((v, k) for k, v in FUEL_LEVELS):
        raise ValueError(f"fuel level {level} isn't offered")
    from .fleet import _save_num  # 1.5 -> "&3fc00000", as the game writes it
    units = needs_fuel(save, level)
    for u in units:
        u.set("fuel_relative", _save_num(str(level)))
    return len(units)


# ------------------------------------------------------------ the current job
# player.current_job -> a player_job unit: cargo, source/target_company
# (company.volatile.<company>.<city>), planned_distance_km, time_upper_limit (game minutes;
# 4294967295 = no deadline, as external contracts have), company_truck, company_trailer, special.
NO_DEADLINE = "4294967295"
JOB_KINDS = {"freight": "Freight market / external contract", "quick": "Quick job",
             "own": "Cargo market (your own trailer)", "special": "Special transport"}


def current_job(save):
    """The player_job unit you're driving now, or None (also None for an ATS car job)."""
    jid = (save.player.get("current_job") or "null") if save.player is not None else "null"
    return save.doc.units.get(jid) if jid != "null" else None


def job_kind(job):
    if (job.get("special") or "null") != "null":
        return "special"
    if (job.get("company_truck") or "null") != "null":
        return "quick"
    if (job.get("company_trailer") or "null") == "null":
        return "own"
    return "freight"


def job_summary(save, job):
    """{'kind', 'cargo', 'from', 'to', 'km', 'left' (minutes to the deadline, None = none)}."""
    from .stats import cargo_name, company_name
    from .savegame import city_name

    def place(field):
        parts = (job.get(field) or "").split(".")
        if len(parts) >= 4:
            return f"{company_name(save.game, parts[2])}, {city_name(save.game, parts[3])}"
        return "-"     # special transports keep their route in the special unit
    limit = job.get("time_upper_limit") or NO_DEADLINE
    left = None if limit == NO_DEADLINE else _int_text(limit) - _int(save.economy, "game_time")
    return {"kind": job_kind(job), "cargo": cargo_name(save.game, (job.get("cargo") or "").split(".")[-1]),
            "from": place("source_company"), "to": place("target_company"),
            "km": _int_text(job.get("planned_distance_km") or "0"), "left": left}


def _int_text(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _reachable(doc):
    """Names of every unit reachable from the economy unit (the game reads a save as one tree
    from there and refuses a file with a second one: "There are multiple unit trees")."""
    root = next((u.name for u in doc.of_type("economy")), None)
    seen, todo = set(), [root] if root else []
    while todo:
        n = todo.pop()
        if n in seen or n not in doc.units:
            continue
        seen.add(n)
        todo.extend(v for _, v in doc.units[n].fields if v in doc.units and v not in seen)
    return seen


def remove_deadline(save):
    """No deadline for the current job, as external contracts have (time_upper_limit)."""
    job = current_job(save)
    if job is None:
        raise ValueError("You're not on a job")
    job.set("time_upper_limit", NO_DEADLINE)


def cancel_job(save):
    """Cancel the current job without a fee. Returns how ('direct' / 'quick travel').
    Freight market and external contract jobs (your truck, a company trailer): as Leon Larsson's
    truck-save-editor does, tested in game - current_job null, the company trailer unhitched,
    and the job and trailer units (now cut off from the save's tree) removed. Your truck stays
    where it is. Other kinds (quick job, cargo market, special transport): the game's own free
    quick travel, whose "Game change detected" cancels unfinished deliveries without penalty."""
    job = current_job(save)
    if job is None:
        raise ValueError("You're not on a job")
    if job_kind(job) != "freight":
        if save.player.get("schedule_quick_travel") is None:
            raise ValueError("This save has no quick travel setting (older game version), so "
                             "this kind of job can't be cancelled here")
        save.player.set("schedule_quick_travel", "true")
        save.player.set("schedule_transfer_to_hq", "false")
        return "quick travel"
    before = _reachable(save.doc)
    trailer = job.get("company_trailer")
    p = save.player
    p.set("current_job", "null")
    if p.get("assigned_trailer") == trailer:            # older saves
        p.set("assigned_trailer", "null")
        if p.get("assigned_trailer_connected") is not None:
            p.set("assigned_trailer_connected", "false")
    for pv in save.doc.of_type("player_vehicles"):      # newer saves
        if pv.get("trailer") == trailer:
            pv.set("trailer", "null")
            if pv.get("stored_trailer_attached") is not None:
                pv.set("stored_trailer_attached", "false")
            if pv.get("stored_trailer_placements") is not None:
                pv.set_array("stored_trailer_placements", [])
    # The job's GPS route (where you were, where it goes): saves without a job have both lists
    # empty. Left in, the route stayed on the GPS and the map (user, in ATS, 2026-12-09).
    # Roads to avoid (stored_gps_avoid_waypoints) are the player's own and stay.
    for e in save.doc.of_type("economy"):
        for key in ("stored_gps_behind_waypoints", "stored_gps_ahead_waypoints"):
            if e.get(key) is not None:
                e.set_array(key, [])
    gone = before - _reachable(save.doc)
    save.doc.remove_many(gone)
    return "direct"


def quick_travel_problem(save):
    """Why a free quick travel can't be asked for now ("" = it can).
    The game cancels unfinished deliveries when it does it, so not during a job."""
    p = save.player
    if p is None or p.get("schedule_quick_travel") is None:
        return "This save has no quick travel setting (older game version)"
    if on_job(save):
        return "Not during a job (the game would cancel it): deliver it first"
    if not p.get_array("trucks") and (p.get("assigned_truck") or "null") == "null":
        return "You have no truck of your own to move"
    return ""


def quick_travel_set(save):
    return save.player is not None and save.player.get("schedule_quick_travel") == "true"


def schedule_quick_travel(save):
    """Ask the game for its free quick travel when the save loads (player.schedule_quick_travel).
    Tested in game by Leon Larsson's truck-save-editor (2026-11-22): the game says "Game change
    detected", moves the vehicles to a safe place and shows its quick travel map once for each
    of your vehicles (truck, then coach), any visited city, free. The player picks the city.
    schedule_transfer_to_hq did nothing there, so it's only turned off."""
    why = quick_travel_problem(save)
    if why:
        raise ValueError(why)
    save.player.set("schedule_quick_travel", "true")
    save.player.set("schedule_transfer_to_hq", "false")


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


# ------------------------------------------------------------------------- locked game screens
# economy.screen_access_list holds the game's screens a career has NOT unlocked yet. The game
# takes one off when the career first earns it while playing: Skills at the first level-up,
# Truck Manager at the first truck bought, and so on. A screen left on the list stays greyed out
# whatever else the save holds, so a level, truck, trailer, driver or agency added by this app
# would leave its screen locked. Idea from Leon Larsson's truck-save-editor (MIT); our own code.
TRUCK_CAREER_FIELDS = ("experience_points", "adr") + tuple(f for f, _ in TRUCK_SKILLS)
COACH_CAREER_FIELDS = ("bus_experience_points",) + tuple(f for f, _ in COACH_SKILLS)
EARNED_SCREENS = (   # (what earns them, screens)
    ("Skills", ("screen.skills",)),
    ("Coach skills", ("screen.bus.skills",)),
    ("Truck Manager", ("screen.truckman", "truck.upgrades", "truck.diag", "jobs.company")),
    ("Trailer Manager", ("screen.trailerman", "trailer.upgrades")),
    ("Driver Manager", ("screen.driverman",)),
    ("Recruitment agencies", ("screen.recruit",)),
)


def _has_any(save, fields):
    for f in fields:
        try:
            if int(save.economy.get(f, "0") or 0) > 0:
                return True
        except ValueError:
            pass
    return False


def _earned(save):
    """{label: earned?} for EARNED_SCREENS, from what the career holds."""
    pl, doc = save.player, save.doc
    hired = any(d in doc and doc[d].type == "driver_ai" for d in pl.get_array("drivers"))
    return {"Skills": _has_any(save, TRUCK_CAREER_FIELDS),
            "Coach skills": _has_any(save, COACH_CAREER_FIELDS),
            "Truck Manager": bool(pl.get_array("trucks")),
            "Trailer Manager": bool(pl.get_array("trailers")),
            "Driver Manager": hired,
            "Recruitment agencies": bool(save.economy.get_array("unlocked_recruitments"))}


def locked_earned(save):
    """Labels of screens the career has earned but the game still has locked."""
    locked = {x.strip('"') for x in save.economy.get_array("screen_access_list")}
    earned = _earned(save)
    return [label for label, screens in EARNED_SCREENS
            if earned[label] and any(s in locked for s in screens)]


def unlock_earned_screens(save):
    """Take the earned screens off the locked list, as the game would have. Returns their labels."""
    labels = locked_earned(save)
    if not labels:
        return []
    off = {s for label, screens in EARNED_SCREENS if label in labels for s in screens}
    a = save.economy.get_array("screen_access_list")
    save.economy.set_array("screen_access_list", [x for x in a if x.strip('"') not in off])
    return labels
