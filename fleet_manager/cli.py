"""Text menu for the ATS/ETS2 Fleet Manager (Free or Charge mode)."""

import argparse
import sys
from pathlib import Path

from collections import Counter

from . import bank, career, fleet, mods, storage, unlocks
from .savegame import SaveGame, city_name

from . import __version__
APP = "ATS/ETS2 Fleet Manager"


# ------------------------------------------------------------------------------- input helpers
def ask(prompt, default=None):
    try:
        s = input(f"{prompt}{f' [{default}]' if default is not None else ''}: ").strip()
    except EOFError:
        print()
        sys.exit(0)
    return s if s else ("" if default is None else str(default))


def ask_yes(prompt, default=False):
    s = ask(prompt + (" (Y/n)" if default else " (y/N)")).lower()
    return default if not s else s.startswith("y")


def ask_int(prompt, lo, hi, default=None, allow=()):
    while True:
        s = ask(prompt, default).lower()
        if s in allow:
            return s
        try:
            n = int(s)
            if lo <= n <= hi:
                return n
        except ValueError:
            pass
        print(f"  Please enter a number from {lo} to {hi}" + (f" or {'/'.join(allow)}" if allow else ""))


def pick(title, items, label=str):
    if not items:
        return None
    if len(items) == 1:
        print(f"{title}: {label(items[0])}")
        return items[0]
    print(f"\n{title}")
    for i, it in enumerate(items, 1):
        print(f"  {i:>3}. {label(it)}")
    n = ask_int("Choose", 1, len(items), 1)
    return items[n - 1]


def money(save, n):
    return f"{'-' if n < 0 else ''}{'$' if save.game == 'ATS' else '€'}{abs(n):,}"


# ------------------------------------------------------------------------------- tables
def sorted_garages(save):
    gs = save.garages()
    hq = save.player.get("hq_city")
    # home base (HQ) first, then the garage your own truck is in, then the rest
    return sorted(gs, key=lambda g: (g.city != hq, g.player_slot < 0, not g.owned, fleet.name_key(g.label)))


def show_garages(save, gs):
    owned = [(i, g) for i, g in enumerate(gs, 1) if g.owned]
    other = [(i, g) for i, g in enumerate(gs, 1) if not g.owned]
    print(f"\n  Your garages ({len(owned)}):")
    print(f"  {'#':>4}  {'city':<22}{'size':<8}{'trucks':>8}{'free':>6}{'trailers':>10}")
    for i, g in owned:
        marks = [m for m, on in (("HQ", g.city == save.player.get("hq_city")), ("you", g.player_slot >= 0)) if on]
        you = f"  ({', '.join(marks)})" if marks else ""
        print(f"  {i:>4}  {g.label:<22}{g.size_name:<8}{g.used_slots():>4}/{len(g.vehicles):<3}"
              f"{len(g.free_slots()):>6}{len(g.trailers):>10}{you}")
    if other:
        print(f"\n  Garages you don't own yet ({len(other)}):")
        cols = 4
        for r in range(0, len(other), cols):
            print("  " + "".join(f"{i:>4} {g.label[:17]:<18}" for i, g in other[r:r + cols]))


def select_garages(save, gs, prompt="Garages"):
    print("\n  Choose garages: numbers and ranges (1,4,7-9), city names, 'owned' or 'all'.")
    while True:
        s = ask(prompt, "owned").lower()
        chosen, bad = [], []
        for tok in s.replace(",", " ").split():
            if tok == "all":
                chosen += gs
            elif tok == "owned":
                chosen += [g for g in gs if g.owned]
            elif "-" in tok and all(p.isdigit() for p in tok.split("-", 1)):
                a, b = map(int, tok.split("-", 1))
                chosen += [gs[i - 1] for i in range(min(a, b), max(a, b) + 1) if 1 <= i <= len(gs)]
            elif tok.isdigit() and 1 <= int(tok) <= len(gs):
                chosen.append(gs[int(tok) - 1])
            else:
                hits = ([g for g in gs if tok in (g.city, g.label.lower())]
                        or [g for g in gs if tok in g.city or tok in g.label.lower()])
                if len(hits) == 1:
                    chosen += hits
                else:
                    bad.append(tok)
        if bad:
            print(f"  Not understood (or more than one city matches): {', '.join(bad)}")
            continue
        uniq = list({g.name: g for g in chosen}.values())
        if uniq:
            return uniq
        print("  No garages chosen.")


def vehicle_name(save, t):
    """The name the game shows ('Kenworth W900 Day Cab'), else the model id."""
    try:
        return (fleet.truck_name if t.kind == "truck" else fleet.trailer_name)(save, t.unit) or t.model
    except Exception:  # an odd / mod vehicle: the id is still useful
        return t.model


def pick_template(save, kind):
    ts = save.templates(kind)
    if not ts:
        print(f"\n  This save has no {kind}s to copy. Buy and configure one in the game first.")
        return None
    print(f"\n  Your {kind}s (pick the one to copy):")
    print(f"  {'#':>4}  {'model':<34}{'price':>16}  {'garage':<18}{'plate'}")
    for i, t in enumerate(ts, 1):
        print(f"  {i:>4}  {vehicle_name(save, t)[:33]:<34}{money(save, t.price):>16}  {t.garage[:17]:<18}"
              f"{t.plate}{f'   <- {t.role}' if t.role else ''}")
    n = ask_int(f"Which {kind}", 0, len(ts), allow=("q",))
    if n in ("q", 0):
        return None
    return ts[n - 1]


def pick_trailers(save):
    """One trailer or several (copied together as a set into each garage): numbers and ranges,
    or 'each' for one of every kind you own. Returns [Template] ([] = cancel)."""
    ts = save.templates("trailer")
    if not ts:
        print("\n  This save has no trailers to copy. Buy and configure one in the game first.")
        return []
    print("\n  Your trailers (pick one, or several to copy them together into each garage):")
    print(f"  {'#':>4}  {'model':<34}{'price':>16}  {'garage':<18}{'plate'}")
    for i, x in enumerate(ts, 1):
        print(f"  {i:>4}  {vehicle_name(save, x)[:33]:<34}{money(save, x.price):>16}  {x.garage[:17]:<18}"
              f"{x.plate}{f'   <- {x.role}' if x.role else ''}")
    print("  Numbers and ranges (1,3-5), or 'each' = one of every kind you own.")
    while True:
        s = ask("Which trailer(s)", "q").lower()
        if s in ("q", "0", ""):
            return []
        if s == "each":
            picked = [x for x, _ in fleet.one_of_each(save, ts)]
            print(f"  {len(picked)} kind(s): " + ", ".join(vehicle_name(save, x) for x in picked[:6])
                  + (" ..." if len(picked) > 6 else ""))
            return picked
        idx = parse_numbers(s, len(ts))
        if idx:
            return [ts[i - 1] for i in idx]
        print("  Not understood.")


def parse_numbers(s, n):
    """'1,3 5-7' -> [1, 3, 5, 6, 7] (1..n, no repeats); [] when anything is not understood."""
    idx = []
    for tok in s.replace(",", " ").split():
        if "-" in tok and all(x.isdigit() for x in tok.split("-", 1)):
            a, b = map(int, tok.split("-", 1))
            idx += list(range(min(a, b), max(a, b) + 1))
        elif tok.isdigit():
            idx.append(int(tok))
        else:
            return []
    return [i for i in dict.fromkeys(idx) if 1 <= i <= n]


def show_order(save, order, cities):
    from collections import Counter
    if order.kind == "truck":
        per = Counter(g for g, _ in order.placements)
    else:
        per = Counter(order.placements)
    if len(order.items) > 1:
        print(f"\n  Order: {order.count} trailers - a set of {len(order.items)} per garage "
              f"({money(save, order.set_price)} a set, value {money(save, order.total)})")
    else:
        print(f"\n  Order: {order.count} x {order.kind}  ({money(save, order.unit_price)} each, "
              f"value {money(save, order.total)})")
    for g, n in per.items():
        extra = " (buy as large)" if g in order.buy else " (upgrade to large)" if g in order.upgrade else ""
        print(f"    {cities[g]:<22} +{n}{extra}")
    if order.shortfall:
        n = order.shortfall
        print(f"  {n} {order.kind}{'s' if n != 1 else ''} {'don' if n != 1 else 'doesn'}'t fit "
              "in the chosen garages!")
    _, from_defs, unknown = (order.source or save).price_detail(order.template)
    if from_defs and not order.used_offer:
        print(f"  (Price from the game's part list: {from_defs} part(s) have no price in the save.)")
    if unknown:
        print(f"  {len(unknown)} part(s) have no known price and count as 0 (mod parts?)!")


def money_mode(state):
    return "Charge my bank account" if state.get("charge") else "Free (bank balance not changed)"


def confirm_and_apply(save, state, order, label):
    """Show the money side of an order, refuse it if it can't be paid, else ask and apply."""
    charge = state.get("charge", False)
    if charge:
        if order.garage_cost:
            print(f"  Garages: {money(save, order.garage_cost)} ({len(order.buy)} bought as large, "
                  f"{len(order.upgrade)} upgraded)")
        print(f"  Total to pay: {money(save, order.grand_total)}   Bank now {money(save, save.money)}"
              f" -> after {money(save, save.money - order.grand_total)}")
        missing = fleet.shortfall_money(save, order)
        loans = None
        if missing:
            loans = bank.plan_loans(save, missing)
            if loans is None:
                room = bank.loan_room(save)
                print(f"  Not enough money - {money(save, missing)} short, and the bank only lends "
                      f"{money(save, room)} more! Buy fewer, or switch to Free with [M].")
                return
            got = sum(o[0] for o in loans)
            print(f"  {money(save, missing)} short! Bank loans that cover it: "
                  f"{bank.describe(loans, lambda n: money(save, n))} = {money(save, got)}"
                  + ("" if bank.is_open(save) else " (the bank is unlocked too)"))
            if not ask_yes("Take these loans and buy?"):
                return
    else:
        print("  Money: Free - your bank balance is not changed.")
    switch_on = ask_copy_mods(save, order)
    if switch_on is None:
        return
    if ask_yes(f"Add these {label}?", True):
        if charge and loans:
            got = bank.take_loans(save, loans)
            state["changes"].append(f"loan {money(save, got)}")
        fleet.apply(save, order, state["cloner"], charge=charge)
        paid = f" (paid {money(save, order.grand_total)})" if charge else ""
        hired = f" + {len(order.drivers.hires)} drivers" if order.drivers and order.drivers.hires else ""
        state["changes"].append(f"+{order.count} {label}{hired}{paid}")
        if switch_on:
            mods.queue(save, switch_on)
            state["changes"].append("switch on mod(s) for this profile: "
                                    + ", ".join(e.split("|", 1)[-1] for e in switch_on))
        print("  Done (in memory). Use W to write the save.")


def ask_copy_mods(save, order):
    """The copies use parts from mods that are off (or not installed): say so and ask.
    Returns None = cancel, else the 'key|name' entries to switch on ([] = none)."""
    need = mods.copy_needs(save, order.source, [u for u, _ in order.items])
    lines = mods.copy_lines(save, order.source, need)
    if not lines:
        return []
    print()
    for line in lines:
        print("  " + line)
    off = mods.copy_off(need)
    if not off and not need["missing"]:
        return []
    if need["missing"]:
        print("  Parts in no installed mod: the game shows 'Missing MOD' in its truck shop and refunds them.")
    choices = ("e", "c", "q") if off and need["profile"] else ("c", "q")
    text = ("[E] switch them back on and copy   " if "e" in choices else "") + "[C] copy without them   [Q] cancel"
    while True:
        c = ask(text, choices[0]).lower()[:1]
        if c in choices:
            break
    if c == "q":
        return None
    return [need["entries"][k] for k in off] if c == "e" else []


def ask_drivers(save, order):
    """Trucks: offer to hire drivers for the new trucks (from the pool, best first)."""
    if order.kind != "truck" or not order.placements:
        return
    if not ask_yes("Hire a driver for each new truck?"):
        return
    order.drivers = fleet.plan_drivers_for(save, order.placements)
    d = order.drivers
    print(f"  Drivers: {len(d.hires)} to hire ({money(save, d.cost)} in Charge mode)"
          + (f", {d.ready} already waiting" if d.ready else "")
          + (f", {d.short} trucks left without one (the game's driver pool ran out)" if d.short else ""))


# ------------------------------------------------------------------------------- actions
def buy_trucks(save, state):
    t = pick_template(save, "truck")
    if not t:
        return
    gs = sorted_garages(save)
    show_garages(save, gs)
    chosen = select_garages(save, gs)
    free_now = sum(len(g.free_slots()) for g in chosen if g.owned)
    print(f"  {len(chosen)} garage(s) chosen, {free_now} free truck slot(s) now.")
    n = ask_int("How many trucks? (number, or 'fill' for every free slot)", 1, 100000, allow=("fill",))
    count = None if n == "fill" else n
    needs = any(not g.owned or len(g.vehicles) < 5 for g in chosen)
    bu = needs and ask_yes("Buy the chosen garages you don't own / upgrade small ones to large when needed?")
    order = fleet.plan_trucks(save, t.unit, [g.name for g in chosen], count, bu)
    if not order.count:
        print("  Nothing fits: no free slots in those garages." +
              ("" if bu else " Try again and allow buying/upgrading garages."))
        return
    show_order(save, order, {g.name: g.label for g in gs})
    ask_drivers(save, order)
    confirm_and_apply(save, state, order, f"{vehicle_name(save, t)} trucks")


def buy_used(save, state):
    offers = sorted(fleet.used_offers(save), key=lambda o: o.days_left)  # ending soonest first
    if not offers:
        print("\n  The used-truck market in this save is empty.")
        return
    ats = save.game == "ATS"
    print(f"\n  Used trucks for sale:")
    print(f"  {'#':>4}  {'model':<28}{'used price':>14}{'sells for':>14}{'new price':>14}{'miles' if ats else 'km':>10}"
          f"{'wear':>6}  {'stars':<6} ends in")
    for i, o in enumerate(offers, 1):
        d = round(o.km * 0.621371) if ats else o.km
        print(f"  {i:>4}  {o.model[:27]:<28}{money(save, o.price):>14}{money(save, o.sell):>14}"
              f"{money(save, o.new_price):>14}{d:>10,}{o.wear:>6.0%}  {fleet.star_text(o.stars):<6} {o.days_left:.1f} game days"
              + ("   <- sells for more" if o.sell > o.price else ""))
    print("  (sells for = what the game pays once it is yours; the dealer's prices are random)")
    n = ask_int("Which used truck", 0, len(offers), allow=("q",))
    if n in ("q", 0):
        return
    o = offers[n - 1]
    as_new = ask_yes("Copy it as new (new price, 0 km)? No = as it is (used price, km and wear kept, "
                     "the offer leaves the market)")
    gs = sorted_garages(save)
    show_garages(save, gs)
    chosen = select_garages(save, gs)
    n = ask_int("How many trucks? (number, or 'fill' for every free slot)", 1, 100000, allow=("fill",))
    count = None if n == "fill" else n
    needs = any(not g.owned or len(g.vehicles) < 5 for g in chosen)
    bu = needs and ask_yes("Buy the chosen garages you don't own / upgrade small ones to large when needed?")
    order = fleet.plan_used(save, o.offer, [g.name for g in chosen], count, bu, as_new)
    if not order.count:
        print("  Nothing fits: no free slots in those garages." +
              ("" if bu else " Try again and allow buying/upgrading garages."))
        return
    show_order(save, order, {g.name: g.label for g in gs})
    ask_drivers(save, order)
    confirm_and_apply(save, state, order, f"used {o.model} trucks" + (" (as new)" if as_new else ""))


def buy_trailers(save, state):
    picked = pick_trailers(save)
    if not picked:
        return
    gs = sorted_garages(save)
    show_garages(save, gs)
    chosen = select_garages(save, gs)
    per = ask_int("How many per garage?", 1, 1000)
    buy = any(not g.owned for g in chosen) and ask_yes("Buy the chosen garages you don't own (as large)?")
    names = [g.name for g in chosen]
    units = [x.unit for x in picked] if len(picked) > 1 else picked[0].unit
    order = fleet.plan_trailers(save, units, names, per, buy)
    if order.region_skipped:
        print(f"  {len(order.region_skipped)} of the chosen garages are outside the countries this trailer set is"
              f" allowed in ({order.region_skipped[0][1]}).\n  It drives fine there, but the game won't let you"
              " change its parts in those garages.")
        if ask_yes("Put it in those garages anyway?"):
            order = fleet.plan_trailers(save, units, names, per, buy, outside_region=True)
    if not order.count:
        print("  None of the chosen garages can take it (not owned, or outside its countries).")
        return
    show_order(save, order, {g.name: g.label for g in gs})
    label = f"{vehicle_name(save, picked[0])} trailers" if len(picked) == 1 else f"trailers ({len(picked)} kinds)"
    confirm_and_apply(save, state, order, label)


def buy_used_trailers(save, state):
    offers = fleet.used_trailer_offers(save)
    if not offers:
        print("\n  No used trailers on offer: the offers are made from the kinds of trailer you own.")
        return
    ats = save.game == "ATS"
    print("\n  Used trailers for sale (the app's own offers, from the kinds you own):")
    print(f"  {'#':>4}  {'model':<34}{'used price':>14}{'new price':>14}{'miles' if ats else 'km':>10}{'worn':>6}")
    for i, o in enumerate(offers, 1):
        d = round(o.km * 0.621371) if ats else o.km
        print(f"  {i:>4}  {o.model[:33]:<34}{money(save, o.price):>14}{money(save, o.new_price):>14}{d:>10,}{o.worn:>6.0%}")
    n = ask_int("Which used trailer", 0, len(offers), allow=("q",))
    if n in ("q", 0):
        return
    o = offers[n - 1]
    gs = sorted_garages(save)
    show_garages(save, gs)
    chosen = select_garages(save, gs)
    per = ask_int("How many per garage?", 1, 1000)
    buy = any(not g.owned for g in chosen) and ask_yes("Buy the chosen garages you don't own (as large)?")
    names = [g.name for g in chosen]
    order = fleet.plan_used_trailer(save, o, names, per, buy)
    if order.region_skipped and ask_yes(f"  {len(order.region_skipped)} garage(s) are outside the countries this "
                                        "trailer is allowed in. Put it there anyway?"):
        order = fleet.plan_used_trailer(save, o, names, per, buy, outside_region=True)
    if not order.count:
        print("  None of the chosen garages can take it (not owned, or outside its countries).")
        return
    show_order(save, order, {g.name: g.label for g in gs})
    confirm_and_apply(save, state, order, f"used {o.model} trailers")


def pick_other_save(save):
    """Another save of the same game: from the profiles or a typed folder. None = cancel."""
    src_path = None
    profiles = storage.find_profiles(save.game)
    if profiles and ask_yes("Pick the save from your profiles? (No = type a folder)", True):
        prof = pick("Profile", profiles, lambda p: f"{p.name}{'  (Steam Cloud)' if p.cloud else ''}")
        slots = prof.slots() if prof else []
        if not slots:
            print("  That profile has no saves.")
            return
        src_path = pick("Save (newest first)", slots, storage.slot_label)
    else:
        s = ask("Save folder (or game.sii)").strip('"')
        if not s:
            return None
        src_path = Path(s)
    if Path(src_path).resolve() == Path(save.slot_dir).resolve():
        print("  That is the save you have open - copy inside it from the menu instead.")
        return None
    try:
        return SaveGame(src_path, save.game, tool=save.tool)
    except Exception as e:  # a broken / foreign file: say so and go back to the menu
        print(f"  Could not open it: {e}")
        return None


def copy_from_save(save, state):
    print("\n  Copy a truck or trailer from another save of the same game (another profile or slot).")
    src = pick_other_save(save)
    if src is None:
        return
    kind = "truck" if ask("Copy [T]rucks or t[R]ailers", "t").lower().startswith("t") else "trailer"
    picked = [pick_template(src, kind)] if kind == "truck" else pick_trailers(src)
    if not picked or not picked[0]:
        return
    t = picked[0]
    gs = sorted_garages(save)
    show_garages(save, gs)
    chosen = select_garages(save, gs)
    names = [g.name for g in chosen]
    if kind == "truck":
        n = ask_int("How many trucks? (number, or 'fill' for every free slot)", 1, 100000, allow=("fill",))
        needs = any(not g.owned or len(g.vehicles) < 5 for g in chosen)
        bu = needs and ask_yes("Buy the chosen garages you don't own / upgrade small ones to large when needed?")
        order = fleet.plan_trucks(save, t.unit, names, None if n == "fill" else n, bu, source=src)
    else:
        per = ask_int("How many per garage?", 1, 1000)
        buy = any(not g.owned for g in chosen) and ask_yes("Buy the chosen garages you don't own (as large)?")
        units = [x.unit for x in picked] if len(picked) > 1 else t.unit
        order = fleet.plan_trailers(save, units, names, per, buy, source=src)
    if not order.count:
        print("  Nothing fits in the chosen garages.")
        return
    show_order(save, order, {g.name: g.label for g in gs})
    ask_drivers(save, order)
    what = f"{vehicle_name(src, t)} {kind}s" if len(picked) == 1 else f"trailers ({len(picked)} kinds)"
    confirm_and_apply(save, state, order, f"{what} (from another save)")


def choose_vehicles(save, kind):
    """Pick trucks / trailers: by kind (identical ones together) or every one in some garages."""
    ts = save.templates(kind)
    if not ts:
        print(f"  This save has no {kind}s.")
        return []
    groups = fleet.group_identical(save, ts, kind)
    print(f"\n  Your {kind}s, identical ones together:")
    print(f"  {'#':>4}  {'model':<36}{'count':>6}  garages")
    for i, grp in enumerate(groups, 1):
        where = Counter(t.garage for t in grp)
        shown = ", ".join(f"{g or '-'}" + (f" x{n}" if n > 1 else "") for g, n in where.most_common(3))
        more = f", +{len(where) - 3} more" if len(where) > 3 else ""
        print(f"  {i:>4}  {vehicle_name(save, grp[0])[:35]:<36}{len(grp):>6}  {shown}{more}")
    print("  Numbers and ranges (1,3-5), 'all', or 'g' to pick every one in some garages.")
    while True:
        s = ask("Which", "q").lower()
        if s in ("q", ""):
            return []
        if s == "g":
            gs = sorted_garages(save)
            show_garages(save, gs)
            labels = {g.label for g in select_garages(save, gs)}
            return [t.unit for t in ts if t.garage in labels]
        if s == "all":
            return [t.unit for t in ts]
        picked, ok = [], True
        for tok in s.replace(",", " ").split():
            if "-" in tok and all(x.isdigit() for x in tok.split("-", 1)):
                a, b = map(int, tok.split("-", 1))
                picked += [i for i in range(min(a, b), max(a, b) + 1) if 1 <= i <= len(groups)]
            elif tok.isdigit() and 1 <= int(tok) <= len(groups):
                picked.append(int(tok))
            else:
                ok = False
        if ok and picked:
            return [t.unit for i in dict.fromkeys(picked) for t in groups[i - 1]]
        print("  Not understood.")


def swap_parts(save, state, kind=None, units=None):
    """Swap one part on trucks / trailers (asks which), or on the given cars / buses (kind car / bus)."""
    if kind is None:
        kind = "truck" if ask("Change [T]rucks or t[R]ailers", "t").lower().startswith("t") else "trailer"
        units = choose_vehicles(save, kind)
    if not units:
        return
    print(f"  {len(units)} {kind}(s) picked.")
    slots = fleet.motor_swap_slots(save, units) if kind in fleet.MOTOR_LISTS else list(fleet.swap_slots(kind))
    slot, name = pick("Part to change", slots, lambda s: s[1])
    name = name.split(" (")[0]
    axle = which = None
    if kind == "trailer" and slot != fleet.BODY_SLOT:
        names = fleet.unit_names(save, units)
        if names:
            w = pick("Which trailer of the set", [(None, "Whole set")] + names, lambda x: x[1])
            which = w[0]
    if fleet.is_wheel_slot(slot):
        axles = list(fleet.axle_names(save, units, slot, which).items())
        if len(axles) > 1:
            a = pick("Axles", [(None, "All axles")] + axles, lambda x: x[1])
            axle = a[0]
    if slot == fleet.BODY_SLOT:
        opts = [(k, o["fits"]) for k, o in fleet.body_options(save, units).items()]
        label = lambda kv: f"{fleet.body_set_name(save.game, kv[0])}   (fits {kv[1]} of {len(units)})"
    else:
        opts = fleet.swap_options(save, units, slot, axle, which)
        label = lambda kv: (f"{fleet.part_name(save.game, kv[0])}   {money(save, fleet.part_price(save.game, kv[0]))}"
                            f"   (fits {kv[1]} of {len(units)})")
    if not opts:
        print(f"  No {name.lower()} can be changed on these {fleet.plural(kind)}.")
        return
    new = pick(f"New {name.lower()}", opts, label)[0]
    if slot == fleet.BODY_SLOT:
        order = fleet.plan_body_swap(save, units, new)
    else:
        order = fleet.plan_swap(save, units, slot, new, axle, which)
    new_name = fleet.body_set_name(save.game, new) if slot == fleet.BODY_SLOT else fleet.part_name(save.game, new)
    print(f"\n  {order.count} {kind}(s) get {name.lower()}: {new_name}")
    extras = (fleet.body_extras(save, order) if slot == fleet.BODY_SLOT
              else fleet.cab_extras(save, order) if slot in fleet.CAB_SLOTS else Counter())
    for (how, where, p), n in sorted(extras.items(), key=lambda kv: -kv[1]):
        if how.startswith("axle"):
            print(f"    {p} {where} axle(s) {'added (same wheels as the one before)' if how == 'axle on' else 'taken off'} (x{n})")
        else:
            what = {"on": "added", "off": "taken off", "changed": "becomes"}[how]
            thing = fleet.part_name(save.game, p)
            print(f"    {(where or '').split('/')[-1].replace('_', ' ')} {what}" + (f" {thing}" if how == "changed" else f": {thing}")
                  + f" (x{n})")
    if order.skipped:
        why = Counter(r for _, r in order.skipped)
        print("  Left as they are: " + ", ".join(f"{n} x {r}" if n > 1 else r for r, n in why.items()))
    if not order.count:
        return
    charge = state.get("charge", False)
    if charge:
        t = order.total
        print(f"  Money: {'costs ' + money(save, t) if t >= 0 else 'gives ' + money(save, -t) + ' back'} "
              f"(new parts' price minus {int(fleet.swap_share(save.game) * 100)}% of the old ones'; paint gets nothing back)"
              f"   Bank {money(save, save.money)} -> {money(save, save.money - t)}")
        if t > save.money:
            print("  Not enough money in the bank for this.")
            return
    else:
        print("  Money: Free - your bank balance is not changed.")
    if not ask_yes(f"Swap the {name.lower()}?", True):
        return
    fleet.apply_swap(save, order, charge=charge)
    paid = (f" (paid {money(save, order.total)})" if order.total >= 0 else f" (+{money(save, -order.total)})") if charge else ""
    state["changes"].append(f"{name.lower()} -> {new_name} on {order.count} {fleet.plural(kind)}{paid}")
    print("  Done (in memory). Use W to write the save.")


def sell(save, state):
    kind = "truck" if ask("Sell [T]rucks or t[R]ailers", "t").lower().startswith("t") else "trailer"
    units = choose_vehicles(save, kind)
    if not units:
        return
    order = fleet.plan_sell(save, kind, units)
    if order.count:
        print(f"\n  {order.count} {kind}(s) to sell - sale value {money(save, order.total)}")
    free = sum(1 for r in order.record.values() if r == "free")
    if free:
        print(f"  {free} of them were added FREE with this tool - they sell for {money(save, 0)}.")
    if order.skipped:
        why = Counter(r for _, r in order.skipped)
        print("  Not sold: " + ", ".join(f"{n} x {r}" if n > 1 else r for r, n in why.items()))
    if order.drivers_left:
        print(f"  {order.drivers_left} AI driver(s) lose their truck - they stay in their garage without one.")
    if not order.count:
        return
    charge = state.get("charge", False)
    print(f"  Money: {'Charge - ' + money(save, order.total) + ' goes to the bank' if charge else 'Free - bank not changed'}")
    if not ask_yes(f"Sell {order.count} {kind}(s)? They are deleted from the save when you write it"):
        return
    fleet.apply_sell(save, order, charge=charge)
    state["changes"].append(f"sold {order.count} {kind}s" + (f" (+{money(save, order.total)})" if charge else ""))
    print("  Done (in memory). Use W to write the save.")


def fleet_list(save):
    rows = fleet.fleet_rows(save)
    a = ask("Sort by [N]ame, [S]ells for, [R]epair, [C]ondition, [T]otal restore, [P]rofit", "n").lower()[:1]
    key = {"s": lambda r: -r.sells, "r": lambda r: -r.repair, "c": lambda r: r.stars,
           "t": lambda r: -r.restore, "p": lambda r: -(r.profit or 0)}.get(a, lambda r: (r.kind, r.name.lower()))
    km = "km" if save.game == "ETS2" else "miles"
    dist = (lambda k: k) if save.game == "ETS2" else (lambda k: round(k * 0.621371))
    print(f"\n  {'type':<8}{'vehicle':<34}{'plate':<12}{km:>10}  {'cond':<6}{'dmg':>5}"
          f"{'repair':>11}{'sells for':>13}{'restore':>13}{'profit':>14}")
    rows = sorted(rows, key=key)
    for r in rows:
        print(f"  {r.kind:<8}{r.name[:33]:<34}{(r.plate or '-')[:11]:<12}{dist(r.km):>10,}  {r.stars}/5   "
              f"{'' if r.damage is None else str(r.damage) + '%':>4}{money(save, r.repair) if r.repair else '-':>11}"
              f"{money(save, r.sells):>13}{money(save, r.restore):>13}"
              f"{'-' if r.profit is None else money(save, r.profit):>14}")
    print(f"  {len(rows)} in all - sells for {money(save, sum(r.sells for r in rows))}, "
          f"{sum(1 for r in rows if r.repair)} to repair ({money(save, sum(r.repair for r in rows))}), "
          f"{sum(1 for r in rows if r.stars < 5)} below 5 stars")
    if ask_yes("Save this list as a CSV file (Excel, Google Sheets)?", default=False):
        default = storage._documents() / fleet.fleet_csv_name(save)
        path = ask("File", str(default)).strip().strip('"') or str(default)
        try:
            n = fleet.write_fleet_csv(save, rows, path)
            print(f"  Saved {n} rows to {path}")
        except OSError as e:
            print(f"  Couldn't write it ({e}). If it is open in Excel, close it and try again.")


def repair_fleet(save, state):
    a = ask("[R]epair damage, re[P]lace worn parts or [T]otal restore", "r").lower()[:1]
    mode = {"p": "replace", "t": "restore"}.get(a, "repair")
    order = fleet.plan_repair(save, mode)
    if not order.count:
        print("  Nothing to do - " + {"repair": "no damage", "replace": "no damage or worn-in wear",
                                      "restore": "every vehicle is like new"}[mode] + " in the fleet.")
        return
    print(f"\n  {'#':>4}  {'type':<8}{'vehicle':<38}{'bill':>12}{'you pay':>12}")
    for i, (u, kind, bill, pay) in enumerate(order.units, 1):
        name = fleet.trailer_name(save, u) if kind == "trailer" else fleet.truck_name(save, u)
        print(f"  {i:>4}  {kind:<8}{name[:37]:<38}{money(save, bill):>12}{money(save, pay):>12}")
    print(f"  Total bill {money(save, order.bill)}, you pay {money(save, order.total)}"
          + {"repair": "   (Repair clears the damage; worn-in wear stays)",
             "replace": "   (Replace: new parts in every worn group)",
             "restore": "   (Total Restore: all wear and the stars' km to 0; the odometer stays)"}[mode])
    charge = state.get("charge", False)
    if charge and order.total > save.money:
        print(f"  Not enough money: the bank has {money(save, save.money)}.")
        return
    print(f"  Money: {'Charge - ' + money(save, order.total) + ' from the bank' if charge else 'Free - bank not changed'}")
    if not ask_yes(f"Service {order.count} vehicle(s)?"):
        return
    fleet.apply_repair(save, order, charge=charge)
    done = {"repair": "repaired", "replace": "replaced worn parts on", "restore": "restored"}[mode]
    state["changes"].append(f"{done} {order.count} vehicle(s)"
                            + (f" (-{money(save, order.total)})" if charge and order.total else ""))
    print("  Done (in memory). Use W to write the save.")


def list_motors(save, here=True):
    """Print the save's cars / buses, numbered. Returns [(unit, kind)]."""
    ms = fleet.owned_motors(save)
    if not ms:
        return ms
    print(f"  {'#':>4}  {'type':<5}{'vehicle':<38}{'price':>14}{'sells for':>14}  {'plate':<12}")
    value = fleet.sale_values(save, [u for u, _ in ms])
    for i, (u, k) in enumerate(ms, 1):
        status = fleet.motor_status(save, u) if here else ""
        from .savegame import _plate_text
        print(f"  {i:>4}  {k:<5}{fleet.truck_name(save, u)[:37]:<38}{money(save, save.price(u)):>14}"
              f"{money(save, value[u]):>14}  "
              f"{_plate_text(save.doc[u].get('license_plate')):<12}{'   <- ' + status if status else ''}")
    return ms


def pick_motors(save, ms, what):
    """Numbers / ranges from the list -> [unit] of one kind ([] = cancel)."""
    while True:
        s = ask(f"Which to {what} (numbers, 1,3-5)", "q").lower()
        if s in ("q", "0", ""):
            return []
        idx = parse_numbers(s, len(ms))
        picked = [ms[i - 1] for i in idx]
        if picked and len({k for _, k in picked}) == 1:
            return [u for u, _ in picked]
        print("  Not understood." if not picked else "  Pick cars or buses, not both at once.")


def motors_menu(save, state):
    print("\n  Your cars (ATS) and buses (ETS2). They have no garage slot: new ones wait at the car /"
          "\n  coach garage in the game, where you pick which one to drive.")
    ms = list_motors(save)
    if not ms:
        print("  This save has no cars or buses. Buy one in the game first (or copy one from another save).")
    act = ask("[C] copy   [F] copy from another save   [P] change parts   [S] sell   [Q] back", "q").lower()[:1]
    if act == "p" and ms:
        units = pick_motors(save, ms, "change parts on")
        if units:
            swap_parts(save, state, fleet.motor_kind(save, units[0]), units)
    elif act in ("c", "f"):
        src = save
        if act == "f":
            src = pick_other_save(save)
            if src is None:
                return
            print()
            ms = list_motors(src, here=False)
            if not ms:
                print("  That save has no cars or buses.")
                return
        elif not ms:
            return
        units = pick_motors(src, ms, "copy")
        if not units:
            return
        n = ask_int("Copies of each", 1, 50, 1)
        order = fleet.plan_motor(save, units, n, source=None if src is save else src)
        what = fleet.plural(order.kind)
        print(f"\n  Order: {order.count} {what if order.count != 1 else order.kind} - "
              + ", ".join(f"{fleet.truck_name(src, u)} ({money(save, p)})" for u, p in order.items)
              + (f", {n} of each" if n > 1 else "") + f" - value {money(save, order.total)}")
        label = what + (" (from another save)" if src is not save else "")
        confirm_and_apply(save, state, order, label)
    elif act == "s" and ms:
        units = pick_motors(save, ms, "sell")
        if not units:
            return
        order = fleet.plan_sell(save, fleet.motor_kind(save, units[0]), units)
        what = fleet.plural(order.kind) if order.count != 1 else order.kind
        if order.count:
            print(f"\n  {order.count} {what} to sell - sale value {money(save, order.total)} "
                  "(what the game pays: the price without the paint job, less km and wear)")
        if order.skipped:
            print("  Not sold: " + ", ".join(r for _, r in order.skipped))
        if not order.count:
            return
        charge = state.get("charge", False)
        print(f"  Money: {'Charge - ' + money(save, order.total) + ' goes to the bank' if charge else 'Free - bank not changed'}")
        if not ask_yes(f"Sell {order.count} {what}? They are deleted from the save when you write it"):
            return
        fleet.apply_sell(save, order, charge=charge)
        state["changes"].append(f"sold {order.count} {what}" + (f" (+{money(save, order.total)})" if charge else ""))
        print("  Done (in memory). Use W to write the save.")


def drivers_menu(save, state):
    c = fleet.driver_counts(save)
    print(f"\n  Drivers: {c['hired']} hired, {c['hireable']} can be hired ({c['pool_f']} women), "
          f"{c['no_driver']} trucks without a driver, {c['no_truck']} drivers without a truck.")
    act = ask("[H] give trucks drivers / hire   [D] dismiss   [L] relocate   [Q] back", "q").lower()[:1]
    if act == "h":
        gs = sorted_garages(save)
        show_garages(save, gs)
        chosen = [g.name for g in select_garages(save, gs) if g.owned]
        hire = ask_yes(f"Also hire drivers for trucks still without one ({money(save, fleet.DRIVER_HIRE_PRICE)} "
                       "each in Charge mode)?", True)
        order = fleet.plan_drivers(save, chosen, pair=True, hire=hire, across=True)
        print(f"  {len(order.moves)} idle driver(s) get a truck (free), {len(order.hires)} hired"
              + (f", {order.short} trucks still without one (pool ran out)" if order.short else ""))
        if not order.count:
            return
        charge = state.get("charge", False)
        if charge and order.cost > save.money:
            print("  Not enough money in the bank for the hiring fees.")
            return
        if ask_yes("Do it?", True):
            fleet.apply_drivers(save, order, charge=charge)
            state["changes"].append(f"drivers: {len(order.moves)} paired, {len(order.hires)} hired"
                                    + (f" (paid {money(save, order.cost)})" if charge and order.cost else ""))
            print("  Done (in memory). Use W to write the save.")
        return
    if act not in ("d", "l"):
        return
    gs = sorted_garages(save)
    labels = {g.name: g.label for g in gs}
    ds = [d for d in fleet.hired_drivers(save) if not fleet.can_change_driver(save, d["driver"])]
    if not ds:
        print("  No hired driver can be changed now (only idle ones waiting in their garage).")
        return
    ds.sort(key=lambda d: (fleet.name_key(labels.get(d["garage"], "")), -d["rating"]))
    print(f"\n  {'#':>4}  {'driver':<20}{'rating':>7}  {'garage':<22}truck")
    for i, d in enumerate(ds, 1):
        print(f"  {i:>4}  {d['name'][:19]:<20}{d['rating']:>7}  {labels.get(d['garage'], d['garage'])[:21]:<22}"
              f"{'yes' if d['truck'] else 'none'}")
    s = ask("Which drivers (numbers, ranges, 'all')", "q").lower()
    if s in ("q", ""):
        return
    idx = []
    for tok in s.replace(",", " ").split():
        if tok == "all":
            idx = list(range(1, len(ds) + 1))
        elif "-" in tok and all(x.isdigit() for x in tok.split("-", 1)):
            a, b = map(int, tok.split("-", 1))
            idx += list(range(min(a, b), max(a, b) + 1))
        elif tok.isdigit():
            idx.append(int(tok))
    picked = [ds[i - 1]["driver"] for i in dict.fromkeys(idx) if 1 <= i <= len(ds)]
    if not picked:
        return
    if act == "d":
        if ask_yes(f"Dismiss {len(picked)} driver(s)? Their trucks stay, without a driver"):
            n = fleet.dismiss_drivers(save, picked)
            state["changes"].append(f"dismissed {n} drivers")
            print("  Done (in memory). Use W to write the save.")
        return
    seats = {g.name: len(fleet.driver_slots(save, g.name)) for g in gs if g.owned}
    owned = [g for g in gs if seats.get(g.name, 0) >= len(picked)]
    if not owned:
        print(f"  No garage has {len(picked)} free driver seats.")
        return
    g = pick(f"Move them to (garages with {len(picked)}+ free driver seats)", owned,
             lambda g: f"{g.label}  ({seats[g.name]} free seats)")
    try:
        n = fleet.relocate_drivers(save, picked, g.name)
    except ValueError as e:
        print(f"  Not moved: {e}")
        return
    state["changes"].append(f"moved {n} drivers to {g.label}")
    print("  Done (in memory). Use W to write the save.")


def open_bank(save, state):
    if not bank.open_bank(save):
        print("  The bank is already open in this save.")
        return
    state["changes"].append("bank opened")
    print(f"  Bank screen unlocked, loan limit {money(save, bank.loan_limit(save))}. Use W to write the save.")


def show_stats(save):
    """[S] The career in numbers and the latest deliveries (only reads the save)."""
    from . import stats
    g = save.game
    ds = stats.deliveries(save)
    sm = stats.summary(save, ds)
    dist = (lambda km: f"{km:,} km") if g == "ETS2" else (lambda km: f"{round(km * 0.621371):,} miles")
    print(f"\n  Deliveries: {sm['deliveries']:,}, earned {money(save, sm['income'])} and {sm['xp']:,} XP, "
          f"{dist(sm['km'])} with cargo")
    print(f"  Average delivery: {money(save, sm['avg_income'])}, {dist(sm['avg_km'])}   Damaged cargo: "
          f"{sm['damaged']:,}   Jobs cancelled: {sm['cancelled']:,}")
    fuel = (f"{sm['fuel_litres']:,} litres" if g == "ETS2"
            else f"{round(sm['fuel_litres'] * 0.264172):,} gallons")
    print(f"  Driven in all: {dist(sm['driven_km'])}   Fuel bought: {fuel}   "
          f"Days on the road: {sm['days']:,}")
    if sm["top_cargo"]:
        print("  Most hauled: " + ", ".join(f"{stats.cargo_name(g, c)} ({n})" for c, n in sm["top_cargo"]))
    te = stats.truck_earnings(save)
    best = sorted(((u, e) for u, e in te.items() if e.days), key=lambda x: x[1].profit, reverse=True)[:5]
    if best:
        print("  Most profitable trucks (from the game's profit log):")
        for u, e in best:
            print(f"    {fleet.truck_name(save, u)[:40]:<41}{money(save, e.profit):>16}")
    n = ask_int("Show how many of the latest deliveries (0 = none)", 0, max(0, len(ds)), min(20, len(ds)))
    for d in ds[:n]:
        frm = stats.place(g, d.from_company, d.from_city) or "Special transport"
        to = stats.place(g, d.to_company, d.to_city) or "Special transport"
        print(f"  day {d.day + 1:>5}  {frm[:30]:<31}-> {to[:30]:<31}{stats.cargo_name(g, d.cargo)[:24]:<25}"
              f"{money(save, d.income):>13}  {dist(d.km)}" + (f"  damage {d.damage:.1%}" if d.damage else ""))


def career_menu(save, state):
    """[P] Your own money, level, skills, ADR classes, coach level and skills; quick fixes."""
    def lvl(kind, xp):
        t = career.level_table(save.game, kind)
        if not t:
            return f"XP {xp:,}"
        lv, into, need = career.level_of(xp, t)
        return f"level {lv} - {career.rank_name(lv, t)} (XP {xp:,}; {into:,} of {need:,} to the next)"

    def number(prompt, cur, top):
        s = ask(prompt, f"{cur:,}").replace(",", "").replace(" ", "")
        try:
            v = int(s)
            if 0 <= v <= top:
                return v
        except ValueError:
            pass
        print(f"  Please enter a whole number from 0 to {top:,}.")
        return None

    def done(changes):
        if changes:
            state["changes"].append("career: " + ", ".join(changes))
            print("  Done (in memory): " + ", ".join(changes) + ". Use W to write the save.")
        else:
            print("  Nothing changed.")

    while True:
        c = career.career(save)
        print(f"\n  Career   Bank {money(save, c['money'])}   {lvl('truck', c['xp'])}")
        print("  Skills: " + ", ".join(f"{n} {c['skills'][f]}" for f, n in career.TRUCK_SKILLS))
        adr = [str(num) for i, (num, _) in enumerate(career.ADR_CLASSES) if c["adr"] >> i & 1]
        print(f"  ADR classes: {', '.join(adr) if adr else 'none'}   (skill points in use: "
              f"{career.points_used(c)}; the game gives one per level)")
        if c["bus_xp"] is not None:
            print(f"  Coach {lvl('bus', c['bus_xp'])}")
            print("  Coach skills: " + ", ".join(f"{n} {c['coach'][f]}" for f, n in career.COACH_SKILLS))
        n_loans = len(save.bank.get_array("loans"))
        print(f"  Loans: {n_loans} ({money(save, bank.owed(save))} owed)   Tanks not full: "
              f"{len(career.needs_fuel(save))}   Trailers with cargo damage: {len(career.damaged_cargo(save))}")
        tired = career.tired_minutes(save)
        n_off, fines = career.offences(save)
        day, wd, hm = career.clock(save)
        hq = save.player.get("hq_city")
        print(f"  Your day: driving since last sleep {tired // 60} h {tired % 60:02d} min   Police record: "
              f"{n_off} offence(s)   Clock: day {day}, {wd} {hm}"
              + ("  (on a job)" if career.on_job(save) else "")
              + f"   Headquarters: {city_name(save.game, hq) if hq else '-'}")
        coach = "   [7] Coach level   [8] Coach skills" if c["bus_xp"] is not None else ""
        print(f"[1] Bank balance   [2] Level   [3] XP   [4] Skills   [5] ADR classes   [6] All skills to max{coach}\n"
              "[L] Pay off loans   [F] Refuel your vehicles   [D] Clear cargo damage   [U] Unlock earned game screens\n"
              "[Q] Free quick travel when the save loads   [J] Current job (cancel, deadline)\n"
              "[R] Rest   [C] Clear police record   [T] Move the clock   [H] Move headquarters   [Enter] Back")
        k = ask("Choose").lower()
        if not k:
            return
        if k == "r":
            done(["rested"] if career.rest(save) else [])
            continue
        if k == "j":
            job = career.current_job(save)
            if job is None:
                print("  You're not on a job.")
                continue
            j = career.job_summary(save, job)
            left = "no deadline" if j["left"] is None else f"{j['left'] // 60} h {j['left'] % 60:02d} min left"
            print(f"  {career.JOB_KINDS[j['kind']]}: {j['cargo']}, from {j['from']} to {j['to']}, "
                  f"{j['km']:,} km, {left}")
            a = ask("[C] Cancel it (no fee)   [D] Remove the deadline   [Enter] Back").lower()[:1]
            if a == "c":
                try:
                    how = career.cancel_job(save)
                except ValueError as e:
                    print(f"  {e}")
                    continue
                if how == "quick travel":
                    print("  When the save loads, the game cancels it without penalty (\"Game change "
                          "detected\") and shows its quick travel map: pick any visited city.")
                else:
                    print("  Cancelled: the job and the company trailer are removed; your truck stays put.")
                done(["current job cancelled"])
            elif a == "d" and j["left"] is not None:
                career.remove_deadline(save)
                done(["deadline of the current job removed"])
            continue
        if k == "q":
            try:
                career.schedule_quick_travel(save)
            except ValueError as e:
                print(f"  {e}")
                continue
            print("  When the save loads, the game shows its quick travel map (for your truck, then a "
                  "coach): pick any visited city, free.")
            done(["free quick travel when the save loads"])
            continue
        if k == "u":
            lk = career.unlock_earned_screens(save)
            if not lk:
                print("  No earned screen is locked. (Write save unlocks them anyway.)")
            done(["game screens unlocked: " + ", ".join(lk)] if lk else [])
            continue
        if k == "c":
            n = career.clear_record(save)
            done([f"police record cleared ({n} offence(s))"] if n else [])
            continue
        if k == "t":
            for i, (name, hour) in enumerate(career.CLOCK_CHOICES, 1):
                print(f"  {i}. {name} ({hour:02d}:00)")
            i = ask_int("Move the clock forward to", 1, len(career.CLOCK_CHOICES), 1)
            if career.on_job(save) and not ask_yes("You are on a job - this can make it late. Go on?"):
                continue
            career.skip_to(save, career.CLOCK_CHOICES[i - 1][1])
            day, wd, hm = career.clock(save)
            done([f"clock -> day {day}, {wd} {hm}"])
            continue
        if k == "h":
            ch = career.hq_choices(save)
            free = sorted((x for x, why in ch.items() if not why), key=lambda x: city_name(save.game, x))
            if not free:
                print("  No other garage of yours has an empty slot (no truck, no driver).")
                continue
            city = pick("New headquarters (your seat and your truck move there)", free,
                        lambda x: city_name(save.game, x))
            career.set_hq(save, city)
            done([f"headquarters -> {city_name(save.game, city)}"])
            continue
        if k == "1":
            v = number("Bank balance", c["money"], 10 ** 15)
            if v is not None:
                done(career.apply(save, {"money": v}))
        elif k in ("2", "7") and (k == "2" or c["bus_xp"] is not None):
            kind, key = ("truck", "xp") if k == "2" else ("bus", "bus_xp")
            t = career.level_table(save.game, kind)
            v = number("Level", career.level_of(c[key], t)[0], 100000)
            if v is not None:
                done(career.apply(save, {key: career.xp_for_level(v, t)}))
        elif k == "3":
            v = number("XP", c["xp"], 2 * 10 ** 9)
            if v is not None:
                done(career.apply(save, {"xp": v}))
        elif k == "4":
            new = {}
            for f, n in career.TRUCK_SKILLS:
                new[f] = ask_int(f"  {n} (0-{career.TRUCK_MAX})", 0, career.TRUCK_MAX, c["skills"][f])
            done(career.apply(save, {"skills": new}))
        elif k == "5":
            for i, (num, name) in enumerate(career.ADR_CLASSES):
                print(f"  {num}. {name}{'  (have)' if c['adr'] >> i & 1 else ''}")
            s = ask("Classes to have, e.g. 1 2 3 4 6 8 (all), or 0 for none", " ".join(adr) or "0")
            nums = [x for x in s.replace(",", " ").split() if x != "0"]
            idx = {str(num): i for i, (num, _) in enumerate(career.ADR_CLASSES)}
            if any(x not in idx for x in nums):
                print("  Use the class numbers 1 2 3 4 6 8.")
                continue
            done(career.apply(save, {"adr": sum(1 << idx[x] for x in nums)}))
        elif k == "6":
            new = {"skills": {f: career.TRUCK_MAX for f, _ in career.TRUCK_SKILLS}, "adr": career.ADR_ALL}
            if c["bus_xp"] is not None:
                new["coach"] = {f: career.COACH_MAX for f, _ in career.COACH_SKILLS}
            done(career.apply(save, new))
        elif k == "8" and c["bus_xp"] is not None:
            new = {f: ask_int(f"  {n} (0-{career.COACH_MAX})", 0, career.COACH_MAX, c["coach"][f])
                   for f, n in career.COACH_SKILLS}
            done(career.apply(save, {"coach": new}))
        elif k == "l":
            if not save.bank.get_array("loans"):
                print("  No loans.")
                continue
            charge = state.get("charge", False)
            print(f"  {money(save, bank.owed(save))} still owed. " + (
                "Charge mode: it comes off your bank balance." if charge
                else "Free mode: the loans are removed, your bank balance stays."))
            if ask_yes("Pay off all loans?", True):
                try:
                    n, owed = career.pay_off_loans(save, charge)
                except ValueError as e:
                    print(f"  Can't: {e}.")
                    continue
                done([f"{n} loan(s) paid off" + (f" ({money(save, owed)})" if charge else "")])
        elif k == "f":
            for i, (name, _) in enumerate(career.FUEL_LEVELS, 1):
                print(f"  {i}. {name}")
            i = ask_int("Fill the tanks to", 1, len(career.FUEL_LEVELS), 1)
            name, lv = career.FUEL_LEVELS[i - 1]
            n = career.refuel(save, lv)
            done([f"{n} vehicle(s) refuelled to {name}"] if n else [])
        elif k == "d":
            n = career.clear_cargo_damage(save)
            done([f"cargo damage cleared on {n} trailer(s)"] if n else [])
        else:
            print("  Unknown choice.")


def show_mods(save):
    prof = mods.profile_dir(save)
    if not prof:
        print("  This save isn't in a profile folder, so there is no mod list to show.")
        return
    on = mods.active_mods(prof, save.tool)
    print(f"\n  Mods on in this profile ({len(on)}), top of the list wins:")
    for i, e in enumerate(on, 1):
        print(f"  {i:>4}. {e.split('|', 1)[-1]}")
    pending = getattr(save, "mods_pending", None)
    if pending:
        print("  To be switched on when you write the save: " + ", ".join(v.split('|', 1)[-1] for v in pending.values()))
    print("  (Changing the order or switching mods on and off: use the window's Mods tab or the game's Mod Manager.)")


def unlock_dealers(save, state):
    print("\n  Unlocks the online truck and trailer dealer screens and marks every city's dealer"
          " as found\n  (what you'd otherwise get by driving to a dealer).")
    if not ask_yes("Unlock dealers?", True):
        return
    screens, cities = unlocks.unlock_dealers(save)
    if not screens and not cities:
        print("  Already unlocked - nothing to change.")
        return
    state["changes"].append("dealers unlocked")
    print(f"  Done (in memory): {screens} dealer screen(s) unlocked, {cities} dealer cities added. "
          "Use W to write the save.")


def unlock_recruit(save, state):
    total = len(unlocks.agency_cities(save))
    if not total:
        print("  The list of recruitment agency cities is missing - run tools\\build_price_table.py.")
        return
    print(f"\n  Unlocks the driver screens and marks all {total} recruitment agencies as found\n"
          "  (what you'd otherwise get by visiting an agency).")
    if not ask_yes("Unlock recruitment agencies?", True):
        return
    screens, cities = unlocks.unlock_recruitments(save)
    if not screens and not cities:
        print("  Already unlocked - nothing to change.")
        return
    state["changes"].append("recruitment agencies unlocked")
    print(f"  Done (in memory): {screens} driver screen(s) unlocked, {cities} agencies added. "
          "Use W to write the save.")


def visit_cities(save, state):
    total = len(unlocks.all_cities(save))
    print(f"\n  Cities visited: {len(save.economy.get_array('visited_cities'))} of {total}.")
    if not ask_yes("Mark every city as visited?", True):
        return
    added = unlocks.visit_all_cities(save)
    if not added:
        print("  Already all visited - nothing to change.")
        return
    state["changes"].append("all cities visited")
    print(f"  Done (in memory): {added} cities added. Use W to write the save.")


def write(save, state, force=False):
    if not state["changes"]:
        print("  Nothing to write.")
        return
    if storage.game_running(save.game) and not force:
        print(f"  {storage.GAMES[save.game]['exe']} is running. Close the game first - it would "
              "overwrite the edited save (or ignore it).")
        return
    new = [p for p in fleet.validate(save) if p not in state["baseline"]]
    if new:
        print("  The edit failed its checks - nothing written:")
        for p in new[:15]:
            print("    - " + p)
        return
    as_new = False
    if storage.is_cloud(save.slot_dir):
        print("  (Writing as a new save isn't offered: it doesn't work with Steam Cloud saves. It needs a "
              "profile with Steam Cloud sync turned off: in the game, edit the profile, Connectivity, untick "
              "'Steam cloud synchronisation'.)")
    else:
        as_new = ask("[O] Over this save (a backup is made first), or as a [N]ew save (the original "
                     "stays as it is)", "o").lower()[:1] == "n"
    if as_new:
        try:
            out = storage.write_new_slot(save)
        except (OSError, ValueError) as e:
            print(f"  Writing failed: {e}")
            return
        print(f"  Written as a new save: \"{storage.save_name(save)}\" (slot {out.name}); the original "
              "is untouched. From now on W writes to the new save.")
    else:
        dest = storage.backup(save)
        print(f"  Backup of the original save: {dest}")
        out = storage.write_save(save)
        print(f"  Written: {out}  (and the info.sii summary)")
    if getattr(save, "screens_unlocked", None):
        print("  Game screens unlocked (earned, but the game still had them greyed out): "
              + ", ".join(save.screens_unlocked))
    mw = getattr(save, "mods_written", None)
    if isinstance(mw, Exception):
        print(f"  Switching the mods on in profile.sii failed: {mw} - switch them on in the game's Mod Manager.")
    elif mw and mw[0]:
        print("  Mods switched on for this profile: " + ", ".join(e.split("|", 1)[-1] for e in mw[0])
              + f"  (backup of profile.sii: {mw[1]})")
    state["changes"].clear()


def restore_menu(save):
    bks = storage.list_backups(save)
    if not bks:
        print("  No backups for this save slot yet.")
        return False
    b = pick("Backups (newest first)", bks, lambda d: d.name)
    if b and ask_yes(f"Restore {b.name} over {save.slot_dir}? This replaces the current save files"):
        storage.restore(b, save.slot_dir)
        print("  Restored. Reloading the save.")
        return True
    return False


# ------------------------------------------------------------------------------- startup
def choose_save():
    games = storage.installed_games()
    if not games:
        print("No ATS or ETS2 profiles found. Use --save <folder> to open a save directly.")
        return None, None
    game = pick("Which game?", games, lambda g: storage.GAMES[g]["title"])
    profiles = storage.find_profiles(game)
    prof = pick("Profile", profiles, lambda p: f"{p.name}{'  (Steam Cloud)' if p.cloud else ''}")
    slots = prof.slots()
    if not slots:
        print("This profile has no saves.")
        return None, None
    slot = pick("Save (newest first) - tip: make a manual save in the game and pick it here",
                slots, storage.slot_label)
    return slot, game


def load(path, game):
    print(f"\nLoading {path} ...")
    save = SaveGame(path, game)
    print(f"  {save.game}  |  {save.source_format}  |  {len(save.doc.units):,} units")
    prof = storage.profile_name_of(save.slot_dir)
    if prof:
        print(f"  Profile: {prof}")
    if save.info.get("name"):
        print(f"  Save name: {save.info['name']}")
    w = save.version_warning()
    if w:
        print(f"  WARNING: {w}")
    if save.normalised:
        print("  Note: this file has non-standard spacing; it will be written in the standard layout.")
    pl = save.player
    owned = sum(1 for g in save.garages() if g.owned)
    print(f"  Bank: {money(save, save.money)}  |  garages owned: {owned}  |  trucks: "
          f"{len(pl.get_array('trucks'))}  |  trailers: {len(pl.get_array('trailers'))}  |  "
          f"drivers: {len(pl.get_array('drivers'))}")
    return save


def main(argv=None):
    ap = argparse.ArgumentParser(description=APP)
    ap.add_argument("--save", help="save slot folder (or game.sii) to open directly")
    ap.add_argument("--game", choices=list(storage.GAMES), help="ATS or ETS2 (with --save)")
    ap.add_argument("--force", action="store_true", help="write even if the game is running")
    ap.add_argument("--version", action="version", version=f"{APP} {__version__}")
    ap.add_argument("--diagnose", action="store_true",
                    help="print the details a bug report needs (personal details taken out) and quit")
    args = ap.parse_args(argv)
    # output sent to a file / pipe gets the Windows code page, which has no 'ł' (Łódź) or '€'
    for stream in (sys.stdout, sys.stderr):
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass

    if args.diagnose:
        from . import diagnose
        print(diagnose.report())
        return 0
    print(f"{APP} {__version__}\n")
    if args.save:
        path, game = Path(args.save), args.game
    else:
        path, game = choose_save()
        if not path:
            return 1
    save = load(path, game)
    state = {"changes": [], "cloner": fleet.Cloner(save), "baseline": fleet.validate(save)}
    if state["baseline"]:
        print(f"  Note: the save already has {len(state['baseline'])} oddity(ies) before any change "
              "(left as they are).")

    while True:
        pending = f"  ({len(state['changes'])} unsaved change(s))" if state["changes"] else ""
        print(f"\n  Bank {money(save, save.money)}   Money: {money_mode(state)}")
        print(f"[1] Buy trucks   [2] Buy trailers   [3] Show garages   [4] Used trucks   [5] Used trailers   [6] Copy from save\n"
              f"[7] Swap parts   [8] Sell   [F] Repair fleet   [L] Fleet list   [G] Fleet map   [9] Drivers   [V] Cars & buses   [O] Mods list   [U] Unlock dealers\n"
              f"[P] Career (money, level, skills, your day)   [S] Statistics   [A] Unlock agencies   "
              f"[C] Visit all cities   [B] Open bank   [M] Free/Charge   [W] Write save   [R] Restore backup   [D] Diagnose   [Q] Quit{pending}")
        c = ask("Choose").lower()
        if c == "m":
            state["charge"] = not state.get("charge", False)
            print(f"  Money mode: {money_mode(state)}")
        elif c == "1":
            buy_trucks(save, state)
        elif c == "4":
            buy_used(save, state)
        elif c == "2":
            buy_trailers(save, state)
        elif c == "5":
            buy_used_trailers(save, state)
        elif c == "6":
            copy_from_save(save, state)
        elif c == "7":
            swap_parts(save, state)
        elif c == "8":
            sell(save, state)
        elif c == "f":
            repair_fleet(save, state)
        elif c == "l":
            fleet_list(save)
        elif c == "g":
            from . import fleetmap
            try:
                print(f"  Fleet map opened in your browser: {fleetmap.open_map(save)}")
            except OSError as e:
                print(f"  Couldn't write the map page ({e}).")
        elif c == "9":
            drivers_menu(save, state)
        elif c == "v":
            motors_menu(save, state)
        elif c == "o":
            show_mods(save)
        elif c == "d":
            from . import diagnose
            print("\n" + diagnose.report() + "\n\n  (Paste the text above into your bug report on GitHub.)")
        elif c == "s":
            show_stats(save)
        elif c == "p":
            career_menu(save, state)
        elif c == "b":
            open_bank(save, state)
        elif c == "3":
            show_garages(save, sorted_garages(save))
        elif c == "u":
            unlock_dealers(save, state)
        elif c == "a":
            unlock_recruit(save, state)
        elif c == "c":
            visit_cities(save, state)
        elif c == "w":
            write(save, state, args.force)
        elif c == "r":
            if state["changes"] and not ask_yes("Discard the unsaved changes?"):
                continue
            if restore_menu(save):
                save = load(save.slot_dir, save.game)
                state = {"changes": [], "cloner": fleet.Cloner(save), "baseline": fleet.validate(save)}
        elif c == "q":
            if state["changes"] and not ask_yes("Quit without writing the changes?"):
                continue
            return 0
