# ATS / ETS2 Fleet Manager

[![VirusTotal](https://img.shields.io/badge/VirusTotal-2%2F72%20(false%20positives)-yellow)](https://www.virustotal.com/gui/file/15520af836c9644f2bdef9f61988abc1eddd0822225420442d7c790f6d718d7c)

A fleet manager and save editor for **American Truck Simulator** and **Euro Truck Simulator 2**.

> **Version 0.9.0, status: BETA.** Back up your saves, and please [report any bugs you find](https://github.com/whitevamp/ATS-ETS2-Fleet-Manager/issues).

---

## A few words first

Yes, I know how to program in Python. I just didn't want to spend a huge amount of time
writing this app myself (call me lazy if you like). So I had an AI, Claude by Anthropic,
write the code for me.

That does **not** mean I described what I wanted and shipped whatever came out. I tested
every step of the app as it was built. When I found an error or something that didn't
behave the way the game does, I got it fixed before moving on. Many features were built by
comparing my in-game results with what the app does: the prices in the shops, what the
game writes to the save, and how drivers, trailers and parts behave. The app was adjusted
until it matched.

So far I have put about **50 hours of testing** into it, on **more than 30 save files across
ATS and ETS2**. In that time I found no remaining errors and **no save-game corruption**.
If you want to use it, go ahead and enjoy it. If not, no hard feelings; there are other
tools out there.

### Why this exists

It started small. I wanted a simple way to change a few things in my ATS/ETS2 save files
for testing, and I didn't feel like editing them by hand. Over time it grew into a full
**ATS/ETS2 fleet manager**. You can buy, copy, sell and customise trucks and trailers, run
your drivers, manage your mods, and more.

### About the "cheat" parts

Some features can be used as cheats, but **none of them are forced on you**. Take buying
trucks as an example. There is a money switch at the top of the window:

- **Charge my bank account**: you pay what the game would charge (and you can take bank
  loans if you are short), or
- **Free**: you make the conscious choice to get it for nothing.

The choice is entirely yours, the player, not the app's. Things bought in Free mode are
remembered, so selling them later doesn't turn into free money (see *Sell* below).

### It's a beta

There may be bugs I didn't catch, especially with mods, map DLCs I don't own, or setups
that differ from mine. **Please [report any bugs you find](https://github.com/whitevamp/ATS-ETS2-Fleet-Manager/issues)**, ideally with:

- the game, and whether it is ATS or ETS2
- what you clicked
- what you expected, and what happened instead

The app makes a backup before every write, so you can always go back (see *Safety*).

With that out of the way, here is what this app can do for your ATS/ETS2 playthrough, and
how to set it up and use it.

---

## Contents

- [Setup](#setup)
- [Safety: backups and the game being closed](#safety-backups-and-the-game-being-closed)
- [What the app can do](#what-the-app-can-do)
- [Updating the game data after a game or DLC update](#updating-the-game-data-after-a-game-or-dlc-update)
- [Files the app creates](#files-the-app-creates)
- [Running the tests](#running-the-tests)
- [For developers: game file notes](#for-developers-game-file-notes)
- [Fun facts about ATS and ETS2](#fun-facts-about-ats-and-ets2)
- [Reporting bugs](#reporting-bugs)
- [Credits](#credits)

---

## Setup

### Requirements

- **Windows**, with ATS and/or ETS2 installed through Steam.
- **Python 3** (only when running from source, not for the Windows program), with tkinter (the standard Windows installer from python.org includes it).
  The app is developed on Python 3.14.
- **Nothing else needs installing.** The app only uses Python's standard library.
  - Optional: if **Pillow** is installed, the Mods tab shows mod icons. Without it, the
    Mods tab still works, just without pictures.

### Get the app

**Easiest: the Windows program.** No Python needed. On the
[Releases page](https://github.com/whitevamp/ATS-ETS2-Fleet-Manager/releases), download
`ATS-ETS2-Fleet-Manager-<version>-windows.zip` and unzip it to a folder of your own (Documents
or the Desktop, not Program Files: the app keeps its backups and settings next to it). Close
the game and double-click `FleetManager.exe`. Windows SmartScreen may warn the first time:
choose *More info*, then *Run anyway*.

#### Antivirus and verifying the download

- **Why a few antivirus engines may flag it:** `FleetManager.exe` is built from this Python
  source with [Nuitka](https://nuitka.net) (a standalone folder, not a single self-extracting
  file) and is **not code-signed**: signing certificates cost hundreds of dollars a year. Some
  heuristic / machine-learning engines (for example Bkav Pro and DeepInstinct) flag unsigned
  programs like this, while the major engines (Microsoft Defender, Malwarebytes, Bitdefender,
  Kaspersky and others) report it clean.
- **Check your download (SHA-256)** for version 0.9.0. In PowerShell:
  `Get-FileHash .\ATS-ETS2-Fleet-Manager-0.9.0-windows.zip`
  - `ATS-ETS2-Fleet-Manager-0.9.0-windows.zip`:
    `15520af836c9644f2bdef9f61988abc1eddd0822225420442d7c790f6d718d7c`
    ([VirusTotal report](https://www.virustotal.com/gui/file/15520af836c9644f2bdef9f61988abc1eddd0822225420442d7c790f6d718d7c))
  - `FleetManager.exe` (in the zip's folder):
    `4bbd1e21b130a93d908e19bcfe6b8f6a8a45328272e38073b8cc6df2fe054441`
    ([VirusTotal report](https://www.virustotal.com/gui/file/4bbd1e21b130a93d908e19bcfe6b8f6a8a45328272e38073b8cc6df2fe054441))
- **Rather not run a prebuilt program?** All the source is in this repository: run it with
  Python as below (`FleetManager.bat` or `python -m fleet_manager`). It needs only Python's
  standard library; Pillow is optional, for mod icons.

**Or run it from source with Python** (needs the requirements above). Either:

- On the [GitHub page](https://github.com/whitevamp/ATS-ETS2-Fleet-Manager), click **Code → Download ZIP** and unzip it anywhere you
  like, or
- clone it with git:

```powershell
git clone https://github.com/whitevamp/ATS-ETS2-Fleet-Manager.git
```

### Start it

1. Open the `ATS-ETS2-Fleet-Manager` folder.
2. Close the game. You may read a save while the game runs, but you can only write with
   the game closed.
3. Double-click **`FleetManager.bat`**.

Or, from a terminal in the app folder:

```powershell
python -m fleet_manager
```

Other ways to start it:

| Command | What it does |
|---|---|
| `python -m fleet_manager` | Opens the window (same as FleetManager.bat). |
| `python -m fleet_manager --save "<save slot folder>" --game ATS` | Opens one save directly (`--game ATS` or `--game ETS2`). |
| `python -m fleet_manager --version` | Prints the app's version. |
| `python -m fleet_manager --diagnose` | Prints the Diagnose report for a bug report and quits. |
| `python -m fleet_manager --text` | A text menu in the terminal. It can do what the window does (buy, used trucks and trailers, copy from another save, swap parts including body, cabin and chassis, sell, repair, replace or restore the whole fleet, a fleet overview list, drivers, cars and buses (copy, sell, change parts), your career (money, level, skills, quick fixes), unlocks, open the bank), Free or Charge mode, with the same mod check on copies. Trailers can be bought or copied as a set: type several numbers (`1,3,5-7`) or `each` for one of each kind you own. Changing the mod list itself is window-only; the text menu can show it. |

### First run

1. Pick the **game** (ATS or ETS2), then your **profile**, then a **save**.
   - Profiles are found in your Documents folder and in Steam Cloud (userdata).
   - You can also open any save folder by hand.
2. Encrypted saves are decoded automatically. The tool for this, `tools\ets2-decrypt.exe`,
   comes with the app. You don't need to change the game's `g_save_format` setting.
3. Make your changes. The preview on each tab shows exactly what will happen, and what it
   will cost, before anything is changed.
4. Click **Write save**. A backup is made first, then the save is written. Or click **Write
   as new save** to keep the original as it is (see below).
5. Start the game and load that save.

---

## Safety: backups and the game being closed

- **Automatic backup before every write.** Backups are stored next to the app in
  `backups\<game>\<profile>\<save slot>\<date-time>\`. Use **Restore a backup...** to put
  one back.
- **Mod list changes have their own backups.** The profile's `profile.sii` is backed up to
  `backups\<game>\<profile>\_profile\<date-time>\` before the mod list is saved. Use
  **Restore a mod-list backup...** on the Mods tab to put one back.
- **Write as new save** (text menu: **W**, then **N**) writes your edit into a new save of the
  same profile, the next free slot number, named like *Autosave (edited)*. The original stays as
  it is, and from then on **Write save** writes to the new one. It's read back after writing; a
  new save that didn't come out right is removed. Checked in game: the new save is listed and
  loads.
  - **It doesn't work with Steam Cloud saves.** It needs a profile with Steam Cloud sync turned
    off. You can turn it off for an existing profile in the game: edit the profile,
    *Connectivity*, untick **Steam cloud synchronisation** (or untick it when creating a
    profile). Then open the save in the app again. The game only lists cloud
    saves it wrote itself, so a new save made by the app would never show; the app says so
    and writes nothing.
  - With a cloud profile you can still keep the original: make a spare save in the game,
    close the game, open that spare save in the app and use the normal **Write save** on it.
- **Writes are refused while the game is running.** The game would overwrite your changes
  anyway, or get confused by them.
- **The save is checked before it is written.** Broken links between units, drivers in two
  places, a garage with fewer driver seats than truck slots, one truck or trailer given to two
  drivers (you count as one), and trailer data the game wouldn't own are caught before anything
  is written.
- **Nothing changes until you click Write save.** If you quit or open another save with
  changes not yet written, the app asks first.
- **Written saves are plain text.** The game reads plain-text saves without any problem.
- **The app works offline.** Its only network use is the optional *Check mod names on the
  Steam Workshop* box on the Mods tab. That box is off by default. When it is on, it sends
  only the Workshop item numbers, with no login and no account details.

---

## What the app can do

Most lists in the app can be sorted by clicking a column heading. Click the same heading
again to reverse the order. Hovering over a truck or trailer shows a card like the game's
own, with engine, gearbox, axles, size, weights, km and part wear.

### Main window

- Pick the game, profile and save, or open a save folder by hand.
- **Money switch: Free / Charge my bank account.**
  - In Charge mode, the preview shows the cost, your bank balance now, and your balance
    after.
  - An order you can't pay for is refused.
  - Tick **Take bank loans** to cover a shortfall with the game's own loan offers, up to
    the game's loan limit.
- **Write save**, **Write as new save**, **Restore a backup...**, and **Open another save**.

### Garage list (left side)

- All garages, with **real city names** (Athens, Cologne, Munich and so on, as the English
  game shows them). Where two cities share a name, the state or country is added
  ("Aberdeen, SD" / "Aberdeen, WA").
- Show owned / not owned / all garages, and a **Find** box. Searching ignores accents, so
  "lodz" finds Łódź.
- Columns: free truck slots, trucks / slots, trailers parked, drivers, women, men. All
  are sortable.
- Your **HQ** and the garage your own truck is in are pinned to the top.
- Quick tick buttons:
  - Tick owned
  - Tick shown
  - Clear
  - **Tick owned with free truck slots**
  - **Tick owned with free driver slots**

### Buy trucks

- Buy copies of any truck you own, with its exact parts and paint.
- Identical trucks are **grouped** ("Volvo FH ×12"); you can switch grouping off.
- Your own truck and the last-driven truck are pinned at the top.
- How many:
  - **This many in total** (spread over the ticked garages),
  - **This many per garage**, or
  - **Fill every free slot**.
- **Buys or upgrades garages** when a ticked garage you don't own, or a small one, is
  needed. It charges the game's garage prices in Charge mode.
- **Also hire drivers for these trucks.** Choose Anyone / Women only / Men only, a minimum
  driver's rating, minimum skills, and most experienced or highest rated first.
- Prices come from the game's own part prices, so they match the dealer.
- **Mod check on every copy.** If the truck or trailer you copy has a part from a mod that
  isn't switched on in this profile (for example a paint job from a mod you've since turned
  off), the preview says so. Before copying, you can switch the mod on, copy without it, or
  cancel. Without the mod, the game treats that part as a "Missing MOD" and refunds it in
  the truck shop. This works the same on Buy trucks, Used trucks, Buy trailers and Copy from
  save.

### Used trucks

- The game's own **used truck market** from your save, with price, km, part wear,
  maintenance cost, engine, gearbox, fuel tank, steering side and when the offer ends.
- Buy one **as it is**: the used price, keeping its km and wear. The offer is removed from
  the market, as when you buy it in the game.
- Or buy it **as new**: the new price, 0 km and no wear. The offer stays.
- A **Sells for** column shows what the game would pay for each truck once it is yours. The
  dealer's prices go up and down at random, so some trucks sell for more than they cost.
  Those are shown in **green**.
- A **Condition** column shows the game's condition stars (★★★★☆). The hover cards for
  your own trucks and trailers show them too.
- The hover cards of your own trucks, trailers, cars and buses also show the game's service prices:
  **Repair all** (each part's price × its damage; it fixes the damage but leaves the worn-in
  wear, so the damage bar ends at a few %) and **Replace all** (the parts' full price; back
  to 0%; trailer cards leave the % out). The wheels are the tyres only. Checked in game on a
  bus, two cars, a truck and a trailer, every row exact. A **You pay** line shows what the
  game's insurance leaves you to pay: its coinsurance (read from the save, normally 10%, at
  least $1,000). Exact on 5 bills in ATS. ETS2 has no coinsurance: you pay the full bill there.
- A **Total Restore** column shows what the game's service charges to make the truck like
  new: $1,000 plus 1.1 × the price of every part (each rounded down), paint included but
  lights, toys and horns left out. Checked in game on 13 trucks, a car and a bus, all exact.
- The same count choices and driver hiring as Buy trucks.

### Buy trailers

- Buy copies of trailers you own, including doubles, B-doubles and HCT sets.
- Pick several trailers to buy them as a **set**. Each ticked garage gets the whole set.
- **One of each kind I own** highlights one trailer per configuration with one click.
- Identical trailers are grouped.
- Trailer hover card: the game's name for it (for example "A-SNZ-20 Wooden-Aluminum Lowboy
  Triple"), body, chassis, axles, length, weights, coupled units, km and wear.
- **Region lock**: trailers that can only be used in some countries or states are flagged.
  You can override the lock, and the app shows a clear warning when you do.

### Used trailers

- The game has no used trailer market, so the app makes its own offers in **km bands**,
  with matching wear and lower prices. Each one is priced at what the game pays when you
  sell it, so it sells back for what it cost.
- A **Total Restore** column shows what the game charges to make the trailer like new
  (checked in the game).

### Copy from save

- Copy trucks or trailers from **any other profile or save of the same game** into this
  one, for example from an old career into a new one.
- The donor save is only read, never changed.
- **Mod check**:
  - The app finds parts that come from mods this profile doesn't have switched on.
  - It finds which installed mod holds each of those parts.
  - It offers to **switch those mods on** for this profile, or to copy without them, or to
    cancel.
  - This also catches a mod part this save already uses when that mod is now off (for
    example an earlier copy of the same truck).
  - DLC can't be switched on by the app. It warns you instead.
- Garage buying and driver hiring work as on the buy tabs.

### Swap parts (customise trucks, trailers, cars and buses in bulk)

Change parts on many vehicles at once.

- **Trucks**: engine, gearbox, headlights, interior, paint job, **cabin**, **chassis**, and
  wheel parts per axle (tyres, rims, hubs and so on).
- **Trailers**:
  - **paint job**
  - **body**: for example, turn reefers into curtainsiders, with matching trailer data
  - tyres and other wheel parts, per axle
  - steering axles
- **Cars** (ATS) and **buses** (ETS2): engine, gearbox, headlights, interior, paint job,
  and wheel parts per axle. Buses list steering-axle and drive-axle wheels apart. Cars of
  different models can have different wheel parts; those show with the model names.
- The **Which trailer** box picks which unit of a double, B-double or HCT set to change.
- **Only parts the game allows.** The list uses the game's own rules for which parts fit
  which truck or trailer.
- **Only DLC your save owns.** Parts from DLC the save doesn't have aren't offered.
- **Prices match the game's shops**, checked in game. You pay the new part's price minus
  the refund for the old one. In ETS2 the refund is 60% of the old part's price; in ATS it
  is the full price. Paint gets nothing back in either game.
  - Paint on a trailer set is charged per unit, as in the game: a double costs 2× and an
    HCT 3×.
  - A body swap is priced as the game's trailer shop prices it, extras included. It was
    checked to the euro against an in-game HCT reefer → curtainsider change, and in ATS
    on four body changes (flatbed → sliding tarp or aluminum, dry van → insulated or reefer).
    Bodies are named as the game's configurator names them (ATS: Sliding Tarp, Dry Van, Reefer).
- **Body swaps and extras**:
  - Extras that don't fit the new body are swapped for the new body's own part, or
    removed. Examples are a reefer's cooling unit, or a banner that only fits the old body.
  - The preview lists everything that changes.
  - **The app doesn't pick new extras for you.** Where something was removed, use the
    game's trailer configurator to add something in its place, such as a toolbox or a fire
    extinguisher where the cooling unit was.
- **Cabin and chassis swaps** (for example, a day cab to a sleeper, or a 6x2 to an 8x6) work
  the way the game's truck configurator does:
  - If the chassis doesn't take the new cabin, it changes to the cabin's own chassis, as
    the game offers when it asks "needs to be removed. Would you like to remove it?". The
    same happens the other way round for a chassis.
  - Parts that no longer fit (interior, seats, tank, side skirt, cab flares and so on) change
    to the new part's own, or come off when there is none. New parts that come with it,
    such as sleeper panels and a sunshield, are added.
  - An axle the new chassis adds gets the same wheels as the axle before it. An axle it
    loses has its wheels taken off.
  - Checked part for part against the game on ATS (Kenworth T680 and W900) and ETS2
    (Volvo FH).
- The part list can be sorted by name, price, fit or DLC.

### Sell

- **Bulk sell** trucks, trailers, or cars / buses (ATS cars, ETS2 buses). Highlight them by hand,
  or highlight everything in the ticked garages. Cars and buses have no garage, so for them use
  *Highlight all* or click; the one parked on the map is never sold.
- A **Sells for** column shows what each one would sell for. A group of identical vehicles
  shows a range when their km or wear differ.
- A clear red warning dialog appears before selling. Cancel is the default button.
- Sale value is what the game pays: the vehicle's price without its paint job, less 1% per
  12,500 km, less wear and damage on the engine, gearbox, chassis and cabin (trailers: chassis
  and body). On a truck each part loses at most 90% of its price, and crash damage to the
  wheels lowers the tyres' value (their worn-in wear doesn't count). Checked in game on new,
  used and crashed trucks, cars, a bus and trailers: exact to the dollar for new vehicles,
  and within about 5 once they have km or damage. Each part's value is rounded up, as the game does. Lights, toys
  and horns fitted on a part count too (see the fun facts below).
- Your own truck and trailer, and the one you are driving, are never sold.
- **Purchase record**: anything you added in **Free** mode sells for **0**, so free trucks
  can't be turned into money. Anything bought in Charge mode sells for what the game pays
  for it.
- Drivers of sold trucks stay hired, idle in their garage.

### Repair

- **Service the whole fleet at once**: every truck, trailer (with its coupled units), car and
  bus that needs it, at the game's own service prices. No driving each one to a service shop.
- **Repair** clears the damage, like the game's *Repair all*. Worn-in wear stays, as in the game.
- **Replace** fits new parts in every group that has damage or worn-in wear (only those groups
  are charged, as in the game). Damage and wear go to 0.
- **Total Restore** does what the game's Total Restore does: all wear goes to 0 and the km the
  condition stars count start again, so the truck is back to 5 stars and sells as if it had no
  km (checked in game). The real odometer stays.
  Priced at the game's restore price (checked in game), with no coinsurance.
- The list shows each one's damage bar, the bill and what you pay. Highlight some to do only
  those; with none highlighted the whole list is done.
- Hover a row for the same card as the other tabs: specs, part wear, condition stars and the
  Repair all / Replace all prices. Everywhere, *Replace all* counts only the worn parts, as the
  Repair tab bills.
- In **ATS** your insurance pays part of the bill (10%, at least $1,000, read from the save).
  The game bills a truck and its trailer together; the app bills each one on its own, so a
  small bill can come out a little higher here. ETS2 has no coinsurance: you pay the bill.
- **Free** mode leaves the bank alone; **Charge** takes what you pay from it.

### Fleet

- **Everything you own in one table**: every truck, trailer set, car and bus with its plate,
  where it is, km, condition stars, damage %, the repair bill, what it sells for, the Total
  Restore price and the new price.
- **Profit** per truck: revenue minus driver wages, maintenance and fuel, from the game's own
  profit log for that truck (the same figures as the game's truck statistics; trucks with no
  log show "-"). Hover a truck for its revenue and each cost. The total for all trucks is under
  the list. A narrow window scrolls the table sideways.
- Click a heading to sort by it (click again to reverse). Sort by *Repair* to see the most
  damaged first, or by *Sells for* to find the most valuable.
- **Show**: everything, trucks, trailers, cars & buses, *Damaged (Repair)*, *Worn or has km
  (Total Restore)*, or below 5 stars.
- **Repair and Total Restore are different**, as in the game. Repair fixes crash damage only, so
  a truck that never crashed has nothing to repair. Total Restore makes it like new: damage, the
  wear from driving, and the km its stars and sale value count. The game offers Total Restore for
  any vehicle, so every row has a price; *like new* means a restore would change nothing.
- The totals below the list add up what is shown: what it all sells for, the new price, the
  repair bills and the restore price.
- Hover a row for its card. The text menu has the same list under **[L] Fleet list**.
- **Export list to CSV...** saves what the list shows (its filter and order) as a file Excel or
  Google Sheets opens, named like *Fleet ATS MyProfile 2026-12-08.csv* in Documents. Money and
  distance are plain numbers you can sum and sort; the currency and km / miles are in the headings.
  [L] Fleet list in the text menu offers the same after printing the list. Only reads the save.
- **Open fleet map** (text menu: **[G] Fleet map**) shows every garage you own on a map in your
  browser, like the game's own garage map. Dot size is how many vehicles are parked there, the HQ
  is orange, and a ring means something there needs a repair. Click a dot or a garage in the list
  for its trucks and trailers: driver, stars, km, damage, repair, sale value and Total Restore.
  Search by city, truck or plate; scroll to zoom and drag to move.
  - It is one page (`cache\fleet_map_<game>.html`) and works offline.
  - **Outline map / Street map / Game map** switch between them; **Show all** zooms out to the
    whole map.
  - **Game map** shows the game's own layout, like its in-game map: every town and garage
    where the game has it, the game's roads and its ferry and train crossings (dashed), all
    read from your game's own map files (base map and map DLC; about 8 seconds the first
    time, then remembered until the game's map files change). Zoom in for the town streets
    and town names. Iceland sits off Scotland, the UK and Scandinavia are pulled in, and so
    on. The coasts and borders are the real ones stretched to fit the game's layout town by
    town, so between towns they're only roughly the game's (the roads are exact). Roads are
    drawn straight between the game's road points, so tight bends look a little angular.
    Map mods aren't read yet. **Save as image** works on it too (main roads and ferries).
    Zoomed in, pins show toll gates, border crossings, weigh stations, agricultural checks
    (ATS), ferry ports, company depots and secret roads, plus road numbers; the **Show on the
    map** box turns each kind on or off (remembered). Hover a pin for what it is.
  - **Save as image** makes a PNG of all your garages with their names, to post on a forum
    or share: on the street map (roads and town names; needs the offline street map) or the
    outline map. **Normal** (up to about 3,000 px) or **Large** (twice as close, up to about
    6,000 px, where crowded areas overlap less). An optional title, at first
    "<profile>'s fleet - <game>" with the garage, truck and trailer counts under it, can be
    changed or turned off. **Vehicle counts per garage**: none (names only), next to each name
    ("Kiel 5 trucks, 15 trailers"; best for smaller fleets), or a list beside the map, most
    vehicles first, in as many columns as it takes (the picture gets wider; best for big
    fleets). Cars and buses aren't kept in garages, so they're counted in the title instead.
    It also has the legend and the map credit (the street map's
    OpenStreetMap licence asks for that). It goes to your browser's downloads folder.
  - **Street map** shows roads and towns under the dots. Once you've downloaded a game's
    street map (below), it works **without internet**; the switch at its top right can still
    change to OpenStreetMap online. Without the download it shows OpenStreetMap online.
  - The app shows the page from a small web server of its own on `127.0.0.1` (your PC only; it
    serves just the map page, its map code and the street maps, and stops when the app
    closes). Open the map with the button rather than the saved file: the street map needs it.
  - **Downloading the offline street map:** Fleet tab, **Download offline street map...** (for the
    loaded save's game). Tick what you want, press **Check size**, then **Download**; a bar
    shows the progress and **Stop** stops it (your old file is kept). It shows what you
    already have. There are two parts:
    - **Street map**: motorways, roads and towns of the game's whole region: about **240 MB for
      ATS** and **470 MB for ETS2**. Zooming in further shows the same detail larger.
    - **Street names around garage towns**: every street with its name, around each town
      where you own a garage, from zoom 11 (names from about zoom 16). For this profile's
      garage towns, or those of every profile of the game (their newest saves are read, never
      changed). **Standard** covers 16 km around each town (10 towns = 23 MB, 124 = 228 MB,
      237 = 916 MB); **Full** is sharper close up and covers 35 km, about 4x the size.
      Download it again after buying garages in new towns: it replaces the old file, and
      warns you if that would drop towns.
    - Only your game's region of the OpenStreetMap world map is downloaded, into the `maps\`
      folder. Downloading needs internet; using the street map afterwards doesn't.
  - The same from PowerShell (the app's window is easier):

    ```powershell
    python tools\get_street_map.py ETS2
    ```

    ```powershell
    python tools\get_street_map.py ETS2 --detail --profile MaeLing
    ```

    `--detail` gets the street names (every profile's garage towns unless `--profile`), `--full`
    the bigger, sharper version, `--zoom 10` a more detailed street map (ETS2: about 1.1 GB).
  - Dots sit at the **real towns' positions**, so a few look a little off from the game's map
    (ETS2's map is squashed in places).
- A vehicle you added **free** with this app shows **0 (added free)** under *Sells for*, as on the
  Sell tab: the app won't pay for something it gave you (see the purchase record under *Sell*).
  Its card also says what the game would pay.
- **Act on what you highlight**: *Repair*, *Replace worn parts*, *Total Restore* or *Sell...*.
  They use the same prices and checks as the Repair and Sell tabs (Sell shows its red warning,
  once per kind). A line above the buttons says what the highlighted rows would cost or sell for;
  highlighted rows that need nothing are left alone.
- A big fleet (thousands of trailers) takes a few seconds to read: the list fills when you open
  the tab, and again after a change.

### Statistics

Your career in numbers, and every delivery in the game's delivery log. Only reads the save.
The text menu has it under **[S] Statistics**.

- **Totals**: deliveries, what they earned (money and XP), distance with cargo, the average
  delivery, how many had damaged cargo, jobs cancelled, distance driven in all, fuel bought
  (litres in ETS2, gallons in ATS), days on the road and the cargo you haul most.
- **Delivery log**, newest first: day, from (company and city), to, cargo, income, XP,
  distance, cargo damage, truck and kind of job (freight market, cargo market, special
  transport...). Click a heading to sort; **Find** searches every column; **Only damaged cargo**
  filters. Special transport jobs have no companies in the log, so they show as *Special
  transport*. Free-roam driving is in the game's log too but isn't a delivery, so it's left out.
- Profit per truck and per driver are on the *Fleet* and *Drivers* tabs.

### Cars & buses

- Your **cars** (ATS) and **buses** (ETS2), bought at the car / coach garage in the game.
  They have no garage slot or driver: the extra ones wait at that garage, where you pick
  which one to drive.
- **Copy** them: highlight one or several and choose how many copies of each. From this
  save, or from the save loaded on *Copy from save*. Each copy gets its own plate, with the
  same mod check as other copies.
- Prices are the sum of the parts, the same figure the game charges (checked in game).
- **Sell** them for what the game pays: the price without the paint job (checked in game).
  The list has a **Sells for** column.
  The car or bus parked on the map is never sold.
- **Hover** over one for its card: engine, gearbox, tank, km, wear, condition, repair and
  replace prices and what it sells for. The car and bus list on *Swap parts* has the same card.
- **Change their parts** on the *Swap parts* tab (choose Cars / Buses there).

### Drivers

- **Pair idle drivers with driverless trucks**, in the same garage first, then across the
  ticked garages.
- **Hire drivers** for every empty truck, from the game's driver pool **and the
  recruitment agencies' current offers**. The fee is the game's own 1,500 hire cost.
- Filters:
  - Anyone / **Women only** / **Men only**
  - **Driver's rating** at least X (the same 0.8–5.0 rating the game shows)
  - **Skills** at least X: ADR, long distance, valuable cargo, fragile, just-in-time,
    eco-driving
  - Most experienced first, or highest rated first
- **Your drivers** list:
  - Columns: name, garage, truck, rating, every skill, XP, training and **profit** (from the
    game's profit log for that driver).
  - All columns are sortable.
  - Driver names and gender come from the game's own driver list.
- Actions on idle drivers:
  - **Dismiss**
  - **Relocate to** another owned garage with free seats
  - Set **skill training**
- Set the **training priority for every driver hired from now on**. This is the game's own
  setting.

### Career

Your own player: what the game shows on your profile and skills screen. Change the values,
press **Apply**, then **Write save**. The text menu has the same under **[P] Career**.

- **Bank balance.**
- **Level and experience (XP)**, kept in step: type a level and the XP for it is filled in,
  or type the XP and the level and rank name show (for example *Level 40 - King of the
  Road*). The XP each level needs comes from the game's own tables, which differ between
  ATS and ETS2. Past level 30 every level needs the same XP as level 30 did.
- **Skills**: Long Distance, High Value Cargo, Fragile Cargo, Just-In-Time Delivery and
  Ecodriving (0-6 each), and **Hazardous Cargo**, ticked class by class (1 Explosives, 2 Gases,
  3 Flammable liquids, 4 Flammable solids, 6 Toxic, 8 Corrosive). **All skills to max** ticks
  everything. The game gives one skill point per level but doesn't check them against your
  level, so any mix loads.
- **Skills button greyed out in the game?** The game keeps a list of screens a profile hasn't
  unlocked yet, and opens Skills only at the profile's first level-up in the game: a level set
  with an editor doesn't count. **Write save takes Skills off that list** once your career has
  any XP or skill (coach skills the same), so the button works. Maxed skills are fine: the game
  shows *All skills unlocked*. See *Unlock earned game screens* below.
- **Your day**:
  - **Rest**: as after a sleep (the hours driven since your last sleep go to 0).
  - **Clear police record**: the offences and the totals on your profile go. Fines already paid
    stay paid; your bank is not changed.
  - **Move clock to** Morning (08:00), Noon, Evening or Night (22:00). It shows the day, weekday
    and time now, and only moves **forward** (the same hour again is a whole day on). If you're
    on a job it warns you first: moving the clock uses up the job's time.
  - **Move headquarters to** another city where you own a garage. Your seat and your own truck
    move with it, into an empty slot there (no truck, no driver), as the game keeps them at the
    HQ. Garages with no empty slot aren't offered.
  - Check the clock and HQ change in game after writing; they were checked on saves only.
- **Coaches DLC** (ETS2, saves from game 1.62 on): the coach level and XP, and the six coach
  skills (0-3 each).
- **Quick fixes**:
  - **Pay off all loans.** In Charge mode what is still owed comes off your bank balance
    (refused if the balance can't cover it). In Free mode the loans just go.
  - **Refuel all your vehicles**: every truck, bus and car you own gets a full tank, or
    **150%** for extra range (the game takes it: about 1.5 tanks of range, tested in game by
    Leon Larsson's truck-save-editor; more isn't offered, as nobody has tested it). Free in
    both modes.
  - **Clear cargo damage** on every trailer, for example the one on your current job. Free in
    both modes.
  - **Unlock earned game screens**: the game greys out a screen until you earn it while playing:
    Skills (first level-up), Coach skills, Truck Manager with truck upgrades, diagnostics and
    the freight market (first truck), Trailer Manager and trailer upgrades (first trailer),
    Driver Manager (first hired driver) and the recruitment agency screen (first agency found).
    Something added by an editor doesn't count, so the screen stays greyed out. **Write save
    always unlocks the screens your career has earned**, and says which; this button (text menu
    **[U]**) is for a save with nothing else to change, like one edited by another tool. It
    shows what is still greyed out. Idea from Leon Larsson's truck-save-editor.
  - **Free quick travel on load** (text menu **[Q]**): after Write save, when you load the save
    the game says *Game change detected*, moves your vehicles to a safe place and shows its own
    quick travel map, once for your truck and once for a coach if you have one. Pick any city
    you've visited; it's free. Not offered during a job, because the game would cancel it.
    Found by Leon Larsson's truck-save-editor; checked in ETS2 with a truck and a coach.
- **Current job** (text menu: **[J]** in Career): what you're hauling, from where to where, the
  distance and the time left.
  - **Cancel the job (no fee)**. For a freight market or external contract job (your truck, a
    company trailer) the job, the company trailer and its GPS route are removed and your truck
    stays where it is; this is how Leon Larsson's truck-save-editor does it, tested in game. For a quick
    job, a cargo market job or a special transport the game cancels it itself: when the save
    loads it says *Game change detected*, cancels unfinished deliveries without penalty and
    shows its free quick travel map.
  - **Remove the deadline**, as external contracts have none.
  - ATS car jobs aren't handled.

### Unlocks

- **Unlock all truck dealers.**
- **Visit all cities**, so every city on the map counts as discovered.
- **Unlock all recruitment agencies**, including the recruitment screens a new profile
  starts with locked.
- **Open the bank** on a new profile, so loans become available.
- Each section shows its state, for example "Already unlocked" in green, or "120 of 388".

### Mods (the profile's mod manager)

- See the mods this profile has switched on, **in the game's load order**, and every
  installed mod that is off. Workshop and local mods are both shown.
- Each mod shows:
  - icon (if Pillow is installed), name, category and version
  - which build the game will load
  - Workshop or Local
  - **install date**
  - description
- **Switch on / off**, **Up / Down / To the top / To the bottom**.
- **Separators** (for example "Mod Marker" mods) are treated as section headers. They can
  move together with their section.
- **Copy the mod list from another profile**: replace this profile's list, or add only the
  missing mods.
- **Suggest an order**: a common community load order (UI, graphics, sounds, physics,
  traffic, parts, paint, trucks, trailers, cargo, maps), worked out from each mod's
  category and files. This is only a suggestion; nothing is saved until you click
  **Save mod list**, and **Discard changes** undoes it.
- **Clashes**: shows mods that replace the same game files, which copy wins, and how to
  reorder if you want the other one.
- **Show: Fits this game version** hides mods made for other game versions: a Workshop mod
  with no build for your version, or a mod whose manifest lists only other versions (for
  example *1.44-1.49* when you run 1.62). Those still show under *Problems*, with the versions
  they were made for. Your game version is read from the game itself.
- **Newest installed first** sorting for the mods that are off.
- Optional: **Check mod names on the Steam Workshop**, to show the same names the game
  shows. This is off by default.
- **Save mod list**, with an automatic backup, and **Restore a mod-list backup...**.

---

## Updating the game data after a game or DLC update

The app ships with tables built from the games' own files: part prices, part names, which
parts fit what, trailer bodies, cities, recruitment agencies and driver names. These are in
`fleet_manager\data\`. After a big game update or a new DLC, they can be rebuilt.

**[UPDATING.md](UPDATING.md) is the full step-by-step guide**: which steps each kind of update
needs, the exact commands, what the tools should print, how to check it worked and what to
commit. In short:

1. Extract the game's `def` files (base game and DLC archives) to `C:\ets2_src` (ETS2) or
   `C:\ats_src` (ATS), for example with SCS's own extractor.
2. Run (this also rebuilds the lights / toys / horns table):

```powershell
python tools\build_price_table.py
```

The prices of lights, toys and horns (`hookups_<game>.json.gz`) are read straight from the
installed games, so they can also be rebuilt alone, with no extracting needed:

```powershell
python tools\build_price_table.py --hookups-only
```

The fleet map's town list (`map_<game>.json.gz`) is rebuilt with `tools\build_map_data.py`.
It reads the installed games' city lists directly; its first lines say which two public data
files to download first. A town it can't place is shown in the map's list but not drawn.

Until you do this, parts from a brand-new DLC are treated like mod parts. They count as 0
in prices, and the preview warns you about them.

---

## Files the app creates

All of these are stored next to the app:

| File / folder | What it is |
|---|---|
| `backups\` | Save and mod-list backups made before every write. |
| `purchases.sqlite` | The purchase record (what was added in Free or Charge mode), so selling works fairly. |
| `settings.json` | App settings, such as remembered choices on the tabs. |
| `steam_names.json` | Mod names from the Steam Workshop. Only made if you tick that box. |
| `cache\` | Cached mod file lists, which make the clash check fast, and the fleet map page. Safe to delete. |
| `maps\` | Offline street maps for the fleet map, if you downloaded them (Fleet tab, *Download offline street map...*). Safe to delete. |

---

## Running the tests

```powershell
python tests\test_core.py
```

The tests work on **copies** of test saves, in a temporary folder. They never touch your
real profiles.

The test saves are **not included in the repo**: they are copies of my own saves. The tests
expect them in `test_saves\` and in a `scripting_folder` next to the app folder, so they
only run on my PC for now. The app itself doesn't need them.

## For developers: game file notes

[docs/GAME_FILE_FORMATS.md](docs/GAME_FILE_FORMATS.md) collects what this project has
worked out about the games' files, for anyone building their own tools. It covers:
- the archives and name tokens;
- the map files (byte offsets of cities, roads, nodes, ferries and map icons, checked on
  game 1.62);
- ferry routes and the map scale;
- save game facts (jobs, the GPS route, quick travel).

The notes are under CC BY 4.0: free to copy and build on, with a credit.

---

## Fun facts about ATS and ETS2

Things I learned about the two games while working on this app:

- **How the condition stars work.** The game averages the permanent (worn-in) wear of the
  engine, gearbox, chassis, cabin and wheels, adds 2% for every 100,000 km, and takes off one
  star for every full 10%. So a truck with one badly worn part can still show 5 stars, and a
  truck with no wear at all drops to 4 stars at 500,000 km and to 3 at 1,000,000 km.
  Repairable damage doesn't count. Found with two test saves of 16 trucks each.

- **Swapping parts costs more in ETS2.** In the truck shop's configurator, ETS2 gives
  back only 60% of the old engine's, gearbox's, tyres' or rims' price: a 40% "used" cut.
  ATS gives back the full price. Example: ATS Cummins X12 350 ($37,950) → Paccar MX-13
  485 gives "Refunds -$37,950"; ETS2 OM 471 350 (€17,040) → OM 473 425 gives
  "Refunds -€10,224".
- **Paint is never refunded.** In both games a new paint job costs its full price.
- **Selling only loses the paint.** A new truck, trailer, car or bus sells for its price
  minus the paint job, in both games: a Kenworth T680 at $166,295 with a $4,500 paint sells
  for $161,795. The game files have a `truck_refund: 0.6`, but that is the ETS2 part-swap
  share, not the sale price.
- **A used truck can sell for more than you paid.** The dealer's used prices go up and
  down at random (75% to 115% of the truck's value), but the sell price follows a fixed
  rule: price without paint, less km and wear. An ETS2 DAF NGD XF bought used for €90,154
  sold back for €107,163 straight away.
- **Cab lights cost extra.** Many trucks come with cab flares, a $50 "light adapter" holding
  five $80 lights, so they really cost $450. The lights don't show as parts, and the game
  never puts them in a part's refund, but it counts them when you buy or sell. This looked
  like a mystery $400 on old Kenworths until a Peterbilt 579 Stand Up Sleeper (no cab
  flares) matched exactly and the other Peterbilts didn't. Found with a 12-truck test save
  and 4 new Peterbilts.
- **The garage list shows 0 km for a used truck.** The truck still keeps its real mileage,
  and that mileage lowers its sell price.
- **A vehicle's price is the sum of its parts.** Buying a truck, car or bus takes exactly
  the total of its parts' prices.
- **Extra cars and buses wait at the garage.** You can own many, but only one car (ATS)
  or bus (ETS2) is parked on the map at a time; the rest wait at the car or coach garage.
- **Dealer trucks bought as they are have no saved part prices.** The game fills them in
  once you change something in the configurator.

---

## Reporting bugs

Open an issue on the [Issues page](https://github.com/whitevamp/ATS-ETS2-Fleet-Manager/issues). Please include:

- the **Diagnose** report: click **Diagnose...** at the bottom of the window, then **Copy to
  clipboard**, and paste it into the issue. It lists the app version, Python and Windows
  versions, the game versions, the profile folders found, and the last warnings and lines
  of each game's `game.log.txt`. Your Windows user name, Steam account number and profile
  names are taken out first. (Text menu: **[D] Diagnose**; or run
  `python -m fleet_manager --diagnose`.)
- which tab and buttons you used
- what you expected, and what happened instead

The backup made before the write lets you get your save back while the bug gets fixed.

---

## Credits

- **[ets2-decrypt](https://github.com/avoinescu/ets2-decrypt)** by the ets2-decrypt
  contributors. The app uses it to decrypt and decode encrypted and binary save files.
  - It ships with this app as `tools\ets2-decrypt.exe`.
  - It is MIT-licensed. Its licence text is included as `tools\ets2-decrypt-LICENSE.txt`.
  - Its binary-save decoder is a Go port of
    **[DecryptTruck](https://github.com/CoffeSiberian/DecryptTruck)** by Fernando Garrido
    (SiberianCoffe), also MIT-licensed.
- **CityHash** (Google): the hash the games' archives use to find files. The app has its
  own pure-Python version of CityHash 1.0.3 in `fleet_manager\hashfs.py`.
- **[GeoNames](https://www.geonames.org/)**: the town positions on the fleet map
  ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
- **[Natural Earth](https://www.naturalearthdata.com/)**: the fleet map's country and state
  outlines (public domain).
- **[OpenStreetMap](https://www.openstreetmap.org/copyright)** contributors: the street map's
  data ([ODbL](https://opendatacommons.org/licenses/odbl/)), offline and online.
- **[Protomaps](https://protomaps.com)**: the daily OpenStreetMap map build the offline street
  map is cut from, and **protomaps-leaflet**, which draws it (BSD-3-Clause, shipped in
  `fleet_manager/data/web/` with its licence).
- **[Leaflet](https://leafletjs.com/)**: the street map's pan and zoom (BSD-2-Clause, shipped
  in `fleet_manager/data/web/` with its licence).
- **[ts-map](https://github.com/dariowouters/ts-map)** by Dario Wouters (MIT): how the games'
  map files are laid out, used for the fleet map's Game map (towns, roads and ferries read
  from your own copy of the game) and the experimental `tools\game_map_probe.py`.
- **[Lucide](https://lucide.dev)** icons (ISC licence, `fleet_manager\data\web\icons\LICENSE-lucide.txt`):
  the Game map's pins.
- **SCS Software**, for American Truck Simulator and Euro Truck Simulator 2. All game
  data the app uses (prices, parts, names, cities) is read from your own copy of the game.
  This app is a fan project. It is not made, supported or endorsed by SCS Software.
- **Claude** (Anthropic) wrote the code. I did the testing, checked the results in game,
  and directed the work.

---

## Licence

The ATS-ETS2 Fleet Manager is licensed under the
**[PolyForm Noncommercial License 1.0.0](https://polyformproject.org/licenses/noncommercial/1.0.0)**
(full text in [LICENSE.md](LICENSE.md)). In plain words:

- You may use it, change it and share it, also changed versions, **for any noncommercial
  purpose**: playing, modding, learning, hobby projects, clubs, schools and the like.
- **No commercial use**: don't sell it or a changed version, and don't use it to make money.
- **Keep the credit**: anyone who passes it on must include the licence (or its link) and the
  `Required Notice:` line at the top of LICENSE.md.
- It comes **as is**, with no warranty. Back up your saves.

The plain-words list is a summary; the licence text is what counts.

These parts are not covered by that licence and keep their own terms (see Credits above):

- `tools\ets2-decrypt.exe`: MIT (`tools\ets2-decrypt-LICENSE.txt`).
- `fleet_manager\data\web\`: Leaflet (BSD-2-Clause) and protomaps-leaflet (BSD-3-Clause),
  with their licence files.
- `fleet_manager\data\map_<game>.json.gz`: town positions from GeoNames (CC BY 4.0) and
  outlines from Natural Earth (public domain).
- The street maps you download: OpenStreetMap data (ODbL).
- The part prices, part names and city lists in `fleet_manager\data\` are read from the games'
  own files and belong to SCS Software.
