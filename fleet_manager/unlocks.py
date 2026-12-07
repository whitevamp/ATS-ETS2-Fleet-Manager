"""Unlocking things a new profile would normally have to discover by driving."""

# economy.screen_access_list is the list of LOCKED menu screens (the game starts from
# /def/initial_save/normal/locked_screens.sui and removes an entry when you unlock it).
# These are the truck/trailer dealer screens ("You need to visit a truck dealer first").
DEALER_SCREENS = [
    '"truck.dealer_map"', '"truck.eshop"', '"truck.eshop.used_trucks"',
    '"trailer.dealer"', '"trailer.eshop"', '"truck.upgrades"', '"trailer.upgrades"',
]


# The driver screens a new profile has locked until you find a recruitment agency.
RECRUIT_SCREENS = ['"screen.recruit"', '"screen.recruit_map"', '"screen.driverman"']


def agency_cities(save):
    """Cities with a recruitment agency (found on the game's map; parts_info "_agencies")."""
    from .savegame import part_info
    return list(part_info(save.game).get("_agencies", []))


def unlock_recruitments(save):
    """Unlock the driver screens and mark every recruitment agency as found (what visiting one
    does). Returns (screens unlocked, agencies added)."""
    eco = save.economy
    locked = eco.get_array("screen_access_list")
    keep = [s for s in locked if s not in RECRUIT_SCREENS]
    if len(keep) != len(locked):
        eco.set_array("screen_access_list", keep)
    have = eco.get_array("unlocked_recruitments")
    added = [c for c in agency_cities(save) if c not in set(have)]
    if added:
        eco.set_array("unlocked_recruitments", have + added)
    return len(locked) - len(keep), len(added)


def all_cities(save):
    """Every city on the save's map: the cities of all companies (company.volatile.<co>.<city>)
    plus the garage cities. This is the list the game itself fills in as you drive."""
    eco = save.economy
    out = {}
    for c in eco.get_array("companies"):
        out.setdefault(c.rsplit(".", 1)[-1], None)
    for g in eco.get_array("garages"):
        out.setdefault(g.split(".", 1)[1], None)
    return list(out)


def unlock_dealers(save):
    """Unlock the online truck/trailer dealer screens and mark every city's dealer as found.
    Returns (screens unlocked, dealer cities added)."""
    eco = save.economy
    locked = eco.get_array("screen_access_list")
    keep = [s for s in locked if s not in DEALER_SCREENS]
    eco.set_array("screen_access_list", keep)
    dealers = eco.get_array("unlocked_dealers")
    have = set(dealers)
    added = [c for c in all_cities(save) if c not in have]
    eco.set_array("unlocked_dealers", dealers + added)
    return len(locked) - len(keep), len(added)


def visit_all_cities(save):
    """Mark every city as visited (what driving through it does). Returns cities added."""
    eco = save.economy
    vc, cnt = eco.get_array("visited_cities"), eco.get_array("visited_cities_count")
    if len(cnt) != len(vc):
        cnt = (cnt + ["1"] * len(vc))[:len(vc)]
    have = set(vc)
    added = [c for c in all_cities(save) if c not in have]
    eco.set_array("visited_cities", vc + added)
    eco.set_array("visited_cities_count", cnt + ["1"] * len(added))
    return len(added)
