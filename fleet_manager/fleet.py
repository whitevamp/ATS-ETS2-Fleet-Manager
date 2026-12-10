"""Cloning templates and placing them in garages."""

import math
import random
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from fnmatch import fnmatchcase

from . import ledger, sii
from .savegame import LARGE_SLOTS, LARGE_STATUS, SaveGame

# letters that don't split into base letter + accent
_FOLD = str.maketrans({"ł": "l", "ø": "o", "đ": "d", "ß": "ss", "æ": "ae", "œ": "oe", "ı": "i", "þ": "th", "ð": "d"})


def name_key(name):
    """Sort/search key that ignores accents: Ålesund -> alesund, Łódź -> lodz."""
    s = unicodedata.normalize("NFKD", name.lower().translate(_FOLD))
    return "".join(c for c in s if not unicodedata.combining(c))


# Garage prices from the game's def/economy_data.sii (the same in ATS and ETS2):
# buying gives a small garage, one upgrade makes it large.
GARAGE_BUY_PRICE = 180000
GARAGE_UPGRADE_PRICE = 100000

# Units a clone points at but must share, never copy.
SHARED_TYPES = {"trailer_def"}

_TRIP_KEYS = re.compile(r"(^trip_.*|cargo_mass|cargo_damage)$")
_ZERO_KEYS = re.compile(r"(_wear|_wear_unfixable|odometer|odometer_float_part|^trip_.*|"
                        r"cargo_mass|cargo_damage)$")


# ------------------------------------------------------------------------------- cloning
class Cloner:
    """Deep-copies one vehicle/trailer (with its parts and slave trailers) as a brand-new one."""

    def __init__(self, save: SaveGame):
        self.save = save
        self.doc = save.doc
        self.ids = save.ids
        self.plates = {u.get("license_plate") for u in self.doc.units.values()
                       if u.type in ("vehicle", "trailer") and u.get("license_plate")}
        self.rng = random.Random()
        self.as_new = True
        self._sample = None
        self.src = self.doc
        self._shared = {}  # (source save id, unit) -> unit in this save (trailer_def from another save)

    def clone(self, name, as_new=True, source=None):
        """Return the name of a fresh copy of unit `name` (new ids everywhere).
        as_new=False keeps the km and the worn-in (unfixable) wear - for buying a used truck.
        source: another SaveGame of the same game to copy from (default: this save)."""
        memo = {}  # fresh per copy: every copy gets its own parts
        self.as_new = as_new
        self.src = source.doc if source is not None and source.doc is not self.doc else self.doc
        try:
            return self._clone(name, memo)
        finally:
            self.src = self.doc

    def _shared_unit(self, name):
        """A shared unit (trailer_def) from another save: reuse an identical one already in this
        save, else copy it under a new id (another save's ids mean nothing here)."""
        key = (id(self.src), name)
        if key not in self._shared:
            src = self.src[name]
            same = next((u.name for u in self.doc.of_type(src.type) if u.fields == src.fields), None)
            if same is None:
                new = sii.Unit(src.type, self.ids.new(), list(src.fields))
                self.doc.add(new)
                same = new.name
            if src.type == "trailer_def":
                own_trailer_def(self.save, same)  # the player owns it, or the game refuses the save
            self._shared[key] = same
        return self._shared[key]

    def plate_sample(self):
        """A plate in the player's format (their own trucks first), for vehicles that have none
        yet - used-truck offers are saved with an empty plate; the game gives one on purchase."""
        if self._sample is None:
            pl = self.save.player
            names = pl.get_array("trucks") + pl.get_array("buses") + pl.get_array("trailers")
            cands = [self.doc[n].get("license_plate", '""') for n in names if n in self.doc]
            cands += sorted(self.plates)
            self._sample = next((c for c in cands if c and c.strip('"').split("|")[0]), "")
        return self._sample

    def _clone(self, name, memo):
        if name in memo:
            return memo[name]
        src = self.src[name]
        new = sii.Unit(src.type, self.ids.new())
        memo[name] = new.name
        fields = []
        for k, v in src.fields:
            if v.startswith(sii.NAMELESS) and v in self.src:
                if self.src[v].type not in SHARED_TYPES:
                    v = self._clone(v, memo)
                elif self.src is not self.doc:
                    v = self._shared_unit(v)
            fields.append((k, v))
        new.fields = fields
        if new.type in ("vehicle", "trailer"):
            self._make_new(new)
        self.doc.add(new)
        return new.name

    def _make_new(self, u):
        """0 km, no wear, no cargo, full tank, bought now, new plate.
        (Not as new: only the trip counters and cargo are cleared; km, wear and fuel stay.)"""
        zero = _ZERO_KEYS if self.as_new else _TRIP_KEYS
        for i, (k, v) in enumerate(u.fields):
            base = k.split("[")[0]
            if zero.search(base) and "[" not in v and v not in ("null",):
                if base == k and u.get_array(base):  # array length line, keep it
                    continue
                u.fields[i] = (k, "0")
        if u.get("fuel_relative") is not None and self.as_new:
            u.set("fuel_relative", "1")
        if u.get("purchase_time") is not None:
            u.set("purchase_time", self.save.game_time)
        plate = u.get("license_plate")
        if plate is not None and not plate.strip('"').split("|")[0]:
            plate = self.plate_sample() if u.type == "vehicle" else ""
        if plate:
            u.set("license_plate", self.new_plate(plate))

    def new_plate(self, raw):
        """Same format and region, different characters. Tags like <img ...> are kept."""
        body, sep, region = raw.strip('"').partition("|")
        for attempt in range(200):
            letters = attempt >= 20  # change letters too if digits alone keep colliding
            out, depth, pos = [], 0, 0
            for ch in body:
                if ch == "<":
                    depth += 1
                elif ch == ">":
                    depth = max(0, depth - 1)
                if depth == 0 and ch != ">":
                    if ch.isdigit():
                        ch = str(self.rng.randint(0, 9))
                    elif letters and "A" <= ch <= "Z" and pos >= 1:
                        ch = chr(self.rng.randint(65, 90))
                    if ch.isalnum():
                        pos += 1
                out.append(ch)
            cand = f'"{"".join(out)}{sep}{region}"'
            if cand not in self.plates:
                self.plates.add(cand)
                return cand
        self.plates.add(raw)
        return raw


# ------------------------------------------------------------------------------- planning
@dataclass
class Order:
    kind: str                       # "truck", "trailer", "car" or "bus"
    template: str                   # unit name
    unit_price: int
    # truck: list of (garage name, slot index); trailer: list of garage names (one per copy)
    placements: list = field(default_factory=list)
    buy: list = field(default_factory=list)        # garages to buy (as large)
    upgrade: list = field(default_factory=list)    # owned garages to upgrade to large
    shortfall: int = 0              # copies that did not fit
    as_new: bool = True             # False: keep km and wear (used truck bought as it is)
    used_offer: str = ""            # used_truck_offer unit this order buys from, if any
    # trailers: several templates copied as one set into each placement [(unit, price), ...];
    # empty = just `template` at `unit_price`
    set_items: list = field(default_factory=list)
    # trucks: drivers to hire for the new trucks (a DriverOrder from plan_drivers_for), or None
    drivers: object = None
    # the SaveGame the template(s) come from when copying from another save (None = this save)
    source: object = None
    # trailers bought used (the app's own offers): (km, worn-in wear 0..1) given to every copy
    used_trailer: tuple = ()
    # trailer sets the game only allows in some countries (country_validity[], e.g. HCT: Finland,
    # Sweden): garages left out [(garage, 'Finland, Sweden')], or - outside_region - placed anyway
    region_skipped: list = field(default_factory=list)
    region_outside: list = field(default_factory=list)

    @property
    def items(self):
        return self.set_items or [(self.template, self.unit_price)]

    @property
    def set_price(self):
        return sum(p for _, p in self.items)

    @property
    def count(self):
        """Vehicles made (a trailer set counts each trailer in it)."""
        return len(self.placements) * len(self.items)

    @property
    def total(self):
        """Value of the vehicles alone."""
        return len(self.placements) * self.set_price

    @property
    def garage_cost(self):
        """Bought garages are made large (buy + upgrade); owned ones are upgraded once."""
        return (len(self.buy) * (GARAGE_BUY_PRICE + GARAGE_UPGRADE_PRICE)
                + len(self.upgrade) * GARAGE_UPGRADE_PRICE)

    @property
    def driver_cost(self):
        return self.drivers.cost if self.drivers else 0

    @property
    def grand_total(self):
        """What the order costs in Charge mode: vehicles, garages and any drivers hired with them."""
        return self.total + self.garage_cost + self.driver_cost


def plan_trucks(save, template, garages, count=None, buy_upgrade=False, unit_price=None, per_garage=None,
                source=None):
    """Spread `count` copies (None = fill every free slot) evenly over the chosen garages.
    per_garage=N instead puts N in each chosen garage (copies that don't fit = shortfall).
    With buy_upgrade, chosen garages that are not owned are bought and small/tiny ones are
    upgraded to large - but only those that actually receive a truck."""
    by_name = {g.name: g for g in save.garages()}
    chosen = [by_name[n] for n in garages]
    slots = {}
    for g in chosen:
        if g.owned:
            free = g.free_slots()
        elif buy_upgrade:
            free = [i for i, v in enumerate(g.vehicles) if v == "null"]
        else:
            free = []
        if buy_upgrade and len(g.vehicles) < LARGE_SLOTS:
            free += list(range(len(g.vehicles), LARGE_SLOTS))
        slots[g.name] = free
    if per_garage is not None:
        slots = {n: s[:per_garage] for n, s in slots.items()}
    capacity = sum(len(s) for s in slots.values())
    want = capacity if count is None else count
    if per_garage is not None:
        want = per_garage * len(chosen)
    order = Order("truck", template, (source or save).price(template) if unit_price is None else unit_price)
    order.source = source
    # round robin: one per garage per round, so the trucks are spread evenly
    idx = {n: 0 for n in slots}
    while order.count < want:
        placed = False
        for g in chosen:
            if order.count >= want:
                break
            if idx[g.name] < len(slots[g.name]):
                order.placements.append((g.name, slots[g.name][idx[g.name]]))
                idx[g.name] += 1
                placed = True
        if not placed:
            break
    order.shortfall = want - order.count
    used = {n for n, _ in order.placements}
    for g in chosen:
        if g.name in used:
            if not g.owned:
                order.buy.append(g.name)
            elif any(s >= len(g.vehicles) for n, s in order.placements if n == g.name):
                order.upgrade.append(g.name)
    return order


def plan_trailers(save, template, garages, per_garage, buy=False, source=None, outside_region=False):
    """`per_garage` copies in each chosen garage (garages have no trailer limit).
    `template` is one trailer unit, or a list of them copied as a set (each one `per_garage`
    times per garage). Garages that are not owned are skipped, or bought when `buy` is set.
    Garages in a country the trailer isn't allowed in (region_problem) are left out, unless
    `outside_region` - it drives fine there, but the game won't let you change its parts."""
    by_name = {g.name: g for g in save.garages()}
    priced = source or save
    if isinstance(template, (list, tuple)):
        items = [(u, priced.price(u)) for u in template]
        order = Order("trailer", items[0][0], items[0][1])
        if len(items) > 1:
            order.set_items = items
    else:
        order = Order("trailer", template, priced.price(template))
    order.source = source
    units = [u for u, _ in order.items]
    for n in garages:
        g = by_name[n]
        why = region_problem(save, units, n, source)
        if why and not outside_region:
            order.region_skipped.append((n, why))
            continue
        if why:
            order.region_outside.append((n, why))
        if not g.owned:
            if not buy:
                order.shortfall += per_garage
                continue
            order.buy.append(n)
        order.placements.extend([n] * per_garage)
    return order


# ------------------------------------------------------------------------------- cars and buses
# The player's cars (ATS) and buses (ETS2) are `vehicle` units like trucks (license_plate_type
# car / bus) listed in player.cars[] / player.buses[] - not in any garage, no driver, no log.
# Only one of each is parked on the map: player.my_vehicles[1] (bus) / [2] (car) names it with
# its position; the others wait at the car / coach garage. Buying one in the game adds only the
# vehicle (+ its parts, a new plate) to the list and takes the sum of its parts' prices.
MOTOR_LISTS = {"car": "cars", "bus": "buses"}


def plural(kind):
    """'trucks', 'trailers', 'cars', 'buses'."""
    return MOTOR_LISTS.get(kind) or f"{kind}s"


def motor_kind(save, unit):
    """'car' or 'bus' for one of the player's cars / buses, else None."""
    pl = save.player
    for kind, key in MOTOR_LISTS.items():
        if unit in pl.get_array(key):
            return kind
    return None


def owned_motors(save, kind=None):
    """[(unit, 'car' / 'bus')] the player owns, cars first."""
    return [(u, k) for k, key in MOTOR_LISTS.items() if kind in (None, k)
            for u in save.player.get_array(key) if u in save.doc]


def motor_status(save, unit):
    """'parked on the map' for the car / bus the game has placed in the world (my_vehicles),
    'in use' for the one being driven, else ''."""
    own, used = save._own_and_used()
    return "in use" if unit in used else "parked on the map" if unit in own else ""


def plan_motor(save, units, copies=1, source=None):
    """`copies` of each of `units` (cars and/or buses of one kind, from this save or `source`),
    added to player.cars / buses. Returns an Order (kind 'car' / 'bus'): placements holds one None
    per round of copies, items the units with their prices."""
    src = source or save
    units = list(dict.fromkeys(units))
    kinds = {motor_kind(src, u) for u in units}
    if not units or None in kinds or len(kinds) != 1:
        raise ValueError("pick cars or buses (one kind) the save owns")
    items = [(u, src.price(u)) for u in units]
    order = Order(kinds.pop(), items[0][0], items[0][1])
    if len(items) > 1:
        order.set_items = items
    order.source = source
    order.placements = [None] * max(0, int(copies))
    return order


# ------------------------------------------------------------------------------- applying
def _own_as_large(doc, gname):
    u = doc[gname]
    veh, drv = u.get_array("vehicles"), u.get_array("drivers")
    u.set_array("vehicles", veh + ["null"] * (LARGE_SLOTS - len(veh)))
    u.set_array("drivers", drv + ["null"] * (LARGE_SLOTS - len(drv)))
    if not u.get_array("trailers") and u.get("trailers") is None:
        u.set_array("trailers", [])
    u.set("status", LARGE_STATUS)


def _new_log(save, utype, list_key):
    """An empty profit / utilization log shaped like the ones already in the save."""
    doc = save.doc
    sample = next((doc[x] for x in save.player.get_array(list_key) if x in doc), None)
    if sample is None:
        sample = next(iter(doc.of_type(utype)), None)
    if sample is not None:
        fields = []
        for k, v in sample.fields:
            if "[" in k:
                continue
            fields.append((k, "0" if re.fullmatch(r"-?\d+|&[0-9a-f]+", v) else v))
    elif utype == "profit_log":
        fields = [("stats_data", "0"), ("acc_distance_free", "0"), ("acc_distance_on_job", "0"),
                  ("history_age", "nil")]
    else:
        fields = [("entries", "0"), ("total_driven_distance_km", "0"),
                  ("total_transported_cargoes", "0"), ("total_transported_weight", "0")]
    u = sii.Unit(utype, save.ids.new(), fields)
    doc.add(u)
    return u.name


def shortfall_money(save, order):
    """How much money is missing to pay for the order (0 = it can be paid)."""
    return max(0, order.grand_total - save.money)


def apply(save, order, cloner=None, charge=False):
    """Carry out a planned order in memory. Returns the new unit names.
    With charge=True the order's grand_total is taken from the bank account; an order the
    player can't pay for is refused before anything changes."""
    doc = save.doc
    if charge:
        missing = shortfall_money(save, order)
        if missing:
            raise ValueError(f"not enough money: {missing:,} short")
    cloner = cloner or Cloner(save)
    save._used_paths_cache = None      # new units bring their parts: rebuild on next ask
    for g in order.buy + order.upgrade:
        _own_as_large(doc, g)
    pl = save.player
    made = []
    if order.kind == "truck":
        trucks, logs = pl.get_array("trucks"), pl.get_array("truck_profit_logs")
        for gname, slot in order.placements:
            g = doc[gname]
            veh = g.get_array("vehicles")
            if veh[slot] != "null":
                raise RuntimeError(f"{gname} slot {slot} is no longer free")
            new = cloner.clone(order.template, order.as_new, order.source)
            ledger.note_bought(save, new, "truck", charge, order.unit_price)
            veh[slot] = new
            g.set_array("vehicles", veh)
            trucks.append(new)
            logs.append(_new_log(save, "profit_log", "truck_profit_logs"))
            made.append(new)
        pl.set_array("trucks", trucks)
        pl.set_array("truck_profit_logs", logs)
        if order.drivers:  # paid with the order's grand_total below
            apply_drivers(save, order.drivers, charge=False)
    elif order.kind in MOTOR_LISTS:
        # cars / buses: only the player's list - no garage, driver or log (see plan_motor)
        key = MOTOR_LISTS[order.kind]
        lst = pl.get_array(key)
        for _ in order.placements:
            for template, price in order.items:
                new = cloner.clone(template, source=order.source)
                ledger.note_bought(save, new, order.kind, charge, price)
                lst.append(new)
                made.append(new)
        pl.set_array(key, lst)
    else:
        trailers, logs = pl.get_array("trailers"), pl.get_array("trailer_utilization_logs")
        defs = pl.get_array("trailer_defs")
        for gname in order.placements:
            g = doc[gname]
            new_here = []
            for template, price in order.items:
                new = cloner.clone(template, source=order.source)
                if order.used_trailer:
                    make_used(save, new, *order.used_trailer)
                ledger.note_bought(save, new, "trailer", charge, price)
                new_here.append(new)
                trailers.append(new)
                logs.append(_new_log(save, "trailer_utilization_log", "trailer_utilization_logs"))
                made.append(new)
            g.set_array("trailers", g.get_array("trailers") + new_here)
        pl.set_array("trailers", trailers)
        pl.set_array("trailer_utilization_logs", logs)
        before = len(defs)
        for new in made:  # the copies' own trailer_def (from another save it has a new id here)
            tdef = doc[new].get("trailer_definition", "null")
            if tdef != "null" and tdef not in defs:
                defs.append(tdef)
        if len(defs) != before:
            pl.set_array("trailer_defs", defs)
    if charge:
        save.bank.set("money_account", str(save.money - order.grand_total))
    if order.used_offer and not order.as_new:
        remove_offer(save, order.used_offer)  # bought as it is: gone from the market, as in the game
    return made


# ------------------------------------------------------------------------------- used trucks
@dataclass
class UsedOffer:
    offer: str          # used_truck_offer unit
    truck: str          # its vehicle unit (a full truck with parts) - the template
    model: str
    price: int          # the used price asked
    new_price: int      # what the same truck costs new (its parts)
    km: int
    wear: float         # worst worn-in (unfixable) wear, 0..1
    days_left: float    # until the offer expires (game days)
    sell: int = 0       # what the game pays for it once bought (sell_value; the dealer's price is random)
    stars: int = 5      # the game's condition stars (condition_stars)
    restore: int = 0    # Total Restore price (restore_price; trucks not checked in game)


def _hexf(v):
    import struct
    try:
        return struct.unpack(">f", bytes.fromhex(v[1:]))[0] if v.startswith("&") else float(v)
    except (ValueError, TypeError):
        return 0.0


def used_offers(save):
    """The used-truck market stored in the save (economy.used_vehicle_assortment)."""
    ref = save.economy.get("used_vehicle_assortment")
    if not ref or ref not in save.doc:
        return []
    out = []
    now = int(save.game_time)
    for name in save.doc[ref].get_array("trucks"):
        if name not in save.doc:
            continue
        o = save.doc[name]
        tname = o.get("truck")
        if tname not in save.doc:
            continue
        v = save.doc[tname]
        wear = max((_hexf(val) for k, val in v.fields if k.endswith("_wear_unfixable") and "[" not in val
                    and not v.get_array(k)), default=0.0)
        for k in ("wheels_wear_unfixable",):
            wear = max([wear] + [_hexf(x) for x in v.get_array(k)])
        out.append(UsedOffer(name, tname, truck_name(save, tname), int(o.get("price", "0")),
                             save.price(tname), int(v.get("odometer", "0")), wear,
                             (int(o.get("expiration_game_time", "0")) - now) / 1440,
                             sell_value(save, tname), condition_stars(save, tname),
                             restore_price(save, tname)))
    return out


def plan_used(save, offer, garages, count=None, buy_upgrade=False, as_new=False, per_garage=None):
    """Like plan_trucks, for a used-truck offer: as it is (the offer's price, km and wear kept)
    or as new (the new price, 0 km)."""
    o = next(x for x in used_offers(save) if x.offer == offer)
    order = plan_trucks(save, o.truck, garages, count, buy_upgrade,
                        unit_price=o.new_price if as_new else o.price, per_garage=per_garage)
    order.as_new, order.used_offer = as_new, offer
    return order


def remove_offer(save, offer):
    """Take an offer off the market: drop it from the list and delete it with its truck."""
    doc = save.doc
    ref = save.economy.get("used_vehicle_assortment")
    a = doc[ref]
    a.set_array("trucks", [x for x in a.get_array("trucks") if x != offer])
    doomed, todo = set(), [offer]
    while todo:  # the offer, its truck and everything only they point at (parts)
        n = todo.pop()
        if n in doomed or n not in doc:
            continue
        doomed.add(n)
        for _, v in doc[n].fields:
            if v.startswith(sii.NAMELESS) and v in doc and doc[v].type not in SHARED_TYPES:
                todo.append(v)
    doc.remove_many(doomed)


# ------------------------------------------------------------------------------- trailer value
# Measured in ETS2 (whitevamp47, the "Used trailer TEST" save, 2026-12-06): four identical reefers
# (parts 108,530 incl. an 8,250 paint job) sold for 100,280 new / 88,249 at 150,000 km /
# 77,849 with 10% worn-in wear on top / 67,449 with 20% repairable wear on top.
#  - value new = all parts except the paint job
#  - km: -1% per 12,500 km (the game gave 88,249 where this gives 88,246)
#  - wear: (repairable + 2 x worn-in) x the price of the chassis + body parts
# Total Restore = per part 1,000 + 1.1 x its price (def/service_data.sii), shown once a trailer
# has any km or wear: 13 parts -> 132,383, the same with or without wear.
TRAILER_KM_LIMIT = 1_250_000
RESTORE_PART_FIXED, RESTORE_PART_COEF = 1000, 1.1
PAINT_TYPE = "vehicle_paint_job_accessory"


def _part_price(save, acc, hookups=True):
    """A part's price: its refund, or the game's price list when the save stores 0, plus the
    lights / toys / horns fitted on it (savegame.hookup_price - never in the refund). Total Restore
    leaves them out (hookups=False)."""
    from .savegame import hookup_price, part_prices
    p = save.doc[acc]
    try:
        refund = int(p.get("refund", "0"))
    except ValueError:
        refund = 0
    own = refund or part_prices(save.game).get(p.get("data_path", "").strip('"'), 0)
    return own + hookup_price(save.game, p) if hookups else own


def _wear_of(u, key):
    """A wear value: plain field, or the worst entry of a per-axle array (wheels)."""
    arr = u.get_array(key)
    return max((_hexf(x) for x in arr), default=0.0) if arr else _hexf(u.get(key) or "0")


# Wear field -> the part folder whose price it takes off the value. Trucks (and cars / buses, same
# vehicle unit): checked in game by the user (ETS2 MaeLing, 2026-12-08) on 4 used trucks bought at
# the game's dealer - the trailer rule with engine, gearbox, chassis and cabin, within EUR 25:
#   Actros StreamSpace 82,424 km -> 106,110 (rule 106,090); DAF XF105 54,343 km -> 107,435 (107,419);
#   DAF NGD XF 29,780 km -> 107,163 (107,142); Volvo FH3 74,238 km -> 94,769 (94,746).
# Wheel wear doesn't count. Repairable wear (x 1) is measured on trailers only.
# Hookups (ATS testing001, user, 2026-12-08): the "Kenworth 400" was the 5 lights (light2, 80 each)
# on the cab flares - counted in the price and the sell value, cut by km, not by wear. See
# savegame.hookup_price; _part_price adds them.

WEAR_PARTS = {
    "trailer": {"chassis_wear": "/chassis/", "trailer_body_wear": "/body/"},
    "vehicle": {"engine_wear": "/engine/", "transmission_wear": "/transmission/",
                "chassis_wear": "/chassis/", "cabin_wear": "/cabin/"},
}
# the tyres lose TRUCK_TYRE_LOSS x the wheels' repairable damage; hubs, nuts and discs (rims) nothing.
# Settled by a crashed Volvo 9700 bus (expensive hubs / nuts: "tyres + hubs + nuts x damage" was 319
# low); 1.13 fits 6 crashed trucks, 2 cars and the bus within 6 (2026-12-08). Worn-in wheel wear
# doesn't count (with it the KW test trucks came out 910 low).
TRUCK_WHEEL_PARTS = ("_tire/",)
TRUCK_TYRE_LOSS = 1.13
TRUCK_MAX_LOSS = 0.9       # a truck part never loses more than 90% of its price to wear


# Condition stars on the game's truck card. Fitted to 32 test trucks (ETS2 MaeLing, user, 2026-12-08):
# loss = the average worn-in wear of the parts (every part weighs the same, wheels count, repairable
# wear does not) + km / 5,000,000; stars = 5 - one per full 10% of loss, at least 1.
# km: 400k -> 5, 500k -> 4, 1M and 1.25M -> 3 (the data allow 1/5.0M .. 1/4.17M per km).
# Trailers: same rule over chassis / body / wheels assumed (10% -> 4 checked; km not checked).
STAR_KM = 5_000_000
STAR_PARTS = {"vehicle": ("engine_wear", "transmission_wear", "chassis_wear", "cabin_wear", "wheels_wear"),
              "trailer": ("chassis_wear", "trailer_body_wear", "wheels_wear")}


def stars_for(km, worn):
    """Stars from km and the average worn-in wear (0..1)."""
    loss = worn + km / STAR_KM
    return max(1, min(5, 5 - int(loss * 10 + 1e-6)))


def star_text(n):
    return "★" * n + "☆" * (5 - n)


def condition_stars(save, unit):
    """The condition stars the game shows for a truck / trailer (see STAR_KM above)."""
    u = save.doc[unit]
    is_trailer = u.type == "trailer"
    units = _trailer_chain(save, unit) if is_trailer else [unit]
    vals = []
    for name in units:
        v = save.doc[name]
        for part in STAR_PARTS["trailer" if is_trailer else "vehicle"]:
            arr = v.get_array(part + "_unfixable")
            if arr:
                vals.append(sum(_hexf(x) for x in arr) / len(arr))
            elif v.get(part + "_unfixable") is not None:
                vals.append(_hexf(v.get(part + "_unfixable") or "0"))
    worn = sum(vals) / len(vals) if vals else 0.0
    return stars_for(integrity_km(u), worn)


def integrity_km(u):
    """The km the condition stars count: integrity_odometer, which Total Restore sets to 0 while
    the real odometer stays (ETS2 STAR 08, 2026-12-08: 1,250,000 -> 0, 3 stars -> 5). Older
    saves without it: the odometer."""
    v = u.get("integrity_odometer")
    return int(v if v is not None else (u.get("odometer", "0") or 0))


def trailer_value(save, trailer, km=None, worn=None, damage=None):
    """What the game pays for a vehicle when you sell it (see the notes above): every part but the
    paint job (parts include their hookups), less 1% per 12,500 km, less (repairable + 2 x worn-in wear) x the price of the worn
    part (trailers: chassis, body; trucks / cars / buses: engine, gearbox, chassis, cabin, tyres -
    per part, at most 90% of it).
    km / worn / damage override the vehicle's own state (for pricing a used offer): km for every
    unit, worn = worn-in (unfixable) wear, damage = repairable wear, both 0..1."""
    total = 0.0
    is_trailer = save.doc[trailer].type == "trailer"
    for unit in _trailer_chain(save, trailer) if is_trailer else [trailer]:
        u = save.doc[unit]
        k = integrity_km(u) if km is None else km   # Total Restore resets it: STAR 08 sold 202,930
        left = max(0.0, 1 - k / TRAILER_KM_LIMIT)
        value = 0
        where = WEAR_PARTS["trailer" if is_trailer else "vehicle"]
        frame = dict.fromkeys(where, 0)  # wear field -> price of that part
        for a in u.get_array("accessories"):
            if a not in save.doc or save.doc[a].type == PAINT_TYPE:
                continue
            price = _part_price(save, a)
            path = save.doc[a].get("data_path", "")
            if not is_trailer:
                # trucks: each worn part (engine, gearbox, chassis, cabin) loses (repairable +
                # 2 x worn-in) x its price, at most 90% of it; the tyres lose 1.13 x the wheels'
                # repairable damage only (worn-in wheel wear doesn't count); each part's value is
                # rounded up (5 damaged ATS trucks, 1% .. 99% damage, 2026-12-08).
                field_ = next((f for f, folder in where.items() if folder in path), None)
                loss = 0.0
                if field_:
                    w = _wear_of(u, field_ + "_unfixable") if worn is None else worn
                    d = _wear_of(u, field_) if damage is None else damage
                    loss = min(d + 2 * w, TRUCK_MAX_LOSS)
                elif any(x in path for x in TRUCK_WHEEL_PARTS):
                    d = _wear_of(u, "wheels_wear") if damage is None else damage
                    loss = min(TRUCK_TYRE_LOSS * d, TRUCK_MAX_LOSS)
                value += math.ceil(price * left - price * loss - 1e-6)
                continue
            # each part's km-cut value rounded UP: the 4 trailer tests exact (were 3 under), trucks
            # with km 0..6 under (were 6..22) - 2026-12-08. The guard keeps whole values whole.
            value += math.ceil(price * left - 1e-6)
            for field_, folder in where.items():
                if folder in path:
                    frame[field_] += price
                    break
        for part, price in frame.items():
            w = _wear_of(u, part + "_unfixable") if worn is None else worn
            d = _wear_of(u, part) if damage is None else damage
            value -= (d + 2 * w) * price
        total += value
    return max(0, round(total))


def restore_price(save, trailer):
    """The game's Total Restore price (all parts of all coupled units, paint included).
    Measured on trailers; trucks priced the same way, without their lights / toys / horns: checked
    in game on 13 ATS trucks (testing001, 2026-12-08), all within 1."""
    out = 0
    for unit in _trailer_chain(save, trailer):
        for a in save.doc[unit].get_array("accessories"):
            if a in save.doc:
                # each part rounded down: 13 trucks + a car exact (round() of the total was 1
                # high on 8 trucks, floor of the total 1 high on the Ford F150)
                out += math.floor(RESTORE_PART_FIXED
                                  + RESTORE_PART_COEF * _part_price(save, a, hookups=False) + 1e-6)
    return out


# The service screen of a truck / car / bus (checked in game on a bus and 2 cars, 2026-12-08, all
# 15 rows exact): per group, Repair = sum of floor(part price x its repairable damage) and clears
# the damage only (worn-in wear stays); Replace = the parts' full price and clears both. The wheels
# row is the tyres only, each with its own axle's wear. Prices without lights / toys / horns.
SERVICE_GROUPS = (("engine", "engine_wear"), ("gearbox", "transmission_wear"),
                  ("chassis", "chassis_wear"), ("cabin", "cabin_wear"), ("wheels", "wheels_wear"))


def coinsurance(save):
    """The service's insurance terms from the save's bank block: (fixed, ratio), e.g. (1000, 0.1)."""
    try:
        return int(save.bank.get("coinsurance_fixed") or 0), _hexf(save.bank.get("coinsurance_ratio") or "0")
    except (TypeError, ValueError):
        return 0, 0.0


def service_to_pay(save, bill):
    """What the game charges for a service bill of `bill` with coinsurance: ratio x bill (the game
    lands 1 under on an exact multiple: 39,600 -> 3,959, 123,120 -> 12,311; 17,916 -> 1,791), at
    least the fixed part, never more than the bill. 5 ATS bills exact (2026-12-08). ATS only: ETS2
    charged a bus and a truck + trailer in full (its "?" lists the damage, no coinsurance) although
    the ETS2 save has the same coinsurance fields."""
    fixed, ratio = coinsurance(save)
    if bill <= 0 or ratio <= 0:
        return bill
    ratio = round(ratio, 6)    # stored as float32: 0.1000000015
    return min(bill, max(fixed, math.ceil(round(bill * ratio, 6)) - 1))


TRAILER_SERVICE_GROUPS = (("body", "trailer_body_wear"), ("chassis", "chassis_wear"),
                          ("wheels", "wheels_wear"))


@dataclass
class ServicePrices:
    repair: dict            # group -> repair price
    replace: dict           # group -> replace price
    damage: int | None      # the service screen's damage bar now, % (None for trailers)
    after_repair: int | None  # ... after Repair all (the worn-in wear left)

    @property
    def repair_all(self):
        return sum(self.repair.values())

    @property
    def replace_all(self):
        return sum(self.replace.values())


def service_prices(save, unit):
    """What the game's service screen shows for a truck / car / bus / trailer: Repair and Replace
    per group (a trailer: body, chassis, wheels, over all its coupled units), and for vehicles the
    damage bar = ceil(mean over the 5 groups of repairable + worn-in wear) (wheels: worst axle), now
    and after Repair all. A trailer's bar didn't fit that (game 26% -> 1%, rule 27% -> 2%): left out."""
    is_trailer = save.doc[unit].type == "trailer"
    groups = TRAILER_SERVICE_GROUPS if is_trailer else SERVICE_GROUPS
    folders = WEAR_PARTS["trailer" if is_trailer else "vehicle"]
    repair = {g: 0 for g, _ in groups}
    replace = dict(repair)
    for part in _trailer_chain(save, unit) if is_trailer else [unit]:
        u = save.doc[part]
        tyres = []
        for a in u.get_array("accessories"):
            if a not in save.doc:
                continue
            path = save.doc[a].get("data_path", "")
            price = _part_price(save, a, hookups=False)
            field_ = next((f for f, folder in folders.items() if folder in path), None)
            if field_:
                g = next(g for g, f in groups if f == field_)
                repair[g] += math.floor(price * _wear_of(u, field_) + 1e-6)
                replace[g] += price
            elif "_tire/" in path:
                tyres.append(price)
        axles = [_hexf(x) for x in u.get_array("wheels_wear")]
        for i, price in enumerate(tyres):
            d = axles[i] if len(axles) == len(tyres) else _wear_of(u, "wheels_wear")
            repair["wheels"] += math.floor(price * d + 1e-6)
            replace["wheels"] += price
    if is_trailer:
        return ServicePrices(repair, replace, None, None)
    u = save.doc[unit]
    both = sum(_wear_of(u, f) + _wear_of(u, f + "_unfixable") for _, f in groups)
    worn = sum(_wear_of(u, f + "_unfixable") for _, f in groups)
    # wear is stored as float32 (0.05 reads 0.0500000007): round off that noise before rounding up
    pct = lambda x: math.ceil(round(x / len(groups) * 100, 4))
    return ServicePrices(repair, replace, pct(both), pct(worn))


# ------------------------------------------------------------------------------- fleet repair
# The service screen for the whole fleet at once. "repair" clears the repairable damage (the
# game's Repair all: worn-in wear stays); "replace" also clears the worn-in wear (Replace all: new
# parts); "restore" is the game's Total Restore: all wear and integrity_odometer to 0 (stars back
# to 5; the real odometer stays). The bill per unit is service_prices' (checked in game); ATS coinsurance applies per bill.
# The game bills a truck and its trailer together; here every truck / trailer set is its own bill.
@dataclass
class RepairOrder:
    mode: str                                    # "repair", "replace" or "restore"
    units: list = field(default_factory=list)    # [(unit, kind, bill, to pay)]
    clean: int = 0                               # units with nothing to fix

    @property
    def count(self):
        return len(self.units)

    @property
    def bill(self):
        return sum(b for _, _, b, _ in self.units)

    @property
    def total(self):
        return sum(p for _, _, _, p in self.units)


def _repair_units(save):
    """[(unit, kind)]: trucks, cars, buses and the first unit of every trailer set (a double's
    rear units are billed with it, as on the service screen)."""
    out = [(t, "truck") for t in save.player.get_array("trucks") if t in save.doc]
    for kind, key in MOTOR_LISTS.items():
        out += [(u, kind) for u in save.player.get_array(key) if u in save.doc]
    trailers = [t for t in save.player.get_array("trailers") if t in save.doc]
    rear = {u for t in trailers for u in _trailer_chain(save, t)[1:]}
    out += [(t, "trailer") for t in trailers if t not in rear]
    return out


def plan_repair(save, mode="repair", units=None):
    """What repairing (mode "repair") or replacing ("replace") `units` ([(unit, kind)], default
    the whole fleet) costs: the bill and, in ATS, what you pay after coinsurance."""
    order = RepairOrder(mode)
    for u, kind in (units if units is not None else _repair_units(save)):
        if mode == "restore":
            if not (_needs_work(save, u, worn=True)
                    or any(integrity_km(save.doc[p]) for p in _chain(save, u))):
                order.clean += 1
                continue
            # Total Restore: the restore price, no coinsurance (it isn't a damage bill); checked
            # in game: ETS2 STAR 08 charged 271,082 = restore_price
            bill = restore_price(save, u)
            order.units.append((u, kind, bill, bill))
            continue
        if not _needs_work(save, u, worn=(mode == "replace")):
            order.clean += 1
            continue
        s = service_prices(save, u)
        if mode == "repair":
            bill = s.repair_all
        else:
            bill = replace_bill(save, u, s)
        pay = service_to_pay(save, bill) if save.game == "ATS" else bill
        order.units.append((u, kind, bill, pay))
    return order


def _service_groups(save, unit):
    return TRAILER_SERVICE_GROUPS if save.doc[unit].type == "trailer" else SERVICE_GROUPS


def _wear_fields(save, unit):
    return [f for _, f in _service_groups(save, unit)]


def _chain(save, unit):
    return _trailer_chain(save, unit) if save.doc[unit].type == "trailer" else [unit]


def _group_worn(save, unit, f, worn=True):
    """True if any unit of the set has damage in field f (worn=True: or worn-in wear)."""
    return any(_wear_of(save.doc[p], f) > 0 or (worn and _wear_of(save.doc[p], f + "_unfixable") > 0)
               for p in _chain(save, unit))


def replace_bill(save, unit, sp=None):
    """Replace all = new parts only in the groups with damage or worn-in wear (ETS2 STAR 09:
    engine worn 45%, the rest 0 -> 17,040 = the engine row)."""
    sp = sp or service_prices(save, unit)
    return sum(sp.replace[g] for g, f in _service_groups(save, unit) if _group_worn(save, unit, f))


def _needs_work(save, unit, worn):
    """True if any unit of the set has repairable damage (or, worn=True, worn-in wear too)."""
    return any(_group_worn(save, unit, f, worn) for f in _wear_fields(save, unit))


def _zero(u, key):
    arr = u.get_array(key)
    if arr:
        u.set_array(key, ["0"] * len(arr))
    elif u.get(key) is not None:
        u.set(key, "0")


# ------------------------------------------------------------------------------- fleet overview
@dataclass
class FleetRow:
    unit: str
    kind: str           # truck / trailer / car / bus
    name: str
    plate: str
    where: str          # garage city, or for cars / buses where they are
    km: int             # the real odometer (what the cards show as Mileage)
    stars: int          # condition stars (count the km since the last Total Restore)
    damage: int | None  # the service screen's damage bar, % (None: trailers, no bar)
    repair: int         # Repair all bill
    sells: int          # what the game pays (0 for one added free with this tool)
    restore: int        # Total Restore price
    price: int          # what it costs new
    like_new: bool = False  # no damage, no worn-in wear, no km on the condition: restore changes nothing
    free: bool = False      # added free with this tool: sells for 0 here (the purchase record)
    profit: int | None = None   # trucks: revenue - wage - maintenance - fuel in the game's profit log


def fleet_csv_name(save):
    """A file name for the export: 'Fleet ATS <profile> <date>.csv'."""
    import datetime
    from . import storage
    prof = storage.profile_name_of(save.slot_dir) or "profile"
    prof = re.sub(r'[<>:"/\\|?*]+', "_", prof).strip() or "profile"
    return f"Fleet {save.game} {prof} {datetime.date.today():%Y-%m-%d}.csv"


def write_fleet_csv(save, rows, path):
    """Write fleet rows to a CSV file Excel / Sheets open directly. Money and distance are plain
    numbers (so they can be summed and sorted); the currency and unit are in the headings."""
    import csv
    cur = "USD" if save.game == "ATS" else "EUR"
    miles = save.game == "ATS"
    dist = (lambda km: round(km * 0.621371)) if miles else (lambda km: km)
    head = ["Type", "Vehicle", "Plate", "Where", "miles" if miles else "km", "Stars", "Damage %",
            f"Repair ({cur})", f"Sells for ({cur})", "Added free", f"Total Restore ({cur})", "Like new",
            f"New price ({cur})", f"Profit ({cur})"]
    # utf-8-sig: Excel then reads accents and the like correctly
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(head)
        for r in rows:
            w.writerow([r.kind.capitalize(), r.name, r.plate or "", r.where or "", dist(r.km), r.stars,
                        "" if r.damage is None else r.damage, r.repair, r.sells, "yes" if r.free else "",
                        r.restore, "yes" if r.like_new else "", r.price,
                        "" if r.profit is None else r.profit])
    return len(rows)


def fleet_rows(save):
    """One row per truck, trailer set, car and bus: the numbers the other tabs show, together."""
    from .savegame import _plate_text
    where = {t.unit: t.garage for k in ("truck", "trailer") for t in save.templates(k)}
    units = _repair_units(save)
    sells = sale_values(save, [u for u, _ in units])
    free = free_units(save, [u for u, _ in units])
    from . import stats
    earned = stats.truck_earnings(save)
    out = []
    for u, kind in units:
        v = save.doc[u]
        sp = service_prices(save, u)
        out.append(FleetRow(
            u, kind, trailer_name(save, u) if kind == "trailer" else truck_name(save, u),
            _plate_text(v.get("license_plate")) or "",
            motor_status(save, u) if kind in MOTOR_LISTS else where.get(u, ""),
            int(v.get("odometer", "0") or 0), condition_stars(save, u), sp.damage, sp.repair_all,
            sells[u], restore_price(save, u), save.price(u),
            not _needs_work(save, u, worn=True) and not any(integrity_km(save.doc[p]) for p in _chain(save, u)),
            u in free, earned[u].profit if kind == "truck" and u in earned and earned[u].days else None))
    return out


def apply_repair(save, order, charge=False):
    """Clear the order's damage (and for "replace" the worn-in wear) on every unit of each set.
    charge=True takes what you pay from the bank. Returns the units fixed."""
    done = []
    for u, _, _, _ in order.units:
        for part in _chain(save, u):
            pu = save.doc[part]
            for f in _wear_fields(save, u):
                _zero(pu, f)
                if order.mode in ("replace", "restore"):
                    _zero(pu, f + "_unfixable")
            if order.mode == "restore":   # the real odometer stays, as in the game
                for k in ("integrity_odometer", "integrity_odometer_float_part"):
                    if pu.get(k) is not None:
                        pu.set(k, "0")
        done.append(u)
    if charge and order.total:
        save.bank.set("money_account", str(save.money - order.total))
    return done


# ------------------------------------------------------------------------------- used trailers
# The game has no used-trailer market, so the app makes one up: for every kind of trailer you
# own, a few copies with km on them and worn-in wear (about 1% per 40,000 km, at most 15%), priced
# at what the game would pay you for that trailer. The offers change once per game day.
USED_TRAILER_BANDS = ((20_000, 150_000), (150_000, 350_000), (350_000, 600_000))
USED_TRAILER_WEAR_KM = 4_000_000   # km for 100% worn-in wear -> 1% per 40,000 km
USED_TRAILER_MAX_WEAR = 0.15


@dataclass
class UsedTrailerOffer:
    offer: str        # stable id: "ut:<kind hash>:<n>"
    template: str     # one of your trailers of this kind (copied when bought)
    model: str
    km: int
    worn: float       # worn-in wear on chassis, body and wheels, 0..1
    price: int        # used price = the game's sell value in this state
    new_price: int    # what the same trailer costs new (all its parts)
    owned: int        # how many of this kind you own


def used_trailer_offers(save):
    import hashlib
    day = int(save.game_time) // 1440
    out = []
    for t, owned in one_of_each(save, save.templates("trailer")):
        key = hashlib.md5(repr(trailer_config(save, t.unit)).encode()).hexdigest()[:10]
        rng = random.Random(f"{day}|{key}")
        model = trailer_name(save, t.unit)
        new_price = save.price(t.unit)
        for n, (lo, hi) in enumerate(USED_TRAILER_BANDS):
            km = rng.randrange(lo, hi) // 100 * 100
            worn = min(USED_TRAILER_MAX_WEAR, km / USED_TRAILER_WEAR_KM * rng.uniform(0.8, 1.2))
            worn = round(worn, 3)
            out.append(UsedTrailerOffer(f"ut:{key}:{n}", t.unit, model, km, worn,
                                        trailer_value(save, t.unit, km, worn, 0.0), new_price, owned))
    return out


def plan_used_trailer(save, offer, garages, per_garage, buy=False, outside_region=False):
    """Like plan_trailers, for one used-trailer offer (its id, or the UsedTrailerOffer itself): each copy gets the offer's km and wear and
    costs the offer's price. Offers are the app's own, so they stay after buying."""
    o = offer if isinstance(offer, UsedTrailerOffer) else         next(x for x in used_trailer_offers(save) if x.offer == offer)
    order = plan_trailers(save, o.template, garages, per_garage, buy, outside_region=outside_region)
    order.unit_price = o.price
    order.used_trailer = (o.km, o.worn)
    return order


def make_used(save, trailer, km, worn):
    """Give a trailer (and its coupled units) km and worn-in wear: odometer + integrity odometer,
    chassis / body / wheels (one value per axle, as the game stores it)."""
    f = "0" if not worn else "&" + __import__("struct").pack(">f", worn).hex()
    for unit in _trailer_chain(save, trailer):
        u = save.doc[unit]
        for k in ("odometer", "integrity_odometer"):
            u.set(k, str(km))
            u.set(k + "_float_part", "0")
        for part in ("chassis_wear", "trailer_body_wear"):
            u.set(part, "0")
            u.set(part + "_unfixable", f)
        td = u.get("trailer_definition", "null")
        axles = int(_hexf(save.doc[td].get("axles") or "0")) if td in save.doc else 0
        axles = axles or len(u.get_array("wheels_wear_unfixable")) or 1
        u.set_array("wheels_wear", ["0"] * axles)
        u.set_array("wheels_wear_unfixable", [f] * axles)


# ------------------------------------------------------------------------------- selling
# Checked in game by the user (2026-12-07), new vehicles at 0 km: the game pays the price WITHOUT
# the paint job, in both games, for trucks, trailers, cars and buses:
#   ETS2 Mercedes New Actros GigaSpace 182,215 (paint 3,510) -> "sell for EUR 178,705"
#   ATS Kenworth T680 76" Sleeper 166,295 (paint 4,500) -> "sell for $161,795"
#   ETS2 Volvo 9700 DD bus 481,310 (paint 6,600) -> card "Current value EUR 474,710"
#   ATS Ford F150 75,450 (paint 4,400) -> card "Current value $71,050"
#   Flatbed 30,700 (paint 2,600) -> "sell for 28,100" in both games (trailer_value, as before)
# So economy_data's "truck_refund: 0.6" is NOT the sale price; it is what the ETS2 shop pays back
# for a part taken off (PART_REFUND, see SWAP_REFUND). With km and wear: the trailer rule, with the
# engine, gearbox, chassis and cabin as the worn parts (checked on 4 used ETS2 trucks, WEAR_PARTS).
PART_REFUND = 0.6


@dataclass
class SellOrder:
    kind: str                                    # "truck", "trailer", "car" or "bus"
    units: list = field(default_factory=list)    # [(unit, sale value)]
    # unit -> "free" (added by this tool in Free mode: sells for 0) / "paid" (Charge mode: what
    # the game pays); not listed = bought in the game, what the game pays
    record: dict = field(default_factory=dict)
    skipped: list = field(default_factory=list)  # [(unit, reason)] - never sold
    drivers_left: int = 0                        # AI drivers whose truck is sold (they stay, idle)

    @property
    def count(self):
        return len(self.units)

    @property
    def total(self):
        return sum(v for _, v in self.units)


def sell_value(save, unit):
    """What the game pays for a truck, trailer, car or bus: its price without the paint job, less
    km and wear (trailer_value)."""
    return trailer_value(save, unit)


def sale_values(save, units):
    """{unit: what it sells for}: sell_value, or 0 for one added free with this tool (ledger)."""
    bought = ledger.lookup(save)
    out = {}
    for u in units:
        rec = bought.get(ledger.plate_of(save, u))
        out[u] = 0 if rec and rec[0] == "free" else sell_value(save, u)
    return out


def free_units(save, units):
    """The units the purchase record says were added FREE with this tool (they sell for 0 here)."""
    bought = ledger.lookup(save)
    return {u for u in units if (bought.get(ledger.plate_of(save, u)) or ("",))[0] == "free"}


def plan_sell(save, kind, units):
    """Which of `units` can be sold and for how much. The player's own truck/trailer and the
    one in use are never sold (the game won't let you either)."""
    own, used = save._own_and_used()
    key = MOTOR_LISTS.get(kind) or ("trucks" if kind == "truck" else "trailers")
    owned = set(save.player.get_array(key))
    order = SellOrder(kind)
    bought = ledger.lookup(save)
    drivers = {}
    for g in save.garages():
        for v, d in zip(g.vehicles, g.drivers):
            if v != "null" and d != "null":
                drivers[v] = d
    for u in dict.fromkeys(units):
        if u not in owned or u not in save.doc:
            order.skipped.append((u, "not in your fleet"))
        elif u in own and kind in MOTOR_LISTS:
            order.skipped.append((u, f"the {kind} parked on the map"))
        elif u in own:
            order.skipped.append((u, f"your own {kind}"))
        elif u in used:
            order.skipped.append((u, f"the {kind} you're using now"))
        elif kind == "truck" and drivers.get(u) == save.player_driver:
            order.skipped.append((u, "your own truck"))
        else:
            rec = bought.get(ledger.plate_of(save, u))
            if rec and rec[0] == "free":
                value = 0
                order.record[u] = "free"
            elif rec:  # paid for with this tool: the game's own value
                value = sell_value(save, u)
                order.record[u] = "paid"
            else:
                value = sell_value(save, u)
            order.units.append((u, value))
            if kind == "truck" and u in drivers:
                order.drivers_left += 1
    return order


def _referrers(doc):
    """{unit name: set of unit names whose fields point at it}."""
    out = {}
    for u in doc.units.values():
        for _, v in u.fields:
            if v.startswith(sii.NAMELESS) or v in doc.units:
                out.setdefault(v, set()).add(u.name)
    return out


def apply_sell(save, order, charge=False):
    """Sell the order's units in memory: they leave player.trucks/trailers (with the matching
    profit / utilization log), their garage, and any AI driver link; the units, their parts,
    slave trailers and logs are deleted. An AI driver whose truck is sold stays in the garage
    without a truck. charge=True puts the sale value in the bank. Returns the units sold."""
    doc, pl = save.doc, save.player
    sold = [u for u, _ in order.units]
    if not sold:
        return []
    gone = set(sold)
    for u in sold:
        ledger.note_sold(save, ledger.plate_of(save, u))
    list_key, log_key = (("trucks", "truck_profit_logs") if order.kind == "truck"
                         else (MOTOR_LISTS[order.kind], None) if order.kind in MOTOR_LISTS
                         else ("trailers", "trailer_utilization_logs"))
    lst = pl.get_array(list_key)
    logs = pl.get_array(log_key) if log_key else []
    keep = [i for i, x in enumerate(lst) if x not in gone]
    dropped_logs = [logs[i] for i, x in enumerate(lst) if x in gone and i < len(logs)]
    pl.set_array(list_key, [lst[i] for i in keep])
    if log_key:
        pl.set_array(log_key, [logs[i] for i in keep if i < len(logs)])
    slot_key = "vehicles" if order.kind == "truck" else "trailers"
    for g in (save.economy.get_array("garages") if order.kind not in MOTOR_LISTS else []):
        gu = doc[g]
        arr = gu.get_array(slot_key)
        if any(x in gone for x in arr):
            if order.kind == "truck":   # the slot stays; its driver (if any) stays too
                gu.set_array(slot_key, ["null" if x in gone else x for x in arr])
            else:
                gu.set_array(slot_key, [x for x in arr if x not in gone])
    # AI drivers that point at a sold truck/trailer (assigned_trailer, adopted_truck, ...)
    for d in pl.get_array("drivers"):
        if d in doc:
            du = doc[d]
            for k, v in list(du.fields):
                if v in gone and "[" not in k:
                    du.set(k, "null")
    # delete the units, their parts and slave trailers, and the logs (with their entries) -
    # but nothing another unit still uses (trailer_def is shared)
    doomed, todo = set(), sold + dropped_logs
    while todo:
        n = todo.pop()
        if n in doomed or n not in doc or doc[n].type in SHARED_TYPES:
            continue
        doomed.add(n)
        for _, v in doc[n].fields:
            if v.startswith(sii.NAMELESS) and v in doc:
                todo.append(v)
    refs = _referrers(doc)
    roots = gone | set(dropped_logs)
    # a part referenced from outside the sold set stays (should not happen, but never break a save)
    changed = True
    while changed:
        changed = False
        for n in list(doomed):
            if n in roots:
                continue
            if refs.get(n, set()) - doomed:
                doomed.discard(n)
                changed = True
    tdefs = {doc[n].get("trailer_definition") for n in doomed if doc[n].type == "trailer"}
    doc.remove_many(doomed)
    if order.kind == "trailer":
        still = {doc[t].get("trailer_definition") for t in pl.get_array("trailers") if t in doc}
        defs = pl.get_array("trailer_defs")
        new_defs = [d for d in defs if d not in tdefs or d in still]
        if new_defs != defs:
            pl.set_array("trailer_defs", new_defs)
            refs = _referrers(doc)
            doc.remove_many(d for d in set(defs) - set(new_defs) if d in doc and not refs.get(d))
    if charge:
        save.bank.set("money_account", str(save.money + order.total))
    return sold


# ------------------------------------------------------------------------------- AI drivers
# def/economy_data.sii: driver_hire_cost: 1500 (ATS $ and ETS2 EUR).
DRIVER_HIRE_PRICE = 1500
# Every save holds the same fixed set of driver.1 ... driver.354 units: the game's driver
# identities (name, face). Hiring moves one from economy.driver_pool into the company; the tool
# never makes up new ones.
_IDLE_EVENT = "3"        # economy_event param an idle hired driver waits on (state 1)
_IDLE_EVENT_DELAY = 30   # game minutes from now, like the game's own idle drivers


@dataclass
class DriverOrder:
    # (from garage, truck slot, to garage, driver slot): a driverless truck moves to an idle driver
    moves: list = field(default_factory=list)
    hires: list = field(default_factory=list)   # (garage, slot, driver unit)
    short: int = 0                               # trucks still without a driver (pool ran out)
    ready: int = 0                               # new trucks that get an idle driver already there

    @property
    def count(self):
        return len(self.moves) + len(self.hires)

    @property
    def cost(self):
        return len(self.hires) * DRIVER_HIRE_PRICE


def _driver_names(game):
    from .savegame import part_info
    return part_info(game).get("_drivers", {})


def driver_name(save, driver):
    """'Sophie I.' - the name the game shows (locale driver_names.sii, name[N] = driver.N)."""
    raw = _driver_names(save.game).get(driver.rsplit(".", 1)[-1], "")
    return raw.lstrip("+") or driver


def driver_gender(save, driver):
    """'F' / 'M' as the game has it (a '+' before the name = female), '' if not known."""
    raw = _driver_names(save.game).get(driver.rsplit(".", 1)[-1])
    return "" if raw is None else ("F" if raw.startswith("+") else "M")


# The skills as the game names them (def/skill_data.sii): save field -> label. Each is 0-6; ADR is
# a bit mask of the 6 hazard classes, counted here as how many classes (0-6).
SKILLS = [("long_dist", "Long distance"), ("heavy", "Valuable cargo"), ("fragile", "Fragile cargo"),
          ("urgent", "Just-in-time"), ("mechanical", "Eco-driving"), ("adr", "ADR classes")]


def driver_skills(save, driver):
    """{'long_dist': 0-6, ..., 'adr': number of ADR classes 0-6}."""
    u = save.doc[driver]
    out = {}
    for field, _ in SKILLS:
        try:
            v = int(u.get(field, "0") or 0)
        except ValueError:
            v = 0
        out[field] = bin(v & 63).count("1") if field == "adr" else max(0, min(6, v))
    return out


def driver_xp(save, driver):
    try:
        return int(save.doc[driver].get("experience_points", "0") or 0)
    except ValueError:
        return 0


def driver_rating(save, driver):
    """The "Driver's rating" the game shows (0.8, 1.7, 2.5 ... 5.0): best skill x 5/6, one decimal.
    Worked out from the game's own screens (ETS2 whitevamp47: 7 hired + 4 agency drivers all match)."""
    return round(max(driver_skills(save, driver).values()) * 5 / 6 + 1e-9, 1)


RATINGS = [round(n * 5 / 6 + 1e-9, 1) for n in range(1, 7)]  # 0.8 1.7 2.5 3.3 4.2 5.0


def driver_matches(save, driver, pick):
    """Does a driver meet `pick` {'rating': min, 'skills': {field: min}} (missing = anything)?"""
    if not pick:
        return True
    if pick.get("rating") and driver_rating(save, driver) < pick["rating"] - 1e-6:
        return False
    sk = driver_skills(save, driver)
    return all(sk.get(f, 0) >= n for f, n in (pick.get("skills") or {}).items() if n)


def driver_pool(save, gender=None, pick=None, agencies=True):
    """Drivers that can be hired: economy.driver_pool, plus (agencies=True) the drivers waiting
    at the recruitment agencies (economy.drivers_offer). gender 'F' / 'M' keeps only those (None =
    anyone); pick = {'rating': min rating, 'skills': {field: min}, 'sort': 'rating' | 'xp'} keeps
    only those that meet it. Best first: highest rating then most experience (sort 'rating'), or
    most experience first (the default, and sort 'xp')."""
    doc = save.doc
    cands = save.economy.get_array("driver_pool")
    if agencies:
        cands = list(dict.fromkeys(cands + [d for d in save.economy.get_array("drivers_offer") if d != "null"]))
    pool = [d for d in cands if d in doc and doc[d].type == "driver_ai"
            and (not gender or driver_gender(save, d) == gender) and driver_matches(save, d, pick)]
    if pick and pick.get("sort") == "rating":
        return sorted(pool, key=lambda d: (-driver_rating(save, d), -driver_xp(save, d)))
    return sorted(pool, key=lambda d: -driver_xp(save, d))


def hired_drivers(save, garages=None):
    """Hired AI drivers by garage: [{'driver', 'name', 'garage', 'slot', 'truck' (unit or None),
    'rating', 'skills', 'xp', 'state'}] - in `garages` if given."""
    out = []
    for g in save.garages():
        if garages is not None and g.name not in garages:
            continue
        for i, (v, d) in enumerate(zip(g.vehicles, g.drivers)):
            if d == "null" or i == g.player_slot or d not in save.doc or save.doc[d].type != "driver_ai":
                continue
            out.append({"driver": d, "name": driver_name(save, d), "garage": g.name, "slot": i,
                        "truck": v if v != "null" else None, "rating": driver_rating(save, d),
                        "skills": driver_skills(save, d), "xp": driver_xp(save, d),
                        "state": save.doc[d].get("state", "")})
    return out


def driver_counts(save, garages=None):
    """{'hired', 'pool' (free pool), 'offers' (at agencies), 'hireable' (both), 'pool_f' (women
    among hireable), 'no_driver' (trucks), 'no_truck' (idle drivers)} - in `garages` if given."""
    pool = driver_pool(save)
    out = {"hired": len([d for d in save.player.get_array("drivers") if d != save.player_driver]),
           "pool": len(driver_pool(save, agencies=False)), "hireable": len(pool),
           "pool_f": sum(driver_gender(save, d) == "F" for d in pool),
           "offers": len([d for d in save.economy.get_array("drivers_offer") if d != "null"]),
           "no_driver": 0, "no_truck": 0}
    for g in save.garages():
        if garages is not None and g.name not in garages:
            continue
        for i, (v, d) in enumerate(zip(g.vehicles, g.drivers)):
            if i == g.player_slot:
                continue
            out["no_driver"] += v != "null" and d == "null"
            out["no_truck"] += v == "null" and d != "null"
    return out


def plan_drivers(save, garages, pair=True, hire=True, across=True, gender=None, pick=None):
    """Over the chosen garages: give idle drivers a driverless truck (free) - from their own
    garage first, then (across=True) from another chosen garage - then hire drivers from the
    pool for the trucks still without one."""
    order = DriverOrder()
    pool = driver_pool(save, gender, pick)
    idle, empty = {}, {}
    chosen = [g for g in save.garages() if g.name in garages and g.owned]
    for g in chosen:
        mine = [i for i in range(len(g.vehicles)) if i != g.player_slot]
        idle[g.name] = [i for i in mine if g.vehicles[i] == "null" and g.drivers[i] != "null"]
        empty[g.name] = [i for i in mine if g.vehicles[i] != "null" and g.drivers[i] == "null"]
    if pair:
        for g in chosen:  # same garage
            n = g.name
            while idle[n] and empty[n]:
                order.moves.append((n, empty[n].pop(0), n, idle[n].pop(0)))
        if across:
            spare = [(n, t) for n in empty for t in empty[n]]
            for n in idle:
                while idle[n] and spare:
                    src, t = spare.pop(0)
                    empty[src].remove(t)
                    order.moves.append((src, t, n, idle[n].pop(0)))
    if hire:
        for g in chosen:
            for slot in empty[g.name]:
                if pool:
                    order.hires.append((g.name, slot, pool.pop(0)))
                else:
                    order.short += 1
    return order


def plan_drivers_for(save, placements, gender=None, pick=None):
    """Drivers for trucks about to be placed at `placements` [(garage, slot)]: a slot that already
    has an idle driver needs nobody (`ready`); the rest are hired from the pool (best first).
    What the pool can't cover is `short` - those trucks sit without a driver."""
    order = DriverOrder()
    pool = driver_pool(save, gender, pick)
    doc = save.doc
    for gname, slot in placements:
        drv = doc[gname].get_array("drivers")
        if slot < len(drv) and drv[slot] != "null":
            order.ready += 1
        elif pool:
            order.hires.append((gname, slot, pool.pop(0)))
        else:
            order.short += 1
    return order


def _queue_events(save, drivers, time, param):
    """Add one economy_event per driver, all at `time`, to the (time-sorted) event queue."""
    doc = save.doc
    names = []
    for driver in drivers:
        ev = sii.Unit("economy_event", save.ids.new(),
                      [("time", str(time)), ("unit_link", driver), ("param", param)])
        doc.add(ev)
        names.append(ev.name)
    q = doc[save.economy.get("event_queue")]
    data = q.get_array("data")
    lo, hi = 0, len(data)
    while lo < hi:  # after every event at the same time or earlier
        mid = (lo + hi) // 2
        if int(doc[data[mid]].get("time", "0")) <= time:
            lo = mid + 1
        else:
            hi = mid
    data[lo:lo] = names
    q.set_array("data", data)
    return names


def apply_drivers(save, order, charge=False):
    """Carry out a DriverOrder in memory. charge=True pays the hiring fee from the bank (refused
    before anything changes if the money isn't there)."""
    doc, pl, eco = save.doc, save.player, save.economy
    if charge and order.cost > save.money:
        raise ValueError(f"not enough money: {order.cost - save.money:,} short")
    for src, t, dst, d in order.moves:
        a, b = doc[src].get_array("vehicles"), doc[dst].get_array("vehicles")
        if a[t] == "null" or b[d] != "null":
            raise RuntimeError(f"{src}/{dst}: slots changed since the plan")
        truck = a[t]
        a[t] = "null"
        doc[src].set_array("vehicles", a)
        b = doc[dst].get_array("vehicles")  # re-read: src and dst may be the same garage
        b[d] = truck
        doc[dst].set_array("vehicles", b)
    if order.hires:
        hired = {d for _, _, d in order.hires}
        policies = [doc[x].get("training_policy") for x in pl.get_array("drivers")
                    if x in doc and doc[x].type == "driver_ai"]
        policy = hire_training(save) or (max(set(policies), key=policies.count) if policies else "1")
        # as the game does (ETS2 whitevamp47 saves 16 -> 17, 10 agency hires): a hired agency
        # driver's offer slot is refilled from the free pool, or becomes null once the pool is
        # empty - drivers_offer stays as long as unlocked_recruitments
        pool = [x for x in eco.get_array("driver_pool") if x not in hired]
        offers = eco.get_array("drivers_offer")
        if any(x in hired for x in offers):
            at = {x: i for i, x in enumerate(offers)}
            for _, _, d in order.hires:
                if d in at:
                    offers[at[d]] = pool.pop(0) if pool else "null"
            eco.set_array("drivers_offer", offers)
        if len(pool) != len(eco.get_array("driver_pool")):
            eco.set_array("driver_pool", pool)
        drivers = pl.get_array("drivers")
        timers = {k: pl.get_array(k) for k in ("driver_flags", "driver_readiness_timer",
                                               "driver_undrivable_truck_timers")
                  if pl.get(k) is not None}
        when = int(save.game_time) + _IDLE_EVENT_DELAY
        for gname, slot, d in order.hires:
            g = doc[gname]
            drv = g.get_array("drivers")
            if drv[slot] != "null":
                raise RuntimeError(f"{gname} driver slot {slot} is no longer free")
            drv[slot] = d
            g.set_array("drivers", drv)
            city = gname.split(".", 1)[1]
            u = doc[d]
            u.set("hometown", city)
            u.set("current_city", city)
            u.set("state", "1")
            u.set("training_policy", policy)
            drivers.append(d)
            for arr in timers.values():
                arr.append("0")
        _queue_events(save, [d for _, _, d in order.hires], when, _IDLE_EVENT)
        pl.set_array("drivers", drivers)
        for k, arr in timers.items():
            pl.set_array(k, arr)
    if charge and order.cost:
        save.bank.set("money_account", str(save.money - order.cost))
    return order.count


# What the game writes, from the user's own ETS2 saves (whitevamp47 "before letgo" -> "after dismiss"
# -> "after relocate" -> "after skills priority", 2026-12-06).
_DISMISSED_STATE = "2147483649"   # 0x80000001: what a driver dismissed in the game is left with
_PARALLEL = ("driver_flags", "driver_readiness_timer", "driver_undrivable_truck_timers")
# Skill training priority: driver training_policy number -> the game's menu text, in menu order.
# Numbers from the user's ETS2 whitevamp47 "skills training save" (one driver set to each).
TRAINING = {"1": "Balanced", "0": "Random", "3": "Long Distance", "4": "High Value Cargo",
            "5": "Fragile Cargo", "6": "Just-In-Time Delivery", "7": "Ecodriving", "2": "ADR"}
# economy.default_training_policy ("Preferred skill training priority when hiring a new driver")
# is saved as a name. 'balanced' / 'long' seen in saves; the rest are the game's own names
# (eurotrucks2.exe string table).
TRAINING_NAMES = {"random": "0", "balanced": "1", "adr": "2", "long": "3", "valuable": "4",
                  "fragile": "5", "jit": "6", "eco": "7"}


def hire_training(save):
    """The training_policy a new hire gets: the save's default_training_policy, like the game."""
    return TRAINING_NAMES.get(save.economy.get("default_training_policy", "").strip('"'))


def set_hire_training(save, policy):
    """Set 'Preferred skill training priority when hiring a new driver' (policy = number)."""
    name = next(n for n, v in TRAINING_NAMES.items() if v == policy)
    save.economy.set("default_training_policy", name)


def driver_garage(save, driver):
    """(garage name, slot) the hired driver sits in, or (None, None)."""
    for g in save.garages():
        if driver in g.drivers:
            return g.name, g.drivers.index(driver)
    return None, None


def can_change_driver(save, driver):
    """'' if the app may dismiss / relocate this driver, else why not. Only idle drivers
    (state 1, waiting in their garage) - like the drivers the game's own saves were made with."""
    if driver not in save.doc or save.doc[driver].type != "driver_ai":
        return "not an AI driver"
    if driver not in save.player.get_array("drivers"):
        return "not hired"
    if save.doc[driver].get("state") != "1":
        return "on a job right now - let it finish first"
    if driver_garage(save, driver)[0] is None:
        return "not in any garage"
    return ""


def dismiss_drivers(save, drivers):
    """Let hired drivers go, as the game does: the garage slot empties (the truck stays, now
    without a driver), the driver leaves player.drivers (and the same place in its parallel arrays),
    its waiting economy_event goes, and it goes back to economy.driver_pool with state 0x80000001
    and training_policy 0 (hometown is kept). No money changes hands."""
    doc, pl, eco = save.doc, save.player, save.economy
    for d in drivers:
        why = can_change_driver(save, d)
        if why:
            raise ValueError(f"{driver_name(save, d)}: {why}")
    gone = set(drivers)
    for d in drivers:
        gname, slot = driver_garage(save, d)
        g = doc[gname]
        drv = g.get_array("drivers")
        drv[slot] = "null"
        g.set_array("drivers", drv)
        u = doc[d]
        u.set("state", _DISMISSED_STATE)
        u.set("training_policy", "0")
    hired = pl.get_array("drivers")
    keep = [i for i, x in enumerate(hired) if x not in gone]
    pl.set_array("drivers", [hired[i] for i in keep])
    for k in _PARALLEL:
        if pl.get(k) is not None:
            arr = pl.get_array(k)
            pl.set_array(k, [arr[i] for i in keep if i < len(arr)])
    eco.set_array("driver_pool", eco.get_array("driver_pool") + list(drivers))
    q = doc[eco.get("event_queue")]
    data = q.get_array("data")
    dead = [e for e in data if e in doc and doc[e].get("unit_link") in gone]
    if dead:
        dead_set = set(dead)
        q.set_array("data", [e for e in data if e not in dead_set])
        doc.remove_many(dead)
    return len(drivers)


def driver_slots(save, garage):
    """Free driver seats in a garage (not the player's): slots with a truck first, then empty ones."""
    g = save.garage(garage)
    free = [i for i, d in enumerate(g.drivers) if d == "null" and i != g.player_slot]
    return sorted(free, key=lambda i: g.vehicles[i] == "null")


def relocate_drivers(save, drivers, garage):
    """Move hired idle drivers to another owned garage, as the game does: each takes a free driver
    seat there (one with a driverless truck first), its old seat empties (the truck stays behind),
    hometown and current_city become the new city. Returns how many moved; raises if there aren't
    enough free seats."""
    doc = save.doc
    g = next((x for x in save.garages() if x.name == garage), None)
    if g is None or not g.owned:
        raise ValueError(f"{garage} is not a garage you own")
    movers = [d for d in drivers if driver_garage(save, d)[0] != garage]
    for d in movers:
        why = can_change_driver(save, d)
        if why:
            raise ValueError(f"{driver_name(save, d)}: {why}")
    seats = driver_slots(save, garage)
    if len(seats) < len(movers):
        raise ValueError(f"{g.label} has {len(seats)} free driver seat(s), {len(movers)} needed")
    city = garage.split(".", 1)[1]
    for d, seat in zip(movers, seats):
        src, slot = driver_garage(save, d)
        a = doc[src].get_array("drivers")
        a[slot] = "null"
        doc[src].set_array("drivers", a)
        b = doc[garage].get_array("drivers")
        b[seat] = d
        doc[garage].set_array("drivers", b)
        doc[d].set("hometown", city)
        doc[d].set("current_city", city)
    return len(movers)


def set_training(save, drivers, policy):
    """Skill training priority for hired drivers: policy = a number from TRAINING."""
    if policy not in TRAINING:
        raise ValueError(f"unknown training policy {policy}")
    for d in drivers:
        save.doc[d].set("training_policy", policy)
    return len(drivers)


# ------------------------------------------------------------------------------- checks
def validate(save):
    """Consistency checks on the fleet. Returns a list of problems (strings)."""
    doc = save.doc
    problems = []
    eco, pl = save.economy, save.player
    for a, b in (("trucks", "truck_profit_logs"), ("trailers", "trailer_utilization_logs"),
                 ("drivers", "driver_flags"), ("drivers", "driver_readiness_timer"),
                 ("drivers", "driver_undrivable_truck_timers")):
        if pl.get(a) is not None and pl.get(b) is not None and \
                len(pl.get_array(a)) != len(pl.get_array(b)):
            problems.append(f"player.{a} ({len(pl.get_array(a))}) and player.{b} "
                            f"({len(pl.get_array(b))}) differ in length")
    seen = {"truck": {}, "driver": {}, "trailer": {}}
    for g in eco.get_array("garages"):
        gu = doc[g]
        veh, drv = gu.get_array("vehicles"), gu.get_array("drivers")
        if len(veh) != len(drv):
            problems.append(f"{g}: {len(veh)} truck slots but {len(drv)} driver slots")
        if gu.get("status") == "0" and (any(x != "null" for x in veh + drv) or gu.get_array("trailers")):
            problems.append(f"{g} is not owned but contains trucks/drivers/trailers")
        for kind, lst in (("truck", veh), ("driver", drv), ("trailer", gu.get_array("trailers"))):
            for x in lst:
                if x == "null":
                    continue
                if x in seen[kind]:
                    problems.append(f"{kind} {x} is in both {seen[kind][x]} and {g}")
                seen[kind][x] = g
    for kind, key in (("truck", "trucks"), ("driver", "drivers"), ("trailer", "trailers")):
        lst = pl.get_array(key)
        if len(set(lst)) != len(lst):
            problems.append(f"player.{key} contains duplicates")
        missing = set(seen[kind]) - set(lst)
        if missing:
            problems.append(f"{len(missing)} garage {kind}(s) missing from player.{key}")
    for key in MOTOR_LISTS.values():
        lst = pl.get_array(key)
        if len(set(lst)) != len(lst):
            problems.append(f"player.{key} contains duplicates")
        bad = [x for x in lst if x not in doc.units or doc[x].type != "vehicle"]
        if bad:
            problems.append(f"player.{key} names {len(bad)} unit(s) that are not vehicles, e.g. {bad[0]}")
    hired = set(pl.get_array("drivers"))
    for key in ("driver_pool", "drivers_offer"):
        both = hired & set(eco.get_array(key))
        if both:
            problems.append(f"{len(both)} driver(s) both hired and in economy.{key}, e.g. {sorted(both)[0]}")
    if pl.get("trailer_defs") is not None:  # the player owns every trailer_def (see own_trailer_def)
        owned = set(pl.get_array("trailer_defs"))
        loose = [u.name for u in doc.of_type("trailer_def") if u.name not in owned]
        if loose:
            problems.append(f"{len(loose)} trailer definition(s) not in player.trailer_defs - the game "
                            f"would refuse the save ('multiple unit trees'), e.g. {loose[0]}")
    dangling = {v for u in doc.units.values() for _, v in u.fields
                if v.startswith(sii.NAMELESS) and v not in doc.units}
    if dangling:
        problems.append(f"{len(dangling)} references to units that don't exist, e.g. {sorted(dangling)[0]}")
    # one truck (or trailer) given to two drivers - you count as one (idea from Yasser5711's
    # editor; none of the user's 30 real saves has it)
    users = {}
    for u in doc.of_type("driver_ai") + doc.of_type("driver_player") + [pl]:
        for k in ("assigned_truck", "adopted_truck", "assigned_trailer", "adopted_trailer"):
            v = u.get(k)
            if v and v != "null":
                users.setdefault((k.split("_")[1], v), set()).add(u.name)
    for (kind, v), who in sorted(users.items()):
        if len(who) > 1:
            problems.append(f"{kind} {v} is given to {len(who)} drivers: {', '.join(sorted(who))}")
    return problems


# ------------------------------------------------------------------------------- truck details
_UNITS = {"hp": "hp", "kw": "kW", "nm": "Nm", "rpm": "rpm", "dg": ",", "lb_ft": "lb-ft", "lbft": "lb-ft"}
# keys the game uses but never translates (checked against locale.scs, Dec 2026)
_UNITS["brand_schwmuller"] = "Schwarzmüller"
_LOWER_WORDS = {"low", "high", "roof", "cab", "day", "big", "top", "sleeper", "space", "comfort"}


def _locale(game):
    from .savegame import part_info
    return part_info(game).get("_locale", {})


def _ui(s, game=None):
    """Game text with @@key@@ tokens -> English ('1@@dg@@600 @@nm@@' -> '1,600 Nm'), using the
    game's own translations (data/parts_info, read from locale.scs) and a few fallbacks."""
    loc = _locale(game) if game else {}
    return re.sub(r"@@(\w+)@@", lambda m: loc.get(m.group(1), _UNITS.get(m.group(1), m.group(1))), s)


def _key_name(key, prefix, game=None):
    """'@@transmission_powershift_g281_12@@' -> 'PowerShift G281-12' from the game's translations;
    without them (table missing, mod part) a close guess built from the key."""
    loc = _locale(game) if game else {}
    k = key.strip("@")
    if k in loc:
        return loc[k]
    words = []
    for w in k.removeprefix(prefix).split("_"):
        if any(c.isdigit() for c in w) or (len(w) <= 3 and w not in _LOWER_WORDS):
            words.append(w.upper())
        else:
            words.append(w.capitalize())
    return " ".join(words)


def truck_name(save, truck):
    """The name the game shows for a truck: brand + series + cabin ('MAN TGX Euro 5 XL',
    'Mercedes-Benz Actros Low Roof Sleeper'). Falls back to the model id (man.tgx)."""
    from .savegame import part_info
    table = part_info(save.game)
    v = save.doc[truck]
    head, cabin = None, ""
    for a in v.get_array("accessories"):
        if a not in save.doc:
            continue
        path = save.doc[a].get("data_path", "").strip('"')
        d = table.get(path)
        if not d:
            continue
        if path.endswith("/data.sii") and d["i"]:
            head = " ".join(_ui(x, save.game) for x in d["i"][:2])
        elif "/cabin/" in path and d["n"]:
            cabin = _key_name(d["n"], "cabin_", save.game)
    if not head or "@@" in head:
        return save._truck_model(v)
    return f"{head} {cabin}".strip()


def _mod_part(v, save, kind):
    """File name of a mod part ('/def/.../engine/cat10khp.sii' -> 'cat10khp')."""
    for a in v.get_array("accessories"):
        path = save.doc[a].get("data_path", "").strip('"') if a in save.doc else ""
        if f"/{kind}/" in path:
            return path.rsplit("/", 1)[-1].removesuffix(".sii")
    return "?"


def truck_details(save, truck, lefthand_traffic=False):
    """What the game's used-truck card shows, as (label, value) pairs: engine power and torque,
    gearbox, cabin, chassis, fuel tank, steering, distance, maintenance and part wear.
    lefthand_traffic=None (a truck you own, not an offer) leaves the steering line out; part wear
    is the repairable + unrepairable wear added up (an offer only has the unrepairable part)."""
    from .savegame import part_info
    table = part_info(save.game)
    v = save.doc[truck]
    got = {}
    for a in v.get_array("accessories"):
        if a not in save.doc:
            continue
        path = save.doc[a].get("data_path", "").strip('"')
        d = table.get(path)
        if not d:
            for kind in ("engine", "transmission"):
                if f"/{kind}/" in path:
                    got[kind] = None  # a part the game's files don't have: from a mod
            continue
        for kind in ("engine", "transmission", "chassis", "cabin"):
            if f"/{kind}/" in path:
                got[kind] = d
        if "t" in d and "/chassis/" not in path:
            got["tank"] = d
    out = []
    mod = "mod part - no details"
    if "engine" in got and got["engine"] is None:
        out.append(("Engine", f"{_mod_part(v, save, 'engine')} ({mod})"))
    elif "engine" in got:
        i = [_ui(x, save.game) for x in got["engine"]["i"]]
        if i:
            out.append(("Engine power", i[0]))
        if len(i) > 1:
            out.append(("Engine torque", " / ".join(i[1:3])))
    if "transmission" in got and got["transmission"] is None:
        out.append(("Gearbox", f"{_mod_part(v, save, 'transmission')} ({mod})"))
    elif "transmission" in got:
        out.append(("Gearbox", _key_name(got["transmission"]["n"], "transmission_", save.game)))
    if "cabin" in got:
        out.append(("Cabin", _key_name(got["cabin"]["n"], "cabin_", save.game)))
    if "chassis" in got:
        out.append(("Chassis", _key_name(got["chassis"]["n"], "chassis_", save.game)))
    tank = (got.get("tank") or got.get("chassis") or {}).get("t")
    if tank:
        out.append(("Fuel tank", f"{tank:,} l" if save.game == "ETS2" else f"{round(tank * 0.264172):,} gal"))
    if save.game == "ETS2" and lefthand_traffic is not None:
        out.append(("Steering", "Right-hand" if lefthand_traffic else "Left-hand"))
    km = int(v.get("odometer", "0"))
    out.append(("Mileage", f"{km:,} km" if save.game == "ETS2" else f"{round(km * 0.621371):,} mi"))
    out.append(("Maintenance", f"+{km // 10000}%"))   # matched the game on 4 ETS2 offers
    wear = {}
    for k, val in v.fields:
        if (k.endswith("_wear") or k.endswith("_wear_unfixable")) and not v.get_array(k):
            name = k.removesuffix("_unfixable").removesuffix("_wear")
            wear[name] = wear.get(name, 0.0) + _hexf(val)
    fix = v.get_array("wheels_wear")
    wheels = [_hexf(x) + (_hexf(fix[i]) if i < len(fix) else 0.0)
              for i, x in enumerate(v.get_array("wheels_wear_unfixable"))]
    parts = [("engine", wear.get("engine")), ("gearbox", wear.get("transmission")),
             ("chassis", wear.get("chassis")), ("cabin", wear.get("cabin")),
             ("wheels", max(wheels) if wheels else None)]
    out.append(("Part wear", "  ".join(f"{n} {int(x * 100)}%" for n, x in parts if x is not None)))
    out.append(("Condition", star_text(condition_stars(save, truck))))
    return out


def _trailer_chain(save, trailer):
    """The trailer unit and its coupled units (doubles, triples: slave_trailer links)."""
    out, u = [], trailer
    while u and u != "null" and u in save.doc and u not in out:
        out.append(u)
        u = save.doc[u].get("slave_trailer")
    return out


def _trailer_parts(save, trailer):
    """{'data': entry, 'body': entry, 'chassis': [entry per unit]} over the whole coupled set.
    A double/triple can start with a jeep (dolly) unit that has no body: the body is further back."""
    from .savegame import part_info
    table = part_info(save.game)
    got = {"chassis": []}
    for unit in _trailer_chain(save, trailer):
        for a in save.doc[unit].get_array("accessories"):
            if a not in save.doc:
                continue
            path = save.doc[a].get("data_path", "").strip('"')
            d = table.get(path)
            if not d:
                continue
            if path.endswith("/data.sii"):
                got.setdefault("data", d)
            elif "/chassis/" in path:
                got["chassis"].append(d)
            elif "/body/" in path:
                got.setdefault("body", d)
    return got


def trailer_countries(save, trailer):
    """The countries the game allows this trailer set in (its definition's country_validity[]:
    an HCT set ['finland', 'sweden']); [] = anywhere."""
    td = _trailer_def(save, trailer)
    return list(td.get_array("country_validity")) if td else []


def garage_country(game, garage):
    """'garage.a_coruna' -> 'spain' (from the game's city files; None for a city it doesn't know)."""
    from .savegame import compat
    return compat(game).get("city_country", {}).get(garage.split(".", 1)[-1])


def country_name(country):
    return country.replace("_", " ").title()


def region_problem(save, trailers, garage, source=None):
    """'' if these trailers may be in the garage's country, else where they may be ('Finland,
    Sweden'). A city the map doesn't know (mod map) can't be judged: ''.
    `source`: the save the trailers are in, when not `save`."""
    country = garage_country(save.game, garage)
    if not country:
        return ""
    for t in trailers:
        ok = trailer_countries(source or save, t)
        if ok and country not in ok:
            return ", ".join(country_name(c) for c in ok)
    return ""


def _trailer_def(save, trailer):
    td = save.doc[trailer].get("trailer_definition")
    return save.doc[td] if td and td in save.doc else None


def _chain_name(game, chain):
    """'rmdouble' -> 'R.M. Double', 'triple' -> 'Triple' (the game's own key is the chain type)."""
    loc = _locale(game)
    return loc.get(chain) or loc.get("chain_" + chain) or chain.replace("_", "-").title()


def trailer_name(save, trailer):
    """Series + body + trailer type, as the game names it ('A-SNZ-20 Wooden-Aluminum Lowboy
    Triple', 'A-SPL-22 Dropdeck'). Falls back to the model id."""
    got = _trailer_parts(save, trailer)
    words = [_ui(x, save.game) for x in (got.get("data") or {}).get("i", [])[:2] if x]
    if got.get("body") and got["body"]["n"]:
        body = _key_name(got["body"]["n"], "body_", save.game)
        if words and body.startswith(words[-1]):  # 'K.SLL' + 'K.SLL Wood 3 ...' -> keep the body
            words.pop()
        if body not in words:
            words.append(body)
    d = _trailer_def(save, trailer)
    chain = (d.get("chain_type") or "single") if d else "single"
    if chain != "single":
        words.append(_chain_name(save.game, chain))
    name = " ".join(words)
    if not name or "@@" in name:
        return save._truck_model(save.doc[trailer])
    return name


def _ft_in(m):
    """Metres -> 26' or 8' 6" (as the ATS trailer card shows sizes)."""
    ft, inch = divmod(round(m / 0.0254), 12)
    return f"{ft}'" + (f" {inch}" + '"' if inch else "")


def trailer_details(save, trailer):
    """(label, value) pairs like the game's trailer card: series, trailer type, body type, body size
    inside, chassis, tare weight, axles (liftable / steerable), total length, weight limit, typical
    cargo, then mileage and part wear. Covers the whole coupled set (doubles, triples)."""
    us = save.game == "ATS"
    loc = _locale(save.game)
    v = save.doc[trailer]
    got = _trailer_parts(save, trailer)
    d = _trailer_def(save, trailer)
    num = lambda key: _hexf((d.get(key) if d else None) or "0")  # plain (5806) or hex float (&45fae4b8)
    mass = lambda kg: f"{round(kg * 2.20462):,} lb" if us else f"{round(kg):,} kg"
    size = (lambda m: _ft_in(m)) if us else (lambda m: f"{m:.2f} m")
    out = []
    series = [_ui(x, save.game) for x in (got.get("data") or {}).get("i", [])[1:2] if x]
    if series and "@@" not in series[0]:
        out.append(("Series", series[0]))
    if d:
        chain = d.get("chain_type") or "single"
        out.append(("Trailer type", _chain_name(save.game, chain)))
        bt = d.get("body_type")
        if bt:
            out.append(("Body type", loc.get(bt, bt.replace("_", " ").title())))
    if got.get("body") and got["body"]["n"]:
        out.append(("Body", _key_name(got["body"]["n"], "body_", save.game)))
        s = got["body"].get("s")
        if s:  # w, h, l
            out.append(("Body inside", f"{size(s[2])} long x {size(s[0])} wide x {size(s[1])} high"))
    names = [_key_name(c["n"], "chassis_", save.game) for c in got["chassis"] if c["n"]]
    if names:
        counted = []
        for n in dict.fromkeys(names):
            k = names.count(n)
            counted.append(f"{k}x {n}" if k > 1 else n)
        out.append(("Chassis", " + ".join(counted)))
    if num("chassis_mass"):
        out.append(("Tare weight", mass(num("chassis_mass") + num("body_mass"))))
    if num("axles"):
        out.append(("Axle count", f"{round(num('axles'))}"))
    lift = sum(c.get("la", 0) for c in got["chassis"])
    steer = sum(c.get("sa", 0) for c in got["chassis"])
    out.append(("Liftable axles", f"Yes ({lift})" if lift else "No"))
    out.append(("Steerable axles", f"Yes ({steer})" if steer else "No"))
    if num("length"):
        out.append(("Total length", size(num("length"))))
    if num("gross_trailer_weight_limit"):
        out.append(("Weight limit", mass(num("gross_trailer_weight_limit"))))
    if d and d.get("body_type") and loc.get("body_cargo_types_" + d.get("body_type")):
        out.append(("Typical cargo", loc["body_cargo_types_" + d.get("body_type")]))
    km = int(v.get("odometer", "0"))
    out.append(("Mileage", f"{round(km * 0.621371):,} mi" if us else f"{km:,} km"))
    wear = {}
    for k, val in v.fields:
        if (k.endswith("_wear") or k.endswith("_wear_unfixable")) and not v.get_array(k):
            name = k.removesuffix("_unfixable").removesuffix("_wear").removeprefix("trailer_")
            wear[name] = wear.get(name, 0.0) + _hexf(val)
    fix = v.get_array("wheels_wear")
    wheels = [_hexf(x) + (_hexf(fix[i]) if i < len(fix) else 0.0)
              for i, x in enumerate(v.get_array("wheels_wear_unfixable"))]
    if wheels:
        wear["wheels"] = max(wheels)
    out.append(("Part wear", "  ".join(f"{n} {int(x * 100)}%" for n, x in wear.items())))
    out.append(("Condition", star_text(condition_stars(save, trailer))))
    return out


def trailer_config(save, trailer):
    """What makes two trailers 'the same kind': the parts of every coupled unit (chassis, body,
    accessories, wheels, paint job file), ignoring plates, colours, wear and km."""
    return tuple(tuple(sorted(save.doc[a].get("data_path", "") for a in save.doc[u].get_array("accessories")
                              if a in save.doc))
                 for u in _trailer_chain(save, trailer))


def one_of_each(save, templates):
    """One trailer per configuration, keeping the list's order (so a pinned / 'your trailer'
    row wins over its copies). Returns [(template, how many of that kind you own), ...]."""
    first, counts = {}, {}
    for t in templates:
        key = trailer_config(save, t.unit)
        first.setdefault(key, t)
        counts[key] = counts.get(key, 0) + 1
    return [(t, counts[k]) for k, t in first.items()]


def truck_config(save, truck):
    """What makes two trucks 'the same': every part file plus its colours (paint job, wheel paint),
    ignoring plates, the driver-plate text, refunds, km and wear."""
    doc = save.doc
    out = []
    for a in doc[truck].get_array("accessories"):
        if a not in doc:
            continue
        u = doc[a]
        out.append((u.get("data_path", ""),) + tuple(v for k, v in u.fields if "color" in k))
    return tuple(sorted(out))


def trailer_look(save, trailer):
    """What makes two trailers 'identical' for grouping a list: every coupled unit's part files plus
    their colours (paint), and the trailer definition's contents. Plates, wear and km ignored."""
    doc = save.doc
    out = []
    for u in _trailer_chain(save, trailer):
        parts = []
        for a in doc[u].get_array("accessories"):
            if a in doc:
                x = doc[a]
                parts.append((x.get("data_path", ""),) + tuple(v for k, v in x.fields if "color" in k))
        td = doc[u].get("trailer_definition", "null")
        out.append((tuple(sorted(parts)), tuple(doc[td].fields) if td in doc else td))
    return tuple(out)


def group_identical(save, templates, kind="truck"):
    """[[template, ...], ...]: templates with the same configuration together, in first-seen order."""
    key = truck_config if kind == "truck" else trailer_look
    groups = {}
    for t in templates:
        groups.setdefault(key(save, t.unit), []).append(t)
    return list(groups.values())


# ------------------------------------------------------------------------------- copy from another save
def _used_paths(save):
    """Every part file any vehicle/trailer in a save uses (cached on the save)."""
    if getattr(save, "_used_paths_cache", None) is None:
        save._used_paths_cache = {u.get("data_path", "").strip('"') for u in save.doc.units.values()
                                  if u.get("data_path")}
    return save._used_paths_cache


def unknown_parts(source, target, units, every=False):
    """{part file: [source units using it]} for parts of `units` (with their coupled trailers)
    that the target can't be sure to have: not in the game's own part list (base game + the DLC
    extracted for the price table) and not used by anything in the target save. Such parts most
    likely come from a mod the target profile doesn't use - copied anyway, the game would show
    the vehicle broken or drop it.
    Copying inside one save (source is target): every part not in the game's list counts, since
    the template itself may carry a part from a mod that has since been switched off (found on
    the user's ETS2 MaeLing: an FH6 with the Frieren pack's paint - the game refunded it as a
    "Missing MOD").
    every=True: parts the target already uses count too (mods.copy_needs - the target's own trucks
    may use a mod that is switched off now; it drops the ones no installed mod has)."""
    from .savegame import part_prices
    known = part_prices(target.game)
    used = set() if source is target or every else _used_paths(target)
    out = {}
    doc = source.doc
    for unit in units:
        seen, cur = set(), unit
        while cur in doc and cur not in seen:
            seen.add(cur)
            for a in doc[cur].get_array("accessories"):
                if a in doc:
                    path = doc[a].get("data_path", "").strip('"')
                    if path and path not in known and path not in used:
                        out.setdefault(path, []).append(unit)
            cur = doc[cur].get("slave_trailer", "null")
    return out


def mod_folders(paths):
    """'/def/vehicle/truck/kenworth.t800_gtm/engine/x.sii' -> 'truck/kenworth.t800_gtm' (counted)."""
    out = {}
    for p in paths:
        bits = p.strip("/").split("/")
        key = "/".join(bits[2:4]) if len(bits) > 4 and bits[1] == "vehicle" else "/".join(bits[:-1])
        out[key] = out.get(key, 0) + 1
    return sorted(out.items(), key=lambda kv: -kv[1])


def _mod_deps(save):
    """{'mod|...|Name'} from the save's info.sii dependencies (every mod active when it was saved)."""
    out = set()
    for u in save.info_doc.units.values():
        out.update(d.strip('"') for d in u.get_array("dependencies") if d.strip('"').startswith("mod|"))
    return out


def mods_missing(source, target):
    """Names of the mods `source` was saved with that `target` wasn't ('GTM Kenworth W900B', ...)."""
    return sorted({d.rsplit("|", 1)[-1] for d in _mod_deps(source) - _mod_deps(target)})


# ---- Parts map: which part fits which (compat_<game>.json.gz, built from the game's defs) ----
# Every part file has a unit name ending in its type ("l2h1.volvo.fh16_2012.cabin"). A part with
# suitable_for[] fits when ANY of the listed parts is on the truck (checked: all ~1,540 trucks in
# the test saves, dealer-built offers included, pass this; "one of each listed type" failed 4).
# conflict_with[] = must not be together; checked both ways. '*' = any text. Parts the map doesn't
# know (mods) can't be judged and are never reported.

def _part_map(game):
    from .savegame import compat
    return compat(game)["parts"]


def part_group(path):
    """Where a part's alternatives live: ('truck/volvo.fh16_2012', 'engine') for a vehicle part,
    ('trailer_owned/krone.coolliner', 'body') for a trailer part, ('f_tire', '') /
    ('trailer_wheel/f_tire', '') for a shared wheel part, None for anything else."""
    bits = path.strip('"').split("/")
    if len(bits) > 5 and bits[1:3] == ["def", "vehicle"] and bits[3] in ("truck", "bus", "car", "trailer_owned"):
        return (f"{bits[3]}/{bits[4]}", bits[5] if bits[5] != "accessory" else "accessory/" + bits[6])
    if len(bits) > 4 and bits[1:3] == ["def", "vehicle"]:
        return ("/".join(bits[3:-1]), "")
    return None


def part_dlc(game, path):
    """The DLC a part comes from, as the save names it ('eut2_metallics'), or '' for the base game
    (read from the game's archives when the map was built)."""
    from .savegame import compat
    return compat(game).get("dlc", {}).get(path, "")


def save_dlcs(save):
    """The DLC ids this save was made with (info.sii dependencies 'dlc|id|..' and 'rdlc|id|..')."""
    return {d.split("|")[1] for d in save.info.get("dependencies", [])
            if d.count("|") >= 1 and d.split("|")[0] in ("dlc", "rdlc")}


def truck_part_paths(save, truck):
    """data_path of every part on the truck, in the save's order."""
    doc = save.doc
    return [doc[a].get("data_path", "").strip('"') for a in doc[truck].get_array("accessories") if a in doc]


def part_problems(game, path, others):
    """Why part `path` can't sit with the parts `others` (paths): [] = fits (or unknown part)."""
    parts = _part_map(game)
    me = parts.get(path)
    if not me:
        return []
    names = [parts[p][0] for p in others if p in parts and p != path]
    out = []
    if me[1] and not any(fnmatchcase(n, s) for s in me[1] for n in names):
        shown = ", ".join(me[1][:4]) + (", ..." if len(me[1]) > 4 else "")
        out.append(f"needs one of: {shown}")
    for c in me[2]:
        out += [f"clashes with {n}" for n in names if fnmatchcase(n, c)]
    for p in others:
        if p in parts and p != path:
            out += [f"clashes with {parts[p][0]}" for c in parts[p][2] if fnmatchcase(me[0], c)]
    return sorted(set(out))


def check_truck(save, truck):
    """{part path: [reasons]} for every part on the truck that breaks the game's rules ({} = fine)."""
    paths = truck_part_paths(save, truck)
    out = {}
    for p in set(paths):
        why = part_problems(save.game, p, paths)
        if why:
            out[p] = why
    return out


_GROUPS = {}
_REWARDS = {}


def _rewards(game):
    if game not in _REWARDS:
        from .savegame import compat
        _REWARDS[game] = set(compat(game).get("reward", []))
    return _REWARDS[game]


def _groups(game):
    """{part_group: [paths]} of every known part (built once per game)."""
    if game not in _GROUPS:
        g = {}
        for p in _part_map(game):
            k = part_group(p)
            if k:
                g.setdefault(k, []).append(p)
        _GROUPS[game] = g
    return _GROUPS[game]


def part_choices(save, truck, path, owned_dlc=None, strict=True):
    """Parts that could replace `path` on this truck with nothing else to change: the new part fits
    the others and every other part still fits (an 8x4 cabin keeps the chassis list to 8x4s).
    The current part is always included; sorted by path. Parts from a DLC the save doesn't
    list are left out (owned_dlc: a set of DLC ids instead of the save's own list). strict=False: only the new part itself has to fit (other parts may then need
    changing - swap_breaks lists them; e.g. every cabin this chassis takes)."""
    key = part_group(path)
    parts = _part_map(save.game)
    group = _groups(save.game).get(key, []) if key else []
    if not group:
        return []
    others = [p for p in truck_part_paths(save, truck) if p != path]
    if owned_dlc is None:
        owned_dlc = save_dlcs(save)
    if path in parts:
        kind = parts[path][0].rsplit(".", 1)[-1]
    else:  # a mod part (e.g. a mod engine): offer the game's parts of the folder's usual kind
        kind = Counter(parts[p][0].rsplit(".", 1)[-1] for p in group).most_common(1)[0][0]
    # other parts whose suitable_for names this kind of part (and fit now) must still fit after
    now = truck_part_paths(save, truck)
    dependents = [p for p in set(others) if p in parts
                  and any(fnmatchcase(kind, s.rsplit(".", 1)[-1]) for s in parts[p][1])
                  and not part_problems(save.game, p, now)]
    out = []
    if path not in parts:
        out.append(path)
    for p in group:
        if parts[p][0].rsplit(".", 1)[-1] != kind:
            continue
        if p == path:
            out.append(p)
            continue
        dlc = part_dlc(save.game, p)
        if dlc and dlc not in owned_dlc:
            continue
        if p in _rewards(save.game):  # academy rewards: only for players who earned them
            continue
        if part_problems(save.game, p, others):
            continue
        after = others + [p]
        if strict and any(part_problems(save.game, d, after) for d in dependents):
            continue
        out.append(p)
    return sorted(out)


def swap_breaks(save, truck, old, new):
    """Parts that fit now but would break if `old` were swapped for `new`: {path: [reasons]}
    (e.g. a new cabin leaves the old cabin's deflectors and paint behind)."""
    before = truck_part_paths(save, truck)
    after = [new if p == old else p for p in before]
    out = {}
    for p in set(after) - {new}:
        if not part_problems(save.game, p, before):
            why = part_problems(save.game, p, after)
            if why:
                out[p] = why
    return out


# ------------------------------------------------------------------------- bulk part swap
# Change one kind of part (engine, gearbox, tyres, paint, ...) on many trucks at once. Only parts
# that fit with nothing else changing are allowed (part_choices strict). Parts an engine brings
# along (its badge, via `overrides[]` in the defs) are switched with it; every truck in the test
# saves carries its parts' overrides, so the slot to switch is always there.
# Charge mode cost = new parts' prices - 60% (ETS2) / 100% (ATS, see SWAP_REFUND) of the old parts'
# prices (refund, or the price list when 0) - the game's truck shop, checked in ETS2: D17A780 EUR 25,560 -> D13S420A EUR 11,700 shows
# "Refunds -15,336, Total -3,636"; AT2812G 10,000 -> AT2812G R 16,000: "Refunds -6,000, Total 10,000".
# The 60% is economy_data truck_refund (PART_REFUND; it is not the sale price). Tyres too
# (Trailmaster 1,430 -> Elemental 1,625: "Refunds -858, Total 767"). Paint jobs give nothing back:
# a 4,600 paint swapped for another 4,600 one cost 4,600.
SWAP_SLOTS = (
    ("engine", "Engine"), ("transmission", "Gearbox"), ("head_light", "Headlights"),
    ("interior", "Interior"), ("paint_job", "Paint job"), ("cabin", "Cabin"), ("chassis", "Chassis"),
    ("f_tire", "Front tyres"), ("r_tire", "Rear tyres"),
    ("f_rim", "Front rims"), ("r_rim", "Rear rims"), ("f_disc", "Front wheels"), ("r_disc", "Rear wheels"),
    ("f_hub", "Front hubs"), ("r_hub", "Rear hubs"),
    ("f_nuts", "Front wheel nuts"), ("r_nuts", "Rear wheel nuts"),
    ("f_cover", "Front hub covers"), ("r_cover", "Rear hub covers"),
)
_SLOT_NAMES = dict(SWAP_SLOTS)
# Trailers: every coupled unit (a double's two trailers, a dolly) has its own paint job and wheel
# parts (def/vehicle/trailer_wheel/...), so a swap changes them on the whole set (or one unit: which).
# Fixed axles carry 'r_' wheel parts, steering axles 'f_' ones (see _axle_order).
TRAILER_SWAP_SLOTS = (
    ("paint_job", "Paint job"), ("body", "Body"), ("r_tire", "Tyres"), ("r_rim", "Rims"), ("r_disc", "Wheels"),
    ("r_hub", "Hubs"), ("r_nuts", "Wheel nuts"), ("r_cover", "Hub covers"),
    ("f_tire", "Steering axle tyres"), ("f_rim", "Steering axle rims"), ("f_disc", "Steering axle wheels"),
    ("f_hub", "Steering axle hubs"), ("f_nuts", "Steering axle wheel nuts"),
    ("f_cover", "Steering axle hub covers"),
)


# Cars (ATS) and buses (ETS2): the same parts as a truck's, but no cabin / chassis swaps (each model
# has one), and their own wheel folders: a bus has a_ wheel parts on its steering axles and b_ on the
# others (the drive axle); a car has one letter for all its wheels (F150 / Bronco x_, Mustang 67 p_;
# q_ / y_ for other models), one unit per axle (offset 0 = front, 2 = rear) like trucks.
MOTOR_SWAP_SLOTS = (
    ("engine", "Engine"), ("transmission", "Gearbox"), ("head_light", "Headlights"),
    ("interior", "Interior"), ("paint_job", "Paint job"),
)
_WHEEL_WORDS = (("tire", "tyres"), ("rim", "rims"), ("disc", "rims"), ("wheel", "wheels"),
                ("hub", "hubs"), ("nuts", "wheel nuts"), ("cover", "hub covers"))
_MOTOR_AXLES = {"a": "Steering axle ", "b": "Drive axle "}


def motor_wheel_label(slot):
    """'Steering axle tyres' (bus a_tire), 'Drive axle rims' (bus b_disc), 'Tyres' (car x_tire)."""
    side, part = slot.split("_", 1)
    word = dict(_WHEEL_WORDS).get(part, part)
    return _MOTOR_AXLES[side] + word if side in _MOTOR_AXLES else word.capitalize()


def motor_swap_slots(save, units):
    """[(slot, name)] the Swap parts tab offers for these cars / buses: the fixed slots, then the
    wheel slots they have. Cars of models with different wheel letters (Mustang p_, F150 x_) get one
    entry each, named with the models ('Rims (Ford Mustang 1967 Fastback)')."""
    have, models = set(), {}
    for u in units:
        if u in save.doc:
            for s in _unit_slots(save, u):
                have.add(s)
                if is_wheel_slot(s):
                    models.setdefault(s, set()).add(truck_name(save, u))
    out = [(s, n) for s, n in MOTOR_SWAP_SLOTS if s in have]
    wheels = sorted((s for s in have if is_wheel_slot(s)),
                    key=lambda s: (s[0] not in _MOTOR_AXLES, s[0],
                                   [w for w, _ in _WHEEL_WORDS].index(s.split("_", 1)[1])))
    names = [motor_wheel_label(s) for s in wheels]
    for s, n in zip(wheels, names):
        if names.count(n) > 1:
            n += " (" + ", ".join(sorted(models[s])) + ")"
        out.append((s, n))
    return out


def slot_label(slot, kind="truck"):
    """The name the Swap parts tab gives a slot ('Front tyres', 'Steering axle tyres', 'Body')."""
    names = dict(TRAILER_SWAP_SLOTS) if kind == "trailer" else _SLOT_NAMES
    if slot in names:
        return names[slot]
    return motor_wheel_label(slot) if is_wheel_slot(slot) else slot


def swap_slots(kind="truck"):
    """[(slot, name)] the Swap parts tab offers for trucks or trailers (cars / buses: the fixed
    ones - their wheel slots depend on the vehicles, see motor_swap_slots)."""
    if kind in MOTOR_LISTS:
        return MOTOR_SWAP_SLOTS
    return TRAILER_SWAP_SLOTS if kind == "trailer" else SWAP_SLOTS


def vehicle_word(save, unit):
    """'truck', 'trailer', 'car' or 'bus'."""
    if save.doc[unit].type == "trailer":
        return "trailer"
    return motor_kind(save, unit) or "truck"


def vehicle_units(save, vehicle):
    """The units a swap works on: [truck], or every coupled unit of a trailer set."""
    return _trailer_chain(save, vehicle) if save.doc[vehicle].type == "trailer" else [vehicle]


def set_units(save, vehicle, which=None):
    """[(index, unit)] a swap works on: every unit, or only unit `which` of a trailer set (0 = the
    first trailer; none if the set is shorter)."""
    units = vehicle_units(save, vehicle)
    if which is None:
        return list(enumerate(units))
    return [(which, units[which])] if which < len(units) else []


def unit_names(save, trailers):
    """[(index, 'Trailer 1' / 'Dolly' / 'Trailer 2')] for the units of these trailer sets, front to
    back ('Unit 3' where the sets differ at that place). [] when none of them is a set."""
    names = {}
    for t in trailers:
        if t not in save.doc:
            continue
        n = 0
        for i, u in enumerate(vehicle_units(save, t)):
            dolly = any("/chassis/dolly" in p for p in truck_part_paths(save, u))
            n += not dolly
            names.setdefault(i, set()).add("Dolly" if dolly else f"Trailer {n}")
    if len(names) < 2:
        return []
    return [(i, next(iter(v)) if len(v) == 1 else f"Unit {i + 1}") for i, v in sorted(names.items())]


def _swap_key(save, vehicle):
    """Vehicles with the same key get the same swap verdict."""
    return tuple(truck_config(save, u) for u in vehicle_units(save, vehicle))


def part_slot(path):
    """'engine', 'paint_job', 'f_tire', 'accessory/badge', ... (None for a path outside def/vehicle)."""
    g = part_group(path)
    if not g:
        return None
    return g[1] or g[0].rsplit("/", 1)[-1]


def part_name(game, path):
    """The game's English name of a part ('Sunlight Silver', '315/70 Trailmaster'), else from the file."""
    from .savegame import compat
    n = compat(game).get("names", {}).get(path)
    if n and "@@" not in n:
        return n
    if n:
        return _key_name(n, "", game)
    return path.rsplit("/", 1)[-1].removesuffix(".sii").replace("_", " ")


def part_price(game, path):
    from .savegame import part_prices
    return part_prices(game).get(path, 0)


def is_wheel_slot(slot):
    """Tyres, rims, wheels, hubs, nuts, hub covers: one set of units per axle."""
    return re.match(r"^[abfpqrxy]_(cover|disc|hub|nuts|rim|tire|wheel)$", slot or "") is not None


def truck_slots(save, truck, axle=None, which=None):
    """{slot: [part unit names]} for the swappable slots this truck has. Wheel parts: one unit per
    axle, told apart by `offset` (the wheel index: 0 = first axle of that kind, 2 = the next, ...);
    axle='2' keeps only that axle's wheel units. A trailer: over all its coupled units (axle '0' =
    the first axle of each); which: only that unit of the set (see set_units)."""
    out = {}
    for _, u in set_units(save, truck, which):
        for s, units in _unit_slots(save, u, axle).items():
            out.setdefault(s, []).extend(units)
    return out


def _unit_slots(save, unit, axle=None):
    """truck_slots for one unit (a truck, or one trailer of a set)."""
    doc = save.doc
    out = {}
    for a in doc[unit].get_array("accessories"):
        if a in doc:
            u = doc[a]
            s = part_slot(u.get("data_path", "").strip('"'))
            if s in _SLOT_NAMES or is_wheel_slot(s):
                if axle is not None and is_wheel_slot(s) and u.get("offset", "0") != axle:
                    continue
                out.setdefault(s, []).append(a)
    return out


def axle_label(slot, axle, trailer=False):
    """'Front axle 1', 'Rear axle 2' ('0' -> 1, '2' -> 2: the offset counts wheels, two per axle);
    a trailer's 'r_' axles are just 'Axle 1', 'Axle 2'."""
    try:
        n = int(axle) // 2 + 1
    except ValueError:
        n = axle
    if slot[:1] in "pqxy":  # a car: one wheel letter for both axles
        return {1: "Front axle", 2: "Rear axle"}.get(n, f"Axle {n}")
    if slot[:1] in _MOTOR_AXLES:  # a bus: a_ = steering axles, b_ = drive axle(s)
        return f"{_MOTOR_AXLES[slot[0]]}{n}"
    if trailer and slot.startswith("r_"):
        return f"Axle {n}"
    return f"{'Front' if slot.startswith('f_') else 'Rear' if slot.startswith('r_') else 'Extra'} axle {n}"


def _axle_order(save, truck):
    """[(front/rear letter, offset)] of a truck's / trailer's axles, front to back: a truck's front
    axles first, then the rear ones. A trailer's steering axles (steerable_axle[], map key "steer")
    carry the f_ wheel parts, wherever they sit (ATS 53' 4-axle: the last one)."""
    from .savegame import compat
    doc = save.doc
    chassis = next((p for p in truck_part_paths(save, truck) if "/chassis/" in p), None)
    steer = compat(save.game).get("steer", {}).get(chassis)
    offs = {"f": set(), "r": set()}
    for a in doc[truck].get_array("accessories"):
        if a in doc:
            s = part_slot(doc[a].get("data_path", "").strip('"')) or ""
            if s in ("f_tire", "r_tire"):
                offs[s[0]].add(doc[a].get("offset", "0"))
    f = [("f", o) for o in sorted(offs["f"], key=lambda x: (len(x), x))]
    r = [("r", o) for o in sorted(offs["r"], key=lambda x: (len(x), x))]
    if steer and len(steer) == len(f) + len(r) and sum(steer) == len(f):
        fi, ri = iter(f), iter(r)
        return [next(fi) if s else next(ri) for s in steer]
    return f + r


def _axle_lifts(save, truck):
    """{(front/rear letter, offset): liftable}: the chassis' liftable_axle[] (front to back - for
    trailers checked in game: axle 1 = the front one) matched to _axle_order."""
    from .savegame import compat
    chassis = next((p for p in truck_part_paths(save, truck) if "/chassis/" in p), None)
    flags = compat(save.game).get("lift", {}).get(chassis, [])
    return {k: (i < len(flags) and flags[i]) for i, k in enumerate(_axle_order(save, truck))}


def axle_names(save, trucks, slot, which=None):
    """{offset: 'Front axle 2 (lift)'} for the axles of `slot` on these trucks ('(lift on some)' when
    only some of the trucks can lift it). Trailers: 'Axle 3' counted front to back over all the
    trailer's axles (steering ones too; 'Axle 2/3' when the picked trailers differ)."""
    axles = wheel_axles(save, trucks, slot, which)
    lifts, where = {}, {}
    seen = set()
    trailer = False
    for t in trucks:
        if t in save.doc:
            trailer = trailer or save.doc[t].type == "trailer"
            for _, u in set_units(save, t, which):
                key = truck_config(save, u)
                if key in seen:
                    continue
                seen.add(key)
                ups = _axle_lifts(save, u)
                for n, (side, off) in enumerate(_axle_order(save, u), 1):
                    if side == slot[0]:
                        lifts.setdefault(off, set()).add(bool(ups.get((side, off))))
                        where.setdefault(off, set()).add(n)
    out = {}
    for off in axles:
        f = lifts.get(off, {False})
        label = axle_label(slot, off, trailer)
        if trailer and where.get(off):
            label = "Axle " + "/".join(str(n) for n in sorted(where[off]))
        out[off] = label + (" (lift)" if f == {True} else " (lift on some)" if True in f else "")
    return out


def wheel_axles(save, trucks, slot, which=None):
    """The axles (offsets, sorted) at least one of `trucks` has wheel units of `slot` on."""
    doc = save.doc
    found = set()
    for t in trucks:
        if t in doc:
            for a in truck_slots(save, t, which=which).get(slot, []):
                found.add(doc[a].get("offset", "0"))
    return sorted(found, key=lambda x: (len(x), x))


_SOFT_SKIPS = ("already has it", "has no ", "a different ")  # a trailer set's other units may still change


def _swap_verdict(save, vehicle, slot, new, choices=None, axle=None, which=None):
    """(None, {unit index: {old path: new path}}) if `new` can go on this truck / trailer set, else
    (reason, None). A trailer set changes on every coupled unit it fits; one unit it can't go on for
    another reason (a rule, a DLC) stops the whole set, so a set is never left half-changed.
    choices: part_choices for a truck's current part, when already worked out. axle: only that
    axle's wheel units (see truck_slots). which: only that unit of a trailer set."""
    pairs = set_units(save, vehicle, which)
    if not pairs:
        return f"has no unit {which + 1} (not a set that long)", None
    if len(vehicle_units(save, vehicle)) == 1:
        why, mapping = _unit_verdict(save, pairs[0][1], slot, new, choices, axle)
        return why, (None if why else {0: mapping})
    plan, first = {}, None
    for i, u in pairs:
        why, mapping = _unit_verdict(save, u, slot, new, None, axle)
        if why is None:
            plan[i] = mapping
        elif why.startswith(_SOFT_SKIPS):
            first = first or why
        else:
            return why, None
    return (None, plan) if plan else (first, None)


def _unit_verdict(save, truck, slot, new, choices=None, axle=None):
    """_swap_verdict for one unit: (None, {old path: new path}) or (reason, None)."""
    from .savegame import compat
    doc = save.doc
    trailer = doc[truck].type == "trailer"
    units = _unit_slots(save, truck, axle).get(slot)
    if not units:
        where = f" on {axle_label(slot, axle, trailer).lower()}" if axle is not None else ""
        return f"has no {slot_label(slot, 'trailer' if trailer else 'truck').lower()}{where}", None
    olds = {doc[a].get("data_path", "").strip('"') for a in units}
    if olds == {new}:
        return "already has it", None
    cur = sorted(olds)[0]
    if part_group(cur) != part_group(new):
        return f"a different {vehicle_word(save, truck)} model", None
    if new not in (part_choices(save, truck, cur) if choices is None else choices):
        if part_dlc(save.game, new) and part_dlc(save.game, new) not in save_dlcs(save):
            return f"needs DLC {part_dlc(save.game, new)}", None
        why = part_problems(save.game, new, [p for p in truck_part_paths(save, truck) if p not in olds])
        return ("doesn't fit: " + why[0]) if why else "doesn't fit with the truck's other parts", None
    ov = compat(save.game).get("overrides", {})
    have = truck_part_paths(save, truck)
    mapping = {o: new for o in olds}
    brought_old = {part_group(o): o for c in olds for o in ov.get(c, []) if o in have}
    for o in ov.get(new, []):
        g = part_group(o)
        there = brought_old.pop(g, None) or next((p for p in have if part_group(p) == g), None)
        if there is None:
            return f"its {part_slot(o).split('/')[-1]} part has no place on this truck", None
        mapping[there] = o
    if brought_old:  # the old part brought something the new one doesn't replace
        return f"would leave the old {part_slot(next(iter(brought_old.values()))).split('/')[-1]} behind", None
    return None, mapping


def _save_vector(text):
    """'(0.002428, 1.000000, 0)' -> '(&3b1f2b37, 1, 0)' - the way the game writes colours."""
    import struct
    out = []
    for x in text.strip("()").split(","):
        f = float(x)
        out.append(str(int(f)) if f in (0.0, 1.0) else "&" + struct.pack(">f", f).hex())
    return "(" + ", ".join(out) + ")"


# What the shop pays back for a part taken off, by game (checked in game by the user, 2026-12-07):
# ETS2 60% (engines, gearboxes, tyres, rims, bus gearbox), ATS 100% (truck engine $37,950 ->
# "Refunds -37,950", gearbox, tyres, rims, car interior / rims). Paint: nothing back in both.
SWAP_REFUND = {"ATS": 1.0, "ETS2": PART_REFUND}


def swap_share(game):
    """Share of an old part's price the game's shop pays back on a swap (ATS 1.0, ETS2 0.6)."""
    return SWAP_REFUND.get(game, PART_REFUND)


def swap_refund(save, acc):
    """What the game's shop pays back for a part taken off: ETS2 60% of its price, ATS all of it;
    none for paint."""
    if save.doc[acc].type == PAINT_TYPE:
        return 0
    return round(_part_price(save, acc) * swap_share(save.game))


@dataclass
class SwapOrder:
    slot: str
    new: str                                     # the new part's path
    axle: str = None                             # wheel parts: only this axle (offset); None = all
    which: int = None                            # trailer sets: only this unit (0 = first); None = all
    trucks: list = field(default_factory=list)   # [(truck, cost)] - cost < 0 = money back
    changes: dict = field(default_factory=dict)  # truck -> {part unit: new path}
    skipped: list = field(default_factory=list)  # [(truck, reason)]
    region_out: int = 0                          # body swaps: sets then parked outside their countries

    @property
    def count(self):
        return len(self.trucks)

    @property
    def total(self):
        return sum(c for _, c in self.trucks)


def plan_swap(save, trucks, slot, new, axle=None, which=None):
    """Put part `new` in `slot` on each of `trucks` (unit names) where it fits. Trucks with the
    same parts get the same verdict (worked out once). axle: wheel parts on that axle only.
    which: on trailer sets, only that unit (0 = the first trailer). Cabin / chassis: plan_cab_swap."""
    if slot in CAB_SLOTS:
        return plan_cab_swap(save, trucks, slot, new)
    doc = save.doc
    order = SwapOrder(slot, new, axle if is_wheel_slot(slot) else None, which)
    axle = order.axle
    cache = {}
    for t in dict.fromkeys(trucks):
        if t not in doc:
            order.skipped.append((t, "not in the save"))
            continue
        key = _swap_key(save, t)
        if key not in cache:
            cache[key] = _swap_verdict(save, t, slot, new, axle=axle, which=which)
        why, plan = cache[key]
        if why:
            order.skipped.append((t, why))
            continue
        change, cost = {}, 0
        for i, u in enumerate(vehicle_units(save, t)):
            if i not in plan:  # a trailer unit that already has it / has no such part
                continue
            mapping = plan[i]
            targets = set(_unit_slots(save, u, axle)[slot])
            for a in doc[u].get_array("accessories"):
                if a in doc:
                    p = doc[a].get("data_path", "").strip('"')
                    # the slot's own units (that axle only), and the parts the new part brings along
                    to = new if a in targets else mapping.get(p) if mapping.get(p) not in (None, new) else None
                    if to:
                        change[a] = to
                        cost += part_price(save.game, to) - swap_refund(save, a)
        order.changes[t] = change
        order.trucks.append((t, cost))
    return order


def swap_options(save, trucks, slot, axle=None, which=None):
    """[(path, trucks it fits)] for `slot`, best fit first then by name - what plan_swap would
    accept for at least one of `trucks` (worked out once per distinct truck). axle: wheel parts
    on that axle only."""
    if slot in CAB_SLOTS:
        return cab_options(save, trucks, slot)
    doc = save.doc
    axle = axle if is_wheel_slot(slot) else None
    seen, counts = {}, Counter()
    for t in trucks:
        if t not in doc:
            continue
        key = _swap_key(save, t)
        if key not in seen:
            curs, cands = set(), {}
            for _, u in set_units(save, t, which):
                units = _unit_slots(save, u, axle).get(slot)
                if units:
                    cur = doc[units[0]].get("data_path", "").strip('"')
                    curs.add(cur)
                    cands.update(dict.fromkeys(part_choices(save, u, cur)))
            single = len(vehicle_units(save, t)) == 1
            seen[key] = []
            for p in sorted(cands):
                if p in curs or not _swap_verdict(save, t, slot, p, list(cands) if single else None, axle, which)[0]:
                    seen[key].append(p)
        counts.update(seen[key])
    return sorted(counts.items(), key=lambda kv: (-kv[1], part_name(save.game, kv[0]).lower(), kv[0]))


def apply_swap(save, order, charge=False):
    """Change the parts in memory; charge=True takes the cost from the bank (or pays money back
    when the new parts are cheaper). Returns the number of trucks changed."""
    if charge and order.total > save.money:
        raise ValueError(f"not enough money: {order.total - save.money:,} short")
    save._used_paths_cache = None      # the parts in use change: rebuild on next ask
    if order.slot == BODY_SLOT:
        return _apply_body(save, order, charge)
    if order.slot in CAB_SLOTS:
        return _apply_cab(save, order, charge)
    from .savegame import compat
    colours = compat(save.game).get("paint", {})
    doc = save.doc
    for t, change in order.changes.items():
        for a, path in change.items():
            u = doc[a]
            u.set("data_path", f'"{path}"')
            u.set("refund", str(part_price(save.game, path)))
            if u.type == PAINT_TYPE:  # the new paint job's own colours (the save keeps a copy)
                for k, v in colours.get(path, {}).items():
                    if u.get(k) is not None:
                        u.set(k, _save_vector(v))
    if charge and order.trucks:
        save.bank.set("money_account", str(save.money - order.total))
    return order.count


# ------------------------------------------------------------------------- trailer body swaps
# The game's trailer configurator (def/vehicle/trailer_owned/<model>/configurations): a
# configuration = the chassis of each unit of a set (an HCT: ch_4_hook + dolly_conv_sp + ch_4);
# its body sets = a body per unit ('' for a dolly) + the trailer definition (masses, volume, body
# type, allowed countries) the save copies into the set's trailer_definition unit. Trailer
# definition units are shared (1,186 HCTs -> one unit), so a swap points the set at another one.
# Extras that stop fitting the new body (a reefer's cooling unit, body-specific markers) are swapped
# for the new body's default in that slot (else the cheapest that fits), or taken off when the
# slot isn't needed; a slot the new body requires (reefer: f_body) gets its default.
BODY_SLOT = "body"
ADDON_TYPE = "vehicle_addon_accessory"


def trailer_model(save, trailer):
    """'scs.box' - the trailer_owned folder of a trailer's parts (None for a job/mod trailer)."""
    for p in truck_part_paths(save, trailer):
        g = part_group(p)
        if g and g[0].startswith("trailer_owned/"):
            return g[0].split("/", 1)[1]
    return None


def trailer_model_name(game, model):
    """'scs.box' -> 'Box' / 'Krone Cool Liner' (the series the game shows), else the folder name."""
    from .savegame import part_info
    d = part_info(game).get(f"/def/vehicle/trailer_owned/{model}/data.sii") or {}
    words = [_ui(x, game) for x in d.get("i", [])[:2] if x]
    name = " ".join(words)
    return name if name and "@@" not in name else model


def _def_source(save, trailer):
    td = _trailer_def(save, trailer)
    return td.get("source_name", "").strip('"') if td else ""


def trailer_config(save, trailer):
    """(model, configuration id) of a trailer set: the game's configuration whose chassis[] list is
    the set's chassis, unit by unit ('hct_4_2s_4'); configuration None when the map has none."""
    from .savegame import compat
    model = trailer_model(save, trailer)
    confs = compat(save.game).get("trailer_configs", {}).get(model, {})
    chassis = [next((p for p in truck_part_paths(save, u) if part_slot(p) == "chassis"), "")
               for u in vehicle_units(save, trailer)]
    hits = [c for c, conf in confs.items() if conf["chassis"] == chassis]
    now = _def_source(save, trailer)
    for c in hits:
        if any(s["def"] == now for s in confs[c]["sets"].values()):
            return model, c
    return model, (hits[0] if hits else None)


def _body_sets(save, trailer):
    from .savegame import compat
    model, conf = trailer_config(save, trailer)
    return compat(save.game)["trailer_configs"][model][conf]["sets"] if conf else {}


def body_set_name(game, key):
    """'scs.box|reefer_s' -> 'Refrigerated, Side Door' (the game's body set name)."""
    from .savegame import compat, part_info
    model, sid = key.split("|", 1)
    for conf in compat(game).get("trailer_configs", {}).get(model, {}).values():
        if sid in conf["sets"]:
            # the body part's own name is what the configurator lists (ATS: the set says
            # "Curtainsider" / "Dry Freighter" / "Refrigerated", the game "Sliding Tarp" / "Dry Van" /
            # "Reefer" - user, 2026-12-08); ETS2 names are the same either way
            body = (conf["sets"][sid].get("body") or [None])[0]
            n = part_info(game).get(body, {}).get("n") if body else None
            n = n or conf["sets"][sid]["name"]
            return _key_name(n, "", game) if "@@" in n else n
    return sid


def _body_misfit(game, path, others, body):
    """part_problems, plus the stricter rule the game uses when a body changes: an extra whose
    suitable_for[] names bodies must name this one (checked in ETS2: a 'long' rear banner listing
    ch_4 and the box bodies came off a ch_4 trailer turned curtainsider - refund 60% of 100)."""
    why = part_problems(game, path, others)
    me = _part_map(game).get(path)
    mine = _part_map(game).get(body, [""])[0] if body else ""
    if not why and me and mine:
        bodies = [x for x in me[1] if x.endswith(".body")]
        if bodies and not any(fnmatchcase(mine, x) for x in bodies):
            why = [f"made for other bodies ({', '.join(bodies[:3])}{', ...' if len(bodies) > 3 else ''})"]
    return why


def _body_extra(save, slot, body, others, owned, model, needed=True):
    """A part for addon `slot` ('accessory/markers') that fits with `others`: the body's own default
    first, then (needed: the slot must stay filled) the cheapest of that slot (no rewards, no DLC the
    save lacks); None if none fits."""
    from .savegame import compat
    defaults = compat(save.game).get("bodies", {}).get(body, {}).get("defaults", []) if body else []
    group = sorted(_groups(save.game).get((f"trailer_owned/{model}", slot), []),
                   key=lambda p: (part_price(save.game, p), p)) if needed else []
    for p in [d for d in defaults if part_slot(d) == slot] + group:
        if p in _rewards(save.game) or (part_dlc(save.game, p) and part_dlc(save.game, p) not in owned):
            continue
        if not _body_misfit(save.game, p, others, body):
            return p
    return None


def _body_verdict(save, trailer, sid, owned):
    """(None, plan) or (reason, None): put body set `sid` on this trailer set. plan = {"def": trailer
    definition id, "units": [({old path: new path or None}, [paths to add]) per unit]}."""
    from .savegame import compat
    c = compat(save.game)
    model, conf = trailer_config(save, trailer)
    if not conf:
        return "a trailer the parts map doesn't know (a mod trailer?)", None
    s = c["trailer_configs"][model][conf]["sets"].get(sid)
    if s is None:
        return "a different chassis (that body isn't offered on it)", None
    if s["def"] == _def_source(save, trailer):
        return "already has it", None
    if s["def"] not in c.get("trailer_defs", {}):
        return "the game's trailer definition for it is missing", None
    bodies = c.get("bodies", {})
    need = set(c.get("vehicles", {}).get(f"trailer_owned/{model}", {}).get("require", []))
    plan = []
    for i, u in enumerate(vehicle_units(save, trailer)):
        new_body = s["body"][i] if i < len(s["body"]) else ""
        dlc = part_dlc(save.game, new_body) if new_body else ""
        if dlc and dlc not in owned:
            return f"needs DLC {dlc}", None
        paths = truck_part_paths(save, u)
        old_body = next((p for p in paths if part_slot(p) == "body"), None)
        change, add = {}, []
        if old_body != (new_body or None):
            if old_body:
                change[old_body] = new_body or None
            else:
                add.append(new_body)
        now = [p for p in paths if p != old_body] + ([new_body] if new_body else [])
        req = set(bodies.get(new_body, {}).get("require", [])) if new_body else set()
        # slots that stay filled: the model's / new body's required ones and the ones the unit's
        # chassis fills by default (cables, bumper); others just come off (a reefer's cooling unit)
        chassis = next((p for p in paths if part_slot(p) == "chassis"), None)
        keep = need | req | {part_slot(d).split("/")[-1] for d in bodies.get(chassis, {}).get("defaults", [])
                             if part_slot(d)}
        types = {save.doc[a].get("data_path", "").strip('"'): save.doc[a].type
                 for a in save.doc[u].get_array("accessories") if a in save.doc}
        for p in list(now):
            if p == new_body or p not in now:
                continue
            why = _body_misfit(save.game, p, now, new_body)
            if not why or _body_misfit(save.game, p, paths, old_body):  # fits, or already didn't (a mod?)
                continue
            slot = part_slot(p) or ""
            if types.get(p) != ADDON_TYPE:
                return f"its {slot.split('/')[-1].replace('_', ' ')} doesn't fit that body ({why[0]})", None
            rest = [x for x in now if x != p]
            short = slot.split("/")[-1]
            rep = _body_extra(save, slot, new_body, rest, owned, model, short in keep)
            if rep is None and (short in need or short in req):
                return f"no {short.replace('_', ' ')} part fits that body", None
            change[p] = rep
            now = rest + ([rep] if rep else [])
        for short in sorted(req):
            if not any(part_slot(p) == "accessory/" + short for p in now):
                rep = _body_extra(save, "accessory/" + short, new_body, now, owned, model)
                if rep is None:
                    return f"no {short.replace('_', ' ')} part fits that body", None
                add.append(rep)
                now.append(rep)
        plan.append((change, add))
    return None, {"def": s["def"], "units": plan}


def body_options(save, trailers):
    """{key 'model|set id': {"fits": n, "now": n fitted now, "prices": {(body prices per unit), ...},
    "dlc": DLC id or ''}} - the bodies the picked trailer sets could change to (their own
    configuration's body sets) and the one they have."""
    from .savegame import compat
    owned = save_dlcs(save)
    seen, out = {}, {}
    for t in trailers:
        if t not in save.doc:
            continue
        k = (_swap_key(save, t), _def_source(save, t))
        if k not in seen:
            model = trailer_model(save, t)
            got = {}
            now = _def_source(save, t)
            for sid, s in _body_sets(save, t).items():
                key = f"{model}|{sid}"
                prices = tuple(part_price(save.game, b) for b in s["body"] if b)
                dlc = next((part_dlc(save.game, b) for b in s["body"] if b and part_dlc(save.game, b)), "")
                if s["def"] == now:
                    got[key] = ("now", prices, dlc)
                elif not _body_verdict(save, t, sid, owned)[0]:
                    got[key] = ("fits", prices, dlc)
            seen[k] = got
        for key, (how, prices, dlc) in seen[k].items():
            o = out.setdefault(key, {"fits": 0, "now": 0, "prices": set(), "dlc": dlc})
            o["fits"] += 1
            o["now"] += how == "now"
            o["prices"].add(prices)
    return out


def plan_body_swap(save, trailers, key):
    """SwapOrder for putting body set `key` ('scs.box|curtain') on these trailer sets. changes =
    {trailer: plan} (see _body_verdict); cost per set = new parts' prices - swap_share (ETS2 60%, ATS 100%) of the old ones'
    (bodies and extras alike, as the trailer shop does for other parts); extras added cost their
    price, extras taken off pay 60% back. region_out = sets that would then be parked outside the
    countries the new trailer definition allows."""
    from .savegame import compat
    doc = save.doc
    model, sid = key.split("|", 1)
    order = SwapOrder(BODY_SLOT, key)
    owned = save_dlcs(save)
    defs = compat(save.game).get("trailer_defs", {})
    cache, where = {}, None
    for t in dict.fromkeys(trailers):
        if t not in doc:
            order.skipped.append((t, "not in the save"))
            continue
        if trailer_model(save, t) != model:
            order.skipped.append((t, "a different trailer model"))
            continue
        units = vehicle_units(save, t)
        if any(doc[u].get("cargo_mass", "0") not in ("0", "0.0") for u in units):
            order.skipped.append((t, "has cargo loaded"))
            continue
        k = (_swap_key(save, t), _def_source(save, t))
        if k not in cache:
            cache[k] = _body_verdict(save, t, sid, owned)
        why, plan = cache[k]
        if why:
            order.skipped.append((t, why))
            continue
        cost = 0
        for u, (change, add) in zip(units, plan["units"]):
            for a in doc[u].get_array("accessories"):
                if a in doc:
                    p = doc[a].get("data_path", "").strip('"')
                    if p in change:
                        new = change[p]
                        cost += (part_price(save.game, new) if new else 0) - swap_refund(save, a)
            cost += sum(part_price(save.game, p) for p in add)
        order.changes[t] = plan
        order.trucks.append((t, cost))
        ok = defs.get(plan["def"], {}).get("country_validity", [])
        if ok:
            if where is None:
                where = {x: g.name for g in save.garages() for x in g.trailers}
            country = garage_country(save.game, where.get(t, ""))
            order.region_out += bool(country and country not in ok)
    return order


def body_extras(save, order):
    """Counter of ('on'/'off'/'changed', extra slot, part path) over the order - what the new body
    brings or takes away besides itself (for the preview)."""
    out = Counter()
    for t, plan in order.changes.items():
        for change, add in plan["units"]:
            for old, new in change.items():
                if part_slot(old) == "body":
                    continue
                out[("changed" if new else "off", part_slot(old), new or old)] += 1
            for p in add:
                if part_slot(p) != "body":
                    out[("on", part_slot(p), p)] += 1
    return out


def _save_num(text):
    """'28.6' -> '&41e4cccd', '96000' -> '96000' (the save writes whole numbers plainly)."""
    import struct
    try:
        f = float(text)
    except ValueError:
        return text
    return str(int(f)) if f.is_integer() else "&" + struct.pack(">f", f).hex()


def _def_unit(save, def_id, template, made):
    """The name of a trailer_def unit holding the game's definition `def_id` (one already in the save
    with exactly those fields, else a new one). template: the set's old definition unit (field order)."""
    from .savegame import compat
    if def_id in made:
        return made[def_id]
    d = compat(save.game)["trailer_defs"][def_id]
    u = sii.Unit("trailer_def", "", list(template.fields) if template else [("trailer", '""')])
    for k, v in d.items():
        if isinstance(v, list):
            u.set_array(k, [_save_num(x) for x in v])
        else:
            u.set(k, _save_num(v))
    u.set("source_name", f'"{def_id}"')
    same = next((x.name for x in save.doc.of_type("trailer_def") if x.fields == u.fields), None)
    if same is None:
        u.name = save.ids.new()
        save.doc.add(u)
        same = u.name
    own_trailer_def(save, same)
    made[def_id] = same
    return same


def own_trailer_def(save, name):
    """The player unit OWNS every trailer_def (player.trailer_defs[]); a trailer's
    trailer_definition is only a link. A trailer_def nobody owns is a second unit tree, and the game
    refuses the save ("There are multiple unit trees in the file" - found on the user's autosave)."""
    pl = save.player
    have = pl.get_array("trailer_defs")
    if name not in have:
        pl.set_array("trailer_defs", have + [name])


def _apply_body(save, order, charge):
    doc = save.doc
    made, doomed = {}, []
    old_defs = {doc[t].get("trailer_definition") for t in order.changes}
    for t, plan in order.changes.items():
        for u, (change, add) in zip(vehicle_units(save, t), plan["units"]):
            keep = []
            for a in doc[u].get_array("accessories"):
                if a in doc:
                    p = doc[a].get("data_path", "").strip('"')
                    if p in change:
                        new = change[p]
                        if new is None:
                            doomed.append(a)
                            continue
                        doc[a].set("data_path", f'"{new}"')
                        doc[a].set("refund", str(part_price(save.game, new)))
                keep.append(a)
            for p in add:
                if "/accessory/" in p:
                    fields = [("slot_name", "0"), ("slot_hookup", "0"), ("paint_color", "(1, 1, 1)")]
                    utype = ADDON_TYPE
                else:
                    fields, utype = [], "vehicle_accessory"
                fields += [("data_path", f'"{p}"'), ("refund", str(part_price(save.game, p)))]
                new = sii.Unit(utype, save.ids.new(), fields)
                doc.add(new)
                keep.append(new.name)
            doc[u].set_array("accessories", keep)
        doc[t].set("trailer_definition", _def_unit(save, plan["def"], _trailer_def(save, t), made))
    # a definition no trailer uses any more goes (the game keeps only the ones in use)
    used = {u.get("trailer_definition") for u in doc.units.values() if u.type == "trailer"}
    unused = {d for d in old_defs if d in doc and d not in used}
    if unused:
        save.player.set_array("trailer_defs", [d for d in save.player.get_array("trailer_defs") if d not in unused])
        doomed += sorted(unused)
    doc.remove_many(doomed)
    if charge and order.trucks:
        save.bank.set("money_account", str(save.money - order.total))
    return order.count


# ------------------------------------------------------------------------- truck cabin / chassis swaps
# What the game's truck configurator does when the cabin or chassis changes (checked 2026-12-07 on
# ETS2 MaeLing - FH6 8x4 -> 6x2 taglift, FH5 l2h1 -> l2h2 - and ATS testing001 - VNL day cab -> 860,
# W900 day -> 86" studio, T680 day -> 76" sleeper, W900 6x2 -> 8x6):
# - the other one of the pair that no longer fits (a sleeper on a day-cab chassis) is swapped for the
#   new part's OWN default (the cabin's defaults[] lists its chassis and the chassis' its cabin) - the
#   game asks "...needs to be removed. Would you like to remove it?" and puts that default on;
# - every other part that no longer fits gets the new cabin's / chassis' default for its slot, or comes
#   off when there is none (T680 day-cab flares, VNL day-cab deflector); parts that still fit stay
#   (a W900 paint the sleeper takes too; ETS2 paints, mirrors);
# - a default of the new cabin / chassis whose slot is empty is added (sleeper panels, sunshield);
# - an axle the new chassis adds gets copies of that side's last axle's wheel parts (W900 8x6: the
#   third rear axle got the same tyre / wheel / hub / nuts); an axle it loses has its wheel parts taken
#   off (FH 8x4 -> 6x2: the second front axle's f_ parts). wheels_wear[] is left alone (as the game).
# Money as the truck shop: new parts' price, minus swap_share (ETS2 60%, ATS 100%) of the old ones' (paint nothing) - assumed from
# the other part swaps; the configurator showed new totals = the sum of the new parts' prices.
CAB_SLOTS = ("cabin", "chassis")
_FIXED_TYPES = ("vehicle_accessory", PAINT_TYPE)  # a slot the truck can't be without (interior, paint)


def _cab_defaults(game, path):
    from .savegame import compat
    return compat(game).get("bodies", {}).get(path, {}).get("defaults", [])


def _chassis_axles(save, truck):
    """{'f': [offsets], 'r': [offsets]} the truck has wheel parts on, front to back."""
    out = {"f": [], "r": []}
    for side, off in _axle_order(save, truck):
        out[side].append(off)
    return out


def _cab_verdict(save, truck, slot, new, owned):
    """(None, plan) or (reason, None): put cabin / chassis `new` on this truck. plan = {"change":
    {old path: new path or None}, "add": [paths], "axles": {"f": n, "r": n} the new chassis has (None:
    as now)}."""
    from .savegame import compat
    game = save.game
    c = compat(game)
    paths = truck_part_paths(save, truck)
    old = next((p for p in paths if part_slot(p) == slot), None)
    if old is None:
        return f"has no {slot}", None
    if old == new:
        return "already has it", None
    if part_group(old) != part_group(new):
        return "a different truck model", None
    if part_dlc(game, new) and part_dlc(game, new) not in owned:
        return f"needs DLC {part_dlc(game, new)}", None
    model = part_group(new)[0].split("/", 1)[-1]
    need = set(c.get("vehicles", {}).get(f"truck/{model}", {}).get("require", []))

    def usable(p):
        return p not in _rewards(game) and not (part_dlc(game, p) and part_dlc(game, p) not in owned)

    change = {old: new}
    now = [p for p in paths if p != old] + [new]
    mains = [new]
    other_slot = "chassis" if slot == "cabin" else "cabin"
    other = next((p for p in paths if part_slot(p) == other_slot), None)
    if other and (part_problems(game, new, now) or part_problems(game, other, now)):
        rep = next((d for d in _cab_defaults(game, new) if part_slot(d) == other_slot), None)
        if rep is None:
            return f"the {other_slot} doesn't fit it (and it names no {other_slot} of its own)", None
        if not usable(rep):
            return f"its own {other_slot} needs DLC {part_dlc(game, rep)}", None
        change[other] = rep
        now = [rep if p == other else p for p in now]
        mains.append(rep)
    why = part_problems(game, new, now)
    if why:
        return f"doesn't fit: {why[0]}", None
    # every part that goes on brings its own defaults[] (the cabin its interior, the interior its
    # seat and roof window, the sideskirt its tank) - first one named for a slot wins
    pool = []

    def bring(p):
        pool.extend(d for d in _cab_defaults(game, p) if d not in pool)

    for m in mains:
        bring(m)
    types = {save.doc[a].get("data_path", "").strip('"'): save.doc[a].type
             for a in save.doc[truck].get_array("accessories") if a in save.doc}
    origin = {}  # current path -> the truck's own path it replaced
    add = []
    for _ in range(8):  # a part that goes on can unseat another one or bring more defaults
        moved = False
        for p in list(dict.fromkeys(now)):
            s = part_slot(p) or ""
            if p in mains or is_wheel_slot(s) or p not in now:
                continue
            if not part_problems(game, p, now):
                continue
            first = origin.get(p, p)
            if first == p and p in paths and part_problems(game, p, paths):  # didn't fit before either (a mod?): leave it
                continue
            rest = [x for x in now if x != p]
            short = s.split("/")[-1]
            fixed = types.get(first) in _FIXED_TYPES or short in need
            cands = [d for d in pool if part_slot(d) == s]
            if fixed:  # no default: the same name for the new cabin (a colour's '_d' twin), else cheapest
                group = sorted(_groups(game).get(part_group(p), []), key=lambda x: (part_price(game, x), x))
                name = part_name(game, first)
                cands += [x for x in group if part_name(game, x) == name] + group
            rep = next((d for d in cands if d != p and usable(d) and not part_problems(game, d, rest)), None)
            if rep is None and fixed:
                return f"no {short.replace('_', ' ')} fits it", None
            if first in change or first in paths:
                change[first] = rep
            else:  # an added default that stopped fitting
                add.remove(first)
                if rep:
                    add.append(rep)
            if rep:
                origin[rep] = first
                bring(rep)
            now = rest + ([rep] if rep else [])
            moved = True
        have = {part_slot(p) for p in now}
        for d in list(pool):
            s = part_slot(d)
            if s and s not in have and usable(d) and not part_problems(game, d, now):
                add.append(d)
                now.append(d)
                have.add(s)
                origin[d] = d
                bring(d)
                moved = True
        if not moved:
            break
    axles = None
    if slot == "chassis" or "chassis" in [part_slot(p) for p in change.values() if p]:
        ch = next(p for p in now if part_slot(p) == "chassis")
        n = c.get("axles", {}).get(ch)
        cur = _chassis_axles(save, truck)
        if n and (n[0] != len(cur["f"]) or n[1] != len(cur["r"])):
            if not cur["f"] or not cur["r"]:
                return "its wheels can't be told apart by axle", None
            axles = {"f": n[0], "r": n[1]}
    return None, {"change": change, "add": add, "axles": axles}


def cab_options(save, trucks, slot):
    """[(path, trucks it fits)] - the cabins / chassis these trucks could change to (other parts
    following as the game's configurator does), best fit first then by name."""
    doc = save.doc
    owned = save_dlcs(save)
    seen, counts = {}, Counter()
    for t in trucks:
        if t not in doc:
            continue
        key = _swap_key(save, t)
        if key not in seen:
            seen[key] = []
            cur = next((p for p in truck_part_paths(save, t) if part_slot(p) == slot), None)
            if cur:
                parts = _part_map(save.game)
                kind = parts[cur][0].rsplit(".", 1)[-1] if cur in parts else slot
                for p in _groups(save.game).get(part_group(cur), []):
                    if parts[p][0].rsplit(".", 1)[-1] != kind:
                        continue
                    if p == cur or not _cab_verdict(save, t, slot, p, owned)[0]:
                        seen[key].append(p)
        counts.update(seen[key])
    return sorted(counts.items(), key=lambda kv: (-kv[1], part_name(save.game, kv[0]).lower(), kv[0]))


def plan_cab_swap(save, trucks, slot, new):
    """SwapOrder for cabin / chassis `new` on these trucks. changes = {truck: {"change": {part unit:
    new path or None}, "add": [paths], "wheels_add": [(template wheel unit, new offset)],
    "plan": the path plan (_cab_verdict)}}."""
    doc = save.doc
    order = SwapOrder(slot, new)
    owned = save_dlcs(save)
    cache = {}
    for t in dict.fromkeys(trucks):
        if t not in doc:
            order.skipped.append((t, "not in the save"))
            continue
        if doc[t].type != "vehicle":
            order.skipped.append((t, "not a truck"))
            continue
        key = _swap_key(save, t)
        if key not in cache:
            cache[key] = _cab_verdict(save, t, slot, new, owned)
        why, plan = cache[key]
        if why:
            order.skipped.append((t, why))
            continue
        units, wheels_add, cost = {}, [], 0
        cur = _chassis_axles(save, t)
        drop = set()
        if plan["axles"]:
            for side in "fr":
                drop |= {(side, o) for o in cur[side][plan["axles"][side]:]}
        last = {side: (cur[side][-1] if cur[side] else None) for side in "fr"}
        for a in doc[t].get_array("accessories"):
            if a not in doc:
                continue
            u = doc[a]
            p = u.get("data_path", "").strip('"')
            s = part_slot(p) or ""
            if is_wheel_slot(s) and plan["axles"]:
                side, off = s[0], u.get("offset", "0")
                if (side, off) in drop:
                    units[a] = None
                    cost -= swap_refund(save, a)
                elif off == last.get(side):
                    for i in range(len(cur[side]), plan["axles"][side]):
                        wheels_add.append((a, str(2 * i)))
                        cost += part_price(save.game, p)
                continue
            if p in plan["change"]:
                to = plan["change"][p]
                units[a] = to
                cost += (part_price(save.game, to) if to else 0) - swap_refund(save, a)
        cost += sum(part_price(save.game, p) for p in plan["add"])
        order.changes[t] = {"change": units, "add": list(plan["add"]), "wheels_add": wheels_add, "plan": plan}
        order.trucks.append((t, cost))
    return order


def cab_extras(save, order):
    """Counter of ('on'/'off'/'changed', slot, part path) over the order - what changes besides the
    new cabin / chassis itself (for the preview). Wheel parts: ('axle on'/'axle off', side, n)."""
    out = Counter()
    for t, ch in order.changes.items():
        for old, new in ch["plan"]["change"].items():
            if new == order.new:
                continue
            out[("changed" if new else "off", part_slot(old), new or old)] += 1
        for p in ch["add"]:
            out[("on", part_slot(p), p)] += 1
        axles = {}
        for a, to in ch["change"].items():
            if to is None and a in save.doc and is_wheel_slot(part_slot(save.doc[a].get("data_path", "").strip('"'))):
                axles.setdefault(("axle off", "front" if save.doc[a].get("data_path", "").strip('"').startswith("/def/vehicle/f_") else "rear"), set()).add(save.doc[a].get("offset"))
        for a, off in ch["wheels_add"]:
            side = "front" if part_slot(save.doc[a].get("data_path", "").strip('"')).startswith("f_") else "rear"
            axles.setdefault(("axle on", side), set()).add(off)
        for (how, side), offs in axles.items():
            out[(how, side, len(offs))] += 1
    return out


def _apply_cab(save, order, charge):
    from .savegame import compat
    colours = compat(save.game).get("paint", {})
    doc = save.doc
    doomed = []
    for t, ch in order.changes.items():
        keep = []
        for a in doc[t].get_array("accessories"):
            if a not in doc:
                continue
            if a in ch["change"]:
                new = ch["change"][a]
                if new is None:
                    doomed.append(a)
                    continue
                u = doc[a]
                u.set("data_path", f'"{new}"')
                u.set("refund", str(part_price(save.game, new)))
                if u.type == PAINT_TYPE:
                    for k, v in colours.get(new, {}).items():
                        if u.get(k) is not None:
                            u.set(k, _save_vector(v))
            keep.append(a)
        for src, off in ch["wheels_add"]:
            fields = [(k, off if k == "offset" else v) for k, v in doc[src].fields]
            p = doc[src].get("data_path", "").strip('"')
            fields = [(k, str(part_price(save.game, p)) if k == "refund" else v) for k, v in fields]
            new = sii.Unit(doc[src].type, save.ids.new(), fields)
            doc.add(new)
            keep.append(new.name)
        for p in ch["add"]:
            if "/accessory/" in p:
                fields = [("slot_name", "0"), ("slot_hookup", "0"), ("paint_color", "(1, 1, 1)")]
                utype = ADDON_TYPE
            else:
                fields, utype = [], "vehicle_accessory"
            fields += [("data_path", f'"{p}"'), ("refund", str(part_price(save.game, p)))]
            new = sii.Unit(utype, save.ids.new(), fields)
            doc.add(new)
            keep.append(new.name)
        doc[t].set_array("accessories", keep)
    doc.remove_many(doomed)
    if charge and order.trucks:
        save.bank.set("money_account", str(save.money - order.total))
    return order.count
