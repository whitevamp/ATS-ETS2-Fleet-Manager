"""Checks for the phase 1 core, run on COPIES of the test saves.

    python tests\\test_core.py
"""

import gzip
import shutil
from collections import Counter
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fleet_manager import fleet, ledger, sii, storage  # noqa: E402
from fleet_manager.savegame import SaveGame  # noqa: E402

SCRIPTS = ROOT.parent / "scripting_folder"
ATS_FLEET = SCRIPTS / "Decrypted_larger_save"
ATS_SMALL = SCRIPTS / "Decrypted_current"
ETS2 = ROOT / "test_saves" / "ets2_slot4"

failures = 0


def check(cond, msg):
    global failures
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        failures += 1


def copy_slot(src, work):
    dst = Path(work) / src.name
    dst.mkdir()
    for f in src.iterdir():
        if f.is_file():
            name = f.name.replace(".decoded", "")
            shutil.copy2(f, dst / name)
    return dst


def chain(doc, name):
    out = []
    while name in doc and name != "null":
        out.append(name)
        name = doc[name].get("slave_trailer", "null")
    return out


def test_roundtrip(path, game):
    print(f"\n== round trip {path.name}")
    s = SaveGame(path, game)
    same = s.doc.text() == s.original_text
    check(same or s.normalised, "unedited text is reproduced (or only whitespace differs)")
    return s


def test_trucks(work):
    print("\n== trucks (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    tpl = s.templates("truck")[0]
    owned = [g for g in s.garages() if g.owned]
    # make room: empty three slots of three garages
    targets = owned[:3]
    for g in targets:
        u = s.doc[g.name]
        veh, drv = u.get_array("vehicles"), u.get_array("drivers")
        for i in range(len(veh)):
            if veh[i] != "null" and drv[i] != s.player_driver:
                pl_trucks = s.player.get_array("trucks")
                logs = s.player.get_array("truck_profit_logs")
                k = pl_trucks.index(veh[i])
                del pl_trucks[k], logs[k]
                s.player.set_array("trucks", pl_trucks)
                s.player.set_array("truck_profit_logs", logs)
                veh[i] = "null"
                break
        u.set_array("vehicles", veh)
    base = fleet.validate(s)
    n_before = len(s.player.get_array("trucks"))
    expect = sum(len(g.free_slots()) for g in s.garages() if g.name in {t.name for t in targets})
    order = fleet.plan_trucks(s, tpl.unit, [g.name for g in targets], None)
    check(order.count == expect and not order.shortfall, f"'fill' finds all {expect} free slots (got {order.count})")
    check(len({g for g, _ in order.placements}) == 3, "spread over all 3 garages")
    made = fleet.apply(s, order)
    check(len(s.player.get_array("trucks")) == n_before + expect, f"player.trucks grew by {expect}")
    src = s.doc[tpl.unit]
    for m in made:
        u = s.doc[m]
        check(len(u.get_array("accessories")) == len(src.get_array("accessories")), f"{m}: same part count")
        check(s.price(m) == tpl.price, f"{m}: same price {tpl.price:,}")
        check(not set(u.get_array("accessories")) & set(src.get_array("accessories")), f"{m}: own parts")
        check(u.get("odometer") == "0" and u.get("engine_wear") == "0", f"{m}: 0 km, no wear")
        check(u.get("purchase_time") == s.game_time, f"{m}: purchase_time = game_time")
    plates = [s.doc[x].get("license_plate") for x in s.player.get_array("trucks")]
    check(len(set(plates)) == len(plates), "all truck plates unique")
    print("     template plate", src.get("license_plate"), "-> clones",
          [s.doc[m].get("license_plate") for m in made])
    new = [p for p in fleet.validate(s) if p not in base]
    check(not new, f"no new validation problems {new[:3]}")

    # spread N over more than one round, and shortfall
    order = fleet.plan_trucks(s, tpl.unit, [g.name for g in targets], 4)
    check(order.count == 0 and order.shortfall == 4, "full garages -> shortfall reported")

    # write, reload, check
    s.slot_dir = slot
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")
    check(s2.doc.text() == s.doc.text(), "written file reloads identically")
    check(not [p for p in fleet.validate(s2) if p not in base], "reloaded save passes checks")


def test_buy_upgrade(work):
    print("\n== buying garages (ATS small save)")
    slot = copy_slot(ATS_SMALL, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    tpl = s.templates("truck")[0]
    unowned = [g for g in s.garages() if not g.owned and not g.vehicles][:2]
    order = fleet.plan_trucks(s, tpl.unit, [g.name for g in unowned], 7, buy_upgrade=True)
    check(order.count == 7 and sorted(order.buy) == sorted(g.name for g in unowned),
          f"7 trucks into 2 bought garages (buy={order.buy})")
    from collections import Counter
    c = Counter(g for g, _ in order.placements)
    check(sorted(c.values()) == [3, 4], f"spread evenly {dict(c)}")
    fleet.apply(s, order)
    for g in unowned:
        u = s.doc[g.name]
        check(u.get("status") == "3" and len(u.get_array("vehicles")) == 5 and len(u.get_array("drivers")) == 5,
              f"{g.city}: now large, 5 slots")
    new = [p for p in fleet.validate(s) if p not in base]
    check(not new, f"no new validation problems {new[:3]}")
    order = fleet.plan_trucks(s, tpl.unit, [unowned[0].name], 1, buy_upgrade=False)
    check(order.shortfall == 0 and order.count == 1, "bought garage has a free slot left")


def test_trailers(work):
    print("\n== trailers incl. doubles (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    ts = s.templates("trailer")
    double = next(t for t in ts if s.doc[t.unit].get("slave_trailer") != "null")
    owned = [g.name for g in s.garages() if g.owned][:4]
    n_tr = len(s.player.get_array("trailers"))
    n_defs = len(s.player.get_array("trailer_defs"))
    order = fleet.plan_trailers(s, double.unit, owned, 3, outside_region=True)
    made = fleet.apply(s, order)
    check(len(made) == 12, "12 trailers made (3 x 4 garages)")
    check(len(s.player.get_array("trailers")) == n_tr + 12, "player.trailers +12 (slaves not listed)")
    check(len(s.player.get_array("trailer_defs")) == n_defs, "trailer_def shared, not copied")
    src_chain = chain(s.doc, double.unit)
    for m in made[:2]:
        ch = chain(s.doc, m)
        check(len(ch) == len(src_chain) and not set(ch) & set(src_chain), f"{m}: own slave chain of {len(ch)}")
        check(s.price(m) == double.price, f"{m}: same price {double.price:,}")
        check(s.doc[m].get("trailer_definition") == s.doc[double.unit].get("trailer_definition"),
              f"{m}: same trailer_definition")
    new = [p for p in fleet.validate(s) if p not in base]
    check(not new, f"no new validation problems {new[:3]}")
    unowned = [g.name for g in s.garages() if not g.owned][:1]
    o = fleet.plan_trailers(s, double.unit, unowned, 2, buy=False, outside_region=True)
    check(o.count == 0 and o.shortfall == 2, "unowned garage skipped without buy")


def test_trailer_set(work):
    print("\n== trailer set: one of each kind into several garages (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    ts = s.templates("trailer")
    kinds = fleet.one_of_each(s, ts)
    check(sum(n for _, n in kinds) == len(ts), f"{len(ts)} trailers -> {len(kinds)} kinds, none lost")
    check(len({fleet.trailer_config(s, t.unit) for t, _ in kinds}) == len(kinds), "each kind once")
    units = [t.unit for t, _ in kinds][:3]
    if len(units) < 2:
        units = [ts[0].unit, ts[0].unit]
    owned = [g.name for g in s.garages() if g.owned][:2]
    order = fleet.plan_trailers(s, units, owned, 2, outside_region=True)
    price = sum(s.price(u) for u in units)
    check(order.count == len(units) * 2 * len(owned), f"{order.count} trailers = {len(units)} kinds x 2 x {len(owned)} garages")
    check(order.total == price * 2 * len(owned), "value = set price x placements")
    money0 = s.money
    s.bank.set("money_account", str(order.grand_total + 5))
    before = {g: len(s.doc[g].get_array("trailers")) for g in owned}
    made = fleet.apply(s, order, charge=True)
    check(len(made) == order.count, f"{len(made)} made")
    check(s.money == 5, "charged the whole set")
    for g in owned:
        check(len(s.doc[g].get_array("trailers")) == before[g] + 2 * len(units), f"{g}: +{2 * len(units)}")
    configs = {fleet.trailer_config(s, u) for u in units}
    check({fleet.trailer_config(s, m) for m in made} == configs, "copies have the same configurations")
    new = [p for p in fleet.validate(s) if p not in base]
    check(not new, f"no new validation problems {new[:3]}")
    one = fleet.plan_trailers(s, [units[0]], owned, 1, outside_region=True)
    check(one.items == [(units[0], s.price(units[0]))] and one.count == len(owned), "a one-item list = a single trailer")


def test_per_garage(work):
    from collections import Counter
    print("\n== trucks per garage (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    tpl = s.templates("truck")[0]
    gs = [g for g in s.garages() if g.owned]
    roomy = [g.name for g in gs if len(g.free_slots()) >= 2][:3]
    o = fleet.plan_trucks(s, tpl.unit, roomy, per_garage=2)
    c = Counter(g for g, _ in o.placements)
    check(o.count == 2 * len(roomy) and set(c.values()) == {2}, f"2 in each of {len(roomy)} garages")
    check(o.total == o.count * o.unit_price, "same unit price as 'in total'")
    tight = [g for g in gs if 0 < len(g.free_slots()) < 5][:1]
    if tight:
        g = tight[0]
        o = fleet.plan_trucks(s, tpl.unit, [g.name], per_garage=5)
        free = len(g.free_slots())
        check(o.count == free and o.shortfall == 5 - free, f"{g.name}: {free} fit, {5 - free} short")
    o2 = fleet.plan_trucks(s, tpl.unit, roomy, count=len(roomy))
    check(o2.count == len(roomy) and set(Counter(g for g, _ in o2.placements).values()) == {1},
          "'in total' = count spread one each")


def test_sell(work):
    print("\n== bulk sell trucks and trailers (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    pl = s.player
    trucks = s.templates("truck")
    yours = [t.unit for t in trucks if t.role]
    driven = {v for g in s.garages() for v, d in zip(g.vehicles, g.drivers)
              if v != "null" and d != "null" and d != s.player_driver}
    pick = [t.unit for t in trucks if not t.role][:6]
    o = fleet.plan_sell(s, "truck", yours + pick)
    check(o.count == len(pick) and len(o.skipped) == len(yours), f"{len(yours)} own truck(s) refused")
    check(o.total == sum(fleet.sell_value(s, u) for u in pick), "sale value = what the game pays")
    import math
    for u in pick:  # in game: price without the paint job, less km (each part rounded up)
        km = int(s.doc[u].get("odometer", "0") or 0)
        left = max(0.0, 1 - km / fleet.TRAILER_KM_LIMIT)
        parts = [fleet._part_price(s, a) for a in s.doc[u].get_array("accessories")
                 if s.doc[a].type != fleet.PAINT_TYPE]
        want = sum(math.ceil(p * left - 1e-6) for p in parts)
        if fleet.sell_value(s, u) != want:
            check(False, f"sell value of {u}: {fleet.sell_value(s, u)} != {want}")
            break
    else:
        check(True, "truck sale value = price without the paint job, less km")
    # hookups (lights on cab flares, toys, horns) count in the price, never in a part's refund
    from fleet_manager.savegame import hookup_price
    hooked = next(t.unit for t in trucks if any(s.doc[a].get_array("slot_hookup")
                                                for a in s.doc[t.unit].get_array("accessories")))
    extra = sum(hookup_price("ATS", s.doc[a]) for a in s.doc[hooked].get_array("accessories"))
    refunds = sum(int(s.doc[a].get("refund", "0") or 0) for a in s.doc[hooked].get_array("accessories"))
    check(extra > 0 and s.price(hooked) >= refunds + extra,
          f"a truck's price counts its hookups ({extra:,} on {fleet.truck_name(s, hooked)})")
    check(hookup_price("ATS", sii.Unit("vehicle_addon_accessory", "x", [
        ("slot_hookup", "5"), *[(f"slot_hookup[{i}]", '"light2.addon_hookup"') for i in range(5)]])) == 400,
          "5 cab-flare lights (light2) = 400, as the game charged")
    accs = s.doc[hooked].get_array("accessories")
    want = sum(math.floor(1000 + 1.1 * fleet._part_price(s, a, hookups=False) + 1e-6) for a in accs)
    check(fleet.restore_price(s, hooked) == want
          and fleet.restore_price(s, hooked) < math.floor(sum(1000 + 1.1 * fleet._part_price(s, a)
                                                                for a in accs)),
          "Total Restore leaves hookups out, each part rounded down (13 trucks + a car checked)")
    # truck damage (5 damaged ATS trucks, 2026-12-08): per part, capped at 90%; wheels: damage only
    u = s.doc[hooked]
    kept = list(u.fields)
    def hexf(x):
        import struct
        return "&" + struct.pack(">f", x).hex()
    for f in ("engine_wear", "transmission_wear", "chassis_wear", "cabin_wear"):
        u.set(f, "0"); u.set(f + "_unfixable", "0")
    n_w = len(u.get_array("wheels_wear")) or 1
    u.set_array("wheels_wear", ["0"] * n_w); u.set_array("wheels_wear_unfixable", ["0"] * n_w)
    # service screen: Repair = floor(price x damage) per part (tyres only for wheels), Replace = price
    sp = fleet.service_prices(s, hooked)
    check(sp.repair_all == 0 and sp.damage == 0 and sp.replace_all > 0, "service: nothing to repair when clean")
    eng = next(a for a in accs if "/engine/" in s.doc[a].get("data_path", ""))
    tyres = [a for a in accs if "_tire/" in s.doc[a].get("data_path", "")]
    u.set("engine_wear", hexf(0.25)); u.set("engine_wear_unfixable", hexf(0.05))
    u.set_array("wheels_wear", [hexf(0.1)] * n_w)
    sp = fleet.service_prices(s, hooked)
    check(sp.repair["engine"] == math.floor(fleet._part_price(s, eng, hookups=False) * 0.25 + 1e-6)
          and sp.replace["engine"] == fleet._part_price(s, eng, hookups=False),
          "service: engine repair = floor(price x damage), replace = price")
    check(sp.replace["wheels"] == sum(fleet._part_price(s, a, hookups=False) for a in tyres),
          "service: the wheels row is the tyres only")
    check(sp.damage == math.ceil((0.30 + 0.1) / 5 * 100 - 1e-9) and sp.after_repair == 1,
          f"service: damage bar = mean of the 5 groups, rounded up; repair leaves the worn-in wear ({sp.damage}, {sp.after_repair})")
    u.set("engine_wear", "0"); u.set("engine_wear_unfixable", "0")
    u.set_array("wheels_wear", ["0"] * n_w)
    tr = next(x for x in s.player.get_array("trailers") if x in s.doc and s.doc[x].type == "trailer")
    tparts = [x for unit in fleet._trailer_chain(s, tr) for x in s.doc[unit].get_array("accessories")
              if any(k in s.doc[x].get("data_path", "") for k in ("/body/", "/chassis/", "_tire/"))]
    sp = fleet.service_prices(s, tr)
    check(sp.damage is None and set(sp.replace) == {"body", "chassis", "wheels"}
          and sp.replace_all == sum(fleet._part_price(s, x, hookups=False) for x in tparts),
          "service: a trailer's rows are body, chassis and tyres (no damage bar)")
    old = (s.bank.get("coinsurance_fixed"), s.bank.get("coinsurance_ratio"))
    s.bank.set("coinsurance_fixed", "1000"); s.bank.set("coinsurance_ratio", "&3dcccccd")
    check([fleet.service_to_pay(s, b) for b in (39600, 17916, 7345, 23659, 123120, 500)]
          == [3959, 1791, 1000, 2365, 12311, 500],
          "service: coinsurance 10% / at least 1,000 (5 ATS bills exact), never more than the bill")
    for k, v in zip(("coinsurance_fixed", "coinsurance_ratio"), old):
        if v is not None:
            s.bank.set(k, v)
    clean = fleet.sell_value(s, hooked)
    u.set_array("wheels_wear_unfixable", [hexf(0.1)] * n_w)
    check(fleet.sell_value(s, hooked) == clean, "worn-in wheel wear doesn't lower a truck's sale value")
    u.set_array("wheels_wear", [hexf(0.5)] * n_w)
    check(fleet.sell_value(s, hooked) < clean, "wheel damage lowers it")
    u.set_array("wheels_wear", ["0"] * n_w); u.set_array("wheels_wear_unfixable", ["0"] * n_w)
    u.set("chassis_wear", hexf(0.95))
    at95 = fleet.sell_value(s, hooked)
    u.set("chassis_wear", hexf(0.9))
    check(at95 == fleet.sell_value(s, hooked) < clean, "a truck part loses at most 90% of its price")
    u.fields[:] = kept
    left = o.drivers_left
    check(left == len(set(pick) & driven), f"{left} AI driver(s) noted")
    n_tr, n_dr, money0 = len(pl.get_array("trucks")), len(pl.get_array("drivers")), s.money
    parts = {a for u in pick for a in s.doc[u].get_array("accessories")}
    fleet.apply_sell(s, o, charge=True)
    check(len(pl.get_array("trucks")) == n_tr - len(pick), f"player.trucks -{len(pick)}")
    check(len(pl.get_array("truck_profit_logs")) == len(pl.get_array("trucks")), "profit logs match")
    check(len(pl.get_array("drivers")) == n_dr, "drivers kept")
    check(not any(u in s.doc for u in pick) and not any(a in s.doc for a in parts), "units and parts deleted")
    check(all(v not in pick for g in s.garages() for v in g.vehicles), "garage slots emptied")
    check(s.money == money0 + o.total, "Charge mode: sale value paid into the bank")
    # trailers: a double (slaves go too); a trailer an AI driver uses
    ts = s.templates("trailer")
    double = next(t.unit for t in ts if not t.role and s.doc[t.unit].get("slave_trailer") != "null")
    used_by = {s.doc[d].get("assigned_trailer") for d in pl.get_array("drivers") if d in s.doc}
    assigned = next(t.unit for t in ts if not t.role and t.unit in used_by and t.unit != double)
    sl = chain(s.doc, double)
    n_tl, money0 = len(pl.get_array("trailers")), s.money
    o = fleet.plan_sell(s, "trailer", [double, assigned])
    fleet.apply_sell(s, o)
    check(len(pl.get_array("trailers")) == n_tl - 2, "player.trailers -2")
    check(len(pl.get_array("trailer_utilization_logs")) == n_tl - 2, "utilization logs match")
    check(not any(u in s.doc for u in sl), f"double's chain of {len(sl)} deleted")
    check(assigned not in {s.doc[d].get("assigned_trailer") for d in pl.get_array("drivers") if d in s.doc},
          "AI driver's assigned_trailer cleared")
    check(s.money == money0, "Free mode: bank not changed")
    still = {s.doc[t].get("trailer_definition") for t in pl.get_array("trailers")}
    check(all(d in still or d not in s.doc for d in pl.get_array("trailer_defs")) and
          still - {"null"} <= set(pl.get_array("trailer_defs")) | still, "trailer_defs in use kept")
    new = [p for p in fleet.validate(s) if p not in base]
    check(not new, f"no new validation problems {new[:3]}")
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")
    check(not [p for p in fleet.validate(s2) if p not in base], "written + reloaded save passes checks")


def test_repair(work):
    print("\n== fleet repair / replace (ATS fleet save)")
    import struct
    hexf = lambda x: "&" + struct.pack(">f", x).hex()
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    for kind in ("trucks", "trailers"):
        for x in s.player.get_array(kind):
            if x in s.doc:
                for p in fleet._chain(s, x):
                    for f in fleet._wear_fields(s, x):
                        fleet._zero(s.doc[p], f); fleet._zero(s.doc[p], f + "_unfixable")
    check(fleet.plan_repair(s, "replace").count == 0, "repair: a clean fleet has nothing to do")
    truck = s.player.get_array("trucks")[0]
    tr = next(x for x in s.player.get_array("trailers") if x in s.doc and s.doc[x].type == "trailer")
    u, t = s.doc[truck], s.doc[tr]
    u.set("engine_wear", hexf(0.25)); u.set("engine_wear_unfixable", hexf(0.05))
    u.set("cabin_wear_unfixable", hexf(0.1))
    t.set("chassis_wear", hexf(0.2))
    o = fleet.plan_repair(s, "repair")
    sp = fleet.service_prices(s, truck)
    check(o.count == 2 and dict((x[0], x[2]) for x in o.units)[truck] == sp.repair_all,
          "repair: the damaged truck and trailer, at the service screen's Repair all")
    r = fleet.plan_repair(s, "replace")
    check(dict((x[0], x[2]) for x in r.units)[truck] == sp.replace["engine"] + sp.replace["cabin"],
          "replace: only the worn groups get new parts (engine + cabin)")
    money0 = s.money
    fleet.apply_repair(s, o, charge=True)
    check(s.money == money0 - o.total, "repair: Charge takes what you pay from the bank")
    check(fleet._wear_of(u, "engine_wear") == 0 and fleet._wear_of(u, "engine_wear_unfixable") > 0
          and fleet._wear_of(t, "chassis_wear") == 0, "repair: damage cleared, worn-in wear stays")
    fleet.apply_repair(s, fleet.plan_repair(s, "replace"))
    check(fleet.service_prices(s, truck).damage == 0, "replace: damage bar 0")
    u.set("integrity_odometer", "1250000"); u.set("odometer", "1250000")
    check(fleet.condition_stars(s, truck) == 3, "stars: 1,250,000 km -> 3")
    r = fleet.plan_repair(s, "restore")
    check(dict((x[0], x[2]) for x in r.units).get(truck) == fleet.restore_price(s, truck),
          "restore: billed at the Total Restore price")
    fleet.apply_repair(s, r)
    check(u.get("integrity_odometer") == "0" and u.get("odometer") == "1250000"
          and fleet.condition_stars(s, truck) == 5,
          "restore: the stars' km go to 0 (5 stars), the odometer stays")
    check(fleet.sell_value(s, truck) == fleet.trailer_value(s, truck, km=0),
          "restore: the sale value counts the restored km (STAR 08 sold 202,930, not 0)")
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")
    check(fleet.plan_repair(s2, "replace").count == 0, "repair: written and read back clean")
    check(not [x for x in fleet.validate(s2) if x not in base], "repair: no new oddities")


def test_fleet_overview(work):
    print("\n== fleet overview (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    rows = fleet.fleet_rows(s)
    trailers = [x for x in s.player.get_array("trailers") if x in s.doc]
    rear = {u for x in trailers for u in fleet._trailer_chain(s, x)[1:]}
    want = (len([x for x in s.player.get_array("trucks") if x in s.doc]) + len(set(trailers) - rear)
            + sum(len(s.player.get_array(k)) for k in fleet.MOTOR_LISTS.values()))
    check(len(rows) == want, f"overview: one row per truck, trailer set, car and bus ({len(rows)})")
    r = rows[0]
    check(r.sells == fleet.sale_values(s, [r.unit])[r.unit] and r.restore == fleet.restore_price(s, r.unit)
          and r.repair == fleet.service_prices(s, r.unit).repair_all
          and r.stars == fleet.condition_stars(s, r.unit),
          "overview: the same numbers as the Sell / Repair tabs and the cards")
    import csv
    from fleet_manager import fleetmap
    out = Path(work) / "fleet.csv"
    fleet.write_fleet_csv(s, rows, out)
    got = list(csv.reader(open(out, encoding="utf-8-sig")))
    check(len(got) == len(rows) + 1 and got[1][1] == rows[0].name, "CSV export: a heading row + one row each")
    d = fleetmap.fleet_map_data(s, rows)
    in_gar = sum(len(g["trucks"]) + len(g["trailers"]) for g in d["garages"])
    check(in_gar + len(d["elsewhere"]) == len(rows), "fleet map: every vehicle once (a garage or elsewhere)")
    check(all(g["lat"] is not None for g in d["garages"]), "fleet map: every owned garage has a position")
    spots = [tuple(v) for gm in ("ATS", "ETS2") for v in fleetmap.map_data(gm)["cities"].values()]
    check(len(set(spots)) == len(spots), "fleet map: no two towns share a position (non-Latin names placed)")
    page = fleetmap.write_map(s, rows, Path(work) / "map.html").read_text(encoding="utf-8")
    check("%%" not in page and '"garages"' in page and "</script>" in page, "fleet map: the page is complete")
    check('id="isave"' in page and '"profile":' in page and 'name="icount"' in page and '"motors":' in page and "OpenStreetMap contributors" in page,
          "fleet map: Save as image is there, with the profile for its title and the map credit")
    # the server hands out only the map pages, the bundled map code and the street maps
    ok = fleetmap._served_file(work, "/map.html") is None and fleetmap._served_file(work, "/../settings.json") is None
    ok = ok and fleetmap._served_file(work, "/lib/../../sii.py") is None and fleetmap._served_file(work, "/lib/x.js") is None
    ok = ok and fleetmap._served_file(work, "/lib/leaflet.js") is not None
    ok = ok and fleetmap._served_file(work, "/maps/ets2_x.pmtiles") is None
    ok = ok and fleetmap.street_map_file("ETS2", detail=True).name == "ets2_detail.pmtiles"
    (Path(work) / "fleet_map_test.html").write_text("x", encoding="utf-8")
    check(ok and fleetmap._served_file(work, "/fleet_map_test.html?x=1") is not None,
          "fleet map server: map pages and map code only, nothing else")
    from fleet_manager import pmtiles
    check([pmtiles.zxy_to_id(0, 0, 0), pmtiles.zxy_to_id(1, 1, 0), pmtiles.zxy_to_id(12, 3423, 1763)]
          == [0, 4, 19078479], "street map: tile ids as the PMTiles spec has them")
    ents = [(5, 0, 100, 1), (6, 100, 50, 3), (20, 0, 100, 1), (21, 900, 7, 0)]
    check(pmtiles.parse_dir(pmtiles.build_dir(ents)) == ents, "street map: directories read back as written")
    z11 = pmtiles.wanted_ids((4.0, 49.2, 4.1, 49.3), 12, minzoom=11)
    check(z11 and min(z11) >= (4 ** 11 - 1) // 3, "street detail: only the zooms asked for")
    # downloading (streetmaps.py) with a fake source: written, read back, and a stop leaves nothing
    from fleet_manager import streetmaps
    towns = streetmaps.towns_of(s)
    check(len(towns) == len(d["garages"]), "street names: one town per owned garage town")
    blob = bytes(range(256)) * 40

    class Src:
        def get(self, off, ln):
            return blob[off:off + ln]
    found = {pmtiles.zxy_to_id(3, x, 2): (x * 1000, 900) for x in range(5)}
    plan = streetmaps.Plan("ETS2", True, "test.pmtiles", Src(), {"data_off": 0, "tcomp": 2, "ttype": 1}, b"",
                           found, (0, 40, 10, 50), 3, 3, ["Kiel", "Reims"], 8)
    orig = fleetmap.street_map_file
    fleetmap.street_map_file = lambda game, detail=False: Path(work) / "maps" / orig(game, detail).name
    try:
        try:
            streetmaps.download(plan, cancel=lambda: True)
            stopped = False
        except streetmaps.Cancelled:
            stopped = True
        check(stopped and not list((Path(work) / "maps").glob("*")), "street map download: a stop leaves no file")
        out = streetmaps.download(plan)
        raw = out.read_bytes()
        h = pmtiles.read_header(raw)
        ents = pmtiles.parse_dir(gzip.decompress(raw[h["root_off"]:h["root_off"] + h["root_len"]]))
        _, off, ln, _ = next(e for e in ents if e[0] == pmtiles.zxy_to_id(3, 2, 2))
        info = streetmaps.installed("ETS2", detail=True)
        check(raw[h["data_off"] + off:h["data_off"] + off + ln] == blob[2000:2900] and info["towns"] == ["Kiel", "Reims"]
              and streetmaps.installed("ATS") is None, "street map download: tiles read back, what's installed known")
    finally:
        fleetmap.street_map_file = orig


def test_purchase_record(work):
    print("\n== purchase record: Free-mode buys sell for 0 (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    tpl = next(t for t in s.templates("truck") if not t.role)
    gs = [g.name for g in s.garages() if g.owned and len(g.free_slots()) >= 2][:1]
    free = fleet.apply(s, fleet.plan_trucks(s, tpl.unit, gs, count=1))
    s.bank.set("money_account", str(10 ** 9))
    paid_order = fleet.plan_trucks(s, tpl.unit, gs, count=1, unit_price=100000)
    paid = fleet.apply(s, paid_order, charge=True)
    ttpl = next(t for t in s.templates("trailer") if not t.role)
    ftrl = fleet.apply(s, fleet.plan_trailers(s, ttpl.unit, gs, 1, outside_region=True))
    stored = ledger.lookup(SaveGame(slot, "ATS"))
    check(not any(ledger.plate_of(s, u) in stored for u in free + paid + ftrl), "nothing stored before Write save")
    o = fleet.plan_sell(s, "truck", free + paid + [tpl.unit])
    v = dict(o.units)
    check(v[free[0]] == 0 and o.record[free[0]] == "free", "free truck (not written yet) sells for 0")
    sv = fleet.sale_values(s, free + paid + [tpl.unit])
    check(sv == v, "Sells for column = what plan_sell pays")
    check(v[paid[0]] == fleet.sell_value(s, paid[0]) and o.record[paid[0]] == "paid",
          "charged truck sells for what the game pays")
    check(v[tpl.unit] == fleet.sell_value(s, tpl.unit) and tpl.unit not in o.record,
          "game-bought truck: what the game pays")
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")  # the game renames _nameless ids on save: plates carry the record
    rec = ledger.lookup(s2)
    check(rec.get(ledger.plate_of(s2, free[0])) == ("free", 0), "written: free truck on record by plate")
    check(rec.get(ledger.plate_of(s2, paid[0])) == ("charge", 100000), "written: charged truck on record")
    check(rec.get(ledger.plate_of(s2, ftrl[0])) == ("free", 0), "written: free trailer on record")
    o = fleet.plan_sell(s2, "trailer", ftrl)
    check(o.total == 0, "free trailer sells for 0")
    money0 = s2.money
    o = fleet.plan_sell(s2, "truck", free)
    fleet.apply_sell(s2, o, charge=True)
    check(s2.money == money0, "Charge-mode sale of a free truck pays nothing")
    plate = ledger.plate_of(s, free[0])
    storage.write_save(s2)
    check(plate not in ledger.lookup(SaveGame(slot, "ATS")), "sold truck leaves the record once written")
    check(not [p for p in fleet.validate(s2) if p not in base], "save passes checks")


def test_drivers(work):
    print("\n== AI drivers: idle drivers get trucks, hire from the pool (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    pl, eco = s.player, s.economy
    owned = [g.name for g in s.garages() if g.owned]
    sold = [t.unit for t in s.templates("truck") if not t.role][:10]
    fleet.apply_sell(s, fleet.plan_sell(s, "truck", sold))       # 10 idle drivers
    tpl = next(t for t in s.templates("truck") if not t.role)
    fleet.apply(s, fleet.plan_trucks(s, tpl.unit, owned, count=40, buy_upgrade=True))  # 40 without
    before = fleet.driver_counts(s)
    pool = fleet.driver_pool(s)
    check(before["no_driver"] >= 30 and before["no_truck"] >= 8, f"set up: {before}")
    o = fleet.plan_drivers(s, [g.name for g in s.garages() if g.owned])
    check(len(o.moves) == before["no_truck"], f"{len(o.moves)} idle drivers paired")
    want = before["no_driver"] - len(o.moves)
    check(len(o.hires) == min(want, len(pool)) and o.short == max(0, want - len(pool)),
          f"{len(o.hires)} hired, {o.short} short (pool {len(pool)})")
    check([d for _, _, d in o.hires] == pool[:len(o.hires)], "most experienced drivers first")
    n_drv, money0 = len(pl.get_array("drivers")), s.money
    n_ev = len(doc_q := s.doc[eco.get("event_queue")].get_array("data"))
    fleet.apply_drivers(s, o, charge=True)
    after = fleet.driver_counts(s)
    check(after["no_truck"] == 0 and after["no_driver"] == o.short, f"after: {after}")
    check(len(pl.get_array("drivers")) == n_drv + len(o.hires), "player.drivers grew")
    check(all(len(pl.get_array(k)) == len(pl.get_array("drivers")) for k in
              ("driver_flags", "driver_readiness_timer", "driver_undrivable_truck_timers")), "driver arrays match")
    check(not set(pl.get_array("drivers")) & set(eco.get_array("driver_pool")), "hired drivers left the pool")
    check(s.money == money0 - 1500 * len(o.hires), "hiring fee 1,500 each in Charge mode")
    g, slot_i, d = o.hires[0]
    u = s.doc[d]
    check(u.get("hometown") == g.split(".", 1)[1] and u.get("state") == "1", f"{d}: hometown {u.get('hometown')}, idle")
    q = s.doc[eco.get("event_queue")].get_array("data")
    check(len(q) == n_ev + len(o.hires) and len(doc_q) == n_ev, "one wake-up event per hire")
    check(all(int(s.doc[a].get("time")) <= int(s.doc[b].get("time")) for a, b in zip(q, q[1:])), "event queue still sorted")
    check(not [p for p in fleet.validate(s) if p not in base], "no new validation problems")
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")
    check(fleet.driver_counts(s2) == after and not [p for p in fleet.validate(s2) if p not in base],
          "written + reloaded")


def test_driver_gender(work):
    print("\n== AI drivers: women only / men only (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    check(fleet.driver_name(s, "driver.10") == "Sophie I." and fleet.driver_gender(s, "driver.10") == "F",
          "driver.10 = Sophie I., female (game's driver_names.sii)")
    check(fleet.driver_gender(s, "driver.3") == "M", "driver.3 = male")
    owned = [g.name for g in s.garages() if g.owned]
    tpl = next(t for t in s.templates("truck") if not t.role)
    fleet.apply(s, fleet.plan_trucks(s, tpl.unit, owned, count=40, buy_upgrade=True))
    women = fleet.driver_pool(s, "F")
    o = fleet.plan_drivers(s, owned, gender="F")
    check(o.hires and all(fleet.driver_gender(s, d) == "F" for _, _, d in o.hires), f"{len(o.hires)} hired, all women")
    need = fleet.driver_counts(s, owned)["no_driver"] - len(o.moves)  # idle drivers get trucks first
    check(len(o.hires) == len(women) and o.short == need - len(women), f"pool had {len(women)} women, {o.short} short")
    fleet.apply_drivers(s, o)
    o = fleet.plan_drivers(s, owned, gender="M")
    check(all(fleet.driver_gender(s, d) == "M" for _, _, d in o.hires) and o.hires, f"then {len(o.hires)} men")
    fleet.apply_drivers(s, o)
    check(not fleet.driver_pool(s, "F") and fleet.driver_counts(s)["pool_f"] == 0, "no women left in the pool")


def test_city_sort(work):
    names = ["Zürich", "Łódź", "Örebro", "Ålesund", "Lleida", "London", "Olsztyn", "Algeciras", "Šiauliai", "Sines"]
    got = sorted(names, key=fleet.name_key)
    check(got == ["Ålesund", "Algeciras", "Lleida", "Łódź", "London", "Olsztyn", "Örebro", "Šiauliai", "Sines", "Zürich"],
          "accented cities sort by their letter")
    check(fleet.name_key("lodz") in fleet.name_key("Łódź"), "search ignores accents")


def test_driver_rating(work):
    print("\n== AI drivers: rating, skills, pick by rating (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    check(fleet.RATINGS == [0.8, 1.7, 2.5, 3.3, 4.2, 5.0], "ratings 0.8 ... 5.0")
    d = fleet.driver_pool(s)[0]
    u = s.doc[d]
    for f, _ in fleet.SKILLS:
        u.set(f, "0")
    u.set("urgent", "2")
    check(fleet.driver_rating(s, d) == 1.7, "best skill 2 -> rating 1.7")
    u.set("adr", "7")  # 3 ADR classes (bits) count as skill level 3
    check(fleet.driver_skills(s, d)["adr"] == 3 and fleet.driver_rating(s, d) == 2.5, "ADR bit mask 7 = 3 -> 2.5")
    u.set("long_dist", "6")
    check(fleet.driver_rating(s, d) == 5.0, "skill 6 -> 5.0")
    pool = fleet.driver_pool(s)
    check(all(fleet.driver_xp(s, a) >= fleet.driver_xp(s, b) for a, b in zip(pool, pool[1:])), "default: most XP first")
    best = fleet.driver_pool(s, pick={"sort": "rating"})
    check(best[0] == d and all(fleet.driver_rating(s, a) >= fleet.driver_rating(s, b) for a, b in zip(best, best[1:])),
          "sort 'rating': highest rating first")
    hi = fleet.driver_pool(s, pick={"rating": 2.5})
    check(d in hi and all(fleet.driver_rating(s, x) >= 2.5 for x in hi), f"rating 2.5+: {len(hi)}")
    ld = fleet.driver_pool(s, pick={"skills": {"long_dist": 6, "adr": 3}})
    check(ld == [d], "skills Long distance 6 + ADR 3: only the one")
    owned = [g.name for g in s.garages() if g.owned]
    tpl = next(t for t in s.templates("truck") if not t.role)
    fleet.apply(s, fleet.plan_trucks(s, tpl.unit, owned, count=5, buy_upgrade=True))
    o = fleet.plan_drivers(s, owned, pair=False, pick={"rating": 5.0})
    check([x for _, _, x in o.hires] == [d] and o.short == fleet.driver_counts(s, owned)["no_driver"] - 1,
          f"plan with rating 5.0: 1 hired, {o.short} short")
    fleet.apply_drivers(s, o)
    h = {r["driver"]: r for r in fleet.hired_drivers(s)}
    check(d in h and h[d]["rating"] == 5.0 and h[d]["truck"] and h[d]["garage"] == o.hires[0][0],
          "hired_drivers lists the new one with its garage, truck and rating")
    check(len(h) == fleet.driver_counts(s)["hired"], f"hired_drivers = {len(h)} = hired count")
    check(not fleet.validate(s), "save still valid")


def test_agency_hire(work):
    print("\n== AI drivers: hiring from the recruitment agencies (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    eco = s.economy
    pool, offers = eco.get_array("driver_pool"), eco.get_array("drivers_offer")
    n_rec = len(eco.get_array("unlocked_recruitments"))
    check(len(offers) == n_rec, f"{len(offers)} offers = {n_rec} agencies")
    c = fleet.driver_counts(s)
    check(c["pool"] == len(pool) and c["offers"] == len(offers) and c["hireable"] == len(pool) + len(offers),
          f"hireable {c['hireable']} = pool {c['pool']} + agencies {c['offers']}")
    check(len(fleet.driver_pool(s, agencies=False)) == len(pool), "agencies=False = the free pool only")
    # one agency driver while the pool still has drivers: its offer slot is refilled from the pool
    d = offers[3]
    owned = [g.name for g in s.garages() if g.owned]
    tpl = next(t for t in s.templates("truck") if not t.role)
    fleet.apply(s, fleet.plan_trucks(s, tpl.unit, owned, count=60, buy_upgrade=True))
    o = fleet.DriverOrder()
    g = next(g for g in s.garages() if g.owned and any(v != "null" and x == "null" and i != g.player_slot
                                                         for i, (v, x) in enumerate(zip(g.vehicles, g.drivers))))
    seat = next(i for i, (v, x) in enumerate(zip(g.vehicles, g.drivers)) if v != "null" and x == "null" and i != g.player_slot)
    o.hires.append((g.name, seat, d))
    fleet.apply_drivers(s, o)
    after = eco.get_array("drivers_offer")
    check(after[3] == pool[0] and len(after) == n_rec and eco.get_array("driver_pool") == pool[1:],
          f"offer slot refilled with the first pool driver ({pool[0]}), list length kept")
    # then hire everyone: offer slots become null once the pool is empty
    o = fleet.plan_drivers(s, owned, pair=False)
    fleet.apply_drivers(s, o)
    after = eco.get_array("drivers_offer")
    check(not eco.get_array("driver_pool") and len(after) == n_rec and set(after) == {"null"},
          f"{len(o.hires)} hired: pool empty, all {n_rec} offer slots null")
    check(fleet.driver_counts(s)["hireable"] == 0 and not fleet.validate(s), "nobody left to hire, save valid")


def test_dismiss_relocate(work):
    print("\n== AI drivers: dismiss, relocate, skill training (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    pl, eco = s.player, s.economy
    rows = fleet.hired_drivers(s)
    idle = [r["driver"] for r in rows if s.doc[r["driver"]].get("state") == "1"]
    busy = [r["driver"] for r in rows if s.doc[r["driver"]].get("state") != "1"]
    check(len(idle) >= 3, f"{len(idle)} idle drivers to work with")
    if busy:
        check("on a job" in fleet.can_change_driver(s, busy[0]), "a driver on a job can't be changed")
        try:
            fleet.dismiss_drivers(s, [busy[0]])
            check(False, "dismissing a working driver is refused")
        except ValueError:
            check(True, "dismissing a working driver is refused (nothing changed)")
    d1, d2, d3 = idle[:3]
    g1, s1 = fleet.driver_garage(s, d1)
    truck = s.doc[g1].get_array("vehicles")[s1]
    n_hired, n_pool = len(pl.get_array("drivers")), len(eco.get_array("driver_pool"))
    q = s.doc[eco.get("event_queue")]
    events = [e for e in q.get_array("data") if s.doc[e].get("unit_link") in (d1, d2)]
    fleet.dismiss_drivers(s, [d1, d2])
    check(len(pl.get_array("drivers")) == n_hired - 2 and d1 not in pl.get_array("drivers"), "2 left player.drivers")
    check(all(len(pl.get_array(k)) == n_hired - 2 for k in fleet._PARALLEL if pl.get(k) is not None),
          "parallel driver arrays shortened too")
    check(eco.get_array("driver_pool")[-2:] == [d1, d2] and len(eco.get_array("driver_pool")) == n_pool + 2,
          "both back at the end of the pool")
    check(s.doc[g1].get_array("drivers")[s1] == "null" and s.doc[g1].get_array("vehicles")[s1] == truck,
          "garage seat empty, truck stays")
    check(s.doc[d1].get("state") == "2147483649" and s.doc[d1].get("training_policy") == "0",
          "state 0x80000001 + training 0, like the game")
    check(events and not any(e in s.doc for e in events) and not set(events) & set(q.get_array("data")),
          f"their {len(events)} waiting event(s) removed")
    src, _ = fleet.driver_garage(s, d3)
    dest = next(g.name for g in s.garages() if g.owned and g.name != src and fleet.driver_slots(s, g.name))
    seat = fleet.driver_slots(s, dest)[0]
    fleet.relocate_drivers(s, [d3], dest)
    city = dest.split(".", 1)[1]
    check(fleet.driver_garage(s, d3) == (dest, seat) and s.doc[d3].get("hometown") == city
          and s.doc[d3].get("current_city") == city, f"moved to {dest} seat {seat}, hometown + current_city")
    full = next((g.name for g in s.garages() if g.owned and g.name != dest and not fleet.driver_slots(s, g.name)), None)
    if full:
        try:
            fleet.relocate_drivers(s, [d3], full)
            check(False, "moving into a full garage is refused")
        except ValueError:
            check(fleet.driver_garage(s, d3)[0] == dest, "moving into a full garage is refused")
    fleet.set_training(s, [d3], "0")
    check(s.doc[d3].get("training_policy") == "0", "training set to Random (0)")
    check(sorted(fleet.TRAINING) == [str(n) for n in range(8)] and fleet.TRAINING["2"] == "ADR"
          and fleet.TRAINING["3"] == "Long Distance", "8 training choices, numbers as the game saves them")
    fleet.set_hire_training(s, "6")
    check(s.economy.get("default_training_policy") == "jit" and fleet.hire_training(s) == "6",
          "new-hire training saved by name (jit)")
    # dismissed drivers can be hired again
    order = fleet.plan_drivers(s, [g1], pair=False)
    check(d1 in [x for _, _, x in order.hires] or d2 in [x for _, _, x in order.hires] or order.short == 0,
          "a dismissed driver can be hired again")
    fleet.apply_drivers(s, order)
    check(all(s.doc[x].get("state") == "1" for _, _, x in order.hires), "re-hired drivers are idle (state 1)")
    check(all(s.doc[x].get("training_policy") == "6" for _, _, x in order.hires),
          "hires get the new-hire training (6), like the game")
    new = [p for p in fleet.validate(s) if p not in base]
    check(not new, f"no new validation problems {new[:2]}")
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")
    check(s2.doc.text() == s.doc.text() and not [p for p in fleet.validate(s2) if p not in base],
          "written save reloads identically and passes checks")


def test_buy_with_drivers(work):
    print("\n== buy trucks + hire drivers for them in one go (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    owned = [g.name for g in s.garages() if g.owned]
    tpl = next(t for t in s.templates("truck") if not t.role)
    idle = fleet.driver_counts(s)["no_truck"]           # idle drivers already in free slots
    pool = len(fleet.driver_pool(s))
    s.bank.set("money_account", str(10 ** 9))
    o = fleet.plan_trucks(s, tpl.unit, owned, count=40, buy_upgrade=True, unit_price=100000)
    o.drivers = fleet.plan_drivers_for(s, o.placements)
    d = o.drivers
    check(d.ready + len(d.hires) + d.short == o.count, f"{o.count} trucks: {d.ready} idle driver, "
          f"{len(d.hires)} hired, {d.short} short")
    check(len(d.hires) == min(pool, o.count - d.ready), f"pool of {pool} used")
    check(d.ready <= idle, "idle drivers counted")
    check(o.grand_total == o.total + o.garage_cost + 1500 * len(d.hires), "fee in the order total")
    money0 = s.money
    fleet.apply(s, o, charge=True)
    check(s.money == money0 - o.grand_total, "Charge mode: trucks + garages + drivers paid once")
    by = {g.name: g for g in s.garages()}
    staffed = sum(by[g].drivers[i] != "null" for g, i in o.placements)
    check(staffed == d.ready + len(d.hires), f"{staffed} new trucks have a driver")
    check(not [p for p in fleet.validate(s) if p not in base], "no new validation problems")


def test_copy_from_save(work):
    print("\n== copy trucks and trailers from another save (ATS fleet save -> small save)")
    src = SaveGame(ATS_FLEET, "ATS")  # read only: nothing is written to the source
    slot = copy_slot(ATS_SMALL, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    src_text = src.doc.text()
    owned = [g.name for g in s.garages() if g.owned]
    t800 = next(t.unit for t in src.templates("truck") if "t800" in src.doc[t.unit].get("data_path", "")
                or any("t800" in src.doc[a].get("data_path", "") for a in src.doc[t.unit].get_array("accessories")
                       if a in src.doc))
    order = fleet.plan_trucks(s, t800, owned, 2, source=src)
    check(order.count == 2 and order.unit_price == src.price(t800), "2 trucks priced from the other save")
    unk = fleet.unknown_parts(src, s, [t800])
    check(any("t800" in k for k in unk), "the t800 mod parts are flagged")
    check(fleet.mods_missing(src, s), "mods the other save uses are listed")
    same = fleet.unknown_parts(src, src, [t800])
    check(any("t800" in k for k in same),
          "copying inside one save: the template's own mod parts are flagged too (mod may be off now)")
    trucks0 = len(s.player.get_array("trucks"))
    made = fleet.apply(s, order, charge=False)
    again = fleet.unknown_parts(src, s, [t800])
    check(not any("t800" in k for k in again), "once copied, the plain check skips parts this save uses")
    every = fleet.unknown_parts(src, s, [t800], every=True)
    check(any("t800" in k for k in every),
          "every=True still lists them (this save's own copies may use a mod that is off now)")
    check(len(s.player.get_array("trucks")) == trucks0 + 2, "+2 trucks")
    check(all(m in s.doc for m in made), "copies live in this save")
    dbl = next(t.unit for t in src.templates("trailer") if len(chain(src.doc, t.unit)) > 1)
    defs0 = len(list(s.doc.of_type("trailer_def")))
    torder = fleet.plan_trailers(s, dbl, owned[:1], 2, source=src, outside_region=True)
    tmade = fleet.apply(s, torder, charge=False)
    check(len(tmade) == 2, "2 double trailers copied")
    tdefs = {s.doc[m].get("trailer_definition") for m in tmade}
    check(len(tdefs) == 1 and all(d in s.doc for d in tdefs), "the copies share one trailer_def in this save")
    check(len(list(s.doc.of_type("trailer_def"))) <= defs0 + 1, "the trailer_def is copied at most once")
    check(len(chain(s.doc, tmade[0])) == len(chain(src.doc, dbl)), "the whole double is copied")
    new = [p for p in fleet.validate(s) if p not in base]
    check(not new, f"no new validation problems {new[:3]}")
    check(src.doc.text() == src_text, "the source save is untouched")
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")
    check(len(s2.player.get_array("trucks")) == trucks0 + 2, "written and reloaded")
    new = [p for p in fleet.validate(s2) if p not in base]
    check(not new, f"reloaded save is clean {new[:3]}")


def test_mods(work):
    print("\n== mods: find the mod a part is in, switch it on for the profile on write")
    import zipfile
    from fleet_manager import mods
    work = Path(work)
    part = "/def/vehicle/truck/x.test/paint_job/skin1.sii"
    z = work / "skin_pack.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("manifest.sii", 'SiiNunit\n{\nmod_package : .p {\n display_name: "Test Skin Pack"\n}\n}\n')
        f.writestr(part.strip("/"), "SiiNunit\n{\n}\n")
    folder_mod = work / "other_mod"
    (folder_mod / "def").mkdir(parents=True)
    inst = {"skin_pack": mods.Mod("skin_pack", z), "other_mod": mods.Mod("other_mod", folder_mod)}
    found, missing = mods.find_mods("ATS", [part, "/def/nowhere.sii"], (), inst)
    check(found == {"skin_pack": [part]} and missing == ["/def/nowhere.sii"], "part found in the zip mod, the other one missing")
    check(mods.mod_name(inst["skin_pack"]) == "Test Skin Pack", "name read from manifest.sii")
    check(mods.workshop_key(1378683697) == "mod_workshop_package.00000000522D0B31", "Workshop key = id as 16 hex digits")
    prof = work / "54657374"  # profile folder name = hex of the profile name
    (prof / "save").mkdir(parents=True)
    (prof / "profile.sii").write_text('SiiNunit\n{\nuser_profile : _nameless.1.2.3 {\n active_mods: 1\n'
                                      ' active_mods[0]: "old_mod|Old Mod"\n customization: 600\n}\n}\n',
                                      encoding="utf-8")
    slot = copy_slot(ATS_SMALL, prof / "save")
    s = SaveGame(slot, "ATS")
    check(mods.profile_dir(s) == prof, "profile folder found from the slot")
    check(mods.active_mods(prof) == ["old_mod|Old Mod"], "profile mod list read")
    mods.queue(s, ["skin_pack|Test Skin Pack", "old_mod|Old Mod"])
    check("skin_pack" in mods.deps_of(s), "save's own mod list (info.sii) gets the mod")
    check(mods.active_mods(prof) == ["old_mod|Old Mod"], "profile untouched before Write save")
    old = storage.BACKUP_DIR
    storage.BACKUP_DIR = work / "backups"
    try:
        storage.write_save(s)
    finally:
        storage.BACKUP_DIR = old
    added, bak = s.mods_written
    check(added == ["skin_pack|Test Skin Pack"], "only the mod that wasn't on is added")
    check(mods.active_mods(prof) == ["old_mod|Old Mod", "skin_pack|Test Skin Pack"],
          "added at the top of the game's list = the end of active_mods (wins)")
    check((bak / "profile.sii").read_text(encoding="utf-8").count("active_mods: 1") == 1, "profile.sii backed up first")
    s2 = SaveGame(slot, "ATS")
    check("skin_pack" in mods.deps_of(s2), "info.sii written with the mod")
    check(not getattr(s2, "mods_pending", None), "nothing left queued")


def test_mod_info(work):
    print("\n== mod details: builds per game version, separators, names, descriptions")
    import zipfile
    from fleet_manager import mods
    work = Path(work)
    vtext = ('SiiNunit\n{\npackage_version_info : .info {\n package_name: "info"\n informational: true\n'
             ' compatible_versions[]: "1.40.*"\n}\npackage_version_info : .old {\n package_name: "161_content"\n'
             ' compatible_versions[]: "1.61.*"\n}\npackage_version_info : .latest {\n package_name: "latest"\n}\n}\n')
    builds = mods.read_versions(vtext)
    check([b["package"] for b in builds] == ["info", "161_content", "latest"], "versions.sii read in order")
    check(mods.pick_build(builds, "1.61.2.1")["package"] == "161_content", "1.61 game -> its own build")
    check(mods.pick_build(builds, "1.62.3.3")["package"] == "latest", "newer game -> the build with no list")
    check(mods.pick_build(builds, "1.40.1")["informational"], "an old game -> the information-only build")
    item = work / "123456"
    item.mkdir()
    (item / "versions.sii").write_text(vtext, encoding="utf-8")
    for name, title in (("161_content", "Old Build"), ("latest", "New Build")):
        with zipfile.ZipFile(item / f"{name}.zip", "w") as z:
            z.writestr("manifest.sii", f'SiiNunit\n{{\nmod_package : .p {{\n display_name: "{title}"\n'
                                       f' author: "Me"\n category[]: "truck"\n icon: "i.jpg"\n'
                                       f' description_file: "d.txt"\n}}\n}}\n')
            z.writestr("d.txt", "﻿[orange]Hello[normal] [8k] world")
            z.writestr("def/x.sii", "")
    mod = mods.Mod(mods.workshop_key(123456), item)
    info = mods.mod_info(mod, "1.62.3.3")
    check(info.name == "New Build" and info.build == "latest" and info.builds == 3, "the loaded build's manifest is read")
    check(info.author == "Me" and info.categories == ("truck",) and not info.marker, "author, category, not a separator")
    check(mods.plain_description(info.description) == "Hello [8k] world", "markup tags and BOM gone, [8k] kept")
    marker = work / "marker.zip"
    with zipfile.ZipFile(marker, "w") as z:
        z.writestr("manifest.sii", 'SiiNunit\n{\nmod_package : .p {\n display_name: "Mod Marker Sounds"\n'
                                   ' icon: "m.jpg"\n description_file: "d.txt"\n}\n}\n')
        z.writestr("m.jpg", b"\xff\xd8\xff")
        z.writestr("d.txt", "a separator")
    m = mods.mod_info(mods.Mod("marker", marker), "1.62.3.3")
    check(m.marker and m.icon == b"\xff\xd8\xff" and m.source == "Local", "a separator: only manifest/icon/description")
    locked = work / "locked.scs"
    locked.write_bytes(b"AEM!" + b"\0" * 60)
    check(mods.mod_info(mods.Mod("locked", locked)).problem.startswith("locked"), "a locked mod is reported, not a crash")


def test_mod_list(work):
    print("\n== mod list: save (bottom-to-top order, game's name format), backups, restore")
    from fleet_manager import mods
    work = Path(work)
    prof = work / "54657374"
    prof.mkdir()
    (prof / "profile.sii").write_text('SiiNunit\n{\nuser_profile : _nameless.1.2.3 {\n active_mods: 2\n'
                                      ' active_mods[0]: "a|Bottom Mod"\n active_mods[1]: "b|Top Mod"\n'
                                      ' customization: 600\n}\n}\n', encoding="utf-8")
    check(mods.entry("k", "Cables | Final") == "k|Cables  Final", "no '|' in a name (the game drops it too)")
    check(mods.entry("k", "HUD tête") == r"k|HUD t\xc3\xaate", "non-ASCII written as \\xNN bytes like the game")
    check(mods.unescape(r"HUD t\xc3\xaate") == "HUD tête", "and read back for showing")
    check(mods.entry("k", r"HUD t\xc3\xaate") == r"k|HUD t\xc3\xaate", "a name from a profile is kept as it is")
    old = storage.BACKUP_DIR
    storage.BACKUP_DIR = work / "backups"
    try:
        bak1 = mods.save_active("ATS", prof, ["b|Top Mod", "c|New", "a|Bottom Mod"])
        check(mods.active_mods(prof) == ["b|Top Mod", "c|New", "a|Bottom Mod"], "saved in the given order")
        check("customization: 600" in (prof / "profile.sii").read_text(encoding="utf-8"), "the rest of profile.sii kept")
        check(mods.active_mods(bak1) == ["a|Bottom Mod", "b|Top Mod"], "the old profile.sii was backed up first")
        mods.save_active("ATS", prof, [])
        check(mods.active_mods(prof) == [], "an empty list is fine")
        bks = mods.profile_backups("ATS", prof)
        check(len(bks) == 2 and bks[-1] == bak1, "backups listed newest first")
        mods.restore_profile("ATS", bak1, prof)
        check(mods.active_mods(prof) == ["a|Bottom Mod", "b|Top Mod"], "restore puts the old list back")
        check(len(mods.profile_backups("ATS", prof)) == 3, "...after backing up the one it replaced")
    finally:
        storage.BACKUP_DIR = old


def test_mod_moves(work):
    print("\n== mod list moves: separators with their section, a lone separator, normal mods")
    from fleet_manager.mods import move_in_list

    def run(L, item, where, sections=True):
        return move_in_list(L, L.index(item), where, [x.startswith("S") for x in L], sections)

    def mods_of(L):
        return [x for x in L if not x.startswith("S")]
    L = ["m1", "m2", "m3", "S"]  # the only separator, just switched on (bottom): the user's ETS2 case
    seen = []
    for w in ("up", "up", "up", "up", "down", "bottom", "top", "down"):
        L = run(L, "S", w)
        seen.append(L.index("S"))
    check(seen == [2, 1, 0, 0, 1, 3, 0, 1], f"lone separator steps one row each way, top/bottom work {seen}")
    check(mods_of(L) == ["m1", "m2", "m3"], "...and never reorders the mods")
    L = ["x", "SA", "a1", "a2", "SB", "b1"]
    check(run(L, "SB", "up") == ["x", "SB", "b1", "SA", "a1", "a2"], "a section jumps over the section above")
    check(run(L, "SA", "down") == ["x", "SB", "b1", "SA", "a1", "a2"], "and over the section below")
    check(run(L, "SA", "up") == ["SA", "x", "a1", "a2", "SB", "b1"], "over a loose mod the separator goes alone")
    check(run(L, "SB", "down") == ["x", "SA", "a1", "a2", "b1", "SB"], "last section: the separator alone moves down")
    check(run(L, "SB", "top") == ["SB", "b1", "x", "SA", "a1", "a2"], "To the top takes the section along")
    check(run(L, "a2", "down") == ["x", "SA", "a1", "SB", "a2", "b1"], "a normal mod moves into the next section")
    check(run(L, "a1", "up") == ["x", "a1", "SA", "a2", "SB", "b1"], "and out of its own")
    check(run(L, "SB", "up", sections=False) == ["x", "SA", "a1", "SB", "a2", "b1"], "unticked: one row only")
    check(run(L, "x", "up") == L and run(L, "b1", "down") == L, "nothing moves past the ends")


def test_mod_suggest(work):
    print("\n== suggested mod order: groups, separators, missing separators, fixes, hints")
    from fleet_manager.mods import ModInfo, missing_markers, suggest_order
    infos = {}

    def mk(key, name, cats=(), marker=False, desc=""):
        infos[key] = ModInfo(key, Path("."), "Local", name=name, categories=tuple(cats), marker=marker,
                             description=desc)
        return f"{key}|{name}"
    T, U, M = mk("t", "Big Truck", ["truck"]), mk("u", "Nice HUD", ["ui"]), mk("m", "Some Map", ["map"])
    F, G = mk("f", "Big Truck fix", ["truck"]), mk("g", "Better Weather", ["graphics"])
    keys = lambda L: [e.split("|")[0] for e in L]
    new, rep = suggest_order([T, U, M, F, G], infos)
    check(keys(new) == ["u", "g", "f", "t", "m"], f"no separators: sorted by group, fix above its group {keys(new)}")
    check(suggest_order(new, infos)[1]["moved"] == 0, "sorting again changes nothing")

    S_tr, S_ui = mk("s_tr", "Trucks separator", marker=True), mk("s_ui", "UI separator", marker=True)
    S_x, P = mk("s_x", "My own stuff", marker=True), mk("p", "Shiny Skin", ["paint_job"])
    T2, Snd = mk("t2", "Small Truck", ["truck"]), mk("snd", "Loud Horn", ["sound"])
    mk("s_pa", "Paint separator", marker=True)  # installed, switched off
    gone = "gone|Not installed"
    L = [gone, S_tr, U, T, S_x, P, S_ui, Snd, T2]
    new, rep = suggest_order(L, infos)
    check(keys(new) == ["s_tr", "t", "t2", "s_x", "p", "s_ui", "u", "snd", "gone"],
          f"mods under their separators, own section kept, not installed at the bottom {keys(new)}")
    check(rep["unmatched"] == {"sound": {"UI separator": 1}}, f"no sound separator: closest group used {rep['unmatched']}")

    L = [S_tr, T, P]
    check(missing_markers(L, infos) == {"paint": "s_pa"}, "an installed, off separator is offered for the paint job")
    new, rep = suggest_order(L, infos, ["s_pa"])
    check(keys(new) == ["s_pa", "p", "s_tr", "t"] and rep["added_markers"] == ["Paint separator"],
          f"the added separator goes above the later group's {keys(new)}")

    H = mk("h", "Cool Lights", ["truck"], desc="Needs DLC.\nLoad above the Scania Mega mod.")
    SC = mk("sc", "Scania Mega Pack", ["truck"])
    new, rep = suggest_order([SC, H], infos)
    check(keys(new) == ["h", "sc"] and rep["hints"], f"'load above X' in the description is followed {keys(new)}")

    print("  -- no category in the manifest: the mod's files decide")
    from fleet_manager.mods import content_group, description_title, mod_group as group
    game = {"truck/scania.r", "truck/volvo.fh16_2012", "trailer_owned/scs.box"}
    lights = ["def/vehicle/addon_hookups/light.sui", "def/vehicle/trailer_owned/scs.box/chassis/x.sii"]
    check(content_group(["def/"], lights, game) == ("tuning", ()), "light mounting points -> tuning parts")
    paint = ["def/vehicle/truck/volvo.fh16_2012/paint_job/a.sii", "def/vehicle/truck/volvo.fh16_2012/paint_job/accessory/a.sii",
             "def/vehicle/trailer_owned/scs.box/paint_job/b.sii"]
    check(content_group(["def/"], paint, game) == ("paint", ("scs.box", "volvo.fh16_2012")), "paint_job folders -> paint")
    parts = ["def/vehicle/truck/scania.r/accessory/x.sii", "def/vehicle/truck/scania.r/cabin/c.sii",
             "def/vehicle/truck/scania.r/chassis/c.sii", "def/vehicle/truck/scania.r/engine/e.sii"]
    check(content_group(["def/"], parts, game)[0] == "tuning", "parts for a truck the game has -> tuning, not a truck")
    newt = [p.replace("scania.r", "ford.fmax") for p in parts] + ["def/vehicle/ai/ford.fmax/x.sii"]
    check(content_group(["def/"], newt, game)[0] == "truck", "a truck the game doesn't have -> truck")
    check(content_group(["def/"], ["def/vehicle/physics.sii", "def/traffic_data.sii"], game)[0] == "physics",
          "physics file -> physics")
    check(content_group(["map/", "def/"], [], game)[0] == "map", "a map folder -> map")
    infos["np"] = ModInfo("np", Path("."), "Local", name="Extra Lighting Pack", content="tuning")
    check(group(infos["np"]) == "tuning", "the files win over the words in the name")
    check(group(ModInfo("x", Path("."), "Local", name="Extra Lights + Lighting")) == "tuning",
          "no files to go on: 'lights' in the name -> tuning, not weather")
    check(description_title("[blue]This mod was created using Mods Studio 2\r\n[orange]www.mods.studio[normal]\r\n\r\n"
                             "[green]Cyber Skin[normal]") == "Cyber Skin", "boilerplate and colour tags skipped in names")
    check(description_title("[blue]This mod was created using Mods Studio 2\r\n[orange]www.mods.studio") == "",
          "nothing but boilerplate -> no name from it")
    long_ = description_title('Add animated 3d model of "Tifa" from "Final Fantasy VII" game, She come with 2 pose\r\n'
                              "Expected a bit clipping here and there.")
    check(long_ == 'Add animated 3d model of "Tifa" from "Final Fantasy VII"...',
          f"a long first line is shortened, not skipped for the next one: {long_}")
    acc = ["def/vehicle/truck/daf.xf/accessory/a.sii", "def/vehicle/truck/scania.r/accessory/b.sii"]
    check(content_group(["def/"], acc, game) == ("tuning", ("daf.xf", "scania.r")), "parts: the trucks they are for")

    eng = ["def/vehicle/truck/kraz.255/chassis/c.sii", "def/vehicle/truck/kraz.255/engine/e.sii",
           "def/vehicle/truck/kraz.255/physics/p.sii", "def/vehicle/truck/scania.r/engine/e.sii"]
    check(content_group(["def/"], eng, game)[0] == "tuning",
          "engines for modded trucks (no cabin) -> tuning, not a new truck or physics")
    from fleet_manager.mods import install_time
    f = Path(work) / "new_mod.scs"
    f.write_bytes(b"x")
    check(abs(install_time(f) - __import__("time").time()) < 120 and install_time(Path(work) / "nope") == 0,
          "install date = when the file arrived")

    from fleet_manager import mods as _m
    old_settings = _m.SETTINGS_FILE
    _m.SETTINGS_FILE = Path(work) / "settings.json"
    try:
        check(_m.setting("mods_newest_first", False) is False, "no settings file: the default")
        _m.set_setting("mods_newest_first", True)
        _m.set_setting("other", 1)
        check(_m.setting("mods_newest_first") is True and _m.setting("other") == 1, "settings are remembered")
    finally:
        _m.SETTINGS_FILE = old_settings

    print("  -- mods that replace the same files")
    import zipfile as _zip
    mk_zip = {}
    for name, files in (("a", {"manifest.sii": "A", "def/x.sii": "A's x", "def/same.sii": "same",
                               "automat/00/1.mat": "a"}),
                        ("b", {"manifest.sii": "B", "def/x.sii": "B's x", "def/same.sii": "same",
                               "automat/00/1.mat": "b", "vehicle/y.dds": "b"}),
                        ("c", {"manifest.sii": "C", "vehicle/y.dds": "c"})):
        z = Path(work) / f"clash_{name}.zip"
        with _zip.ZipFile(z, "w") as zf:
            for n, data in files.items():
                zf.writestr(n, data)
        mk_zip[name] = ModInfo(name, z, "Local", name=name.upper())
    cl = _m.find_clashes(["a|A", "b|B", "c|C"], mk_zip)
    check(cl == {("a", "b"): ["def/x.sii"], ("b", "c"): ["vehicle/y.dds"]},
          f"only different copies of the same file count (not manifest, automat/, identical files): {cl}")
    check(_m.clash_winner(["a|A", "b|B"], "b", "a") == "a" and _m.clash_winner(["b|B", "a|A"], "a", "b") == "b",
          "the mod higher in the list wins")
    check(_m.file_kind("def/x.sii") == "settings (def)" and _m.file_kind("sound/a.bank") == "sounds",
          "file kinds")

    print("  -- names from the Steam Workshop (opt-in; Steam faked here)")
    import io
    import json
    import urllib.request
    from fleet_manager import mods
    old_file, old_open = mods.STEAM_FILE, urllib.request.urlopen
    mods.STEAM_FILE = Path(work) / "steam_names.json"
    sent = []

    def fake_open(req, timeout=None):
        sent.append(req.data.decode())
        return io.BytesIO(json.dumps({"response": {"publishedfiledetails": [
            {"publishedfileid": "111", "result": 1, "title": "Real Title", "tags": [{"tag": "Paintjobs"}]},
            {"publishedfileid": "222", "result": 9}]}}).encode())
    try:
        urllib.request.urlopen = fake_open
        ws = {mods.workshop_key(111): ModInfo(mods.workshop_key(111), Path("."), "Workshop", name="Paint job - scs.box"),
              mods.workshop_key(222): ModInfo(mods.workshop_key(222), Path("."), "Workshop", name="Workshop item 222")}
        check(not mods.steam_settings()["on"] and mods.apply_steam_names(ws) == 0, "off by default: nothing used")
        mods.set_steam_lookup(True)
        check(mods.steam_todo(ws) == ["111", "222"], "on: both items still to ask")
        check(mods.fetch_steam_names(mods.steam_todo(ws)) == 1, "one title came back")
        check(len(sent) == 1 and "publishedfileids%5B0%5D=111" in sent[0] and "key" not in sent[0],
              "only the item numbers are sent")
        check(mods.steam_todo(ws) == [], "a removed item is remembered too: each is asked once")
        mods.apply_steam_names(ws)
        a = ws[mods.workshop_key(111)]
        check(a.name == "Real Title" and a.local_name == "Paint job - scs.box" and mods.mod_group(a) == "paint",
              "Steam title shown, the PC's name kept, the tag sorts it")
        mods.set_steam_lookup(False)
        b = ModInfo(a.key, Path("."), "Workshop", name="Paint job - scs.box")
        check(mods.apply_steam_names({b.key: b}) == 0 and b.name == "Paint job - scs.box", "off again: PC names only")
    finally:
        urllib.request.urlopen, mods.STEAM_FILE = old_open, old_file


def test_ets2(work):
    print("\n== ETS2 early-game save (no trucks)")
    slot = copy_slot(ETS2, work)
    s = SaveGame(slot, "ETS2")
    check(s.templates("truck") == [], "no truck templates")
    hq = next(g for g in s.garages() if g.owned)
    check(hq.size_name == "tiny" and hq.player_slot == 0 and hq.free_slots() == [],
          "tiny HQ: the player's seat is never offered")
    check(s.version_warning() is None, f"save version {s.info.get('version')} is known")
    check(s.info.get("dependencies") is not None, f"info.sii read ({len(s.info.get('dependencies', []))} dependencies)")


def test_unlock(work):
    print("\n== unlock dealers + info.sii summary (ETS2 early-game save)")
    from fleet_manager import unlocks
    slot = copy_slot(ETS2, work)
    s = SaveGame(slot, "ETS2")
    check('"truck.eshop"' in s.economy.get_array("screen_access_list"), "online truck dealer starts locked")
    screens, cities = unlocks.unlock_dealers(s)
    check(screens >= 1 and cities > 100, f"{screens} screens unlocked, {cities} dealer cities added")
    check(unlocks.unlock_dealers(s) == (0, 0), "second run changes nothing")
    storage.write_save(s)
    s2 = SaveGame(slot, "ETS2")
    locked = s2.economy.get_array("screen_access_list")
    check(not set(locked) & set(unlocks.DEALER_SCREENS), "no dealer screen left locked after reload")
    check('"screen.bank"' not in locked or '"screen.bank"' in s.economy.get_array("screen_access_list"),
          "other locks untouched")
    info = next(iter(s2.info_doc.units.values()))
    n = len(s2.economy.get_array("unlocked_dealers"))
    check(info.get("info_unlocked_dealers") == str(n), f"info.sii info_unlocked_dealers = {n}")
    check(info.get("info_money_account") == str(s2.money), "info.sii money matches")
    check(s2.info.get("name") == s.info.get("name"), f"save name kept ({s2.info.get('name')})")


def test_unlock_recruit(work):
    print("\n== unlock recruitment agencies (ETS2 early-game save)")
    from fleet_manager import unlocks
    slot = copy_slot(ETS2, work)
    s = SaveGame(slot, "ETS2")
    agencies = unlocks.agency_cities(s)
    check(len(agencies) == 139 and "aberdeen" in agencies, f"{len(agencies)} agency cities known (ETS2 map)")
    locked = s.economy.get_array("screen_access_list")
    check('"screen.recruit"' in locked and not s.economy.get_array("unlocked_recruitments"),
          "driver screens start locked, no agency found")
    screens, added = unlocks.unlock_recruitments(s)
    check(screens == 2 and added == 139, f"{screens} screens unlocked, {added} agencies added")
    check(unlocks.unlock_recruitments(s) == (0, 0), "second run changes nothing")
    check([x for x in locked if x not in unlocks.RECRUIT_SCREENS] == s.economy.get_array("screen_access_list"),
          "other locks untouched")
    storage.write_save(s)
    s2 = SaveGame(slot, "ETS2")
    info = next(iter(s2.info_doc.units.values()))
    check(info.get("info_unlocked_recruitments") == "139", "info.sii info_unlocked_recruitments = 139")
    check(not fleet.validate(s2), "save passes checks")


def test_visit_cities(work):
    print("\n== visit all cities (ETS2 early-game save)")
    from fleet_manager import unlocks
    slot = copy_slot(ETS2, work)
    s = SaveGame(slot, "ETS2")
    total = len(unlocks.all_cities(s))
    check(total > 300, f"{total} cities on the map")
    added = unlocks.visit_all_cities(s)
    check(added == total - 1, f"{added} added (kiel was already visited)")
    check(unlocks.visit_all_cities(s) == 0, "second run changes nothing")
    storage.write_save(s)
    s2 = SaveGame(slot, "ETS2")
    vc, cnt = s2.economy.get_array("visited_cities"), s2.economy.get_array("visited_cities_count")
    check(len(vc) == total and len(cnt) == total and len(set(vc)) == total, "lists match, no duplicates")
    info = next(iter(s2.info_doc.units.values()))
    check(info.get("info_visited_cities") == str(total), f"info.sii info_visited_cities = {total}")


def test_charge(work):
    print("\n== charge mode (ATS small save)")
    slot = copy_slot(ATS_SMALL, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    tpl = s.templates("truck")[0]
    unowned = [g for g in s.garages() if not g.owned and not g.vehicles][:2]
    order = fleet.plan_trucks(s, tpl.unit, [g.name for g in unowned], 3, buy_upgrade=True)
    check(order.garage_cost == 2 * (fleet.GARAGE_BUY_PRICE + fleet.GARAGE_UPGRADE_PRICE),
          f"2 bought garages cost {order.garage_cost:,}")
    check(order.grand_total == 3 * tpl.price + order.garage_cost, f"total {order.grand_total:,}")
    # too little money: refused, nothing changes
    s.bank.set("money_account", str(order.grand_total - 1))
    text_before = s.doc.text()
    check(fleet.shortfall_money(s, order) == 1, "1 short")
    try:
        fleet.apply(s, order, charge=True)
        check(False, "order you can't pay is refused")
    except ValueError:
        check(s.doc.text() == text_before, "order you can't pay is refused, save untouched")
    # enough money: paid
    s.bank.set("money_account", str(order.grand_total + 5000))
    fleet.apply(s, order, charge=True)
    check(s.money == 5000, f"bank left with 5,000 (got {s.money:,})")
    # free mode leaves the bank alone
    o2 = fleet.plan_trucks(s, tpl.unit, [unowned[0].name], 1)
    fleet.apply(s, o2)
    check(s.money == 5000, "Free mode: bank unchanged")
    check(not [p for p in fleet.validate(s) if p not in base], "no new validation problems")
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")
    info = next(iter(s2.info_doc.units.values()))
    check(s2.money == 5000 and info.get("info_money_account") == "5000", "bank and info.sii saved")


def test_loans(work):
    print("\n== bank loans (ATS small save)")
    from fleet_manager import bank
    slot = copy_slot(ATS_SMALL, work)
    s = SaveGame(slot, "ATS")
    s.bank.set("loan_limit", "500000")
    check(bank.plan_loans(s, 30000) == [(50000, 0.20, 6)], "30k short -> one 50k loan")
    check([o[0] for o in bank.plan_loans(s, 450000)] == [400000, 50000], "450k short -> 400k + 50k")
    check(bank.plan_loans(s, 600000) is None, "over the 500k limit -> refused")
    tpl = s.templates("truck")[0]
    owned = [g for g in s.garages() if g.owned and g.free_slots()]
    order = fleet.plan_trucks(s, tpl.unit, [owned[0].name], 1)
    s.bank.set("money_account", str(order.grand_total - 7000))
    loans = bank.plan_loans(s, fleet.shortfall_money(s, order))
    check(loans == [(10000, 0.23, 4)], f"7k short -> 10k loan ({loans})")
    bank.take_loans(s, loans)
    fleet.apply(s, order, charge=True)
    check(s.money == 3000, f"bank left with 3,000 (got {s.money:,})")
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")
    ls = bank.loans(s2)
    check(len(ls) == 1 and bank.owed(s2) == 10000, "loan saved, 10,000 owed")
    u = ls[0]
    # the shape of a loan taken in-game (ATS whitevamp47, save "10k-bank-loan-test-save")
    check([k for k, _ in u.fields] == ["amount", "original_amount", "time_stamp", "interest_rate", "duration"]
          and u.get("interest_rate") == "&3e6b851f" and u.get("duration") == "4"
          and u.get("time_stamp") == s2.game_time, f"same fields as the game's own loan: {u.fields}")
    check(bank.loan_room(s2) == 490000, "490,000 left to borrow")
    info = next(iter(s2.info_doc.units.values()))
    check(info.get("info_money_account") == "3000", "info.sii money matches")


def test_bank_locked(work):
    print("\n== loan on a new profile with the bank locked (ETS2 early-game save)")
    from fleet_manager import bank
    slot = copy_slot(ETS2, work)
    s = SaveGame(slot, "ETS2")
    check(not bank.is_open(s) and s.bank.get("loan_limit") == "0", "bank starts locked, limit 0")
    check(bank.loan_room(s) == 500000, "it can still lend 500,000 (opened with the loan)")
    m = s.money
    bank.take_loans(s, bank.plan_loans(s, 5000))
    storage.write_save(s)
    s2 = SaveGame(slot, "ETS2")
    locked = s2.economy.get_array("screen_access_list")
    check(bank.BANK_SCREEN not in locked and s2.bank.get("app_enabled") == "true"
          and s2.bank.get("loan_limit") == "500000", "bank screen unlocked, app on, limit 500,000")
    check(len(locked) == len(s.economy.get_array("screen_access_list")) and bank.owed(s2) == 10000
          and s2.money == m + 10000, "only the bank screen changed; 10k loan, money +10,000")
    u = bank.loans(s2)[0]
    check(u.get("duration") == "5", "ETS2 loan length 5 weeks")
    check(not bank.open_bank(s2), "opening again changes nothing")


def test_stock_truck_price(work):
    print("\n== price of a truck bought as-is (all refunds 0 in the save)")
    slot = copy_slot(ROOT / "test_saves" / "ets2_stock_truck", work)
    s = SaveGame(slot, "ETS2")
    t = s.templates("truck")[0]
    price, from_defs, unknown = s.price_detail(t.unit)
    check(price == 118270, f"volvo.fh_2021 stock = 118,270 like the game's 'Original price' (got {price:,})")
    check(from_defs > 0 and not unknown, f"{from_defs} parts priced from the game data, none unknown")
    s.bank.set("money_account", "1000000")
    hq = [g.name for g in s.garages() if g.owned]
    order = fleet.plan_trucks(s, t.unit, hq, 1)
    if order.count:
        fleet.apply(s, order, charge=True)
        check(s.money == 1000000 - 118270, "Charge mode takes 118,270")


def test_used(work):
    for src, game in ((ATS_SMALL, "ATS"), (ETS2, "ETS2")):
        print(f"\n== used trucks ({game} {src.name})")
        (work / game).mkdir()
        slot = copy_slot(src, work / game)
        s = SaveGame(slot, game)
        base = fleet.validate(s)
        offers = fleet.used_offers(s)
        check(len(offers) > 5, f"{len(offers)} offers on the market")
        check(all(o.sell == fleet.sell_value(s, o.truck) > 0 for o in offers), "each offer shows what it sells for")
        check(all(o.stars == fleet.condition_stars(s, o.truck) for o in offers), "each offer shows its stars")
        check(all(o.restore == fleet.restore_price(s, o.truck) > o.new_price for o in offers),
              "each offer shows its Total Restore price (parts x 1.1 + 1,000 each: more than new)")
        # the stars rule, from the 32 test trucks checked in game (2026-12-08)
        for km, worn, want in ((0, 0.08, 5), (0, 0.10, 4), (0, 0.30, 2), (0, 0.75, 1), (400_000, 0, 5),
                               (500_000, 0, 4), (1_250_000, 0, 3), (300_000, 0.08, 4), (0, 0.09, 5)):
            check(fleet.stars_for(km, worn) == want, f"{km:,} km, {worn:.0%} worn-in -> {want} stars")
        o0 = offers[0]
        v = s.doc[o0.truck]
        kept = list(v.fields)
        for part in fleet.STAR_PARTS["vehicle"]:
            k = part + "_unfixable"
            if v.get_array(k):
                v.set_array(k, ["0"] * len(v.get_array(k)))
            else:
                v.set(k, "0")
        v.set("odometer", "0"); v.set("integrity_odometer", "0")
        v.set("engine_wear_unfixable", "&" + __import__("struct").pack(">f", 0.45).hex())  # one part only
        v.set("cabin_wear", "&3f000000")  # repairable 50%: doesn't count
        check(fleet.condition_stars(s, o0.truck) == 5, "one part at 45% and repairable wear -> still 5 stars")
        v.fields[:] = kept
        o = offers[0]
        src_truck = s.doc[o.truck]
        garages = [g.name for g in s.garages() if not g.owned][:1]
        # as it is
        n_units = len(s.doc.units)
        s.bank.set("money_account", "10000000")
        order = fleet.plan_used(s, o.offer, garages, 2, buy_upgrade=True, as_new=False)
        check(order.unit_price == o.price and order.count == 2, f"2 at the used price {o.price:,}")
        made = fleet.apply(s, order, charge=True)
        check(s.money == 10000000 - order.grand_total, "charged used price + garage")
        for m in made:
            u = s.doc[m]
            check(u.get("odometer") == src_truck.get("odometer")
                  and u.get("engine_wear_unfixable") == src_truck.get("engine_wear_unfixable"),
                  f"{m}: km {u.get('odometer')} and worn-in wear kept")
            check(u.get("purchase_time") == s.game_time, f"{m}: bought now")
            plate = u.get("license_plate").strip('"')
            check(plate.split("|")[0] != "", f"{m}: has a plate {plate[-30:]}")
        check(o.offer not in s.doc and o.truck not in s.doc
              and o.offer not in s.doc[s.economy.get("used_vehicle_assortment")].get_array("trucks"),
              "offer and its truck removed from the market")
        new = [p for p in fleet.validate(s) if p not in base]
        check(not new, f"no new validation problems {new[:3]}")
        # sell value of a used truck: the rule checked in game on 4 ETS2 dealer trucks
        u = s.doc[made[0]]
        import math
        left = 1 - int(u.get("odometer")) / fleet.TRAILER_KM_LIMIT
        base_ = sum(math.ceil(fleet._part_price(s, a) * left - 1e-6) for a in u.get_array("accessories")
                    if s.doc[a].type != fleet.PAINT_TYPE)  # each part rounded up, as the game does
        worn = sum(fleet._part_price(s, a) * fleet._wear_of(u, f + "_unfixable")
                   for a in u.get_array("accessories")
                   for f, folder in fleet.WEAR_PARTS["vehicle"].items()
                   if folder in s.doc[a].get("data_path", ""))
        want = round(base_ - 2 * worn)
        check(worn > 0 and fleet.sell_value(s, made[0]) == want,
              f"used truck sells for parts - paint, less km and 2 x worn-in wear ({want:,})")
        # as new
        o2 = fleet.used_offers(s)[0]
        order = fleet.plan_used(s, o2.offer, garages, 1, buy_upgrade=True, as_new=True)
        check(order.unit_price == o2.new_price, f"as new costs the new price {o2.new_price:,}")
        m = fleet.apply(s, order)[0]
        u = s.doc[m]
        check(u.get("odometer") == "0" and u.get("engine_wear_unfixable") == "0", "as new: 0 km, no wear")
        check(o2.offer in s.doc, "as new: offer stays on the market")
        storage.write_save(s)
        s2 = SaveGame(slot, game)
        check(not [p for p in fleet.validate(s2) if p not in base], "written save reloads and passes checks")
        check(len(fleet.used_offers(s2)) == len(offers) - 1, "market has one offer less")


def test_used_trailers(work):
    print("\n== used trailers + trailer value (ATS fleet save)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    t = s.templates("trailer")[0].unit
    paint = sum(fleet._part_price(s, a) for u in fleet._trailer_chain(s, t)
                for a in s.doc[u].get_array("accessories") if s.doc[a].type == fleet.PAINT_TYPE)
    new_value = s.price(t) - paint
    check(fleet.trailer_value(s, t, 0, 0, 0) == new_value, f"new trailer sells for its parts minus paint {new_value:,}")
    n_parts = sum(1 for u in fleet._trailer_chain(s, t) for a in s.doc[u].get_array("accessories")
                  if s.doc[a].type != fleet.PAINT_TYPE)
    v150 = fleet.trailer_value(s, t, 150000, 0, 0)
    check(0 <= v150 - new_value * 0.88 <= n_parts, "150,000 km: -12% (each part rounded up)")
    check(fleet.trailer_value(s, t, 0, 0.1, 0) == fleet.trailer_value(s, t, 0, 0, 0.2),
          "10% worn-in costs the same as 20% repairable (2x)")
    check(fleet.restore_price(s, t) > s.price(t), "Total Restore costs more than the trailer new")
    offers = fleet.used_trailer_offers(s)
    kinds = len(fleet.one_of_each(s, s.templates("trailer")))
    check(len(offers) == 3 * kinds, f"{len(offers)} offers = 3 for each of {kinds} kinds")
    check(all(0 < o.worn <= 0.15 and o.price < o.new_price for o in offers), "wear 0-15%, cheaper than new")
    check([o.offer for o in fleet.used_trailer_offers(s)] == [o.offer for o in offers]
          and [o.km for o in fleet.used_trailer_offers(s)] == [o.km for o in offers], "same offers all game day")
    o = max(offers, key=lambda x: x.km)
    owned = [g.name for g in s.garages() if g.owned][:2]
    s.bank.set("money_account", "10000000")
    n_before = len(s.player.get_array("trailers"))
    order = fleet.plan_used_trailer(s, o.offer, owned, 2, outside_region=True)
    check(order.count == 4 and order.unit_price == o.price, f"4 copies at the used price {o.price:,}")
    made = fleet.apply(s, order, charge=True)
    check(s.money == 10000000 - 4 * o.price, "charged 4 x the used price")
    check(len(s.player.get_array("trailers")) == n_before + 4, "4 trailers added to the fleet")
    for m in made[:1]:
        u = s.doc[m]
        axles = int(fleet._hexf(s.doc[u.get("trailer_definition")].get("axles")))
        check(u.get("odometer") == str(o.km) and u.get("integrity_odometer") == str(o.km), f"km {o.km:,} set")
        check(abs(fleet._hexf(u.get("chassis_wear_unfixable")) - o.worn) < 1e-6
              and fleet._hexf(u.get("chassis_wear")) == 0, "worn-in wear set, no repairable damage")
        check(len(u.get_array("wheels_wear_unfixable")) == axles, f"wheel wear: one value per axle ({axles})")
        check(fleet.sell_value(s, m) == o.price, "sells back for what it cost")
    check(fleet.used_trailer_offers(s)[0].offer == offers[0].offer, "the offer stays after buying")
    sell = fleet.plan_sell(s, "trailer", made[:1])
    check(sell.units[0][1] == o.price, "Sell tab values it with the game's rule")
    check(not [p for p in fleet.validate(s) if p not in base], "no new validation problems")
    storage.write_save(s)
    s2 = SaveGame(slot, "ATS")
    check(s2.doc[made[0]].get("odometer") == str(o.km), "written save keeps the km")
    check(not [p for p in fleet.validate(s2) if p not in base], "written save reloads and passes checks")


def test_parts_map(work):
    print("\n== parts map (which part fits which)")
    from fleet_manager.savegame import compat
    for game in ("ATS", "ETS2"):
        m = compat(game)
        check(len(m["parts"]) > 10000 and m["vehicles"], f"{game} map: {len(m['parts']):,} parts, {len(m['vehicles'])} vehicles")
    tail = lambda p: p.rsplit("/", 1)[-1]  # noqa: E731
    for src in (ATS_FLEET, ATS_SMALL):
        s = SaveGame(src, "ATS")
        trucks = [u.name for u in s.doc.of_type("vehicle")]
        bad = [t for t in trucks if fleet.check_truck(s, t)]
        check(not bad, f"{src.name}: all {len(trucks)} trucks pass the game's rules")
    s = SaveGame(ATS_SMALL, "ATS")
    truck = next(u.name for u in s.doc.of_type("vehicle")
                 if len(fleet.part_choices(s, u.name, next(p for p in fleet.truck_part_paths(s, u.name) if "/cabin/" in p), strict=False)) > 1)
    parts = fleet.truck_part_paths(s, truck)
    cab = next(p for p in parts if "/cabin/" in p)
    chs = next(p for p in parts if "/chassis/" in p)
    eng = next(p for p in parts if "/engine/" in p)
    engines = fleet.part_choices(s, truck, eng)
    check(eng in engines and len(engines) > 1 and all("/engine/" in p for p in engines),
          f"engine choices: {len(engines)} ({tail(eng)} included; a mod engine gets the game's list)")
    tyre = next(p for p in parts if "/f_tire/" in p)
    check(len(fleet.part_choices(s, truck, tyre)) > 3, "tyres: the shared ones are offered")
    for c in fleet.part_choices(s, truck, chs):
        check(not fleet.swap_breaks(s, truck, chs, c), f"chassis {tail(c)} keeps every part fitting")
    loose = fleet.part_choices(s, truck, cab, strict=False)
    check(cab in loose and len(loose) > 1, f"cabins this chassis takes: {[tail(c) for c in loose]}")
    others = [p for p in parts if p != chs]
    wrong = next((c for c in fleet._groups("ATS")[fleet.part_group(chs)]
                  if "/chassis/" in c and fleet.part_problems("ATS", cab, others + [c])), None)
    check(wrong is not None and cab in fleet.swap_breaks(s, truck, chs, wrong),
          f"chassis {tail(wrong or '')} would leave the cabin unfitted, and swap_breaks says so")
    for src, g in ((ATS_FLEET, "ATS"), (ATS_SMALL, "ATS")):
        sv = SaveGame(src, g)
        owned = fleet.save_dlcs(sv)
        dlcs = {fleet.part_dlc(g, p) for u in list(sv.doc.of_type("vehicle")) + list(sv.doc.of_type("trailer"))
                for p in fleet.truck_part_paths(sv, u.name)} - {""}
        check(dlcs and dlcs <= owned, f"{src.name}: parts on its trucks/trailers come from {len(dlcs)} DLCs, all listed in the save")
    check(not any(fleet.part_dlc("ATS", p) not in owned for p in engines if fleet.part_dlc("ATS", p)),
          "choices never offer a DLC the save doesn't have")


def test_swap(work):
    print("\n== bulk part swap")
    from fleet_manager.savegame import compat
    slot = copy_slot(ATS_SMALL, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    ov = compat("ATS")["overrides"]
    trucks = [t for t in s.player.get_array("trucks") if t in s.doc]
    # a truck whose engine brings a badge, and another engine that brings one too (any truck in
    # the save - the dealers' used offers have them; the owned VNL 2025s don't)
    pick = None
    for t in [u.name for u in s.doc.of_type("vehicle")]:
        eng = next((p for p in fleet.truck_part_paths(s, t) if "/engine/" in p and p in ov), None)
        if eng:
            other = next((p for p, _ in fleet.swap_options(s, [t], "engine") if p != eng and p in ov), None)
            if other:
                pick = (t, eng, other)
                break
    check(pick is not None, "found a truck with a badge-bringing engine and another one to swap to")
    t, eng, new = pick
    o = fleet.plan_swap(s, [t], "engine", new)
    check(o.count == 1 and not o.skipped, f"engine swap planned: {eng.rsplit('/', 1)[-1]} -> {new.rsplit('/', 1)[-1]}")
    check(set(o.changes[t].values()) == {new} | set(ov[new]), "the new engine's badge comes with it")
    want = sum(fleet.part_price("ATS", p) - fleet.swap_refund(s, a) for a, p in o.changes[t].items())
    check(o.total == want, f"cost = new prices - the old ones (ATS shop pays back 100%) ({o.total:,})")
    # the refunds the game's shops showed (user, 2026-12-07)
    check(round(37950 * fleet.swap_share("ATS")) == 37950 and round(8750 * fleet.swap_share("ATS")) == 8750,
          "ATS shop pays back the whole old engine / gearbox price")
    check(round(17040 * fleet.swap_share("ETS2")) == 10224 and round(16000 * fleet.swap_share("ETS2")) == 9600,
          "ETS2 shop pays back 60% (engine 10,224, gearbox 9,600)")
    check(fleet.plan_swap(s, [t], "engine", eng).skipped == [(t, "already has it")], "same part: 'already has it'")
    money0 = s.money
    fleet.apply_swap(s, o, charge=True)
    check(s.money == money0 - o.total, f"Charge mode: bank moves by the order total ({o.total:,})")
    paths = fleet.truck_part_paths(s, t)
    check(new in paths and eng not in paths and all(b in paths for b in ov[new]), "engine and badge swapped")
    check(not fleet.check_truck(s, t), "the truck still follows the game's rules")
    back = fleet.plan_swap(s, [t], "engine", eng)
    check(back.count == 1 and set(back.changes[t].values()) == {eng} | set(ov[eng]),
          "and back again, with the old badge")
    other_model = next((x for x in trucks if fleet.part_group(next(p for p in fleet.truck_part_paths(s, x) if '/engine/' in p))
                        != fleet.part_group(new)), None)
    if other_model:
        why = dict(fleet.plan_swap(s, [other_model], "engine", new).skipped)
        check(why.get(other_model) == "a different truck model", "another truck model is left alone")
    tyres = fleet.swap_options(s, trucks, "f_tire")
    check(len(tyres) > 3, f"front tyres: {len(tyres)} options for {len(trucks)} trucks")
    owned = fleet.save_dlcs(s)
    paint = fleet.swap_options(s, trucks, "paint_job")
    check(all(not fleet.part_dlc("ATS", p) or fleet.part_dlc("ATS", p) in owned for p, _ in paint),
          f"paint jobs: {len(paint)} options, none from a DLC the save lacks")
    check(not any(p in fleet._rewards("ATS") for p, _ in paint), "academy-reward paint jobs are not offered")
    pj = next(p for p, n in paint if p in compat("ATS")["paint"] and n == max(x for _, x in paint))
    po = fleet.plan_swap(s, trucks, "paint_job", pj)
    check(po.total == po.count * fleet.part_price("ATS", pj),
          f"paint: full price, nothing back for the old paint ({po.count} x {fleet.part_price('ATS', pj):,})")
    fleet.apply_swap(s, po, charge=False)
    u = next(a for a in s.doc[po.trucks[0][0]].get_array("accessories") if s.doc[a].type == fleet.PAINT_TYPE)
    want = fleet._save_vector(compat("ATS")["paint"][pj].get("mask_r_color", "(0, 0, 0)"))
    check("mask_r_color" not in compat("ATS")["paint"][pj] or s.doc[u].get("mask_r_color") == want,
          f"paint job {fleet.part_name('ATS', pj)} on {po.count} trucks, with its own colours")
    # wheel parts per axle: a truck with two rear axles, swap only the second one
    two = next((x for x in [u.name for u in s.doc.of_type("vehicle")]
                if len(fleet.truck_slots(s, x).get("r_tire", [])) == 2), None)
    check(two is not None and fleet.wheel_axles(s, [two], "r_tire") == ["0", "2"],
          "a truck with two rear axles: wheel units at offsets 0 and 2")
    tyre = next(p for p, _ in fleet.swap_options(s, [two], "r_tire", "2")
                if p not in fleet.truck_part_paths(s, two))
    one = fleet.plan_swap(s, [two], "r_tire", tyre, "2")
    both = fleet.plan_swap(s, [two], "r_tire", tyre)
    check([s.doc[a].get("offset") for a in one.changes[two]] == ["2"] and len(both.changes[two]) == 2,
          "axle '2' changes only that axle's tyre; no axle = both")
    if len({s.doc[a].get("data_path") for a in fleet.truck_slots(s, two)["r_tire"]}) == 1:  # same tyre on both
        check(both.total == 2 * one.total, f"each axle is charged on its own ({one.total:,} for one, {both.total:,} for both)")
    names = fleet.axle_names(s, [two], "r_tire")
    check(names.get("2", "").startswith("Rear axle 2"), f"axle names: {list(names.values())}")
    check(fleet.plan_swap(s, [two], "engine", tyre, "2").axle is None, "the axle choice is ignored for non-wheel parts")
    storage.write_save(s)
    r = SaveGame(slot, "ATS")
    check(new in fleet.truck_part_paths(r, t) and not [p for p in fleet.validate(r) if p not in base],
          "written save reloads with the new parts and passes checks")


def test_trailer_swap(work):
    print("\n== trailer part swap (doubles / triples change on every coupled unit)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    trs = [t for t in s.player.get_array("trailers") if t in s.doc]
    check([k for k, _ in fleet.swap_slots("trailer")][:3] == ["paint_job", "body", "r_tire"], "trailer slots: paint job, body, tyres, ...")
    sets = [t for t in trs if len(fleet.vehicle_units(s, t)) >= 3]
    t = sets[0]
    units = fleet.vehicle_units(s, t)
    paint = [a for u in units for a in fleet._unit_slots(s, u)["paint_job"]]
    check(len(fleet.truck_slots(s, t)["paint_job"]) == len(units) == len(paint),
          f"a {len(units)}-trailer set: one paint job per coupled trailer")
    opts = fleet.swap_options(s, [t], "paint_job")
    cur = {s.doc[a].get("data_path").strip('"') for a in paint}
    new = next(p for p, _ in opts if p not in cur and fleet.part_price("ATS", p))
    o = fleet.plan_swap(s, [t], "paint_job", new)
    check(o.count == 1 and len(o.changes[t]) == len(units), "a repaint changes every trailer of the set")
    check(o.total == len(units) * fleet.part_price("ATS", new), "paint: full price per trailer, nothing back")
    other = next(x for x in trs if part_model(s, x) != part_model(s, t))
    o2 = fleet.plan_swap(s, [t, other], "paint_job", new)
    check(o2.skipped == [(other, "a different trailer model")], "another trailer model's paint is skipped")
    fleet.apply_swap(s, o)
    check(fleet.plan_swap(s, [t], "paint_job", new).skipped == [(t, "already has it")], "applied: 'already has it'")
    # tyres on axle 2 only (sets: axle 2 of each coupled trailer that has one)
    axles = fleet.axle_names(s, [t], "r_tire")
    check(axles.get("0", "").startswith("Axle 1"), f"trailer axles are named Axle 1, 2, ...: {list(axles.values())}")
    two = [a for u in units for a in fleet._unit_slots(s, u, "2").get("r_tire", [])]
    tyre = next(p for p, _ in fleet.swap_options(s, [t], "r_tire", "2")
                if p not in {s.doc[a].get("data_path").strip('"') for a in two})
    o = fleet.plan_swap(s, [t], "r_tire", tyre, "2")
    check(set(o.changes[t]) == set(two), f"axle 2 tyres only, on every trailer that has one ({len(two)} units)")
    want = sum(fleet.part_price("ATS", tyre) - fleet.swap_refund(s, a) for a in two)
    check(o.total == want, f"tyres: new price - the old (100% back in ATS) ({o.total:,})")
    # one trailer of the set only ('Which trailer' box): its axle 1, nothing on the others
    names = fleet.unit_names(s, [t])
    check([i for i, _ in names] == list(range(len(units))) and names[0][1] == "Trailer 1",
          f"set units named front to back: {[n for _, n in names]}")
    last = len(units) - 1
    one = fleet.plan_swap(s, [t], "r_tire", tyre, "0", last)
    mine = set(fleet._unit_slots(s, units[last], "0")["r_tire"])
    check(one.which == last and set(one.changes[t]) == mine, "which=last: only the last trailer's axle 1")
    check(fleet.plan_swap(s, [t], "r_tire", tyre, "0", 9).skipped[0][1].startswith("has no unit 10"),
          "a unit the set doesn't have is skipped")
    money0 = s.money
    fleet.apply_swap(s, o, charge=True)
    check(s.money == money0 - o.total, "Charge mode takes the total from the bank")
    storage.write_save(s)
    r = SaveGame(slot, "ATS")
    check(all(r.doc[a].get("data_path").strip('"') == tyre for a in two)
          and all(r.doc[a].get("data_path").strip('"') == new for a in paint), "written save keeps the new paint and tyres")
    check(not any(fleet.check_truck(r, u) for x in trs for u in fleet.vehicle_units(r, x))
          and not [p for p in fleet.validate(r) if p not in base], "every trailer still passes the game's rules")


def test_trailer_region(work):
    print("\n== trailer sets only in the countries / states the game allows (country_validity[])")
    s = SaveGame(ATS_FLEET, "ATS")  # read only
    trs = [t for t in s.player.get_array("trailers") if t in s.doc]
    t = next((t for t in trs if fleet.trailer_countries(s, t)), None)
    check(t is not None, f"a set with a country list: {fleet.trailer_countries(s, t)[:4]}")
    ok = fleet.trailer_countries(s, t)
    owned = [g.name for g in s.garages() if g.owned]
    inside = [g for g in owned if fleet.garage_country("ATS", g) in ok]
    outside = [g for g in owned if fleet.garage_country("ATS", g) and fleet.garage_country("ATS", g) not in ok]
    check(fleet.garage_country("ATS", "garage.aberdeen_sd") == "south_dakota", "garage -> state from the city files")
    o = fleet.plan_trailers(s, t, inside + outside, 1)
    check(sorted(o.placements) == sorted(inside) and [g for g, _ in o.region_skipped] == outside,
          f"left out of {len(outside)} garages outside its states, placed in {len(inside)}")
    o = fleet.plan_trailers(s, t, inside + outside, 1, outside_region=True)
    check(len(o.placements) == len(inside + outside) and len(o.region_outside) == len(outside),
          "override: placed everywhere, the outside ones listed")
    single = next((x for x in trs if not fleet.trailer_countries(s, x)), None)
    if single:
        check(not fleet.plan_trailers(s, single, owned, 1).region_skipped, "a trailer with no list goes anywhere")
    check(fleet.region_problem(s, [t], "garage.not_a_city") == "", "a city the map doesn't know isn't judged")


def test_trailer_body(work):
    print("\n== trailer body swaps (the game's trailer configurator: body sets per chassis layout)")
    slot = copy_slot(ATS_FLEET, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    trs = [t for t in s.player.get_array("trailers") if t in s.doc]
    box = [t for t in trs if fleet.trailer_model(s, t) == "scs.box"]
    t = next(t for t in box if len(fleet.vehicle_units(s, t)) >= 3)
    model, conf = fleet.trailer_config(s, t)
    check(model == "scs.box" and conf, f"a box triple's chassis layout is found: {conf}")
    opts = fleet.body_options(s, box)
    now = fleet._def_source(s, t).rsplit(".", 1)[-1]
    check(opts.get(f"scs.box|{now}", {}).get("now"), f"its body set now ({now}) is listed as fitted")
    key = next(k for k in opts if k != f"scs.box|{now}" and k.endswith(("dryvan", "curtain", "insulated")))
    o = fleet.plan_body_swap(s, trs, key)
    check(t in o.changes and all(why == "a different trailer model" or why == "already has it"
                                 or "chassis" in why for _, why in o.skipped),
          f"{fleet.body_set_name('ATS', key)}: {o.count} box sets, other models skipped")
    units = fleet.vehicle_units(s, t)
    want = {p for u in units for p in fleet.truck_part_paths(s, u) if fleet.part_slot(p) == "body"}
    old_def = s.doc[t].get("trailer_definition")
    shared = sum(1 for x in trs if s.doc[x].get("trailer_definition") == old_def)
    money0 = s.money
    fleet.apply_swap(s, o, charge=True)
    check(s.money == money0 - o.total, f"Charge mode: bank moves by the total ({o.total:,})")
    sid = key.split("|")[1]
    check(fleet._def_source(s, t).endswith("." + sid), f"the set's trailer definition is now {fleet._def_source(s, t)}")
    d = fleet._trailer_def(s, t)
    check(d.get("body_type") == compat_def("ATS", fleet._def_source(s, t))["body_type"], "body type from the game's def")
    owned = set(s.player.get_array("trailer_defs"))
    check(d.name in owned and all(u.name in owned for u in s.doc.of_type("trailer_def")),
          "the player owns the new definition (player.trailer_defs - else the game refuses the save)")
    still = any(s.doc[x].get("trailer_definition") == old_def for x in trs)
    check((old_def in s.doc and old_def in s.player.get_array("trailer_defs")) if still
          else (old_def not in s.doc and old_def not in s.player.get_array("trailer_defs")),
          f"the old shared definition ({shared} sets) " + ("stays - still in use" if still else "goes - nothing uses it"))
    got = {p for u in units for p in fleet.truck_part_paths(s, u) if fleet.part_slot(p) == "body"}
    check(got and got != want, f"bodies changed: {sorted(x.rsplit('/', 1)[-1] for x in got)}")
    check(not any(fleet.check_truck(s, u) for x in o.changes for u in fleet.vehicle_units(s, x)),
          "every changed set passes the game's rules (extras swapped / taken off)")
    check(fleet.plan_body_swap(s, [t], key).skipped == [(t, "already has it")], "applied: 'already has it'")
    storage.write_save(s)
    r = SaveGame(slot, "ATS")
    check(fleet._def_source(r, t).endswith("." + sid) and not [p for p in fleet.validate(r) if p not in base],
          "written save keeps the new body and still validates")
    # back again: the original body set
    o2 = fleet.plan_body_swap(r, [t], f"scs.box|{now}")
    fleet.apply_swap(r, o2)
    check(fleet._def_source(r, t).endswith("." + now) and not fleet.check_truck(r, t), f"and back to {now}")


def compat_def(game, def_id):
    from fleet_manager.savegame import compat
    return compat(game)["trailer_defs"][def_id]


def part_model(s, trailer):
    return next(fleet.part_group(p)[0] for p in fleet.truck_part_paths(s, trailer) if p.endswith("/data.sii"))


def test_cab_swap(work):
    print("\n== cabin / chassis swaps (ATS testing001: base trucks and the game's own cab-swapped ones)")
    slot = copy_slot(ROOT / "test_saves" / "ats_cab_swap", work)
    s = SaveGame(slot, "ATS")
    d = s.doc

    def parts(t):
        return Counter((d[a].get("data_path", "").strip('"'), d[a].get("offset") or "")
                       for a in d[t].get_array("accessories"))

    cases = (("_nameless.2a1.1617.1af8", "cabin", "_nameless.2a1.1617.1f78"),   # T680 day -> 76" sleeper
             ("_nameless.2a0.ef44.dc78", "cabin", "_nameless.29d.d6f3.53a8"),   # W900 day -> 86" studio
             ("_nameless.29d.d6f3.53a8", "chassis", "_nameless.29d.d6f3.8528"))  # W900 6x2 -> 8x6 (+1 axle)
    want = {src: parts(dst) for src, _, dst in cases}
    for src, slot_, dst in cases:
        new = next(p for p in fleet.truck_part_paths(s, dst) if fleet.part_slot(p) == slot_)
        o = fleet.plan_swap(s, [src], slot_, new)
        check(o.count == 1, f"{slot_} -> {new.rsplit('/', 1)[-1]}: planned ({o.skipped})")
        fleet.apply_swap(s, o)
        check(parts(src) == want[src], f"{slot_} -> {new.rsplit('/', 1)[-1]}: same parts as the game's "
                                       f"(app only {sorted(parts(src) - want[src])}, game only {sorted(want[src] - parts(src))})")
    names = [p for p, _ in fleet.swap_options(s, [t for t in s.player.get_array("trucks") if t in d], "cabin")]
    check(any(p.endswith("t680_2022/cabin/s52m.sii") for p in names), "cabin list offers the T680 52\" sleeper")
    o = fleet.plan_swap(s, ["_nameless.2a1.1617.1af8"], "cabin", "/def/vehicle/truck/volvo.vnl2025/cabin/74h.sii")
    check(o.skipped == [("_nameless.2a1.1617.1af8", "a different truck model")], "another model's cabin is refused")
    storage.write_save(s)
    r = SaveGame(slot, "ATS")
    check(all(not fleet.check_truck(r, t) for t in r.player.get_array("trucks") if t in r.doc),
          "written and read back: no part breaks the game's rules")


def test_motor_swap(work):
    print("\n== swap parts on cars (ATS) and buses (ETS2)")
    work = Path(work) / "motor_swap"
    work.mkdir()
    # ATS Mustang 67 rims, front axle: F70x14 Steel $600 -> Wired $1,500 = "Refunds -600, Total 900" in game
    s = SaveGame(copy_slot(ROOT / "test_saves" / "ats_cars", work), "ATS")
    cars = [u for u, _ in fleet.owned_motors(s)]
    slots = dict(fleet.motor_swap_slots(s, cars))
    check(slots.get("p_disc", "").startswith("Rims (Ford Mustang") and slots.get("x_tire", "").startswith("Tyres ("),
          "car wheel slots per wheel letter, named with their models when they differ")
    check("cabin" not in slots and "chassis" not in slots, "no cabin / chassis swaps for cars")
    mustang = next(u for u in cars if "Mustang" in fleet.truck_name(s, u))
    check(fleet.axle_names(s, [mustang], "p_disc") == {"0": "Front axle", "2": "Rear axle"}, "car axles: front / rear")
    wire = "/def/vehicle/p_disc/mustang67_f70x14_wire.sii"
    check(wire in [p for p, _ in fleet.swap_options(s, cars, "p_disc")], "the Mustang's rim choices come from the parts map")
    o = fleet.plan_swap(s, cars, "p_disc", wire, axle="0")
    check(o.count == 1 and o.total == 900, f"front rims cost what the game charged (900, got {o.total:,})")
    money0 = s.money
    fleet.apply_swap(s, o, charge=True)
    check(money0 - s.money == 900, "Charge mode takes 900")
    paths = fleet.truck_part_paths(s, mustang)
    check(paths.count(wire) == 1 and paths.count("/def/vehicle/p_disc/mustang67_f70x14_steel.sii") == 1,
          "only the front axle changed")
    o = fleet.plan_swap(s, cars, "interior", "/def/vehicle/car/ford.mustang_67/interior/deluxe_black.sii")
    check(o.count == 0 and any("different car model" in r for _, r in o.skipped) and
          any(r == "already has it" for _, r in o.skipped), "other models are left as they are")
    check(fleet.validate(s) == [], "ATS: validate passes")
    # ETS2 buses: gearbox at 60% back, drive axle tyres on all 3
    slot = copy_slot(ROOT / "test_saves" / "ets2_buses", work)
    s = SaveGame(slot, "ETS2")
    buses = [u for u, _ in fleet.owned_motors(s)]
    slots = dict(fleet.motor_swap_slots(s, buses))
    check(slots.get("a_tire") == "Steering axle tyres" and slots.get("b_tire") == "Drive axle tyres", "bus wheel slots")
    volvo = buses[0]
    check(fleet.axle_names(s, [volvo], "a_tire") == {"0": "Steering axle 1", "2": "Steering axle 2"}, "bus axle names")
    o = fleet.plan_swap(s, buses, "transmission", "/def/vehicle/bus/volvo.9700_23/transmission/at2612f.sii")
    check(o.count == 1 and o.total == 11000 - 9600, f"gearbox: 11,000 - 60% of 16,000 ({o.total:,})")
    o = fleet.plan_swap(s, buses, "b_tire", "/def/vehicle/b_tire/2.sii")
    old = fleet.part_price("ETS2", "/def/vehicle/b_tire/1.sii")
    want = 3 * (fleet.part_price("ETS2", "/def/vehicle/b_tire/2.sii") - round(old * 0.6))
    check(o.count == 3 and o.total == want, f"drive axle tyres on 3 buses ({o.total:,})")
    fleet.apply_swap(s, o, charge=True)
    check(fleet.validate(s) == [], "ETS2: validate passes")
    storage.write_save(s)
    s2 = SaveGame(slot, "ETS2")
    check(all("/def/vehicle/b_tire/2.sii" in fleet.truck_part_paths(s2, u) for u in buses), "written and read back")


def test_cars_buses(work):
    print("\n== cars (ATS) and buses (ETS2): list, copy, sell")
    for name, game, kind, paid in (("ats_cars", "ATS", "car", 236_725), ("ets2_buses", "ETS2", "bus", 603_355)):
        slot = copy_slot(ROOT / "test_saves" / name, work)
        s = SaveGame(slot, game)
        owned = fleet.owned_motors(s)
        check(owned and all(k == kind for _, k in owned), f"{game}: the save's {fleet.plural(kind)} are listed")
        check(sum(s.price(u) for u, _ in owned[1:]) == paid,
              f"{game}: price = sum of the parts = what the game charged for those bought in game ({paid:,})")
        parked = owned[0][0]
        check(fleet.motor_status(s, parked) == "parked on the map", f"{game}: the one on the map is marked")
        before = len(owned)
        o = fleet.plan_motor(s, [u for u, _ in owned[-2:]], 2)
        check(o.kind == kind and o.count == 4, f"{game}: 2 copies of 2 {fleet.plural(kind)} = 4")
        money0 = s.money
        made = fleet.apply(s, o, charge=True)
        check(money0 - s.money == o.total == 2 * o.set_price, f"{game}: Charge mode takes their price")
        lst = s.player.get_array(fleet.MOTOR_LISTS[kind])
        check(len(lst) == before + 4 and all(u in lst for u in made), f"{game}: the copies join player.{fleet.MOTOR_LISTS[kind]}")
        check(not any(u in g.vehicles for g in s.garages() for u in made), f"{game}: no garage slot is used")
        plates = [s.doc[u].get("license_plate") for u in lst]
        check(len(set(plates)) == len(plates), f"{game}: every copy has its own plate")
        check(all(s.doc[u].get("license_plate_type") == kind for u in made), f"{game}: plate type stays {kind}")
        so = fleet.plan_sell(s, kind, [parked, made[0]])
        check(so.count == 1 and so.skipped == [(parked, f"the {kind} parked on the map")],
              f"{game}: the parked one is never sold")
        fleet.apply_sell(s, so)
        check(made[0] not in s.doc and made[0] not in s.player.get_array(fleet.MOTOR_LISTS[kind]),
              f"{game}: a sold copy is gone with its parts")
        check(not fleet.validate(s), f"{game}: validate passes ({fleet.validate(s)[:2]})")
        storage.write_save(s)
        r = SaveGame(slot, game)
        check(len(fleet.owned_motors(r)) == before + 3 and not fleet.validate(r), f"{game}: written and read back")


def test_career(work):
    print("\n== career: money, level, skills, coach skills, quick fixes")
    from fleet_manager import bank, career
    for game in ("ETS2", "ATS"):
        t = career.level_table(game)
        check(t and len(t["xp"]) == 30 and t["names"][0] == [0, "Newbie"], f"{game}: level table from the game")
        check(career.level_of(0, t)[0] == 0 and career.level_of(199, t)[0] == 0
              and career.level_of(200, t)[0] == 1, f"{game}: level 0 at 0 XP, level 1 at {t['xp'][0]} XP")
        top = sum(t["xp"])
        check(career.level_of(top, t)[0] == 30 and career.level_of(top + 3 * t["xp"][-1], t)[0] == 33,
              f"{game}: past level 30 every level needs the last step ({t['xp'][-1]:,})")
        check(all(career.level_of(career.xp_for_level(lv, t), t)[:2] == (lv, 0) for lv in range(0, 120)),
              f"{game}: xp_for_level and level_of agree")
    check(career.level_table("ETS2", "bus") and not career.level_table("ATS", "bus"), "coach levels: ETS2 only")
    check(career.rank_name(30, career.level_table("ETS2")) == "Elite", "rank name for level 30")

    slot = copy_slot(ROOT / "test_saves" / "ets2_buses", work)
    s = SaveGame(slot, "ETS2")
    base = fleet.validate(s)
    check(career.has_coach(s), "ETS2 1.62 save has coach skills")
    ch = career.apply(s, {"money": 5_000_000, "xp": career.xp_for_level(40, career.level_table("ETS2")),
                          "skills": {"long_dist": 6, "heavy": 9, "fragile": 2}, "adr": 0b101,
                          "bus_xp": 1234, "coach": {"long_duty": 3, "ecodriving": 7}})
    c = career.career(s)
    check(c["money"] == 5_000_000 and c["skills"]["long_dist"] == 6 and c["skills"]["heavy"] == 6
          and c["skills"]["fragile"] == 2 and c["adr"] == 5, "money, skills (capped at 6) and ADR set")
    check(c["bus_xp"] == 1234 and c["coach"]["long_duty"] == 3 and c["coach"]["ecodriving"] == 3,
          "coach XP and skills set (capped at 3)")
    check(career.level_of(c["xp"], career.level_table("ETS2"))[0] == 40 and len(ch) == 9,
          f"level 40 and one line per change ({len(ch)})")
    check(career.apply(s, career.career(s)) == [], "applying the same values changes nothing")
    check(career.points_used(c) == 6 + 6 + 2 + 2, "skill points counted (ADR classes one each)")

    # loans: take two, pay them off in Charge mode, then Free mode
    bank.take_loans(s, [(10000, 0.23, 5), (50000, 0.20, 5)])
    names = s.bank.get_array("loans")
    before = s.money
    n, owed = career.pay_off_loans(s, charge=True)
    check(n == 2 and owed == 60000 and s.money == before - 60000 and not s.bank.get_array("loans")
          and not any(x in s.doc for x in names), "Charge: loans paid from the bank, loan units removed")
    bank.take_loans(s, [(10000, 0.23, 5)])
    s.bank.set("money_account", "100")
    try:
        career.pay_off_loans(s, charge=True)
        refused = False
    except ValueError:
        refused = True
    check(refused and len(s.bank.get_array("loans")) == 1, "Charge: refused when the bank can't cover it")
    before = s.money
    check(career.pay_off_loans(s, charge=False) == (1, 10000) and s.money == before, "Free: loans removed, bank kept")

    # fuel and cargo damage
    own = career._owned_vehicles(s)
    own[0].set("fuel_relative", "&3f000000")    # half full
    check(len(career.needs_fuel(s)) >= 1, "a half-full tank is found")
    n = career.refuel(s)
    check(n >= 1 and not career.needs_fuel(s) and own[0].get("fuel_relative") == "1", f"refuel fills {n} tank(s)")
    trailers = s.doc.of_type("trailer")
    if trailers:
        trailers[0].set("cargo_damage", "&3d4ccccd")    # 0.05
        check(career.clear_cargo_damage(s) == 1 and not career.damaged_cargo(s), "cargo damage cleared")
    check(not [p for p in fleet.validate(s) if p not in base], "no new oddities")
    storage.write_save(s)
    r = SaveGame(slot, "ETS2")
    check(career.career(r) == career.career(s), "written and read back the same")
    check(r.info_doc is None or next(iter(r.info_doc.units.values())).get("info_money_account") == str(r.money),
          "info.sii shows the new money")

    slot = copy_slot(ATS_SMALL, work)
    s = SaveGame(slot, "ATS")
    base = fleet.validate(s)
    check(not career.has_coach(s) and career.career(s)["bus_xp"] is None, "ATS: no coach section")
    career.apply(s, {"skills": {f: 6 for f, _ in career.TRUCK_SKILLS}, "adr": career.ADR_ALL})
    check(not [p for p in fleet.validate(s) if p not in base], "ATS: skills maxed, no new oddities")
    check(career.points_used(career.career(s)) == 36, "ATS: all 36 skill points")
    trailers = s.doc.of_type("trailer")
    trailers[0].set("cargo_damage", "&3d4ccccd")    # 0.05
    check(len(trailers) > 0 and career.clear_cargo_damage(s) == 1 and not career.damaged_cargo(s)
          and trailers[0].get("cargo_damage") == "0", "ATS: cargo damage cleared")


def test_stats_and_day(work):
    print("\n== statistics, profits, your day")
    from fleet_manager import career, stats
    check(career.rank_name(21, career.level_table("ATS")) == "Professional"
          and career.rank_name(21, career.level_table("ETS2")) == "Master",
          "ATS rank names come from its override file (level 21: Professional; ETS2: Master)")
    check(stats.cargo_name("ATS", "almond_box") == "Almond Boxes" and stats.company_name("ATS", "18w_trl_svc") == "18 Wheels",
          "cargo and company names from the game")
    s = SaveGame(ATS_FLEET, "ATS")
    ds = stats.deliveries(s)
    sm = stats.summary(s, ds)
    check(len(ds) == 11 and sm["deliveries"] == 11 and sm["income"] == sum(d.income for d in ds),
          f"ATS fleet save: 11 deliveries (free-roam entries left out), {sm['income']:,} earned")
    check(all(ds[i].ended >= ds[i + 1].ended for i in range(len(ds) - 1)), "deliveries newest first")
    te = stats.truck_earnings(s)
    with_log = [e for e in te.values() if e.days]
    check(len(te) == len(s.player.get_array("trucks")) and with_log
          and all(e.profit == e.revenue - e.wage - e.maintenance - e.fuel for e in with_log),
          f"profit per truck ({len(with_log)} with a log)")
    rows = {r.unit: r for r in fleet.fleet_rows(s)}
    u, e = next((u, e) for u, e in te.items() if e.days)
    check(rows[u].profit == e.profit and all(r.profit is None for r in rows.values() if r.kind != "truck"),
          "Fleet rows carry the truck's profit (trailers none)")
    de = stats.driver_earnings(s)
    check(de and any(e.days for e in de.values()), f"profit per hired driver ({len(de)})")

    slot = copy_slot(ROOT / "test_saves" / "ets2_buses", work)
    s = SaveGame(slot, "ETS2")
    base = fleet.validate(s)
    s.player.set("driving_time", "500")
    check(career.tired_minutes(s) == 500 and career.rest(s) and career.tired_minutes(s) == 0, "rest")
    log = s.doc[s.economy.get("police_offence_log")]
    e = sii.Unit("police_offence_log_entry", s.ids.new(), [("time", "600"), ("type", "3"), ("fine", "150")])
    s.doc.add(e)
    log.set_array("detailed_history_entries", [e.name])
    counts = log.get_array("offence_total_counts")
    counts[3] = "1"
    log.set_array("offence_total_counts", counts)
    fines = log.get_array("offence_total_fines")
    fines[3] = "150"
    log.set_array("offence_total_fines", fines)
    check(career.offences(s) == (1, 150), "an offence on the record")
    check(career.clear_record(s) == 1 and career.offences(s) == (0, 0) and e.name not in s.doc,
          "record cleared, its entry unit removed")
    t0 = int(s.economy.get("game_time"))
    skipped = career.skip_to(s, 8)
    day, wd, hm = career.clock(s)
    check(hm == "08:00" and skipped > 0 and int(s.economy.get("game_time")) == t0 + skipped,
          f"clock moved forward to {wd} {hm}")
    check(career.skip_to(s, 8) == 1440, "same hour again: a whole day on (never back)")
    old_hq = s.player.get("hq_city")
    seat = career._seat(s)
    truck = s.doc[seat[0]].get_array("vehicles")[seat[1]]
    city = next(c for c, why in career.hq_choices(s).items() if not why)
    career.set_hq(s, city)
    nseat = career._seat(s)
    check(s.player.get("hq_city") == city and nseat[0] == "garage." + city
          and s.doc[nseat[0]].get_array("vehicles")[nseat[1]] == truck
          and s.doc[seat[0]].get_array("drivers")[seat[1]] == "null", f"HQ {old_hq} -> {city}: seat and truck moved")
    check(not [p for p in fleet.validate(s) if p not in base], "no new oddities")
    storage.write_save(s)
    r = SaveGame(slot, "ETS2")
    info = next(iter(r.info_doc.units.values()))
    check(r.player.get("hq_city") == city and info.get("time") == r.economy.get("game_time"),
          "written and read back; info.sii's clock follows")


def test_locked_screens(work):
    print("\n== locked game screens (screen_access_list)")
    from fleet_manager import career
    slot = copy_slot(ROOT / "test_saves" / "ets2_buses", work)
    s = SaveGame(slot, "ETS2")
    e = s.economy
    e.set_array("screen_access_list", ['"screen.bank"', '"screen.skills"', '"screen.bus.skills"',
                                       '"screen.trailerman"', '"screen.recruit"', '"jobs.bus.company"'])
    e.set("experience_points", "5000")
    e.set("bus_experience_points", "0")
    for f, _ in career.COACH_SKILLS:
        e.set(f, "0")
    s.player.set_array("trailers", [])
    e.set_array("unlocked_recruitments", ["reims"])
    check(career.locked_earned(s) == ["Skills", "Recruitment agencies"],
          f"earned but locked: {career.locked_earned(s)} (no coach XP, no trailer: those stay)")
    storage.write_save(s)
    check(s.screens_unlocked == ["Skills", "Recruitment agencies"], "Write save unlocks them and says which")
    r = SaveGame(slot, "ETS2")
    left = [x.strip('"') for x in r.economy.get_array("screen_access_list")]
    check(left == ["screen.bank", "screen.bus.skills", "screen.trailerman", "jobs.bus.company"],
          "the rest of the list is kept, in order")
    r.economy.set("long_duty", "3")
    check(career.unlock_earned_screens(r) == ["Coach skills"] and career.locked_earned(r) == [],
          "a coach skill earns Coach skills")


def test_fuel_slot_checks(work):
    print("\n== fuel past 100%, write as a new save, shared-truck check")
    from fleet_manager import career
    prof = Path(work) / "profile_x" / "save"
    prof.mkdir(parents=True)
    slot = copy_slot(ROOT / "test_saves" / "ets2_buses", prof)
    (prof / "7").mkdir()                       # an existing numbered slot: the new one is 8
    s = SaveGame(slot, "ETS2")
    n = career.refuel(s, 1.5)
    tanks = [u.get("fuel_relative") for u in career._owned_vehicles(s)]
    check(n and all(t == "&3fc00000" for t in tanks) and not career.needs_fuel(s, 1.5),
          f"{n} tank(s) at 150%, written as the game writes floats (&3fc00000)")
    check(career.needs_fuel(s, 1.0) == [] and career.refuel(s, 1.0) == 0, "150% counts as full")
    try:
        career.refuel(s, 3.0)
        check(False, "untested fuel levels refused")
    except ValueError:
        check(True, "untested fuel levels refused")

    base = fleet.validate(s)
    d = s.doc.of_type("driver_ai")[:1]
    if d:
        mine = s.player.get("assigned_truck")
        truck = s.player.get_array("trucks")[0]
        s.player.set("assigned_truck", truck)
        d[0].set("assigned_truck", truck)
        check(any("given to 2 drivers" in p for p in fleet.validate(s) if p not in base),
              "a truck given to you and a hired driver is caught")
        d[0].set("assigned_truck", "null")
        s.player.set("assigned_truck", mine)
    else:
        print("  skip shared-truck check: no hired driver in this save")

    before = (slot / "game.sii").read_bytes()
    new = storage.write_new_slot(s)
    check(new.name == "8" and (slot / "game.sii").read_bytes() == before,
          "new slot 8 written, the original untouched")
    r = SaveGame(new, "ETS2")
    nm = next(iter(r.info_doc.units.values())).get("name")
    check(nm.endswith(' (edited)"') and all(t == "&3fc00000" for t in
          (u.get("fuel_relative") for u in career._owned_vehicles(r))),
          f"it reads back with the edit, named {nm}")
    check(s.slot_dir == new and s.path == new / "game.sii", "later writes go to the new save")
    check(set(p.name for p in slot.iterdir()) <= set(p.name for p in new.iterdir()),
          "the slot's other files (pictures) are copied too")
    cloud = Path(work) / "Steam" / "userdata" / "1" / "227300" / "remote" / "profiles" / "p" / "save" / "1"
    check(storage.is_cloud(cloud) and not storage.is_cloud(slot), "Steam Cloud saves are told apart")


def test_mod_versions(work):
    print("\n== mods: fits this game version")
    from fleet_manager.mods import _fits, wrong_version, ModInfo
    cases = (("1.62.3.3", ["1.62.*"], True), ("1.62.3.3", ["1.61.*"], False),
             ("1.47.1", ["1.44-1.49"], True), ("1.62.2", ["1.44-1.49"], False),
             ("1.36.2", ["1.36.X*"], True), ("1.62.2", ["1.36.X*", "1.62.*"], True))
    check(all(_fits(v, p) == e for v, p, e in cases), "version patterns: 1.62.*, ranges 1.44-1.49, 1.36.X*")
    m = ModInfo("x", Path("."), "Local")
    m.problem = "made for other game versions (1.44-1.49)"
    ok = wrong_version(m)
    m.problem = "locked - can't be read"
    check(ok and not wrong_version(m), "only version problems are hidden by the filter")


def test_quick_travel(work):
    print("\n== free quick travel when the save loads")
    from fleet_manager import career
    dst = Path(work) / "qt"
    dst.mkdir()
    s = SaveGame(copy_slot(ROOT / "test_saves" / "ets2_buses", dst), "ETS2")
    check(career.quick_travel_problem(s) == "" and not career.quick_travel_set(s), "can be asked for")
    career.schedule_quick_travel(s)
    check(s.player.get("schedule_quick_travel") == "true" and s.player.get("schedule_transfer_to_hq") == "false",
          "schedule_quick_travel true, transfer to HQ off")
    s.player.set("current_job", "job.x")
    try:
        career.schedule_quick_travel(s)
        ok = False
    except ValueError:
        ok = True
    check(ok, "refused during a job")


def test_current_job(work):
    print("\n== current job: cancel, remove the deadline")
    from fleet_manager import career
    dst = Path(work) / "job"
    dst.mkdir()
    s = SaveGame(copy_slot(ROOT / "test_saves" / "ets2_slot2", dst), "ETS2")
    job = career.current_job(s)
    check(job is not None and career.job_kind(job) == "quick", "a quick job is found")
    check(career._reachable(s.doc) == set(s.doc.units), "the game's save is one tree from the economy")
    career.remove_deadline(s)
    check(career.job_summary(s, job)["left"] is None, "deadline removed")
    check(career.cancel_job(s) == "quick travel" and s.player.get("schedule_quick_travel") == "true",
          "a quick job is cancelled by the game's quick travel")
    (Path(work) / "job2").mkdir()
    s = SaveGame(copy_slot(ROOT / "test_saves" / "ets2_slot2", Path(work) / "job2"), "ETS2")
    job = career.current_job(s)
    job.set("company_truck", "null")          # make it a freight market job (own truck)
    jid, trailer = job.name, job.get("company_trailer")
    check(career.cancel_job(s) == "direct", "a freight job is cancelled directly")
    check(s.player.get("current_job") == "null" and jid not in s.doc.units and trailer not in s.doc.units,
          "job and company trailer removed")
    check(career._reachable(s.doc) == set(s.doc.units), "still one tree (nothing cut off left behind)")
    e = s.doc.of_type("economy")[0]
    check(e.get("stored_gps_ahead_waypoints") == "0" and e.get("stored_gps_behind_waypoints") == "0"
          and career._reachable(s.doc) == set(s.doc.units), "the job's GPS route is cleared (history kept)")


def test_game_map(work):
    print("\n== game map: tokens, rubber sheet, page data")
    from fleet_manager import gamemap, fleetmap
    check(gamemap.token(sum(gamemap._L.index(c) * 38 ** i for i, c in enumerate("berlin"))) == "berlin",
          "SCS tokens decode (base 38)")
    real = {"a": (50.0, 0.0), "b": (50.0, 10.0), "c": (55.0, 5.0), "d": (45.0, 5.0), "e": (51.0, 4.0)}
    game = {"a": (0, 0), "b": (40000, 1000), "c": (20000, -30000), "d": (21000, 25000), "e": (15000, -2000)}
    rs = gamemap.RubberSheet(real, game)
    check(all(abs(rs(*real[c])[0] - game[c][0]) < 0.01 and abs(rs(*real[c])[1] - game[c][1]) < 0.01
              for c in real), "every pin lands exactly on its game spot")
    far = rs(80.0, -60.0)
    check(all(abs(v) < 1e7 for v in far), "far away points follow the single stretch (no fling)")
    s = SaveGame(copy_slot(ROOT / "test_saves" / "ets2_slot3", Path(work) / "gm"), "ETS2") \
        if (Path(work) / "gm").mkdir() is None else None
    # a sector's node table, found from the file's end; one node's data holds the number 1,
    # which must not be taken for the table's count
    import struct
    def node(uid, x, z, last=0):
        return struct.pack("<Qiii4fQQi", uid, x * 256, 0, z * 256, 0.0, 0.0, 0.0, 1.0, 0, 0, last)
    nodes = node(7, 10, 20) + node(8, 30, 40, last=1) + node(9, 50, 60)   # "1" just before node 9
    sector = bytes(0x14) + b"\xaa" * 40 + struct.pack("<i", 3) + nodes + struct.pack("<iQ", 1, 7)
    check(gamemap.node_table(sector) == (0x14 + 40, 3), "node table found whole, not from a number inside it")
    lines = gamemap._chains([(1, 2), (2, 3), (3, 4), (3, 5)])
    check(sorted(map(len, lines)) == [2, 2, 3], "road pieces join into lines up to the junctions")
    check(gamemap._thin([[0, 0], [50, 1], [100, 0], [100, 80]], 4) == [[0, 0], [100, 0], [100, 80]],
          "points that add nothing are dropped")
    check(gamemap._svg_path([[[10, 20], [15, 10], [15, 10]]]) == "M10 20l5-10", "road lines become short path text")
    check(gamemap.ferry_path([[[0, 0], [10, 0], [20, 5]], [[30, 0], [20, 5], [10, 0]]]) == "M0 0l10 0 10 5M30 0l-10 5",
          "ferry stretches two routes share are drawn once (so the dashes show)")
    check([gamemap.road_number(x) for x in ("d_a7", "is80", "us20", "toll_ico", "parking")] == ["A7", "I-80", "US 20", None, None],
          "road number icons become their text")
    check(len(gamemap._merge([[0, 0], [50, 50], [500, 0]], 100)) == 2, "icons close together count once")
    C = gamemap.CELL
    sq = gamemap._cells([[[10, 10], [20, 30]], [[C + 5, 0], [C + 50, 40], [C + 90, 80]], [[0, 0], [5, 5]]])
    check(len(sq) == 2 and sq[0][:4] == [0, 0, 20, 30] and sq[1][:4] == [C + 5, 0, C + 90, 80],
          "roads are grouped in squares, each with the box around it (the page shows the ones in view)")
    old, old_rd = gamemap.positions, gamemap.roads
    gamemap.positions = lambda g, rebuild=False: None
    fake = {"over": "M0 0l1 1", "mid": [], "main": [[0, 0, 1, 1, "M0 0l1 1"]], "local": [], "ferries": [[[0, 0], [100, 100]]],
            "points": {"toll": [[5700, 0]], "ferry": [[0, 5700, "calais"]]}, "shields": [[0, 0, "A7"]]}
    gamemap.roads = lambda g, rebuild=False: fake
    try:
        page = fleetmap.build_html(s)
        check('"gm":null' in page, "no game files: the page opens without a Game map")
        gamemap.positions = lambda g, rebuild=False: {"cities": {c: [1000.0, 2000.0] for c in fleetmap.map_data("ETS2")["cities"]},
                                                      "land": [[[0, 0], [5700, 0], [0, 5700]]], "lines": [], "versions": [907]}
        d = fleetmap.game_map(s, fleetmap.fleet_map_data(s))
        check(d and d["towns"] and d["land"][0][1] == [1.0, 0.0], "game positions become page coordinates")
        check(d["roads"] == {"scale": fleetmap.GM_SCALE, "over": "M0 0l1 1", "mid": [], "main": fake["main"],
                             "local": [], "ferry": "M0 0l100 100"}, "the game's roads and ferries go to the page")
        check(d["pins"]["toll"]["pts"] == [[1.0, 0.0, ""]] and d["pins"]["ferry"]["pts"][0][2] == "Calais"
              and "<path" in d["pins"]["toll"]["icon"] and d["shields"] == [[0.0, 0.0, "A7"]],
              "toll gates, ferry ports and road numbers go to the page with their icons")
        gamemap.roads = lambda g, rebuild=False: None
        check(fleetmap.game_map(s, fleetmap.fleet_map_data(s))["roads"] is None, "no roads read: Game map without them")
    finally:
        gamemap.positions, gamemap.roads = old, old_rd


def test_diagnose(work):
    print("\n== diagnose report")
    from fleet_manager import diagnose, __version__
    home = str(Path.home())
    s = diagnose.scrub(home + "\\Documents\\x  c:\\steamapps\\userdata\\123456\\227300\\remote\\profiles\\4D61654C696E67\\save")
    check(home.lower() not in s.lower() and "123456" not in s and "4D61654C696E67" not in s,
          "user folder, Steam id and profile names taken out: " + s)
    r = diagnose.report()
    check(__version__ in r and Path.home().name.lower() not in r.lower(), "report has the version, no user name")


def test_backup(work):
    print("\n== backup / restore")
    slot = copy_slot(ETS2, work)
    s = SaveGame(slot, "ETS2")
    old = storage.BACKUP_DIR
    storage.BACKUP_DIR = Path(work) / "backups"
    try:
        orig = (slot / "game.sii").read_bytes()
        b = storage.backup(s)
        (slot / "game.sii").write_text("SiiN\n{\n}\n")
        storage.restore(b, slot)
        check((slot / "game.sii").read_bytes() == orig, "restore brings the original bytes back")
        check(storage.list_backups(s) == [b], "backup is listed")
    finally:
        storage.BACKUP_DIR = old


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="fleetmgr_test_") as w:
        ledger.DB_PATH = Path(w) / "purchases.sqlite"  # never the real purchase record
        for i, (p, g) in enumerate(((ATS_FLEET, "ATS"), (ATS_SMALL, "ATS"), (ETS2, "ETS2"))):
            test_roundtrip(p, g)
        for t in (test_trucks, test_buy_upgrade, test_trailers, test_trailer_set, test_per_garage, test_sell, test_repair, test_fleet_overview, test_purchase_record, test_drivers, test_driver_gender, test_city_sort, test_driver_rating, test_agency_hire, test_dismiss_relocate, test_buy_with_drivers, test_copy_from_save, test_mods, test_mod_info, test_mod_list, test_mod_moves, test_mod_suggest, test_ets2, test_unlock, test_unlock_recruit, test_visit_cities, test_charge, test_loans, test_bank_locked, test_stock_truck_price, test_used, test_used_trailers, test_parts_map, test_swap, test_trailer_swap, test_trailer_region, test_trailer_body, test_cab_swap, test_cars_buses, test_motor_swap, test_career, test_stats_and_day, test_locked_screens, test_fuel_slot_checks, test_mod_versions, test_quick_travel, test_current_job, test_game_map, test_diagnose, test_backup):
            sub = Path(w) / t.__name__
            sub.mkdir()
            t(sub)
    print(f"\n{'ALL PASSED' if not failures else f'{failures} FAILURE(S)'}")
    sys.exit(1 if failures else 0)
