"""Build the part price tables the app falls back on when a save has `refund: 0`.

A truck bought as-is from a dealer is saved with every part's refund at 0 (the game fills the
refunds in once the truck is customised), so its price can't be read from the save. The game's
own part definitions carry the price:  /def/vehicle/.../<part>.sii  ->  price: 600

    python tools\\build_price_table.py            (uses C:\\ets2_src and C:\\ats_src)
    python tools\\build_price_table.py ETS2 D:\\my_extracted_ets2
    python tools\\build_price_table.py --compat-only     (only the parts map, compat_<game>.json.gz)
    python tools\\build_price_table.py --hookups-only    (only hookups_<game>.json.gz, from the game)
    python tools\\build_price_table.py --names-only      (only level tables, cargo and company names)

Writes fleet_manager/data/parts_<game>.json.gz : {"/def/vehicle/...sii": price, ...}
and parts_info_<game>.json.gz : details the game shows for a truck (engine power/torque lines,
gearbox/cabin/chassis name keys, fuel tank size) - {path: {"n": name, "i": [info], "t": litres}}.
The English text for those keys ("@@transmission_powershift_g281_12@@" -> "PowerShift G281-12")
is read from the game's own locale.scs (tools/hashfs.py) and stored in parts_info under "_locale".
hookups_<game>.json.gz : {"light2.addon_hookup": 80, ...} - the lights, toys and horns an add-on
part carries (a part's slot_hookup[] in the save), read straight from the installed game's .scs.
Re-run after a game update or new DLC (extract the defs first with extract_scs.py --defs-only).
"""

import gzip
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "fleet_manager" / "data"
SOURCES = {"ETS2": Path(r"C:\ets2_src"), "ATS": Path(r"C:\ats_src")}
GAME_DIRS = {"ETS2": Path(r"C:\SteamApps\steamapps\common\Euro Truck Simulator 2"),
             "ATS": Path(r"C:\SteamApps\steamapps\common\American Truck Simulator")}
LANG = "en_us"
# Recruitment agency cities: the unlock-mod builders find them on the extracted map (agency
# prefabs inside city areas) and write them into their game.sii template. Re-run those builders
# after a map DLC, then this script.
_MODS = ROOT.parent / "scripting_folder"
AGENCY_SOURCES = {
    "ATS": _MODS / "ATS_Unlock_Mod/build/cheat_all_cities_dealers_garages_unlocked/def/initial_save/normal/game.sii",
    "ETS2": _MODS / "ETS2_Unlock_Mod/build/cheat_ets2_all_cities_dealers_garages_unlocked/def/initial_save/normal/game.sii",
}

ACCESSORY = re.compile(r"^\s*accessory_\w*data\s*:", re.M)
PRICE = re.compile(r"^\s*price\s*:\s*(\d+)", re.M)
DETAIL = re.compile(r"^\s*accessory_(truck|engine|transmission|chassis|cabin|trailer|trailer_body)_data\s*:", re.M)
KEYVAL = re.compile(r'key\[\]\s*:\s*"([^"]*)"\s*\n\s*val\[\]\s*:\s*"((?:[^"\\]|\\.)*)"')
TOKEN = re.compile(r"@@(\w+)@@")


def read_locale(game):
    """{key: English text} from the game's locale.scs (locale/common.sui + locale/<LANG>/*)."""
    sys.path.insert(0, str(ROOT))
    from tools.hashfs import HashFS
    arc = GAME_DIRS[game] / "locale.scs"
    if not arc.is_file():
        print(f"  {game}: {arc} not found - names stay as guesses")
        return {}
    out = {}
    with HashFS(arc) as fs:
        # *override* files last: they win (ATS renames ranks there - "Professional" at level 20)
        names = sorted((n for n in fs.listdir(f"locale/{LANG}") if not n.startswith("/")),
                       key=lambda n: "override" in n)
        files = ["locale/common.sui"] + [f"locale/{LANG}/{n}" for n in names]
        for f in files:
            text = fs.read(f).decode("utf-8-sig", "replace")
            for k, v in KEYVAL.findall(text):
                out[k] = v.replace('\\"', '"')
    return out
NAME = re.compile(r'^\s*name\s*:\s*"([^"]*)"', re.M)
INFO = re.compile(r'^\s*info\[\]\s*:\s*"([^"]*)"', re.M)
TANK = re.compile(r"^\s*(?:fuel_)?tank_size\s*:\s*(\d+)", re.M)
SIZE = re.compile(r"^\s*size\s*:\s*\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*\)", re.M)
LIFT = re.compile(r"^\s*liftable_axle\[\]\s*:\s*(\w+)", re.M)
STEER = re.compile(r"^\s*steerable_axle\[\]\s*:\s*(\w+)", re.M)
POWERED = re.compile(r"^\s*powered_axle\[\]\s*:\s*(\w+)", re.M)
TRUCK_BODY = re.compile(r"/def/vehicle/truck/[^/]+/(cabin|chassis)/")
BODYTYPE = re.compile(r"^\s*body_type\s*:\s*(\w+)", re.M)
CHAINTYPE = re.compile(r"^\s*chain_type\s*:\s*(\w+)", re.M)


CITY_UNIT = re.compile(r"city_data\s*:\s*city\.(\w+)")
CITY_NAME = re.compile(r'^\s*city_name\s*:\s*"([^"]*)"', re.M)
CITY_COUNTRY = re.compile(r"^\s*country\s*:\s*(\w+)", re.M)
COUNTRY_UNIT = re.compile(r"country_data\s*:\s*country\.data\.(\w+)")
COUNTRY_CODE = re.compile(r'^\s*country_code\s*:\s*"([^"]*)"', re.M)


CITY_LOCALIZED = re.compile(r'^\s*city_name_localized\s*:\s*"@@(\w+)@@"', re.M)


def read_cities(src, loc=None):
    """{city id: name the game shows} from def/city/*.sui ('corpus_chris' -> 'Corpus Christi').
    The English game shows city_name_localized ('@@athens@@' -> 'Athens') when the city has one,
    else city_name (the local spelling, 'Αθήνα'). A name used by more than one city gets its
    state/country code ('Aberdeen, SD')."""
    loc = loc or {}
    codes = {}
    for f in (src / "def" / "country").glob("*.sui"):
        text = f.read_text(encoding="utf-8", errors="replace")
        u, c = COUNTRY_UNIT.search(text), COUNTRY_CODE.search(text)
        if u and c:
            codes[u.group(1)] = c.group(1)
    found = {}
    for f in (src / "def" / "city").glob("*.sui"):
        text = f.read_text(encoding="utf-8", errors="replace")
        for block in re.split(r"(?=city_data\s*:)", text):
            u, n = CITY_UNIT.search(block), CITY_NAME.search(block)
            if u and n:
                c = CITY_COUNTRY.search(block)
                key = CITY_LOCALIZED.search(block)
                name = loc.get(key.group(1)) if key else None
                found[u.group(1)] = ((name or n.group(1)).strip(), c.group(1) if c else "")
    count = {}
    for name, _ in found.values():
        count[name] = count.get(name, 0) + 1
    return {cid: (f"{name}, {codes.get(ctry, ctry.replace('_', ' ').title())}" if count[name] > 1 else name)
            for cid, (name, ctry) in sorted(found.items())}


DRIVER_NAME = re.compile(r'^\s*name\[(\d+)\]\s*:\s*"([^"]*)"', re.M)


def read_driver_names(game):
    """{'110': '+Sophie I.', ...} from locale.scs locale/en_gb/driver_names.sii: name[N] is the
    save's driver.N; the game marks female drivers with a leading '+'."""
    sys.path.insert(0, str(ROOT))
    from tools.hashfs import HashFS
    arc = GAME_DIRS[game] / "locale.scs"
    if not arc.is_file():
        return {}
    with HashFS(arc) as fs:
        for lang in (LANG, "en_gb"):
            path = f"locale/{lang}/driver_names.sii"
            if fs.exists(path):
                text = fs.read(path).decode("utf-8-sig", "replace")
                return {str(int(n)): v for n, v in DRIVER_NAME.findall(text)}
    return {}


LEVEL_XP = re.compile(r"^\s*level_xp\[(\d+)\]\s*:\s*(\d+)", re.M)
LEVEL_NAME = re.compile(r'^\s*level_names\[\]\s*:\s*"(\d+)\|@@(\w+)@@"', re.M)


def read_levels(src, loc):
    """The XP each level needs and the rank names, for trucks and (ETS2) coaches:
    {"truck": {"xp": [200, 500, ...], "names": [[0, "Newbie"], ...]}, "bus": {...}}.
    From def/economy_data_xp.sii and def/bus_economy_data_xp.sii; levels past the table need
    the last entry's XP each."""
    out = {}
    for kind, name in (("truck", "economy_data_xp.sii"), ("bus", "bus_economy_data_xp.sii")):
        f = src / "def" / name
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8-sig", errors="replace")
        xp = [int(v) for _, v in sorted(((int(i), v) for i, v in LEVEL_XP.findall(text)))]
        names = [[int(lv), loc.get(key, key)] for lv, key in LEVEL_NAME.findall(text)]
        if xp:
            out[kind] = {"xp": xp, "names": names}
    return out


CARGO_UNIT = re.compile(r"cargo_data\s*:\s*cargo\.(\w+)")
COMPANY_UNIT = re.compile(r"company_permanent\s*:\s*company\.permanent\.(\w+)")
QUOTED_NAME = re.compile(r'^\s*name\s*:\s*"([^"]*)"', re.M)


def read_unit_names(folder, unit, loc):
    """{token: English name} from def/cargo/*.sui (name "@@cn_apples@@") or def/company/*.sui
    (name "18 Wheels") - what the delivery log shows."""
    out = {}
    if not folder.is_dir():
        return out
    for f in sorted(folder.glob("*.sui")):
        text = f.read_text(encoding="utf-8-sig", errors="replace")
        m, n = unit.search(text), QUOTED_NAME.search(text)
        if m and n:
            name = n.group(1)
            key = re.fullmatch(r"@@(\w+)@@", name)
            out[m.group(1)] = loc.get(key.group(1), name) if key else name
    return out


def read_names(src, loc):
    """The parts_info entries that only need the defs and the locale: level tables, cargo and
    company names."""
    return {"_levels": read_levels(src, loc),
            "_cargo": read_unit_names(src / "def" / "cargo", CARGO_UNIT, loc),
            "_companies": read_unit_names(src / "def" / "company", COMPANY_UNIT, loc)}


def build_names(game, src):
    """--names-only: put the level tables and cargo / company names into the existing
    parts_info_<game>.json.gz (the rest of it is left as it is)."""
    f = OUT / f"parts_info_{game.lower()}.json.gz"
    with gzip.open(f, "rt", encoding="utf-8") as fh:
        info = json.load(fh)
    info.update(read_names(src, read_locale(game)))
    with gzip.open(f, "wt", encoding="utf-8") as fh:
        json.dump(info, fh, separators=(",", ":"), sort_keys=True)
    print(f"  {game}: levels " + ", ".join(f"{k} {len(v['xp'])}" for k, v in info["_levels"].items())
          + f"; {len(info['_cargo'])} cargo names, {len(info['_companies'])} company names")


def read_agencies(game):
    """['alamosa', ...] - cities with a recruitment agency (from the unlock-mod template)."""
    f = AGENCY_SOURCES[game]
    if not f.is_file():
        return None
    text = f.read_text(encoding="utf-8", errors="replace")
    return sorted(set(re.findall(r"^\s*unlocked_recruitments\[\d*\]\s*:\s*(\w+)", text, re.M)))


# Parts map (which part fits which): every part file of a vehicle or owned trailer
# (def/vehicle/truck|bus|car|trailer_owned/<model>/) and the shared wheel parts (def/vehicle/f_tire,
# r_nuts, a_cover, ..., t_wheel, trailer_wheel/*). Add-on hookups (lights/horns placed on model
# slots the defs don't describe) are left out.
COMPAT_VEHICLES = ("truck", "bus", "car", "trailer_owned")
COMPAT_WHEELS = re.compile(r"^([abfpqrxy]_(cover|disc|hub|nuts|rim|tire|wheel)|t_wheel|trailer_wheel)$")
UNIT = re.compile(r"^\s*accessory_\w*data\s*:\s*([\w.]+)", re.M)
SUITABLE = re.compile(r'^\s*suitable_for\[\]\s*:\s*"([^"]*)"', re.M)
CONFLICT = re.compile(r'^\s*conflict_with\[\]\s*:\s*"([^"]*)"', re.M)
OVERRIDES = re.compile(r'^\s*overrides\[\]\s*:\s*"([^"]*)"', re.M)
DATA_LIST = re.compile(r'^\s*(fallback|require|defaults)\[\]\s*:\s*"?([^"\s]*)"?', re.M)


INCLUDE = re.compile(r'^\s*@include\s+"([^"]+)"[^\n]*$', re.M)
PAINT_COLOUR = re.compile(r"^\s*((?:mask_[rgb]|flake|flip|base)_color)\s*:\s*(\([^)]*\))", re.M)
REWARD = re.compile(r"^\s*academy_reward\s*:", re.M)


def read_def(f, src, depth=0):
    """A def file's text with its @include "x.sui" lines replaced by those files (relative to the
    file, or to the extracted root for '/def/...'). Paint jobs keep name, price and colours there."""
    text = f.read_text(encoding="utf-8", errors="replace")
    if depth > 5 or "@include" not in text:
        return text

    def inc(m):
        name = m.group(1)
        g = (src / name.lstrip("/")) if name.startswith("/") else (f.parent / name)
        return read_def(g, src, depth + 1) if g.is_file() else ""
    return INCLUDE.sub(inc, text)


NAMED_PARTS = re.compile(r"/(engine|transmission|cabin|chassis|head_light|interior|paint_job|body|"
                         r"[abfpqrxy]_(cover|disc|hub|nuts|rim|tire|wheel)|t_wheel|trailer_owned/[^/]+/accessory/\w+)/")
DLC_ID = re.compile(r"^\s*id\s*:\s*(\w+)", re.M)


def part_dlcs(game, paths, src=None):
    """{path: DLC id as the save names it ('eut2_metallics')} for the part files that only a DLC
    archive holds (the game folder's dlc_*.scs; a file the base archives also hold is base game).
    The id is the DLC manifest's `id` (extracted as <src>/dlc_x.manifest.sii), the same name
    info.sii dependencies[] use."""
    sys.path.insert(0, str(ROOT))
    from fleet_manager.hashfs import HashFS, path_hash
    folder = GAME_DIRS[game]
    if not folder.is_dir():
        print(f"  {game}: {folder} not found - no DLC marks")
        return {}
    ids = {}
    for m in (src.glob("dlc_*.manifest.sii") if src else ()):
        found = DLC_ID.search(m.read_text(encoding="utf-8", errors="replace"))
        if found:
            ids[m.name.split(".")[0]] = found.group(1)
    hashes = {p: path_hash(p) for p in paths}
    base, dlc = set(), {}
    for f in sorted(folder.glob("*.scs")):
        try:
            with HashFS(f) as a:
                if f.name.startswith("dlc_"):
                    ident = ids.get(f.stem, f.stem)
                    for p, h in hashes.items():
                        if h in a.entries:
                            dlc.setdefault(p, ident)
                else:
                    base.update(p for p, h in hashes.items() if h in a.entries)
        except (OSError, ValueError) as e:
            print(f"  {game}: skipped {f.name} ({e})")
    return {p: d for p, d in dlc.items() if p not in base}


CONF_UNIT = re.compile(r"^\s*trailer_configuration\s*:\s*\.(\w+)", re.M)
SET_UNIT = re.compile(r"^\s*trailer_body_set\s*:\s*\.(\w+)", re.M)
CONF_CHASSIS = re.compile(r'^\s*chassis\[\]\s*:\s*"([^"]*)"', re.M)
SET_BODY = re.compile(r'^\s*body\[\]\s*:\s*"([^"]*)"', re.M)
SET_DEF = re.compile(r"^\s*trailer_definition\s*:\s*([\w.]+)", re.M)
DEF_UNIT = re.compile(r"^\s*trailer_def\s*:\s*([\w.]+)", re.M)
DEF_FIELD = re.compile(r"^\s*(\w+)(\[\])?\s*:\s*([^\s#]+)", re.M)


def read_trailer_bodies(src, loc):
    """Body swaps: the game's trailer configurator data.
    "trailer_configs": {model: {config id: {"name", "chain", "chassis": [path per unit],
    "sets": {set id: {"name", "def": trailer_def unit, "body": [path or '' per unit]}}}}}
    from def/vehicle/trailer_owned/<model>/configurations/<config>.sii and <config>/<set>.sii;
    "trailer_defs": {unit: {field: value or [values]}} from def/vehicle/trailer_defs/*.sii (the
    save copies one into each trailer set's trailer_definition unit)."""
    def english(text):
        return TOKEN.sub(lambda k: loc.get(k.group(1), k.group(0)), text)
    configs = {}
    for folder in sorted((src / "def" / "vehicle" / "trailer_owned").glob("*/configurations")):
        model = folder.parent.name
        for f in sorted(folder.glob("*.sii")):
            text = read_def(f, src)
            m = CONF_UNIT.search(text)
            if not m:
                continue
            n, c = NAME.search(text), CHAINTYPE.search(text)
            conf = {"name": english(n.group(1)) if n else m.group(1), "chain": c.group(1) if c else "",
                    "chassis": CONF_CHASSIS.findall(text), "sets": {}}
            for g in sorted((folder / m.group(1)).glob("*.sii")):
                t = read_def(g, src)
                s, d = SET_UNIT.search(t), SET_DEF.search(t)
                if s and d:
                    n = NAME.search(t)
                    conf["sets"][s.group(1)] = {"name": english(n.group(1)) if n else s.group(1),
                                                "def": d.group(1), "body": SET_BODY.findall(t)}
            if conf["sets"]:
                configs.setdefault(model, {})[m.group(1)] = conf
    defs = {}
    for f in sorted((src / "def" / "vehicle" / "trailer_defs").glob("*.sii")):
        text = read_def(f, src)
        m = DEF_UNIT.search(text)
        if not m:
            continue
        body = text[m.end():]
        d = {}
        for key, arr, val in DEF_FIELD.findall(body):
            if arr:
                d.setdefault(key, []).append(val)
            else:
                d[key] = val
        d.setdefault("country_validity", [])
        d.setdefault("mass_ratio", [])
        defs[m.group(1)] = d
    return configs, defs


def build_compat(game, src):
    """compat_<game>.json.gz: {"parts": {path: [unit name, [suitable_for], [conflict_with]]},
    "vehicles": {"truck/volvo.fh16_2012" (or "trailer_owned/<model>"): {"fallback": {slot: file}, "require": [slot],
    "defaults": [path]}}}. A part's unit name ("l2h1.volvo.fh16_2012.cabin") ends in its type;
    the rules name other parts' unit names, '*' = any text. "overrides": {path: [paths]} = parts
    this part brings with it (an engine -> its badge, replacing the badge in that slot).
    "dlc": {path: DLC id} for parts only a DLC has (part_dlcs). "names": {path: English name} for
    the parts a swap offers (engine, gearbox, cabin, chassis, lights, interior, paint, wheel parts);
    a key the locale lacks stays as '@@key@@'. "paint": {path: {colour field: "(r, g, b)"}} = a paint
    job's default colours (the save copies them onto the truck). "reward": [paths] = academy
    rewards (only for players who earned them). "lift": {chassis path (truck or trailer): [liftable per axle,
    front to back]} for chassis with a lift axle (the 8x4/4 midlift: [false, true, false, false]).
    "steer": {trailer chassis path: [steerable per axle, front to back]} - a trailer's steering
    axles carry the save's f_ wheel parts, its other axles the r_ ones (ATS ch_53_4s: last axle).
    "city_country": {city id: country id} ('a_coruna': 'spain'), for trailer sets' country_validity[].
    "bodies": {path: {"defaults": [paths], "require": [slots]}} for trailer bodies / chassis and every
    truck part with defaults[] (cabin / chassis swaps). "axles": {truck chassis: [front, rear axles]}."""
    base = src / "def" / "vehicle"
    parts, vehicles, overrides, names, paint, reward, lift, steer = {}, {}, {}, {}, {}, [], {}, {}
    bodies = {}  # trailer body / chassis and truck cabin / chassis path: {"defaults": [...], "require": [slot]}
    axles = {}   # truck chassis path: [front axles, rear axles]
    loc = read_locale(game)
    folders = [base / v for v in COMPAT_VEHICLES] + [d for d in base.iterdir() if COMPAT_WHEELS.match(d.name)]
    for folder in folders:
        if not folder.is_dir():
            continue
        for f in folder.rglob("*.sii"):
            text = read_def(f, src)
            path = "/" + f.relative_to(src).as_posix()
            if f.name == "data.sii" and f.parent.parent.name in COMPAT_VEHICLES:
                v = {"fallback": {}, "require": [], "defaults": []}
                for key, val in DATA_LIST.findall(text):
                    if key == "fallback" and "|" in val:
                        slot, file = val.split("|", 1)
                        v["fallback"][slot] = file
                    elif key in ("require", "defaults"):
                        v[key].append(val)
                vehicles[f"{f.parent.parent.name}/{f.parent.name}"] = v
            m = UNIT.search(text)
            if m:
                parts[path] = [m.group(1), SUITABLE.findall(text), CONFLICT.findall(text)]
                o = OVERRIDES.findall(text)
                if o:
                    overrides[path] = o
                n = NAME.search(text)
                if n and NAMED_PARTS.search(path):
                    names[path] = TOKEN.sub(lambda k: loc.get(k.group(1), k.group(0)), n.group(1))
                if "/paint_job/" in path:
                    c = dict(PAINT_COLOUR.findall(text))
                    if c:
                        paint[path] = c
                if REWARD.search(text):
                    reward.append(path)
                # truck parts: every one with defaults[] (a cabin -> its chassis, interior, ...; an
                # interior -> its seats; a sideskirt -> its tank) - a cabin / chassis swap brings them on
                if ("/trailer_owned/" in path and ("/body/" in path or "/chassis/" in path)) \
                        or TRUCK_BODY.match(path) or ("/def/vehicle/truck/" in path and "defaults[]" in text):
                    b = {"defaults": [], "require": []}
                    for key, val in DATA_LIST.findall(text):
                        if key in b:
                            b[key].append(val)
                    bodies[path] = b
                # trucks and owned trailers: both list axles front to back (checked in game)
                if "/chassis/" in path:
                    flags = [x == "true" for x in LIFT.findall(text)]
                    if any(flags):
                        lift[path] = flags
                    flags = [x == "true" for x in STEER.findall(text)]
                    if "/trailer_owned/" in path and any(flags):
                        steer[path] = flags
                    if "/truck/" in path:  # [front axles, rear axles]: the f_ / r_ wheel parts
                        n = len(POWERED.findall(text))
                        front = 0
                        while front < len(flags) and flags[front]:
                            front += 1
                        front = max(front, 1)
                        if n:
                            axles[path] = [front, n - front]
    dlc = part_dlcs(game, parts, src)
    # city -> country, for the trailer sets' country_validity[] (an HCT set only in Finland / Sweden)
    city_country = {}
    for f in (src / "def" / "city").glob("*.sui"):
        for block in re.split(r"(?=city_data\s*:)", f.read_text(encoding="utf-8", errors="replace")):
            u, c = CITY_UNIT.search(block), CITY_COUNTRY.search(block)
            if u and c:
                city_country[u.group(1)] = c.group(1)
    configs, defs = read_trailer_bodies(src, loc)
    out = OUT / f"compat_{game.lower()}.json.gz"
    with gzip.open(out, "wt", encoding="utf-8") as fh:
        json.dump({"parts": parts, "vehicles": vehicles, "overrides": overrides, "dlc": dlc, "names": names,
                   "paint": paint, "reward": sorted(reward), "lift": lift, "steer": steer,
                   "city_country": city_country, "bodies": bodies, "axles": axles, "trailer_configs": configs,
                   "trailer_defs": defs}, fh, separators=(",", ":"), sort_keys=True)
    print(f"  {game}: {sum(len(c) for c in configs.values())} trailer configurations, "
          f"{sum(len(x['sets']) for c in configs.values() for x in c.values())} body sets, "
          f"{len(defs)} trailer defs, {len(bodies)} bodies")
    print(f"{game}: parts map {len(parts):,} parts, {len(vehicles)} vehicles, "
          f"{sum(bool(p[1] or p[2]) for p in parts.values()):,} with rules, {len(overrides):,} with overrides, "
          f"{len(dlc):,} from {len(set(dlc.values()))} DLCs -> {out} "
          f"({out.stat().st_size // 1024} KB)")


HOOKUP_UNIT = re.compile(r"^\s*accessory_\w*hookup\w*\s*:\s*([\w.]+)\s*\{(.*?)^\s*\}", re.S | re.M)


def build_hookups(game, src=None):
    """{hookup unit: price} for the lights / toys / horns add-on parts carry (slot_hookup[] in the
    save). The game counts them in a truck's price and sell value (5 x light2 = 400 on cab flares,
    checked in ATS 2026-12-08). Read from the installed game's archives, base first, DLC after."""
    sys.path.insert(0, str(ROOT))
    from fleet_manager.hashfs import HashFS, path_hash
    folder, d = GAME_DIRS[game], "/def/vehicle/addon_hookups"
    out, files = {}, 0
    arcs = sorted(folder.glob("*.scs"), key=lambda f: (f.name.startswith("dlc_"), f.name))
    for f in arcs:
        try:
            with HashFS(f) as a:
                if path_hash(d) not in a.entries:
                    continue
                for n in a.listdir(d):
                    if n.startswith("/") or not n.endswith((".sui", ".sii")) \
                            or path_hash(f"{d}/{n}") not in a.entries:  # listed here, stored elsewhere
                        continue
                    text = a.read(f"{d}/{n}").decode("utf-8", "replace")
                    files += 1
                    for name, body in HOOKUP_UNIT.findall(text):
                        m = PRICE.search(body)
                        out[name] = int(m.group(1)) if m else 0
        except (OSError, ValueError) as e:
            print(f"  {game}: skipped {f.name} ({e})")
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / f"hookups_{game.lower()}.json.gz"
    with gzip.open(dest, "wt", encoding="utf-8") as fh:
        json.dump(out, fh, separators=(",", ":"), sort_keys=True)
    print(f"{game}: {len(out)} hookups from {files} files -> {dest}")


def build(game, src):
    table, info, body_types = {}, {}, set()
    base = src / "def" / "vehicle"
    for f in base.rglob("*.sii"):
        text = read_def(f, src)
        if not ACCESSORY.search(text):
            continue
        m = PRICE.search(text)
        path = "/" + f.relative_to(src).as_posix()
        table[path] = int(m.group(1)) if m else 0
        tank = TANK.search(text)
        if DETAIL.search(text) or tank:
            n = NAME.search(text)
            d = {"n": n.group(1) if n else "", "i": INFO.findall(text)}
            if tank:
                d["t"] = int(tank.group(1))
            if "/trailer_owned/" in path:
                body_types.update(BODYTYPE.findall(text))
                body_types.update(CHAINTYPE.findall(text))
                # trailer card: body inside size (w, h, l in m), liftable / steerable axle counts
                size = SIZE.search(text)
                if size:
                    d["s"] = [round(float(x), 4) for x in size.groups()]
                lift = sum(x == "true" for x in LIFT.findall(text))
                steer = sum(x == "true" for x in STEER.findall(text))
                if lift:
                    d["la"] = lift
                if steer:
                    d["sa"] = steer
            info[path] = d
    # keep the translations the details use: part names, info lines and their @@unit@@ tokens
    loc = read_locale(game)
    for f in (src / "def" / "vehicle").rglob("*.sii"):
        if "trailer_def" in f.as_posix():
            body_types.update(CHAINTYPE.findall(f.read_text(encoding="utf-8", errors="replace")))
    body_types.update(("single", "double", "triple", "bdouble", "b_double", "rmdouble", "tpdouble", "hct"))
    used = set(body_types)  # 'lowboy' -> 'Lowboy', 'rmdouble' -> 'R.M. Double' (trailer_definition)
    for d in info.values():
        for s in [d["n"]] + d["i"]:
            used.update(TOKEN.findall(s))
    # trailer card: 'chain_triple' -> 'Triple', 'body_cargo_types_lowboy' -> 'Heavy machinery...'
    used.update(k for k in loc if k.startswith(("chain_", "body_cargo_types_")))
    info["_locale"] = {k: loc[k] for k in sorted(used) if k in loc}
    info["_cities"] = read_cities(src, loc)
    info["_drivers"] = read_driver_names(game)
    info.update(read_names(src, loc))
    agencies = read_agencies(game)
    if agencies is None:  # keep the list from the last build
        from fleet_manager.savegame import part_info
        agencies = part_info(game).get("_agencies", [])
        print(f"  {game}: {AGENCY_SOURCES[game]} not found - keeping {len(agencies)} agency cities")
    info["_agencies"] = agencies
    print(f"  {game}: {len(agencies)} recruitment agency cities")
    print(f"  {game}: {len(info['_drivers'])} driver names "
          f"({sum(v.startswith('+') for v in info['_drivers'].values())} women)")
    print(f"  {game}: {len(info['_cities']):,} city names")
    print(f"  {game}: {len(loc):,} translations read, {len(info['_locale']):,} kept")
    OUT.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT / f"parts_info_{game.lower()}.json.gz", "wt", encoding="utf-8") as fh:
        json.dump(info, fh, separators=(",", ":"), sort_keys=True)
    out = OUT / f"parts_{game.lower()}.json.gz"
    with gzip.open(out, "wt", encoding="utf-8") as fh:
        json.dump(table, fh, separators=(",", ":"), sort_keys=True)
    print(f"{game}: {len(table):,} parts ({len(info):,} with details) from {src} -> {out} "
          f"({out.stat().st_size // 1024} KB)")
    build_compat(game, src)
    build_hookups(game)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a not in ("--compat-only", "--hookups-only", "--names-only")]
    step = (build_compat if "--compat-only" in sys.argv else
            build_hookups if "--hookups-only" in sys.argv else
            build_names if "--names-only" in sys.argv else build)
    if len(args) == 2:
        step(args[0].upper(), Path(args[1]))
    else:
        for g, s in SOURCES.items():
            step(g, s)
