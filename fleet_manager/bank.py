"""Bank loans, written the way the game writes them.

A loan in the save (seen in an ATS save after taking a 10,000 loan in-game):

    bank : ... { loans: 1  loans[0]: _nameless.193.829e.46b8 ... }
    bank_loan : _nameless.193.829e.46b8 {
     amount: 10000            <- still owed (goes down as it is paid back)
     original_amount: 10000
     time_stamp: 32075        <- economy.game_time when taken
     interest_rate: &3e6b851f <- 0.23 as a hex float
     duration: 4              <- weeks
    }
and the loan money is added to bank.money_account.

The loan offers are from the game's def/bank_data.sii. bank.loan_limit caps what can be owed
in total (500,000; 0 until the bank is open - see open_bank).
"""

import struct

from . import sii

# (amount, interest rate, weeks) per game, from def/bank_data.sii
OFFERS = {
    "ATS": [(10000, 0.23, 4), (50000, 0.20, 6), (100000, 0.18, 8), (400000, 0.12, 10)],
    "ETS2": [(10000, 0.23, 5), (50000, 0.20, 5), (100000, 0.18, 5), (400000, 0.12, 10)],
}


# A new profile starts with the bank locked: "screen.bank" is in economy.screen_access_list
# (the list of LOCKED screens), bank.app_enabled is false and bank.loan_limit is 0. Once the
# game opens it, the screen is unlocked, app_enabled is true and loan_limit is 500,000 (seen in
# every ATS and ETS2 save on the test PC). Nothing about the bank is in info.sii.
BANK_SCREEN = '"screen.bank"'
OPEN_LOAN_LIMIT = 500000


def is_open(save):
    return (BANK_SCREEN not in save.economy.get_array("screen_access_list")
            and save.bank.get("app_enabled") == "true")


def open_bank(save):
    """Unlock the bank screen and its loans, as the game does. Returns True if anything changed."""
    if is_open(save) and int(save.bank.get("loan_limit", "0")) > 0:
        return False
    eco = save.economy
    eco.set_array("screen_access_list", [s for s in eco.get_array("screen_access_list") if s != BANK_SCREEN])
    save.bank.set("app_enabled", "true")
    if int(save.bank.get("loan_limit", "0")) <= 0:
        save.bank.set("loan_limit", str(OPEN_LOAN_LIMIT))
    return True


def loan_limit(save):
    """The bank's limit; a bank that isn't open yet gets the normal limit once opened."""
    lim = int(save.bank.get("loan_limit", "0"))
    return lim if lim > 0 else OPEN_LOAN_LIMIT


def hex_float(x):
    return "&" + struct.pack(">f", x).hex()


def loans(save):
    return [save.doc[n] for n in save.bank.get_array("loans") if n in save.doc]


def owed(save):
    return sum(int(u.get("amount", "0")) for u in loans(save))


def loan_room(save):
    """How much more the player may borrow."""
    return max(0, loan_limit(save) - owed(save))


def plan_loans(save, need):
    """The game's loan offers that cover `need`, fewest and cheapest first:
    as many big loans as needed, then the smallest offer that covers the rest.
    Returns a list of offers, or None if the bank won't lend that much."""
    if need <= 0:
        return []
    offers = sorted(OFFERS[save.game])
    room = loan_room(save)
    picked = []
    left = need
    big = offers[-1]
    while left > big[0]:
        picked.append(big)
        left -= big[0]
    picked.append(next(o for o in offers if o[0] >= left))
    if sum(o[0] for o in picked) > room:
        return None
    return picked


def take_loans(save, offers):
    """Add the loans to the save and their money to the bank account (opening the bank first if
    the profile hasn't got it yet, so the loans show in the game). Returns the amount."""
    if offers:
        open_bank(save)
    names = save.bank.get_array("loans")
    total = 0
    for amount, rate, weeks in offers:
        u = sii.Unit("bank_loan", save.ids.new(), [
            ("amount", str(amount)), ("original_amount", str(amount)),
            ("time_stamp", save.game_time), ("interest_rate", hex_float(rate)),
            ("duration", str(weeks))])
        save.doc.add(u)
        names.append(u.name)
        total += amount
    save.bank.set_array("loans", names)
    save.bank.set("money_account", str(save.money + total))
    return total


def describe(offers, fmt):
    """'2 x 400,000 + 1 x 50,000' style text."""
    from collections import Counter
    c = Counter(o[0] for o in offers)
    rates = {o[0]: o for o in offers}
    return ", ".join(f"{n} x {fmt(a)} ({rates[a][1]:.0%}, {rates[a][2]} weeks)"
                     for a, n in sorted(c.items(), reverse=True))
