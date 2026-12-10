"""Read-only figures: what each truck and hired driver has earned, every delivery in the game's
delivery log, and the career's totals. Nothing here changes the save.

Profit logs: a truck's is player.truck_profit_logs[i] for player.trucks[i]; a hired driver's is
driver_ai.profit_log. Each profit_log has stats_data[] -> profit_log_entry units, one per game
day it worked: revenue, wage, maintenance, fuel, distance (km), cargo_count, timestamp_day.
Profit = revenue - wage - maintenance - fuel. How far back the game keeps them isn't known, so
the app calls them "from the game's profit log", not lifetime figures.

Delivery log: economy.delivery_log -> delivery_log.entries[] -> delivery_log_entry.params[], by
position (as Truck Save Editor's notes have it, checked against the game's delivery screen):
0 game minute it ended, 1 / 2 from / to company (company.volatile.<company>.<city>), 3 cargo
(cargo.<token>), 4 XP, 5 income, 6 km, 7 cargo damage (0-1), 15 minute it started,
16 truck (vehicle.<brand>.<model>), 18 kind (quick, compn = freight market, on_compn = external
contract, freerm = free roam). Entries without cargo (free roam) aren't deliveries.
"""

from collections import Counter
from dataclasses import dataclass

from .savegame import city_name, part_info

DAY = 1440    # game minutes in a day
KINDS = {"quick": "Quick job", "compn": "Freight market", "on_compn": "External contract",
         "cargo_market": "Cargo market", "spec_oversize": "Special transport"}


def _int(v):
    try:
        return int(float(str(v).strip('"')))
    except (TypeError, ValueError):
        return 0


def _float(v):
    v = str(v or "0").strip('"')
    try:
        if v.startswith("&"):
            import struct
            return struct.unpack(">f", bytes.fromhex(v[1:]))[0]
        return float(v)
    except (TypeError, ValueError):
        return 0.0


# ------------------------------------------------------------------ profit logs
@dataclass
class Earnings:
    revenue: int = 0
    wage: int = 0
    maintenance: int = 0
    fuel: int = 0
    km: int = 0
    loads: int = 0      # cargo_count summed
    days: int = 0       # days with an entry

    @property
    def costs(self):
        return self.wage + self.maintenance + self.fuel

    @property
    def profit(self):
        return self.revenue - self.costs


def earnings_of(save, log):
    """Earnings from one profit_log unit (empty if it's missing)."""
    e = Earnings()
    if not log or log == "null" or log not in save.doc:
        return e
    for name in save.doc[log].get_array("stats_data"):
        u = save.doc[name] if name in save.doc else None
        if u is None:
            continue
        e.revenue += _int(u.get("revenue"))
        e.wage += _int(u.get("wage"))
        e.maintenance += _int(u.get("maintenance"))
        e.fuel += _int(u.get("fuel"))
        e.km += _int(u.get("distance"))
        e.loads += _int(u.get("cargo_count"))
        e.days += 1
    return e


def truck_earnings(save):
    """{truck unit: Earnings} for every truck you own."""
    pl = save.player
    return {t: earnings_of(save, log)
            for t, log in zip(pl.get_array("trucks"), pl.get_array("truck_profit_logs"))}


def truck_earnings_of(save, truck):
    """Earnings of one truck (None if it isn't one of yours)."""
    pl = save.player
    trucks = pl.get_array("trucks")
    if truck not in trucks:
        return None
    logs = pl.get_array("truck_profit_logs")
    i = trucks.index(truck)
    return earnings_of(save, logs[i] if i < len(logs) else None)


def driver_earnings(save):
    """{driver unit: Earnings} for every hired driver."""
    return {d: earnings_of(save, save.doc[d].get("profit_log"))
            for d in save.player.get_array("drivers") if d in save.doc and save.doc[d].type == "driver_ai"}


# ------------------------------------------------------------------ deliveries
@dataclass
class Delivery:
    day: int            # game day it ended (0 = the career's first)
    ended: int          # game minute
    from_company: str
    from_city: str
    to_company: str
    to_city: str
    cargo: str          # token
    xp: int
    income: int
    km: int
    damage: float       # 0-1
    minutes: int        # how long it took (0 if not known)
    truck: str          # brand.model token
    kind: str           # quick / compn / on_compn / ...


def _company_city(v):
    v = v.strip('"')
    if v.startswith("company.volatile."):
        parts = v[len("company.volatile."):].rsplit(".", 1)
        if len(parts) == 2:
            return parts[0], parts[1]
    return v, ""


def deliveries(save):
    """Every delivery in the game's log, newest first."""
    log = save.economy.get("delivery_log")
    if not log or log not in save.doc:
        return []
    out = []
    for name in save.doc[log].get_array("entries"):
        if name not in save.doc:
            continue
        p = [x.strip('"') for x in save.doc[name].get_array("params")]
        get = lambda i: p[i] if i < len(p) else ""      # noqa: E731
        if not get(3).startswith("cargo."):
            continue                                    # free roam, no cargo
        fc, fcity = _company_city(get(1))
        tc, tcity = _company_city(get(2))
        ended, started = _int(get(0)), _int(get(15))
        out.append(Delivery(ended // DAY, ended, fc, fcity, tc, tcity, get(3)[len("cargo."):],
                            _int(get(4)), _int(get(5)), _int(get(6)), _float(get(7)),
                            ended - started if 0 < started <= ended else 0,
                            get(16).removeprefix("vehicle."), get(18)))
    out.sort(key=lambda d: d.ended, reverse=True)
    return out


def cargo_name(game, token):
    return part_info(game).get("_cargo", {}).get(token) or token.replace("_", " ").capitalize()


def company_name(game, token):
    return part_info(game).get("_companies", {}).get(token) or token.replace("_", " ").title()


def place(game, company, city):
    """'Venture, Eugene'."""
    return f"{company_name(game, company)}, {city_name(game, city)}" if city else company_name(game, company)


def truck_label(token):
    """'kenworth.w990' -> 'Kenworth W990'."""
    return " ".join(w.replace("_", " ").title() for w in token.split(".")) if token else ""


def kind_label(kind):
    return KINDS.get(kind, kind.replace("_", " ").capitalize() if kind else "")


# ------------------------------------------------------------------ totals
def summary(save, ds=None):
    """The career in numbers (Statistics page)."""
    ds = deliveries(save) if ds is None else ds
    e = save.economy
    by_mode = [_int(x) for x in e.get_array("total_distances_by_mode")]
    n = len(ds)
    income = sum(d.income for d in ds)
    km = sum(d.km for d in ds)
    cargo = Counter(d.cargo for d in ds)
    return {
        "deliveries": n,
        "income": income,
        "xp": sum(d.xp for d in ds),
        "km": km,
        "avg_income": income // n if n else 0,
        "avg_km": km // n if n else 0,
        "damaged": sum(1 for d in ds if d.damage > 0),
        "top_cargo": cargo.most_common(5),
        "cancelled": _int(e.get("cancelled_job_count")),
        "days": _int(e.get("game_time")) // DAY,
        "driven_km": max(_int(e.get("total_distance")), sum(by_mode)),
        "fuel_litres": _int(e.get("total_fuel_litres")),
    }
