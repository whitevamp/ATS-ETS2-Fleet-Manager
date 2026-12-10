"""A loaded save: garages, the player's vehicles (templates) and the bank."""

from dataclasses import dataclass, field
from pathlib import Path

from . import sii

# Garage `status` -> truck slots. 0 = not owned.
# 6 = tiny (1 slot, the starter HQ), 3 = large (5 slots): both seen in real saves.
# 2 = small (3 slots): the common community reading, not yet seen in one of our saves.
STATUS_SLOTS = {"6": 1, "2": 3, "3": 5}
STATUS_NAME = {"0": "not owned", "6": "tiny", "2": "small", "3": "large"}
LARGE_STATUS, LARGE_SLOTS = "3", 5

KNOWN_SAVE_VERSIONS = {"ETS2": {105}, "ATS": set()}  # ATS: version not checked yet

_PART_PRICES = {}


_PART_INFO = {}


def city_name(game, city):
    """'corpus_chris' -> 'Corpus Christi' (from the game's def/city files, in parts_info);
    a city the table doesn't know (mod map, new DLC) -> 'Corpus Chris'."""
    return part_info(game).get("_cities", {}).get(city) or city.replace("_", " ").title()


def part_info(game):
    """{part data_path: {"n": name key, "i": [info lines], "t": tank litres}} for engines,
    gearboxes, chassis, cabins and tanks (built by tools/build_price_table.py). Empty if missing."""
    if game not in _PART_INFO:
        import gzip
        import json
        f = Path(__file__).resolve().parent / "data" / f"parts_info_{game.lower()}.json.gz"
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                _PART_INFO[game] = json.load(fh)
        except OSError:
            _PART_INFO[game] = {}
    return _PART_INFO[game]


_COMPAT = {}


def compat(game):
    """The parts map {"parts": {path: [unit name, [suitable_for], [conflict_with]]}, "vehicles":
    {"truck/<model>": {"fallback", "require", "defaults"}}} (tools/build_price_table.py). Empty if missing."""
    if game not in _COMPAT:
        import gzip
        import json
        f = Path(__file__).resolve().parent / "data" / f"compat_{game.lower()}.json.gz"
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                _COMPAT[game] = json.load(fh)
        except OSError:
            _COMPAT[game] = {"parts": {}, "vehicles": {}}
    return _COMPAT[game]


_HOOKUP_PRICES = {}


def hookup_prices(game):
    """{hookup unit ('light2.addon_hookup'): price} (built by tools/build_price_table.py)."""
    if game not in _HOOKUP_PRICES:
        import gzip
        import json
        f = Path(__file__).resolve().parent / "data" / f"hookups_{game.lower()}.json.gz"
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                _HOOKUP_PRICES[game] = json.load(fh)
        except OSError:
            _HOOKUP_PRICES[game] = {}
    return _HOOKUP_PRICES[game]


def hookup_price(game, part):
    """What the lights / toys / horns fitted on an add-on part cost (its slot_hookup[] entries).
    The game counts them in the truck's price and sell value, but never in the part's refund:
    5 x light2 (80) = 400 on cab flares (ATS testing001, user, 2026-12-08). A hookup the table
    doesn't know (a mod's) counts 0."""
    hooks = part.get_array("slot_hookup")
    if not hooks:
        return 0
    table = hookup_prices(game)
    return sum(table.get(h.strip('"'), 0) for h in hooks)


def part_prices(game):
    """{part data_path: price} from the game's defs (built by tools/build_price_table.py).
    Empty if the table is missing - prices then come from the save's refunds only."""
    if game not in _PART_PRICES:
        import gzip
        import json
        f = Path(__file__).resolve().parent / "data" / f"parts_{game.lower()}.json.gz"
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                _PART_PRICES[game] = json.load(fh)
        except OSError:
            _PART_PRICES[game] = {}
    return _PART_PRICES[game]


@dataclass
class Garage:
    name: str            # garage.<city>
    city: str
    status: str
    vehicles: list
    drivers: list
    trailers: list
    player_slot: int = -1  # slot whose driver is the player (never filled by the tool)
    label: str = ""        # the city's name as the game shows it ('Corpus Christi')

    @property
    def owned(self):
        return self.status != "0"

    @property
    def size_name(self):
        return STATUS_NAME.get(self.status, f"status {self.status}")

    def free_slots(self):
        return [i for i, v in enumerate(self.vehicles) if v == "null" and i != self.player_slot]

    def used_slots(self):
        return sum(1 for v in self.vehicles if v != "null")

    def capacity_if_large(self):
        """Free slots this garage would have after buying it / upgrading it to large."""
        extra = max(0, LARGE_SLOTS - len(self.vehicles))
        return len(self.free_slots()) + extra


@dataclass
class Template:
    kind: str            # "truck" or "trailer"
    unit: str            # the vehicle/trailer unit name
    model: str           # e.g. volvo.vnl2018 / scs.box.single_53_4s.reefer
    price: int           # sum of all part refunds (incl. slave trailers)
    garage: str = ""     # city it is parked in, if any
    plate: str = ""
    yours: bool = False  # the player's own truck/trailer, or the one in use
    parts: int = 0
    role: str = ""       # "your truck" / "last driven" / "your trailer" / "in use" - pinned first


def _plate_text(raw):
    s = (raw or "").strip('"')
    s = s.split("|")[0]
    out, depth = [], 0
    for ch in s:
        if ch == "<":
            depth += 1
        elif ch == ">":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
    return "".join(out).strip()


class SaveGame:
    def __init__(self, path, game=None, tool=None):
        """path: a save slot folder or a .sii file."""
        path = Path(path)
        if path.is_dir():
            for n in ("game.sii", "game.decoded.sii"):
                if (path / n).is_file():
                    path = path / n
                    break
            else:
                raise FileNotFoundError(f"No game.sii in {path}")
        self.path = path
        self.slot_dir = path.parent
        self.tool = tool
        text, self.source_format = sii.read_text(path, tool)
        self.doc, self.normalised = sii.parse(text, path.name)
        self.original_text = text
        self.economy = self.doc.one("economy")
        self.player = self.doc[self.economy.get("player")]
        self.bank = self.doc[self.economy.get("bank")]
        dp = self.doc.of_type("driver_player")
        self.player_driver = dp[0].name if dp else None
        self.info = self._read_info()
        self.game = game or self._guess_game()
        self.ids = sii.IdGen(self.doc)

    # ---------------------------------------------------------------- info.sii
    def _read_info(self):
        """info.sii is the summary the game shows in the save list (money, XP, counts)."""
        self.info_doc = self.info_path = self.info_text = None
        info = {}
        for n in ("info.sii", "info.decoded.sii"):
            p = self.slot_dir / n
            if p.is_file():
                try:
                    text, _ = sii.read_text(p, self.tool)
                    doc, _ = sii.parse(text, n)
                    u = next(iter(doc.units.values()))
                    info = {"name": u.get("name", "").strip('"'), "version": u.get("version"),
                            "dependencies": [d.strip('"') for d in u.get_array("dependencies")]}
                    self.info_doc, self.info_path, self.info_text = doc, p, text
                except Exception as e:  # info is only informative
                    info = {"error": str(e)}
                break
        return info

    # info.sii field -> how to compute it from the save
    INFO_FIELDS = {
        "info_money_account": lambda s: str(s.money),
        # truck + coach XP (Truck Save Editor's notes); "time" is the game clock
        "info_players_experience": lambda s: str(int(s.economy.get("experience_points") or 0)
                                                 + int(s.economy.get("bus_experience_points") or 0)),
        "time": lambda s: s.economy.get("game_time"),
        "info_unlocked_recruitments": lambda s: str(len(s.economy.get_array("unlocked_recruitments"))),
        "info_unlocked_dealers": lambda s: str(len(s.economy.get_array("unlocked_dealers"))),
        "info_visited_cities": lambda s: str(len(s.economy.get_array("visited_cities"))),
    }

    def sync_info(self):
        """Bring info.sii's summary in line with game.sii. Returns the changed fields."""
        if self.info_doc is None:
            return {}
        u = next(iter(self.info_doc.units.values()))
        changed = {}
        for key, fn in self.INFO_FIELDS.items():
            new = fn(self)
            if new is not None and u.get(key) is not None and u.get(key) != new:
                changed[key] = (u.get(key), new)
                u.set(key, new)
        return changed

    def info_dirty(self):
        return self.info_doc is not None and self.info_doc.text() != self.info_text

    def _guess_game(self):
        p = str(self.path).lower()
        if "american truck simulator" in p or "\\270880\\" in p:
            return "ATS"
        if "euro truck simulator 2" in p or "\\227300\\" in p:
            return "ETS2"
        # ATS cities have state suffixes in garage names far more often; plates carry the region.
        for v in self.doc.of_type("vehicle")[:50]:
            region = (v.get("license_plate", "").strip('"').split("|") + [""])[1]
            if region in ("california", "nevada", "arizona", "oregon", "washington", "utah",
                          "idaho", "colorado", "new_mexico", "texas", "montana", "wyoming"):
                return "ATS"
        return "ETS2"

    def version_warning(self):
        v = self.info.get("version")
        known = KNOWN_SAVE_VERSIONS.get(self.game, set())
        if v and known and int(v) not in known:
            return (f"save format version {v} has not been tested with this tool "
                    f"(tested: {', '.join(map(str, sorted(known)))})")
        return None

    # ---------------------------------------------------------------- money
    @property
    def money(self):
        return int(self.bank.get("money_account", "0"))

    @property
    def game_time(self):
        return self.economy.get("game_time", "0")

    # ---------------------------------------------------------------- garages
    def garages(self):
        return [self._garage(g) for g in self.economy.get_array("garages")]

    def _garage(self, g):
        u = self.doc[g]
        drivers = u.get_array("drivers")
        city = g.split(".", 1)[1]
        gar = Garage(g, city, u.get("status", "0"), u.get_array("vehicles"),
                     drivers, u.get_array("trailers"), label=city_name(self.game, city))
        if self.player_driver in drivers:
            gar.player_slot = drivers.index(self.player_driver)
        return gar

    def garage(self, name):
        """One garage (built alone - the hired-drivers list asks for hundreds)."""
        if name in self.doc and self.doc[name].type == "garage":
            return self._garage(name)
        return next(g for g in self.garages() if g.name == name)

    # ---------------------------------------------------------------- vehicles
    def price(self, unit_name):
        """Purchase price (incl. slave trailers) - see price_detail."""
        return self.price_detail(unit_name)[0]

    def price_detail(self, unit_name):
        """Purchase price = sum of the parts' refund values. A truck bought as-is from a dealer
        is saved with every refund at 0 (the game fills them in once it is customised), so a
        part with refund 0 takes the game's own price from data/parts_<game>.json.gz. On top,
        every part's hookups (slot_hookup[]: the lights on cab flares, dashboard toys, horns).
        Returns (price, parts priced from the game data, parts whose price is unknown)."""
        table = part_prices(self.game)
        total, from_defs, unknown = 0, 0, []
        seen, cur = set(), unit_name
        while cur in self.doc and cur not in seen:
            seen.add(cur)
            u = self.doc[cur]
            for a in u.get_array("accessories"):
                if a not in self.doc:
                    continue
                p = self.doc[a]
                total += hookup_price(self.game, p)  # lights / toys / horns: never in the refund
                try:
                    refund = int(p.get("refund", "0"))
                except ValueError:
                    refund = 0
                if refund:
                    total += refund
                    continue
                path = p.get("data_path", "").strip('"')
                if path in table:
                    total += table[path]
                    from_defs += table[path] > 0
                else:
                    unknown.append(path)
            cur = u.get("slave_trailer", "null")
        return total, from_defs, unknown

    def _truck_model(self, u):
        for a in u.get_array("accessories"):
            p = self.doc[a].get("data_path", "").strip('"') if a in self.doc else ""
            if p.endswith("/data.sii") and "/vehicle/" in p:
                return p.split("/")[-2]
        return "unknown truck"

    def _trailer_model(self, u):
        d = u.get("trailer_definition", "null")
        if d in self.doc:
            src = self.doc[d].get("source_name", "").strip('"')
            if src:
                return src.replace("trailer_def.", "", 1)
        for a in u.get_array("accessories"):
            p = self.doc[a].get("data_path", "").strip('"') if a in self.doc else ""
            if "/trailer_owned/" in p or "/trailer/" in p:
                return p.split("/")[4] if len(p.split("/")) > 4 else p
        return "unknown trailer"

    def _yours(self):
        own, used = self._own_and_used()
        return own | used

    def _own_and_used(self):
        """(the player's own vehicles, the vehicles in use now = last driven).
        Newer saves keep them in player_vehicles units: player.my_vehicles[] (one per mode:
        truck/bus/car) and player.assigned_vehicles; older ones in player.my_truck /
        assigned_truck (and _trailer). Usually the same truck; they differ e.g. on a quick job."""
        def collect(pv_names, keys):
            out = set()
            for n in pv_names:
                if n in self.doc:
                    for k in ("vehicle", "trailer"):
                        v = self.doc[n].get(k)
                        if v and v != "null":
                            out.add(v)
            for k in keys:
                v = self.player.get(k)
                if v and v != "null":
                    out.add(v)
            return out
        pl = self.player
        own = collect(pl.get_array("my_vehicles"), ("my_truck", "my_trailer"))
        used = collect([pl.get("assigned_vehicles", "null")], ("assigned_truck", "assigned_trailer"))
        return own, used

    def templates(self, kind):
        where = {}
        for g in self.garages():
            for v in g.vehicles + g.trailers:
                where.setdefault(v, g.label)
        own, used = self._own_and_used()
        out = []
        key = "trucks" if kind == "truck" else "trailers"
        for name in self.player.get_array(key):
            if name not in self.doc:
                continue
            u = self.doc[name]
            model = self._truck_model(u) if kind == "truck" else self._trailer_model(u)
            out.append(Template(kind, name, model, self.price(name), where.get(name, ""),
                                _plate_text(u.get("license_plate")), name in own | used,
                                len(u.get_array("accessories")),
                                (f"your {kind}" if name in own else
                                 ("last driven" if kind == "truck" else "in use") if name in used else "")))
        # your own truck first, then the last driven one, then the rest in the save's order
        rank = {f"your {kind}": 0, "last driven": 1, "in use": 1, "": 2}
        out.sort(key=lambda t: rank[t.role])
        return out
