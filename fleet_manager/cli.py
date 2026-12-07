"""Text menu for the ATS/ETS2 Fleet Manager (Free or Charge mode)."""

import argparse
import sys
from pathlib import Path

from . import bank, fleet, storage, unlocks
from .savegame import SaveGame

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


def pick_template(save, kind):
    ts = save.templates(kind)
    if not ts:
        print(f"\n  This save has no {kind}s to copy. Buy and configure one in the game first.")
        return None
    print(f"\n  Your {kind}s (pick the one to copy):")
    print(f"  {'#':>4}  {'model':<34}{'price':>16}  {'garage':<18}{'plate'}")
    for i, t in enumerate(ts, 1):
        print(f"  {i:>4}  {t.model[:33]:<34}{money(save, t.price):>16}  {t.garage[:17]:<18}"
              f"{t.plate}{f'   <- {t.role}' if t.role else ''}")
    n = ask_int(f"Which {kind}", 0, len(ts), allow=("q",))
    if n in ("q", 0):
        return None
    return ts[n - 1]


def show_order(save, order, cities):
    from collections import Counter
    if order.kind == "truck":
        per = Counter(g for g, _ in order.placements)
    else:
        per = Counter(order.placements)
    print(f"\n  Order: {order.count} x {order.kind}  ({money(save, order.unit_price)} each, "
          f"value {money(save, order.total)})")
    for g, n in per.items():
        extra = " (buy as large)" if g in order.buy else " (upgrade to large)" if g in order.upgrade else ""
        print(f"    {cities[g]:<22} +{n}{extra}")
    if order.shortfall:
        n = order.shortfall
        print(f"  {n} {order.kind}{'s' if n != 1 else ''} {'don' if n != 1 else 'doesn'}'t fit "
              "in the chosen garages!")
    _, from_defs, unknown = save.price_detail(order.template)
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
    if ask_yes(f"Add these {label}?", True):
        if charge and loans:
            got = bank.take_loans(save, loans)
            state["changes"].append(f"loan {money(save, got)}")
        fleet.apply(save, order, state["cloner"], charge=charge)
        paid = f" (paid {money(save, order.grand_total)})" if charge else ""
        state["changes"].append(f"+{order.count} {label}{paid}")
        print("  Done (in memory). Use W to write the save.")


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
    confirm_and_apply(save, state, order, f"{t.model} trucks")


def buy_used(save, state):
    offers = sorted(fleet.used_offers(save), key=lambda o: o.days_left)  # ending soonest first
    if not offers:
        print("\n  The used-truck market in this save is empty.")
        return
    ats = save.game == "ATS"
    print(f"\n  Used trucks for sale:")
    print(f"  {'#':>4}  {'model':<28}{'used price':>14}{'new price':>14}{'miles' if ats else 'km':>10}{'wear':>6}  ends in")
    for i, o in enumerate(offers, 1):
        d = round(o.km * 0.621371) if ats else o.km
        print(f"  {i:>4}  {o.model[:27]:<28}{money(save, o.price):>14}{money(save, o.new_price):>14}{d:>10,}"
              f"{o.wear:>6.0%}  {o.days_left:.1f} game days")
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
    confirm_and_apply(save, state, order, f"used {o.model} trucks" + (" (as new)" if as_new else ""))


def buy_trailers(save, state):
    t = pick_template(save, "trailer")
    if not t:
        return
    gs = sorted_garages(save)
    show_garages(save, gs)
    chosen = select_garages(save, gs)
    per = ask_int("How many per garage?", 1, 1000)
    buy = any(not g.owned for g in chosen) and ask_yes("Buy the chosen garages you don't own (as large)?")
    names = [g.name for g in chosen]
    order = fleet.plan_trailers(save, t.unit, names, per, buy)
    if order.region_skipped:
        print(f"  {len(order.region_skipped)} of the chosen garages are outside the countries this trailer set is"
              f" allowed in ({order.region_skipped[0][1]}).\n  It drives fine there, but the game won't let you"
              " change its parts in those garages.")
        if ask_yes("Put it in those garages anyway?"):
            order = fleet.plan_trailers(save, t.unit, names, per, buy, outside_region=True)
    if not order.count:
        print("  None of the chosen garages can take it (not owned, or outside its countries).")
        return
    show_order(save, order, {g.name: g.label for g in gs})
    confirm_and_apply(save, state, order, f"{t.model} trailers")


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
    dest = storage.backup(save)
    print(f"  Backup of the original save: {dest}")
    out = storage.write_save(save)
    print(f"  Written: {out}  (and the info.sii summary)")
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
    args = ap.parse_args(argv)

    print(f"{APP}\n")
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
        print(f"[1] Buy trucks   [2] Buy trailers   [3] Show garages   [4] Used trucks   [U] Unlock dealers   [A] Unlock agencies   [C] Visit all cities\n"
              f"[M] Free/Charge   [W] Write save   [R] Restore backup   [Q] Quit{pending}")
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
