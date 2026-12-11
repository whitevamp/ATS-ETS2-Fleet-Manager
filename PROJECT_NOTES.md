# ATS/ETS2 Fleet Manager - project notes

Handover from the planning session (2026-12-03).

## Status (2026-12-03): phase 1 core built
Run `FleetManager.bat` (or `python -m fleet_manager [--save <slot folder> --game ATS|ETS2]`).
Tests: `python tests\test_core.py` (works on temp copies; all pass).
- `fleet_manager/sii.py` - parser (from ats_fleet_editor), decrypt via `tools\ets2-decrypt.exe`.
- `fleet_manager/savegame.py` - garages, templates (player trucks/trailers), price = sum of refunds.
- `fleet_manager/fleet.py` - Cloner (fresh memo per copy, trailer_def shared, slave trailers copied,
  new plate, 0 km/no wear, purchase_time = game_time), plan_trucks (round-robin, 'fill',
  buy/upgrade only garages that get a truck), plan_trailers, apply, validate.
- `fleet_manager/storage.py` - finds profiles (Documents + Steam userdata/remote), backups to
  `backups\<game>\<profile>\<slot>\<time>\`, restore, refuses to write while the game runs.
- `fleet_manager/cli.py` - text menu (`python -m fleet_manager --text`), Free or Charge mode; caught up with the window 2026-12-07 (see "CLI catch-up").
Facts confirmed while building: ATS parts also carry `refund`; garage status 6 = tiny (1 slot),
3 = large (5); 2 = small is assumed, not yet seen. Garage slot i pairs vehicles[i] with drivers[i];
the player's own seat is never filled. Not done yet: buses/cars.
In-game (user, 2026-12-04): window app works in ATS and ETS2 (copying, unlocks); the ETS2 unlock
mod works too.
- `fleet_manager/unlocks.py` + menu [U]: `economy.screen_access_list` is the list of LOCKED menu
  screens (game default: `def/initial_save/normal/locked_screens.sui`). Removing
  "truck.eshop" etc. ungreys the online dealer; every city is also added to `unlocked_dealers`.
- info.sii holds the save-list summary (`info_money_account`, `info_players_experience`,
  `info_unlocked_dealers/recruitments`, `info_visited_cities`). Every write re-syncs it from game.sii.
Known: `scripting_folder\Decrypted_current` has old damage (council_bluf lists salina_ks trucks,
one trailer listed 6x in salina_ks); the tool reports such pre-existing issues and leaves them.

## The idea
A desktop tool that edits ATS or ETS2 saves to bulk-buy vehicles:
- Buy N copies of a truck/trailer the player already configured in-game (a "template" in the save).
- Spread trucks over selected garages (multi-select list of the player's garages, free slots shown).
  Options: "use all owned garages", "also buy/upgrade garages", "fill all free slots".
- Trailers: same, plus "how many per selected garage" (no slot limit like trucks).
- Coaches/buses (ETS2) and road-trip cars (ATS): player-only, no garage, no AI drivers -
  just add N copies to the player's list. Lower priority.
- Money: master switch **Free** / **Charge my bank account**. Charge mode shows bank balance,
  order total and balance after; if short, optional bank loan (up to the game's limit).
- Start screen: "ATS or ETS2?" (skip if only one game is installed).
- Later phases: SQLite parts/price database, DLC filtering, a configurator.
- Name: "ATS/ETS2 Fleet Manager" (not "Configurator").

## Build order
1. Core: load save, clone template N times, garage list, Free mode, automatic backup. Text UI first.
2. UI: game picker, garage multi-select.
3. Charge mode: balance, order total, loans.
4. SQLite database (base game + DLC parts and prices, mods added at runtime tagged "mod"), then the configurator.
Use a COPY of a profile for testing - never the player's real saves.

## Facts found in the saves
- **Price of a vehicle = sum of its parts' `refund` values.** Verified: ETS2 coach, 44 parts,
  refunds sum to 481,910 = exact bank difference before/after buying it. Paint option changes it
  (black paint +600). Clone price needs no game data, works with protected mods.
  (Still to confirm the `refund` field in ATS saves - very likely the same.)
- Clones should be written as brand new: 0 km, no wear, fresh purchase_time.
- Selling has an immediate value drop (game rule) - irrelevant, the tool only buys.
- **DLC the profile uses** is listed in the save's `info.sii` `dependencies[]`:
  `"dlc|eut2_coaches|DLC - Coaches"`, `"rdlc|..."` (cosmetic), `"mod|..."`. No Steam API needed.
  info.sii is sometimes encrypted - the decryptor handles it.
- ETS2 save format version 105 (info.sii `version`). Check it, warn on unknown versions.
- `player` unit: `trucks[]`, `trailers[]`, `buses[]`, `cars[]`, `drivers[]`, `my_vehicles_mode`,
  `assigned_vehicles`; `player_vehicles` units store the parked vehicle per mode.
- `garage : garage.<city>`: `vehicles[]`, `drivers[]`, `trailers[]`, `status` (0 = not owned;
  starter HQ garage was status 6). Sizes: tiny 1 / small 3 / large 5 truck slots - confirm the
  status codes from a save with a real fleet (the ATS saves in scripting_folder have one).
- `bank`: `money_account`, `loans[]`, `loan_limit`, `overdraft`... (loan rules are in the game defs - to check).
- ETS2 garage count went 119 -> 237 since May 2026 (map growth). Read garages from the save, never hard-code.

Test saves (decoded, plain text):
- ETS2 profile `776869746576616D703437`: slot 2 = May 2026 (old format), slot 3 = before buying a
  coach, slot 4 = after. Early-game profile: only the Kiel HQ garage, no own trucks.
- ATS saves with a fleet: `..\scripting_folder\Decrypted_larger_save`, `Decrypted_current`.

## Existing code to build on - `..\scripting_folder\ats_fleet_editor.py`
Already has: SII parser (`Unit`, `SiiDoc`) with a round-trip check, `load_save` (decrypts with
`ets-decrypt\ets2-decrypt.exe`), `IdGen` (collision-free `_nameless` ids), `Cloner` (deep copy with
re-linked references), garage/truck/trailer/driver logic, `apply_buy_garages`, `validate`,
`write_output` (renames the old file first). Needed change: the Cloner copies from a donor save
once; it must clone one template many times inside the same save (fresh memo per copy).

## Game data
- `C:\ats_src` (2.5 GB): ATS `def`, `map\usa` .base/.aux, manifests, version.sii (rest deleted;
  re-extract if needed). Used by `scripting_folder\ATS_Unlock_Mod\build_unlock_mod.py`.
- `C:\ets2_src` (456 MB): ETS2 1.62.3.3 definitions only. 72 trucks, 6 buses, 62 ownable trailers,
  107 DLC manifests. Part prices are in the defs (`price:`), matching save refunds.
  `locale.scs` can't be extracted by scs_extractor (no file list) - only matters for part names.
- `C:\ets2_map_src` (2.6 GB): ETS2 1.62.3.3 `map\europe` only (base_map.scs + 17 map/DLC archives,
  extract_scs with keep_only ["map"]). Used by `scripting_folder\ETS2_Unlock_Mod\build_unlock_mod_ets2.py`
  (+ `check_unlock_mod_ets2.py`): 388 cities, 139 recruitment agencies, 237 garages.
- Extractor: `scripting_folder\ATS_SRC_Files_Plus_DLC\extract_scs.py` - `--defs-only`, `--exclude`;
  original kept as `extract_scs_full_backup.py`. The ETS2 install has old 2025 DLC copies in
  `New folder` and `old` - always run with `--exclude "New folder" --exclude old`.

## Paths
- ATS docs: `Documents\American Truck Simulator`, Workshop app 270880.
- ETS2 docs: `Documents\Euro Truck Simulator 2`, Workshop app 227300.
- Game installs: `C:\SteamApps\steamapps\common\...`

## Step 2 (2026-12-03): window built
`FleetManager.bat` now opens a window (`fleet_manager/gui.py`, tkinter, no installs);
`python -m fleet_manager --text` keeps the text menu. Picker (game / profile / save list, or
open a folder) -> main screen: garage checklist (show owned/not owned/all, find, tick owned /
shown / clear), tabs Buy trucks / Buy trailers / Unlocks with a live preview, Write save
(backup + write + info.sii), Restore a backup, Open another save. Loads in a thread with GC
paused (tk objects must be freed on the main thread). DPI-aware; sizes scale with the display.
Tested by driving the window on copies (ATS Decrypted_current, ETS2 save 9 with 1,185 trucks).
Garage list: 'Tick owned with free truck slots' button; click a heading to sort (again = reverse);
headings say 'Free truck slots' / 'Trucks / slots' / 'Trailers parked'.
Unlocks tab: 'Visit all cities' (`visited_cities` + `visited_cities_count`, all company+garage
cities: 388 ETS2 / 289 ATS, same set as the unlock mods). Dealer unlock now uses that set too.
Possible polish: group identical trucks in the template list (save 9 lists 1,185 rows).

## Idea: used trucks (user, 2026-12-03)
Both games store the used-truck market in the save: `used_vehicle_assortment.trucks[]` ->
`used_truck_offer` units (`truck` = a full `vehicle` unit with parts, `price`,
`expiration_game_time`, `lefthand_traffic`); `next_generation_game_time` = when the list refreshes.
ETS2 test save has 28 offers. The existing Cloner can use an offer's `truck` as a template
directly (buy N of a used truck, or as-new copies), or the app could build its own offers.

## Copy from save (built 2026-12-05)
Tab "Copy from save": pick any slot of any profile of the same game (or Browse a folder), Load it
(read only), pick trucks (group rows work) or trailers (several = a set), tick garages, copy.
Driver hiring and garage buying work as on the buy tabs; the price comes from the source save.
- `Cloner.clone(name, as_new, source)` reads from `source.doc`, writes into this save with new ids.
  A `trailer_def` from the other save is reused if this save has an identical one, else copied once
  (`Cloner._shared`); `apply` adds the copies' own defs to `player.trailer_defs`.
- `Order.source` = the SaveGame the template comes from; `plan_trucks/plan_trailers(source=)`.
- Mods: `unknown_parts(source, target, units)` = parts not in parts_<game>.json.gz and not used
  anywhere in the target save; `mods_missing` = the source info.sii `mod|` dependencies the target
  lacks. Shown in the preview; on copy an "Copy anyway?" Yes/No warning (No = nothing changes).
- Another game's save is refused. Test: `test_copy_from_save`.
- Switching mods on (built 2026-12-05, `fleet_manager/mods.py`): `installed_mods(game)` = local
  Documents\<game>\mod + Workshop content\<appid>\<id> in every Steam library (key
  "mod_workshop_package.%016X" / local file stem). `find_mods(game, paths, prefer)` opens each mod's
  archives (zip, HashFS v1/v2 - hashfs.py moved into fleet_manager, v1 added; "AEM!" locked = skipped)
  and says which mod holds each unknown part; the source save's own mods are searched first (0.01 s),
  a full scan of 206 mods ~2 s. GUI caches per (source, parts). Copy shows ModDialog: "Switch them on
  and copy" / "Copy without them" / Cancel; no dialog when the mods are already on.
  `mods.queue(save, entries)` adds "mod|key|name" to info.sii at once and keeps the profile change
  pending; `storage.write_save` -> `mods.flush`: profile.sii backed up to
  backups\<game>\<profile>\_profile\<time>\, entries APPENDED to active_mods = top of the game's list (wins; fixed 2026-12-05, first version put them first = bottom), written
  as plain text. Result on save.mods_written ((added, backup) or the exception). Entry text comes
  from the source save's dependencies (its exact name), else manifest display_name.
  Test: `test_mods`. Real case: ETS2 Volvo FH 2024 paint fh6_xxl_0 = Frieren VOLVO FH5/FH6 Pack.

Original notes:
- The Cloner copies inside one save; it needs a donor-doc mode (read from the donor, write into
  the target, new ids from the target's IdGen) - the old `ats_fleet_editor.py` Cloner did this.
- `trailer_def` is shared inside a save, so from a donor it must be copied once (or matched to an
  identical one in the target) and added to `player.trailer_defs`.
- Check the parts' DLC/mods: compare the donor's info.sii `dependencies` (and part `data_path`s)
  with the target's, and warn if the target profile lacks a DLC/mod the vehicle uses.
- Same game only (ATS parts can't go into ETS2).
- **Enable the mods too (user, 2026-12-04):** mods are installed per game and shared by all profiles,
  so the app can switch them on for the target profile. Ask: "This truck needs mod(s) X, Y - enable
  them for this profile too?" Yes -> enable and copy; No -> stop with a warning; plus a
  "Copy anyway (without the mods)" override, clearly marked as the user's choice.
  Where things are (checked, ATS whitevamp47):
  - The profile's switched-on mods: `profiles\<id>\profile.sii` (ScsC, decrypt) ->
    `active_mods[]: "mod_workshop_package.00000000522D0B31|GTM Kenworth W900B"` (package|name);
    local mods look like `"ats_physics_fix|ats_physics_fix"`. List order: active_mods is stored BOTTOM to TOP of the Mod Manager list (see Mods tab section).
  - A save's info.sii `dependencies[]` = the same strings with a `mod|` prefix (`dlc|` for DLC).
    It lists EVERY mod active when the game saved, not just the ones a vehicle uses.
  - Which mod a vehicle needs: its parts' `data_path`s that are not in the base-game/DLC price table
    (data/parts_<game>.json.gz) come from a mod; to name the exact mod, look the path up in the
    candidate mods' files (Workshop: steamapps\workshop\content\<app>\<id>\*.scs/.zip; local:
    Documents\<game>\mod). Fallback: offer the donor's mods that the target profile lacks.
  - Enabling = add the entries to the target profile.sii `active_mods` (game closed; write plain
    text, back it up first) and to the target save's info.sii `dependencies`.
  - DLC (`dlc|...`) can't be switched on by the app - the player must own it: warn only.

## Recruitment agencies in Unlocks (built 2026-12-05)
- Unlocks tab "Recruitment agencies" + CLI [A]: `unlocks.unlock_recruitments(save)` removes "screen.recruit", "screen.recruit_map", "screen.driverman" from `screen_access_list` (a new ETS2 profile has the first two locked) and adds every agency city to `economy.unlocked_recruitments`. info.sii `info_unlocked_recruitments` is re-synced on write.
- Agency cities are NOT the garage cities: the unlock-mod builders find them on the extracted map (agency prefabs inside city areas): 139 ETS2, 81 ATS. `tools/build_price_table.py` reads them from those builds' game.sii templates (AGENCY_SOURCES) into parts_info "_agencies" (keeps the old list if a template is missing). After a map DLC: re-run the unlock-mod builder, then build_price_table.
- `scripting_folder\Decrypted_current` lists 124 agencies - probably made with an older unlock mod that added every city.
- test_unlock_recruit.

## Step 3 (2026-12-04): Charge mode
Money switch under the window header (and [M] in the text menu): **Free** (bank untouched) or
**Charge my bank account**. In Charge mode the preview shows garage cost, total to pay, bank now
and after; an order the player can't pay for is refused (`fleet.apply(..., charge=True)` raises
before changing anything). `Order.garage_cost` / `grand_total`; `fleet.shortfall_money`.
Prices from `def/economy_data.sii` (same in both games): `price_small_garage` 180,000 (buying gives
a small garage), `price_garage_upgrade` 100,000. The tool buys garages as large = 280,000; an
owned tiny/small garage upgraded to large = one upgrade, 100,000 (assumed - not checked what the
game charges for tiny -> large). info.sii `info_money_account` follows via sync_info.
**Bank loans (`fleet_manager/bank.py`):** format read from an in-game loan (ATS whitevamp47,
save "10k-bank-loan-test-save", slot 110): `bank.loans[]` -> `bank_loan` unit with `amount` (still
owed), `original_amount`, `time_stamp` (= economy.game_time), `interest_rate` (hex float, 0.23 =
&3e6b851f), `duration` (weeks); the money is added to `money_account`; `loan_limit` unchanged.
Offers from `def/bank_data.sii` (ETS2: 10k/23%/5wk, 50k/20%/5wk, 100k/18%/5wk, 400k/12%/10wk;
ATS weeks 4/6/8/10). `bank.loan_limit` caps the total owed (500,000; 0 = bank not open yet).
In Charge mode with "Take bank loans" ticked (text menu: asked when short), the shortfall is covered
by as many 400k loans as needed plus the smallest offer that covers the rest.
**Bank lock (user's idea, 2026-12-04):** a new profile has the bank locked - all in game.sii, nothing
in info.sii: `"screen.bank"` in `economy.screen_access_list`, `bank.app_enabled: false`,
`bank.loan_limit: 0`. Open = screen removed, `app_enabled: true`, `loan_limit: 500000` (the value
in every ATS/ETS2 save on the PC). `bank.open_bank` does that; taking a loan calls it first, and
the Unlocks tab has an "Open the bank" button. `screen_visit_list` (unvisited screens, for the
game's "new" marker) is left alone.

## Stock dealer trucks have refund 0 (user found it, 2026-12-04)
A truck bought as-is from the dealer is saved with EVERY part's `refund: 0` (seen: ETS2 volvo.fh_2021,
bought, sold, bought again - still 0); once customised the game fills the refunds in. The game's
part `price:` values in the defs add up exactly to the dealer's "Original price" (118,270).
So `SaveGame.price_detail` uses the refund when > 0, else the part price from
`fleet_manager/data/parts_<game>.json.gz` (built by `tools/build_price_table.py` from C:\ets2_src /
C:\ats_src - re-run after game updates/new DLC). Parts in neither (mod parts) count as 0 and the
preview warns. Paint jobs: a custom paint's refund can differ from its def price (def 0, refund
4,600), which is why the refund wins when present. Test save: `test_saves\ets2_stock_truck`
(decoded copy of that profile's slot 2). Clones keep the template's refunds as they are.
This price table is the seed for step 4's parts database.

## Pinned rows (user, 2026-12-04)
Garage list (sorted by City, the default): HQ (`player.hq_city`) first, then the garage your own
truck is in ("you"), then A-Z/Z-A; other column sorts are plain. Truck/trailer lists: your own
vehicle first ("your truck", from `player.my_vehicles[]` -> player_vehicles.vehicle, or older
`player.my_truck`), then the one in use if different ("last driven", from
`player.assigned_vehicles` / `assigned_truck`) - usually the same truck; a quick-job truck is
rented, not in player.trucks, so it never shows. `Template.role` holds the label.

## Used trucks (built 2026-12-04)
Tab "Used trucks" (text menu [4]). `fleet.used_offers(save)` reads `economy.used_vehicle_assortment`
-> `trucks[]` -> `used_truck_offer {truck, price, expiration_game_time, lefthand_traffic}`; the
offer's `truck` is a full `vehicle` with parts (all refunds 0 -> new price from the part table).
Offer trucks keep km (`odometer`, `integrity_odometer`) and worn-in wear (`*_wear_unfixable`, hex
floats ~5-12%); fixable wear is 0; `license_plate: ""` (the game gives one on purchase).
Used prices run ~75-110% of new (game's own prices; some cost more than new).
- **As it is**: used price; `Cloner.clone(as_new=False)` keeps km, unfixable wear and fuel, clears
  trips/cargo, purchase_time = now; afterwards `remove_offer` drops the offer, its truck and parts
  (`SiiDoc.remove`), like buying it in-game. N copies of one offer are allowed.
- **As new**: new price, 0 km / no wear (normal clone); the offer stays.
- Empty plates get a new one in the player's format (`Cloner.plate_sample`: own trucks, buses,
  trailers, then any plate in the save).
- ATS distance is shown in miles = odometer x 0.621371; the save stores km (checked 2026-12-08: the game's
  used dealer shows the Mack Pinnacle at 22,310 mi, the save has 35,905 km).
Tests: test_used (ATS Decrypted_current, ETS2 slot4).
Headings sort (click again = reverse); default "Offer ends in", soonest first (user's idea).
Used trailers: built 2026-12-06, see "Used trailers + trailer value" below.

## Used truck details + Unlocks status (2026-12-04)
Hover a row in Used trucks -> a card like the game's (`gui.HoverCard`, `fleet.truck_details`).
Checked against 4 ETS2 offers in-game (whitevamp472 autosave): all values match.
- Part wear = the save's `*_wear_unfixable` (engine, transmission, chassis, cabin; wheels = max of
  `wheels_wear_unfixable[]`), shown with decimals dropped (9.9% -> 9%) like the game.
- Maintenance = +(odometer // 10000)% (58,219 km -> +5%, 94,417 -> +9%): matched 4/4 in ETS2;
  ATS not checked. Condition stars not shown (formula unknown; all were 5 stars).
- Engine power/torque = engine def `info[]` lines with @@hp@@/@@kw@@/@@nm@@/@@dg@@/@@rpm@@ swapped;
  fuel tank = tank accessory `fuel_tank_size`/`tank_size`, else chassis `tank_size` (ATS shown in
  gallons); steering = offer `lefthand_traffic` true -> Right-hand (ETS2 only).
- Gearbox/cabin/chassis names: defs only hold locale keys (`@@transmission_zf_12as2330td@@`), and
  locale.scs can't be extracted, so the name is built from the key ("ZF 12AS2330TD"; Actros shows
  "Powershift G281 12" where the game says "PowerShift G281-12").
- Data: `fleet_manager/data/parts_info_<game>.json.gz` (~16 KB), built with the price table.
Unlocks tab: each section says "Already ..." in green and greys its button when done, else
"X of Y" (dealer cities found / cities visited) or "Bank: locked".

## Exact names from the game's locale.scs
- Part and truck names now come from the game's own English text, not guesses.
- `tools/hashfs.py` reads SCS HashFS v2 archives by path (pure Python, no packages). Paths are hashed with **CityHash64 v1.0.3** (1.1 gives different hashes), lower case, without the leading slash. locale.scs has no root listing, but `locale` and `locale/en_us` do.
- `tools/build_price_table.py` reads `locale/common.sui` (brands, series) + `locale/en_us/*` and keeps the keys the parts use in `parts_info_<game>.json.gz` under `"_locale"`. Re-run after a game update.
- `fleet.truck_name(save, truck)` = brand + series + cabin ("MAN TGX Euro 5 XL", "Mercedes-Benz Actros Low Roof Sleeper", ATS "Volvo VNL 2014 300"). Falls back to the model id (e.g. a mod truck).
- `_ui` / `_key_name` look keys up in `_locale` first ("PowerShift G281-12"); the old guess is only the fallback.
- Used trucks list column "Truck" and the hover card title use the full name.

## Hover card in Buy trucks
- Buy trucks list shows full names (`truck_name`) and has the same hover card as Used trucks (`MainFrame.truck_card`), plus Plate and Parked in.
- `truck_details(save, truck, None)` = a truck you own: no Steering line (only offers store lefthand_traffic). Part wear = `*_wear` + `*_wear_unfixable`.
- Engine/gearbox from a mod (not in the game's defs) shows as "cat10khp (mod part - no details)".
- DONE: the same card for trailers - Buy trailers, Used trailers, Copy from save and Sell all have it (user confirmed 2026-12-08), with sortable headings.
  DONE (user confirmed 2026-12-06): Buy trucks, Used trucks, Buy trailers and Used trailers all sort by heading.

## Trailer hover card (Buy trailers)
- No used trailer market in the save (used_vehicle_assortment only has trucks), and new trailers aren't in the save, so the card is on Buy trailers.
- parts_info now also holds accessory_trailer_data (brand/series info) and accessory_trailer_body_data (body name).
- `fleet.trailer_name` = brand + series + body ("A-SPL-22 Dropdeck", "Kässbohrer K.SLL Wood 3 / 3H - 24 / 30" - series dropped when the body name starts with it).
- `fleet.trailer_details`: body, chassis, axles/length/masses from the save's trailer_definition unit (ATS in ft/lb), coupled units (slave_trailer chain), mileage, part wear.
- `MainFrame.vehicle_card(kind, unit)` serves both Buy trucks and Buy trailers.
- DONE: sortable headings on the Buy trucks / Buy trailers lists (user confirmed 2026-12-06).

## Trailer card = the game's trailer card (fix: A-SNZ-20 showed "Jeep")
- Doubles/triples are a chain of units (slave_trailer). The first unit can be a jeep/dolly with no body, so names and details now read the whole chain (`_trailer_chain`).
- Only the first unit has a trailer_definition (axles, length, masses, chain_type, body_type are for the whole set); slave units have `trailer_definition: null`.
- Name = series + body + trailer type: "A-SNZ-20 Wooden-Aluminum Lowboy Triple", "A-SSP-21 Vertical Bottom Dumper R.M. Double".
- Chain type names: the locale key is the chain type itself (rmdouble = "R.M. Double", tpdouble, bdouble, hct), then chain_<type>.
- Body type: locale key = body_type ("lowboy"); typical cargo = body_cargo_types_<body_type>.
- parts_info trailer extras: body "s" = inside size (w, h, l in m), chassis "la"/"sa" = liftable/steerable axle counts.
- ATS sizes in feet/inches (26', 8' 6"), ETS2 in metres. Numbers in trailer_definition may be hex floats.

## Sortable Buy lists + trailer sets (bulk copy)
- Buy trucks / Buy trailers headings sort (click again = reverse, arrow shows). Pinned rows (your truck, last driven, your trailer) stay on top. Default = the save's order.
- Buy trailers: Ctrl/Shift-click several trailers = a set; each ticked garage gets the whole set x "per ticked garage".
- "One of each kind I own (N kinds among M trailers)" highlights one trailer per configuration (`fleet.one_of_each`); picking rows by hand unticks it.
- Same kind = `fleet.trailer_config`: the data_path of every part of every coupled unit (colours, plates, wear, km ignored). ATS fleet test save: 145 trailers -> 17 kinds.
- `Order.set_items` [(unit, price)]: `items`, `set_price`; count = placements x items; Charge mode pays each trailer's own price. `plan_trailers` takes one unit or a list.
- CLI still copies one trailer at a time (one template per order; the window can copy several kinds as a set).

## Bulk sell (trucks and trailers) - Sell tab
- Sell tab: Trucks / Trailers toggle, multi-select list (same columns, sorting, hover card), buttons "Highlight all in ticked garages", "Highlight all", "Clear highlight". Nothing highlighted at start.
- Confirm = `SellDialog`: bold red "WARNING / You are about to SELL N TRUCKS!" box, Cancel is the focused default, Esc cancels.
- Value: def/economy_data.sii `truck_refund: 0.6` -> 60% of save.price (all parts incl. slave trailers). No trailer figure exists in the game, so trailers use 0.6 too. (SUPERSEDED 2026-12-07: see "Selling = price without the paint job") Charge mode adds it to the bank; Free mode leaves the bank alone.
- `fleet.plan_sell(save, kind, units)` -> SellOrder (units [(unit, value)], skipped [(unit, reason)], drivers_left). Never sells the player's own / in-use truck or trailer, or the truck in the player's driver slot.
- `fleet.apply_sell`: removes from player.trucks/trailers + the log at the same index; truck garage slot -> null (its AI driver stays, idle); trailer dropped from garage.trailers; driver_ai fields pointing at it (assigned_trailer, adopted_truck...) -> null; deletes unit, parts, slave chain, log + log entries, but keeps anything still referenced from outside; trailer_def dropped from player.trailer_defs only when no owned trailer uses it.
- Refs found in the ATS fleet save: trucks <- player.trucks, garage.vehicles, player_vehicles.vehicle (own truck only); trailers <- player.trailers, garage.trailers, driver_ai.assigned_trailer. economy_event unit_link points at drivers, not vehicles.
- Money-cheat paint mods (e.g. paint_job/money30.sii, refund 4,264,467,296) make a truck's price - and sale value - huge; that is what the game pays too.
- tests: test_sell (17 checks, write + reload).
- Speed: `SiiDoc.remove()` scans the whole file per unit - selling 1,181 ETS2 trucks (~47k units with parts, 184k segments) took 5+ minutes. Use `SiiDoc.remove_many()` (one pass) for bulk deletes: now 0.3 s. GUI `busy()` shows a watch cursor + "please wait" in the bottom bar while adding / selling / writing.

## Purchase record (Free-mode buys can't be sold for money)
- `fleet_manager/ledger.py`, SQLite file `purchases.sqlite` in the app folder (Python's sqlite3, nothing to install). Table purchases(game, profile, plate, kind, mode free/charge, paid, added).
- Keyed by game + profile folder + license plate: the game renames _nameless ids on every save, plates stay; every copy the tool makes gets its own plate.
- fleet.apply notes each new truck/trailer (paid = unit price / set item price in Charge mode, 0 in Free); apply_sell notes the plate as sold. Kept on `save.ledger_pending` and stored only by storage.write_save (after the game file is written) - discarded changes never count.
- plan_sell: "free" -> sells for 0; "charge" -> 60% of what was paid; not on record (bought in the game, or added before the record existed) -> 60% of the price. (SUPERSEDED 2026-12-07: see "Selling = price without the paint job") SellOrder.record marks them; Sell list shows "(added free)", preview counts them.
- Limits (guard rail, not anti-cheat): deleting the file or changing a plate in the game resets it.
- Tests point ledger.DB_PATH at the temp folder - never the real file. test_purchase_record.

## AI drivers - Drivers tab
- Every save (ATS and ETS2, any size) holds the same 354 `driver_ai` units driver.1..354 = the game's fixed driver identities (+ one driver_player). Unhired ones sit in economy.driver_pool (and economy.drivers_offer = the agencies' current offers - see "Agency offers" below). Never create new driver ids. => at most 353 AI drivers; a 1,181-truck fleet can't be fully staffed.
- A hire (from the ATS fleet save + Decrypted_current): driver leaves driver_pool -> player.drivers (+ "0" in driver_flags, driver_readiness_timer, driver_undrivable_truck_timers; driver_quit_warned is not parallel) -> garage.drivers[slot] (slot = its truck's slot); hometown = current_city = garage city; state 1 (idle); training_policy = the one most hired drivers have (1 with default "balanced"; pool has 0); one economy_event {time: game_time + 30, unit_link: driver, param: 3} inserted into the time-sorted economy_event_queue.data. Idle hired drivers all have exactly such a param-3 event a few game minutes ahead; working ones have 1/2/4.
- Hire fee: def/economy_data.sii driver_hire_cost 1500 (ATS $ / ETS2 EUR) -> Charge mode only.
- `fleet.plan_drivers(save, garages, pair, hire, across)` -> DriverOrder(moves [(src, truck slot, dst, driver slot)], hires [(garage, slot, driver)], short). Pairs idle drivers (driver, no truck) with driverless trucks: same garage first, then across ticked garages (the truck moves - trucks have no garage link of their own). Hires from the pool, most experienced first. `apply_drivers`, `driver_counts`, `driver_pool`.
- validate: a driver both hired and in driver_pool/drivers_offer is a problem.
- Sold trucks' drivers stay idle in their garage (tested in ATS by the user: no complaints from the game).
- Names + gender: locale.scs `locale/en_gb/driver_names.sii` (only en_gb has it; path found in amtrucks.exe "/locale/%lang%/driver_names.sii"): `name[N]: "+Sophie I."` = driver.N; the file's own comment: "Prefix female names with +". 355 names in both games (ATS 89 women, ETS2 88). Not in the save. build_price_table stores them as parts_info "_drivers" {"N": raw name}.
- `fleet.driver_name`, `driver_gender` ('F'/'M'), `driver_pool(save, gender)`, `plan_drivers(..., gender='F'|'M'|None)`; driver_counts has pool_f. Drivers tab: "Hire: Anyone / Women only / Men only" (remembered in state), status shows the pool split, preview lists the names hired. Mix by ticking some garages for women, then the rest for men.
- Portraits: base.scs material/ui/driver/N.tobj, 256x256 BGRA, stored GDeflate-compressed (HashFS method 3, header 04 FB) - tools/hashfs.py can't read those (not needed now).
- City names (fixed 2026-12-06): `_cities` used def/city `city_name` = local spelling ('Αθήνα', 'Köln', 'Београд'), so Greek/Cyrillic cities sorted after Z and looked missing (user: Athens and Kalamata "not shown"). Now `read_cities(src, loc)` uses `city_name_localized` translated from locale.scs (the English game's names: Athens, Cologne, Belgrade, Munich - 79 ETS2 names changed; ATS only fixed 'East St. Louis ' trailing space). parts_info `_cities` was refreshed in place (the rest of the tables untouched).
- Accented names the game itself keeps (Ålesund, Örebro, Łódź, Šiauliai, Zürich…) sorted after Z too: city lists now sort/search with `fleet.name_key` (lowercase, accents stripped, ł/ø/ð/ß… folded), so Łódź sits between Lleida and London and typing 'lodz' finds it. Used for the garage list, relocate list, hired-drivers garage column and the CLI.
- Garage list: second row of tick buttons "Tick owned with free truck slots" / "Tick owned with free driver slots" (a drivers[] slot that is null; the player seat not counted). The Drivers tab only hires for trucks, so a free driver slot with no truck gets nobody.
- Garage list: sortable "Drivers", "Women", "Men" columns (AI drivers only, the player not counted; numbers sort biggest first). `MainFrame.gdrivers(g)` -> (total, women, men), cached per fill_garages.
- Hire with bought trucks: Buy trucks + Used trucks have "Also hire drivers for these trucks" + Anyone/Women/Men (shared `drv_gender`, remembered with `hire_with`). `fleet.plan_drivers_for(save, placements, gender)` -> DriverOrder (hires, ready = slot already has an idle driver, short = pool ran out). Attached as `Order.drivers`; `Order.grand_total` includes `driver_cost`, so the money check / loans / Charge cover it; `fleet.apply` hires right after placing the trucks (charge=False there - paid once with the order). Preview: names hired, idle-driver count, "NOTE: N truck(s) will sit idle without a driver". Meant to be reused by the copy-from-another-save feature. test_buy_with_drivers.
- **Driver's rating + skills (built 2026-12-06).** Skills in the driver unit (names from def/skill_data.sii): long_dist, heavy (= "Valuable cargo"), fragile, urgent (= "Just-in-time"), mechanical (= "Eco-driving"), each 0-6; adr = bit mask of 6 hazard classes, counted as popcount(adr & 63). The game's "Driver's rating" = round(max(skills) x 5/6, 1) -> 0.8 1.7 2.5 3.3 4.2 5.0 (`fleet.RATINGS`); worked out from the user's ETS2 whitevamp47 screens: 7 hired + 4 agency drivers all match, ADR counts (Patricia Y.: mech 1, adr 2 -> 1.7). The game's Level is NOT in def files (Tina 5,758 XP shows "Level 4, 1158/2000"), so the app shows XP.
  - `fleet.driver_skills`, `driver_xp`, `driver_rating`, `driver_matches(save, d, pick)`, `driver_pool(save, gender, pick)` with pick = {'rating': min, 'skills': {field: min}, 'sort': 'xp' | 'rating'} (rating sort = rating then XP). `plan_drivers(..., pick)`, `plan_drivers_for(..., pick)`.
  - GUI `pick_widgets` (Drivers tab + both buy tabs, shared vars, remembered in state drv_rating / drv_sort / drv_skills): "Driver's rating at least" Any/0.8..5.0, "Best first: Most experience / Highest rating", "Skills at least" 0-6 per skill. Status shows how many in the pool match; previews list names with their rating; the "short" note names the filter.
  - `fleet.hired_drivers(save, garages)` -> rows; Drivers tab list "Your drivers" (ticked garages, or all): Driver, Garage, Truck, Rating, 6 skills, XP; headings sort. test_driver_rating.
- **Hiring from the recruitment agencies (built 2026-12-06).** economy.drivers_offer is parallel to economy.unlocked_recruitments (one offer per unlocked agency). The user hired 10 agency drivers in ETS2 whitevamp47 (save 16 -> 17; replaying with the app on a copy of 16 = identical offers / pool / player.drivers / garages / money): each hire costs 1,500 like a pool hire; the hired driver's offer slot is refilled with the first driver of economy.driver_pool, or set to "null" once the pool is empty (the list keeps its length). The driver itself gets the same as a pool hire (hometown = current_city = garage city, state 1, training_policy = new-hire training, a param-3 event ~25-35 min ahead; slot_truck_* the game fills in later).
  - `driver_pool(save, gender, pick, agencies=True)` = free pool + agency offers (agencies=False = pool only); `apply_drivers` does the refill/null. `driver_counts` has pool, offers, hireable; Drivers tab: "Can be hired: N (X in the game's pool + Y at recruitment agencies; ...)". test_agency_hire.
  - Before this, the user's save had pool 0 and 139 offers, so the app said "out of drivers" while the game could still hire 139.
- **Dismiss / relocate / skill training (built 2026-12-06)**, copied from the user's own ETS2 whitevamp47 saves "before letgo" (slot 12) -> "after dismiss of 1 driver" (13) -> "after relocate of one driver" (14) -> "after skills priority of 1 dri" (15). Replaying them with the app on a copy of 12 gives the game's own result unit for unit (only slot_truck_axle_count/mass differ, see below).
  - Dismiss (Suzan V., driver.113, idle in Aarhus): garage.drivers[slot] -> null (truck stays), driver leaves player.drivers and the same index of driver_flags / driver_readiness_timer / driver_undrivable_truck_timers, its param-3 economy_event is removed (queue + unit), it is appended to economy.driver_pool, state 2147483649 (0x80000001), training_policy 0; hometown/current_city kept. No money. `fleet.dismiss_drivers`.
  - Relocate (Naomi C., driver.201, Aalborg seat 3 -> Rostock seat 0, which had a driverless truck): seats swap null/driver, hometown = current_city = new city; the truck stays in Aalborg. The game also refreshed slot_truck_axle_count/mass for the new truck - 213 of 215 hired drivers in that save still have the defaults (2 / 10000), so the app leaves them. Events untouched. `fleet.relocate_drivers(save, drivers, garage)` fills `driver_slots` (free seats, trucks first); refuses when too few.
  - Training: per driver `training_policy` number. From the user's "skills training save" (slot 16: one driver per choice, replayed by the app on a copy of 15 = identical): 0 Random, 1 Balanced, 2 ADR, 3 Long Distance, 4 High Value Cargo, 5 Fragile Cargo, 6 Just-In-Time Delivery, 7 Ecodriving - NOT menu order (menu: Balanced, Random, Long, High Value, Fragile, JIT, Eco, ADR). `fleet.TRAINING`.
  - economy `default_training_policy` = "Preferred skill training priority when hiring a new driver", saved as a name: random/balanced/adr/long/valuable/fragile/jit/eco (balanced + long seen in saves, the rest from eurotrucks2.exe strings). The game gives it to every new hire (user confirmed), so `apply_drivers` now uses `hire_training(save)` (falls back to the most common hired policy). GUI: "Skill training for every driver hired from now on" + Set (`set_hire_training`).
  - Only idle drivers (state 1) - `can_change_driver` refuses others (the game saves were made with idle ones).
  - GUI: under "Your drivers" (multi-select): Dismiss, "Relocate to" (owned garages with free seats, "City (N free)") + Move, "Skill training" Random/Balanced + Set; Training column. test_dismiss_relocate.
- Not done (drivers): nothing known left from the user's list.
- tests: test_drivers (14 checks, write + reload). Big ETS2 copy: 353 hired in 0.6 s.

## Grouped truck and trailer lists (Buy, Sell, Copy)
- `fleet.truck_config(save, truck)`: sorted (data_path + colour fields) of every accessory - same parts and paint/wheel colours = identical; plates, driver-plate text, refunds, km, wear ignored. `fleet.group_identical(save, templates, kind)` (trailers use trailer_config). ATS fleet save 305 trucks -> 8 groups; the 1,181-truck ETS2 save -> 1 group.
- GUI: truck trees use show="tree headings" (#0 = expand arrow). Group row iid "grp:<first unit>", values "Name   xN", price of the first, "N garages", "N trucks"; children = the trucks. Pinned rows (your truck / last driven) and one-offs stay plain rows. Checkbox "Group identical trucks" (shared, state["group_trucks"], default on).
- `MainFrame.picked_units(tv)`: highlighted rows -> units (a group row = all its trucks). `select_units(tv, units)`: a fully covered group is highlighted as its row, partial ones open with the trucks highlighted. Buy trucks uses the first picked unit as the template; Sell uses all. Hover on a group: first truck's card + "Copies: N".
- Trailer lists are grouped too (added 2026-12-05, Buy trailers / Sell / Copy from save): key `fleet.trailer_look` = per coupled unit, sorted (data_path + colours) of its parts plus the trailer_def's fields (stricter than `trailer_config`, which ignores paint and drives "One of each kind"). Own setting state["group_trailers"]; `group_var(kind)` / `on_group(kind)` refill every list of that kind. `tv.group_one` (Buy/Copy trailer lists, which pick sets): a group row = ONE trailer of that kind; Sell: the whole group. "One of each kind" highlights through `select_units`. Big ETS2 save: 3,558 trailers -> 3 groups in 0.2 s.

## Truck count: in total / per garage / fill
- Buy trucks and Used trucks have 3 choices: "This many in total" (spread round-robin, 5 = one each in 5 garages), "This many per garage" (1-5, each ticked garage gets N; what doesn't fit = shortfall), "Fill every free slot".
- `plan_trucks(..., per_garage=N)` / `plan_used(..., per_garage=N)`. GUI helper: `count_choices` / `count_choice`. Typing in a box selects its choice.

## Real city names
- `tools/build_price_table.py` reads def/city/*.sui (`city_name`) + def/country/*.sui (`country_code`) into parts_info "_cities": {id: name}. ATS 297, ETS2 399 cities.
- A name used twice gets the state/country code: "Aberdeen, SD" / "Aberdeen, WA", "Kansas City, MO".
- `savegame.city_name(game, id)`; `Garage.label` = the name; Template.garage (Parked in) uses it. Unknown city (mod map, new DLC) -> title-cased id.
- Ids stay for matching (hq_city, garage.<id>); search in the GUI and CLI matches the id or the name.

## Mods tab, step 1 - read only (built 2026-12-05)
- Tab "Mods" (last tab), read the first time it is opened (~1-3 s, `mods.all_mod_info`), cached per
  game; "Read the mods again" re-reads. Rows: icon (Pillow thumbnail), # (1 = top of the game's list,
  wins), name, category, version, build loaded, Workshop/Local, status. On mods in game order, then a
  divider row and every installed mod that is off. Separators: bold blue rows "---- name ----".
  Filters: All / On / Off / Separators / Problems + Find. Details below: big icon, author, version,
  categories, Workshop id, position, builds ("the game 1.62.2.2 loads 'universal'"), folder,
  description (game markup tags stripped by `plain_description`).
- ORDER (checked in game.log.txt + the user's markers): the game mounts active_mods in array order and
  later mounts override earlier ones, so active_mods[0] = BOTTOM of the Mod Manager list and the last
  entry = top (wins). TheSimGuy markers come right after their own mods in the array.
- Names: Workshop manifests often have no display_name - the game shows the Workshop title. Local
  copies of it: game.log.txt "Active workshop mod ID <id> (name: X, version:", every profile's
  active_mods and recent saves' info.sii dependencies (`known_names`). For Workshop mods that name
  wins over the manifest's; else manifest; else first description line; else "Workshop item <id>".
- Game version: <library>\steamapps\common\<game>\version.scs (version.sii, HashFS v2), else
  game.log.txt `g_game_version`. Build choice (`pick_build`): first versions.sii entry whose
  compatible_versions match, else the first with none; matched the game's own choice for 31/31 ATS
  and 205/205 ETS2 mods (game.log mount lines).
- Separator = manifest + icon/description only (no folders, no archives) and no problem. Locked
  ("AEM!" or password zip) mods: status stays On/Off, details say locked (the game still loads them).
- Test: `test_mod_info`.

## Mods tab, step 2 - change the list (built 2026-12-05)
- Working copy `self._mod_active` (top first) vs `self._mod_orig` (as on disk); `mods_dirty()`; rows
  not yet saved say "(not saved)"; red "Mod list changed - not saved yet"; App.unsaved() counts it
  (quit / other save ask first). "Read the mods again" keeps unsaved edits (new on-disk mods, e.g.
  from Write save's Copy-from-save switch-on, are put on top of them).
- Switch on / off (button or double-click): a mod goes to the TOP, a separator to the BOTTOM (so it
  starts as an empty section instead of taking over the loose mods under it).
- Up / Down / To the top / To the bottom: `mods.move_in_list(items, i, where, markers, sections)`.
  "Move separators with their section" (default on): a separator's section = it + the mods under it
  down to the next separator. Up/Down swap it with the neighbouring SECTION. Where there is no
  section to swap with - loose mods above it, or its section runs to the end of the list - the
  separator row moves alone, so mods join/leave its section but never change order. (Fixed
  2026-12-05 after the user's ETS2 test: a lone separator just switched on jumped to #1 on Up and
  then couldn't move down - its "section" was the whole list.) A normal mod always moves one row
  (into or out of a section). Test: `test_mod_moves`.
- "Copy the list from another profile...": ProfileListDialog, Replace (exact list and order) or Add
  the missing ones (to the top, in their order); mods not installed on this PC are skipped.
- Save mod list (own button, the user's choice - not Write save): game must be closed;
  `mods.save_active(game, folder, entries bottom-to-top)` backs up profile.sii to
  backups/<game>/<profile>/_profile/<time>/ then rewrites active_mods only (plain text).
  Discard changes; "Restore a mod-list backup..." (`profile_backups`, `restore_profile`, which backs
  up the current one first).
- Entries written like the game does (`mods.entry`): '|' dropped from the name, non-ASCII / quote /
  backslash as \xNN UTF-8 bytes; names read from profiles are shown decoded (`unescape`).
- Checked on a copy of ATS whitevamp47 (every action, save = what was shown, restore = original).
  Test: `test_mod_list`. Steps 3) auto order and 4) clashes are built - see below.

## Mods tab, step 3 - suggested order (built 2026-12-05)
- "Suggest an order" button (save row). Changes only the working list: nothing is written until
  Save mod list; Discard changes goes back. Not official rules - the usual community order.
- `mods.GROUPS`, top (wins) to bottom: backgrounds/loading screens, UI, graphics & weather, sounds,
  physics, AI traffic, interiors, tuning parts, paint jobs, trucks, trailers, cargo, other,
  models/yards, maps. `mod_group`: manifest categories (first hit in `_CATEGORY_GROUP`: map > truck
  > trailer > cargo > graphics ...); loading/background names with ui/other = backgrounds; mods with
  no categories and all separators go by words in the name (`_WORD_GROUP`).
- `suggest_order(items, infos, add_markers)` -> (list, report):
  - no separators on: whole list sorted by group, the user's order kept inside a group;
  - separators keep the user's order; each mod goes under the separator of its group; mods under a
    separator of unknown kind (user's own section) stay there; a group with no separator goes to the
    closest group's separator (tie = the one further down: interiors -> tuning parts);
  - fixes/patches/add-ons/compat (`_FIX`) go above their group; "load above/below X" in a mod's
    name/description is followed when X names active mod(s) of one group (`_hints`);
  - mods not installed go to the bottom.
- `missing_markers`: before sorting, the app offers to switch on installed-but-off separators for
  groups that have mods but no separator (Yes / No = sort without / Cancel). An added separator goes
  in above the first separator of a later group.
- Checked on copies: ATS whitevamp47 (7 separators offered, 32 mods moved) and ETS2 MaeLing (4
  offered, 10 moved); saved list on disk == shown; clicking again says already in order.
  Test: `test_mod_suggest`. Step 4) clashes is built - see the next section.
- Tightened (user report, 2026-12-05): many Workshop mods have no category (e.g. "ATS to ETS2 Extra
  Lights + Lighting More Mounting Points" was sorted as weather from the word "Lighting"; Mods Studio
  paint jobs had none and were named "blue]This mod was created using Mods Studio 2").
  - Two steps: manifest categories first; when there are none (or only "other") `content_group`
    reads the mod's def/ paths (`_def_files`; multi-DLC mods: base/def): map/, new truck, new
    trailer, def/cargo, weather/climate, physics, addon_hookups / accessory / engine (= tuning,
    checked before AI traffic: truck mods carry an AI copy), paint_job, sound, ui, models.
  - "New truck/trailer" = a folder the game itself doesn't have: `game_vehicles(game)` lists
    def/vehicle/truck + trailer_owned from the game's def.scs and dlc_*.scs (0.3 s). So parts packs
    and "Everything unlocked" (which touch the game's own trucks' engines) are tuning, F-MAX is a truck.
  - Category column shows the files' group in brackets when the manifest has none, e.g. "(paint jobs / skins)".
  - Names: `description_title` skips colour tags and boilerplate lines (Mods Studio, links, "do not
    distribute", "supported trucks"); a long first line is cut at a word with "..." (never skipped
    for a later line: that gave "Expected a bit clipping here and there." for 7 co-driver mods);
    else from the files: "Paint job - volvo.fh16_2012, scs.box" / "Parts - daf.xf, ..." (files are
    also read for mods with a category when they have no display_name). Mods with nothing local to
    go on stay "Workshop item <id>" until the game logs their Workshop title.

## Mods tab - install date, newest first (built 2026-12-05)
- `ModInfo.installed` = `mods.install_time(path)`: the mod folder/file's creation time (st_birthtime).
  Checked: Steam keeps the folder on updates, so it is the first-install time; Steam's own
  appworkshop_*.acf "timetouched" is reset on every check (all 224 items had the same time) - no use.
- "Installed" column ("today", "yesterday", else the date) and in the details line.
- Checkbox "Newest installed first (mods not on)": sorts the installed-but-off part newest first;
  the 'on' part always keeps the game's load order. Remembered in settings.json next to the
  app (`mods.setting` / `set_setting`, key "mods_newest_first") - a general file for app settings.
- Found while testing: GA071MA engine pack (engines for ~40 trucks incl. modded ones) was "truck":
  a new truck now needs its own cabin; parts (engine/transmission/accessory) are checked before
  physics. Description lines "Autor:/Author:/Credits" are skipped for names.

## Mods tab - names from the Steam Workshop (opt-in, built 2026-12-05)
- Checkbox "Check mod names on the Steam Workshop" (user's wording: one-time connection, no account
  details). Off by default; off = the app never connects. This is the app's ONLY network use.
- `mods.fetch_steam_names(ids)`: POST to Steam's public ISteamRemoteStorage/GetPublishedFileDetails
  (no key, no login), 100 ids per call, sends only the Workshop item numbers. Every answer is kept,
  removed/private ones too (empty title), so each item is asked once. Runs in a thread (`steam_fetch`
  in gui), started when the box is ticked and on each load of the Mods tab for new mods only.
- Kept in `steam_names.json` next to the app: {"on": bool, "items": {id: {title, tags}}}.
- `apply_steam_names(infos)` (only while on): the Steam title replaces the name (it's what the game
  shows), the PC's name is kept in `info.local_name` and shown in the details with the tags. Fixes
  separators too ("MOD Category Separator" -> "MOD 11 Paint job Skins Category Separator").
- Workshop tags = third opinion for grouping (`tag_group`, `_TAG_GROUP` built from the tags seen
  on this PC: Paintjobs, Truck parts, Cabin accessories, Light bars, Interiors, Weather Setups, ...),
  after manifest categories and files. Category column: "(tuning parts, tag)".
- This PC: ETS2 220 asked -> 212 titles (8 removed from the Workshop), ATS 51 -> 51; ~3 s.
  Test: in `test_mod_suggest` (Steam faked).

## Mods tab, step 4 - clashes: mods that replace the same files (built 2026-12-05)
- `mods.find_clashes(items, infos, game, progress)` -> {(key_a, key_b): [file names]} for the mods
  that are on (separators and locked mods skipped). Who wins is NOT stored: `clash_winner(items, a, b)`
  = the one higher in the list (smaller #), so moving mods updates the text without a new check.
- Compared by path hash (`hashfs.path_hash`): HashFS archives only have hashes; zip/folder names are
  hashed (pure-Python CityHash - the slow part). Names for HashFS files are looked up afterwards only
  for shared files (`_Pack.walk_names` over the folder listings); 0 unnamed of 6482 on this PC.
- Not counted (`mod_file_list`): root files (manifest, icon, description), folders, automat/
  (generated .mat files named after their content), and files byte-for-byte the same in every mod
  that has them (read both copies; `_Pack.read_hash`). This cut ETS2 all-mods pairs 2069 -> 162.
- File lists cached per mod in cache/mod_files_<game>.pickle next to the app, keyed by the loaded
  build's (path, size, mtime). All 225 ETS2 mods on: 30 s first time, 4 s cached; real profiles
  (10-35 mods on) 0.1-1.3 s first time.
- `file_kind`: settings (def), map, sounds, UI, UI images, models / textures, textures, other.
- GUI: runs in a thread by itself whenever the SET of mods that are on changes (and after "Read the
  mods again"); label in the save row ("⚠ N clash(es) ... (Show: Clashes)"); Show: "Clashes"; clashing
  rows amber with "⚠N" in Status; details (text box) list each other mod, file count by kind, up to 4
  files, and whose copy is used + "move this mod above #n" hint.
- Found on this PC: ETS2 MaeLing "Everything unlocked at Level 0" vs "Volvo FH5 Improved Dashboard"
  (3 interior .sii); ATS whitevamp471 ats_physics_fix overrides Real Traffic Density's
  def/traffic_data.sii, Engines and transmissions vs CAT C15 6NZ Stock sound (225), GTM Fixes over
  the GTM trucks (intended). Test: in `test_mod_suggest` (made-up zip mods).
- Not handled: multi-DLC layout mods (base/, dlc_*/ folders) are compared as-is (their base/ paths
  don't line up with other mods' root paths).
  - Name words: "lights / light bar / beacon / mounting" -> tuning before "lighting" -> graphics.
  - Result on this PC: ETS2 36 mods without a category -> 30 placed by their files; ATS 13 -> 5.

## Idea: Mods / load order tab (user, 2026-12-05 - step 1 built, see above)
Simple mod manager for one profile: icon + name + category, on/off, reorder, copy a mod list from
another profile, switch on the mods a copied truck needs (the deferred Copy-from-save piece), and an
automatic order offered as a suggestion (no official rules: category-based, user can undo).
Plan: 1) read and show only  2) enable/disable/reorder/copy list (backup profile.sii, game closed)
3) auto order suggestion  4) maybe conflict detection (mods replacing the same files).
All four steps are built (clashes = "Mods tab, step 4" above).
What was checked (read only, this PC):
- Enabled mods + order: profile.sii `active_mods[]` ("package|name", last entry = top, wins). Installed mods:
  Documents\<game>\mod (folders, .scs, .zip) and Workshop C:\SteamApps\steamapps\workshop\content\
  <227300 ETS2 | 270880 ATS>\<id>\ (Steam path from HKCU\Software\Valve\Steam SteamPath; other
  libraries in steamapps\libraryfolders.vdf). ETS2 205 Workshop mods, ATS 51.
- manifest.sii `mod_package`: display_name, package_version, author, category[] (e.g. "ui", "other"),
  icon (a .jpg in the mod root - Pillow 12 is installed, Tk can't show jpg alone), description_file.
- Workshop mods updated across game versions (the author adds a build per game update and keeps
  the old ones for players on older game versions): versions.sii lists `package_version_info` units: package_name (a
  folder/.zip/.scs next to it) + compatible_versions[] ("1.57.*"); a unit with none = the newest /
  fallback; `informational: true` = only an info package (not loaded). Pick like the game does: the
  package whose compatible_versions match the game version, else the fallback. 30 ETS2 + 9 ATS mods
  have several builds (one ETS2 mod has 24, one per game update). Only one build is ever loaded.
- Separator mods ("Mod Marker ..." by TheSimGuy, ATS Workshop 37070xxxxx..3708049602): a zip with only
  manifest.sii, manifest.jpg, description.txt - no game content. Detect = no files besides those, show
  them as section headers in the list; the auto order should keep the user's markers as anchors.

## Used trailers + trailer value (built 2026-12-06)
The game has NO used-trailer market. Researched (user's request) before building:
- A trailer unit stores the same history as a truck: `odometer` / `integrity_odometer` (+ `_float_part`),
  `chassis_wear`, `trailer_body_wear`, `wheels_wear[]` (ONE value per axle, not per wheel; empty array
  until worn), each with a `_unfixable` (worn-in) twin, plus cargo_damage.
- Scan of every save in every profile (read-only): ATS whitevamp47 saves 44/45 hold a company JOB trailer
  with 65,332 km (the game spawns job trailers with km) and an owned AI-driven trailer with 1,474 km and no
  wear (AI driving adds km, no wear). Player driving adds all wear (ETS2 MaeLing, 77 km).
- Trailer Manager "Distance on job / Cargo / Weight transported" = player.trailer_utilization_logs
  (total_driven_distance_km), NOT the odometer. The game shows the odometer nowhere.
- In-game test (user, ETS2 whitevamp47, "Used trailer TEST" = copy of autosave, 4 identical Kiel reefers,
  parts 108,530 incl. 8,250 paint):

  | plate | km | worn-in | repairable | stars | sell | Total Restore |
  |---|---|---|---|---|---|---|
  | TEST1 | 0 | 0 | 0 | 5 | 100,280 | greyed out |
  | TEST2 | 150,000 | 0 | 0 | 5 | 88,249 | 132,383 |
  | TEST3 | 150,000 | 10% | 0 | 4 | 77,849 | 132,383 |
  | TEST4 | 150,000 | 10% | 20% | 4 | 67,449 | 132,383 |

  Rule (`fleet.trailer_value`): parts without the paint job; x (1 - km/1,250,000) (game 88,249 vs 88,246);
  minus (repairable + 2 x worn-in) x chassis part price (chassis_wear) and x body part price
  (trailer_body_wear). Wheels wear does not count. Stars follow worn-in wear only. Total Restore
  (`fleet.restore_price`) = per part 1,000 + 1.1 x price (def/service_data.sii), any km/wear enables it,
  same price regardless of wear. Buy price new = all parts incl. paint (108,530, confirmed in-game).
  Measured in ETS2 only; ATS assumed the same. Only one km point measured (linear assumed).
- Sell tab: trailers now use trailer_value (was 60% of price - wrong for trailers). Trucks still 60%
  (economy_data truck_refund, not checked in-game). (SUPERSEDED 2026-12-07: see "Selling = price without the paint job") Free-added stays 0.
- Tab "Used trailers": `fleet.used_trailer_offers` = for each kind you own (one_of_each), 3 offers in km
  bands 20-150k / 150-350k / 350-600k, worn-in = km/4,000,000 x 0.8-1.2 (max 15%) on chassis, body, wheels,
  repairable 0; price = trailer_value in that state. Seeded by game day + kind hash, so the same all day.
  `plan_used_trailer` -> plan_trailers + unit_price + Order.used_trailer=(km, worn); apply clones as new then
  `make_used`. Offers stay after buying (app-made). GUI reuses the listed offers (0.4 s to build on 3,558).
  Tests: test_used_trailers (ATS fleet save).


## Parts map - which part fits which (built 2026-12-06, first step of the truck configurator)
- User's idea, checked in the defs: `def/vehicle/truck/<model>/` holds every part of that truck
  (engine, transmission, chassis, cabin, paint_job, interior, head_light, accessory/<slot>/);
  the save's `data_path` is the same file path. `data.sii` lists fallback[] ("slot|file"), require[]
  (slots every truck fills) and defaults[].
- Not everything in the folder fits every version: parts carry `suitable_for[]` / `conflict_with[]`
  with other parts' unit names ("l2h1.volvo.fh16_2012.cabin", the last word is the part type;
  '*' wildcards, e.g. "*.volvo.*.chassis"). Cabins list their chassis; deflectors, interiors,
  paint jobs list cabins; some cabins say conflict_with chassis instead (ATS VNL 2025).
- Wheels are shared folders `def/vehicle/[abfr]_(tire|rim|wheel|hub|nuts|disc|cover)`: tyres,
  rims, wheels have no rules (fit any truck, as the user said); ~35 hub/disc/cover files are
  brand-only ("*.volvo.*.chassis"); nuts/hubs clash with some hub covers.
- **suitable_for = ANY listed part present** (not "one of each listed type"): checked on ~3,400
  trucks in 8 save copies (ATS fleet 305 + 620, ATS 20, ETS2 1,215 x2, 34, 30): 0 problems.
  The "each type" reading failed 4 dealer-built Scania R offers (trlr_cables lists chassis OR mg exhausts).
  conflict_with is checked both ways.
- One older copy (scratch ets2big, 2026-12-05, 1,181 x Volvo FH 2024 8x4 + L2H3 aero cabin + mod
  engine cat797f) breaks the base rules (8 parts) - a parts mod probably loosens them. So mods can
  change what fits: treat findings as warnings, never block on them.
- Built by `tools/build_price_table.py` (also `--compat-only`, ~25 s for both games) into
  `fleet_manager/data/compat_<game>.json.gz` (ETS2 55,836 parts / 443 KB, ATS 21,247 / 187 KB):
  {"parts": {path: [unit, [suitable_for], [conflict_with]]}, "vehicles": {"truck/<model>": data.sii lists}}.
  Covers def/vehicle/truck, bus, car + the shared wheel folders; trailers and addon_hookups
  (lights/horns on model slots the defs don't describe) left out. Loader `savegame.compat(game)`.
- fleet.py: `part_problems(game, path, others)`, `check_truck(save, truck)` -> {path: reasons},
  `part_choices(save, truck, path, owned_dlc=None, strict=True)` (strict = nothing else on the
  truck has to change; strict=False = the part itself fits, e.g. every cabin the chassis takes),
  `swap_breaks(save, truck, old, new)` -> parts that would stop fitting, `part_group`, `part_dlc`.
  A mod part (not in the map) gets the game's parts of that folder (mod engine -> the game's engines).
- Example (ETS2 FH 2024 8x4, L3H3 8x4): strict choices = 10 engines, 8 gearboxes, 16 tyres,
  148 paint jobs, cabin/chassis only the current one (interior, deflectors, paint depend on them);
  loose: 4 cabins (L2H3 8x4 would leave the GT XXL interior and the paint job unfitted).
- DLC: done exactly, see "Swap parts" below (the file-name mark was only a partial guess).
- Bulk part swap: built, see "Swap parts" below.

## Parts map, part 2 + Swap parts tab (built 2026-12-06)
- **Trailers in the map** (user's idea): def/vehicle/trailer_owned/<model>/ (body, chassis,
  paint_job, accessory/...) + shared trailer wheels t_wheel, trailer_wheel/*. ~27,700 trailer units
  in 6 save copies pass the rules (unknowns = mod paint jobs and job/company trailers). Trailer
  swaps are NOT built yet - the map is ready for them.
- **@include**: paint jobs keep name, price and colours in a shared .sui (`@include
  "academy_settings.sui"`). The builder didn't follow includes: 18,656 ETS2 / 6,979 ATS paint jobs
  had price 0 in parts_<game>.json.gz (dealer trucks with them were priced too low). `read_def`
  now inlines includes for both tables; nothing else in the tables changed (checked by diff).
- **overrides[]**: a part brings other parts (engine -> its badge "badge_460"/"cummins"; cab
  fenders -> chassis fenders; mirror -> int_display ...). Every truck in 5 saves carries its parts'
  overrides (0 exceptions), so a swap switches them in the same slot. Map key "overrides".
- **DLC, exact**: the builder looks each part file up in the game folder's dlc_*.scs (HashFS path
  hash; a file the base archives also hold = base game) and names the DLC by its manifest `id`
  (<src>/dlc_x.manifest.sii -> "eut2_metallics") = the save's info.sii dependencies name. ETS2 40,236
  parts from 94 DLCs, ATS 12,526 from 45. Check: every DLC part on every truck/trailer in 5 saves
  is from a DLC that save lists (0 misses). `fleet.part_dlc(game, path)`, `fleet.save_dlcs(save)`;
  part_choices leaves out DLCs the save lacks.
- Map also holds "names" (English, from locale.scs, for engine/gearbox/cabin/chassis/lights/
  interior/paint/body/wheel parts: "Sunlight Silver", "315/70 Trailmaster"), "paint" (a paint job's
  default mask/flake/flip/base colours) and "reward" (academy_reward parts - not offered).
  Sizes: compat_ets2 1.1 MB, compat_ats 420 KB. Full rebuild ~80 s, --compat-only ~35 s.
- **Swap parts tab** (between Copy from save and Sell): 1) trucks (the grouped multi-select list,
  hover card, "Highlight all in ticked garages / all / clear"); 2) "Part to change" (Engine,
  Gearbox, Headlights, Interior, Paint job, front/rear tyres, rims, wheels, hubs, nuts, hub covers)
  and the list of parts that fit: Part ("(fitted now)"), Price, Fits "N of M", DLC (only when it's
  another DLC than the truck's own); 3) preview + "Swap the part on these trucks".
- fleet: `SWAP_SLOTS`, `part_slot`, `part_name`, `part_price`, `truck_slots`, `swap_options(save,
  trucks, slot)`, `plan_swap(save, trucks, slot, new)` -> SwapOrder (trucks [(t, cost)], changes
  {t: {unit: path}}, skipped [(t, reason)]), `apply_swap(save, order, charge)`. Verdicts are worked
  out once per identical truck (truck_config): 1,185 trucks plan in 0.15 s.
- Only "clean" swaps (part_choices strict: nothing else has to change). Skipped reasons: already
  has it / a different truck model / needs DLC x / doesn't fit: ... / its badge part has no place /
  would leave the old badge behind.
- Apply: data_path + refund (= the part's price) on the same unit; wheels: every axle's unit; paint:
  the new paint's colours written in the game's style ("(&3b1f1f15, 1, 0)").
- **Money (checked in-game by the user, ETS2)**: the truck shop pays back 60% of the old part's
  price (economy_data truck_refund, now PART_REFUND - NOT the sale price, see "Selling = price without the paint job") and charges the new part's full
  price. D17A780 EUR 25,560 -> D13S420A EUR 11,700: "Refunds -15,336, Total to pay -3,636";
  AT2812G 10,000 -> AT2812G R 16,000: "Refunds -6,000, Total 10,000" (save with no mods). The app
  gives exactly -3,636 and 10,000 for the same swaps (engine badges cost 0). Old price = the part's
  refund, or the price list when 0. First version paid back 100% (wrong for ETS2). ATS was assumed the same - WRONG: ATS pays back 100%, see "ATS part swaps pay back 100%" below.
  Tyres the same (Trailmaster 1,430 -> Elemental 1,625: "Refunds -858, Total 767" - the user
  changed only the MIDLIFT tyre of an FH 2024 "8x4/4 midlift" (chassis/8x4.sii); app on a 4x2: 767).
  **Paint jobs: no refund** - a 4,600 paint swapped for another 4,600 cost 4,600 (`swap_refund`).
  Wheels: one set of wheel units (tire, disc, hub, nuts) per axle, told apart by `offset` = wheel
  index (8x4/4 midlift: front offset 0 = steer axle, 2 = midlift; rear 0 and 2). The game prices
  each axle's tyre on its own (midlift alone = 767), so the app's "Front tyres" (both front axles)
  = 2 x 767 = 1,534 - the same as doing both in the game.
- **Per-axle wheel swaps** (user asked, 2026-12-06): "Axles:" box next to "Part to change" (greyed
  for non-wheel parts): All axles / Front axle 1 / Front axle 2 (lift) / Rear axle 1 / ... Axle n =
  offset // 2 + 1 per front/rear side. "(lift)" from the chassis' liftable_axle[] (map key "lift",
  front axles first then rear, matched to the wheel units by offset; "(lift on some)" when only
  some picked trucks lift it). fleet: `is_wheel_slot`, `truck_slots(save, t, axle)`, `wheel_axles`,
  `axle_names`, `axle_label`; plan_swap / swap_options / _swap_verdict take axle (offset string).
  Copy check: 1,185 FH 8x4/4 midlift, front axle 2 only -> Elemental = EUR 908,895 = 1,185 x 767
  (the user's in-game midlift figure); axle 1 kept its Trailmaster; save reloads.
  The dealer configurator (a truck not bought yet) charges the plain price difference - not
  relevant, the app only changes owned trucks. There a cabin change can reset "connected parts"
  (Aero Sleeper -> Sleeper, same price, showed -150).
- Copy checks (ETS2 autosave copy, 1,185 trucks, Charge): engine + paint + front tyres + rear nuts
  swapped on all, bank moved by exactly each total, 0 rule problems, written save reloads (badge_700
  with the D17A700). Test: `test_parts_map`, `test_swap` (ATS small save: a dealer offer's DD13 ->
  X15 swaps the Detroit badge for the Cummins one and back).
- Speed fix found on the way: `SaveGame.garage(name)` built every garage to return one; the hired
  drivers list calls it ~460 times per refresh -> 7.3 s per click in the 1,185-truck save, now 0.5 s.
- Later: (trailer body swaps: built, see below), bigger truck swaps (cabin/chassis with swap_breaks listing what else
  must change), CLI. (Trailer part swaps: built, see below. Mod clashes and the sortable Buy lists:
  done - user confirmed 2026-12-06.)

## Trailer swaps on the Swap parts tab (built 2026-12-06)
- "1. Change: (o) Trucks ( ) Trailers" on the Swap parts tab (like Sell). Trailer list = the set's
  first unit (the player's trailers[] only holds those); a group row = every trailer in it.
- Slots (`fleet.TRAILER_SWAP_SLOTS`, `swap_slots(kind)`): Paint job, Tyres / Rims / Wheels / Hubs /
  Wheel nuts / Hub covers (r_ parts under def/vehicle/trailer_wheel), and "Steering axle ..." (f_
  parts: a self-steering axle, e.g. the last axle of ATS scs.box ch_53_4s). Body: see "Trailer body
  swaps" below. Chassis not offered.
- A double / triple: every coupled unit (incl. the dolly) has its own paint job, chassis, body and
  wheel units, and the map's rules are per unit. `vehicle_units(save, v)` = [truck] or the chain;
  `truck_slots` gathers over it, `_unit_slots` = one unit. `_swap_verdict` -> {unit index:
  {old: new}}: a unit that already has it / has no such part / is another model is passed over;
  any other reason (rule, DLC) stops the whole set (never half-changed). Cache key `_swap_key`.
- Axles - CHECKED IN GAME (user, ETS2 HCT: semitrailer + dolly + semitrailer, a different tyre on
  each of axles 1-4): offset 0 = the FRONT axle of each trailer, counting back - same as trucks.
  liftable_axle[] is front to back too (ETS2: 126 tri-axle chassis say true,false,false = front
  lift, as real European trailers). Map key "lift" now covers trailer chassis.
- Steering axles: the save keeps their wheels as f_ parts with their own offsets; the map's new
  "steer" key (steerable_axle[] of trailer chassis) puts them in place (`_axle_order`): ATS scs.box
  ch_53_4s = [F,F,F,T] -> its f_ wheels are Axle 4. Trailer labels = position over ALL axles
  ("Axle 4 (lift)"; "Axle 2/3" when the picked trailers differ). Slot names "Steering axle ...".
- "Which trailer:" box (user asked 2026-12-06: Axle 1 hit the front axle of trailer 1, the dolly
  AND trailer 2): Whole set / Trailer 1 / Dolly / Trailer 2 (`unit_names`: a unit with a
  chassis/dolly* part = Dolly; 'Unit n' where the picked sets differ). `which` = index in the chain,
  passed to truck_slots / axle_names / wheel_axles / swap_options / plan_swap (SwapOrder.which);
  sets too short: "has no unit n". Works for paint too (one trailer of a double).
- Money: same rule as trucks - CHECKED IN GAME (user, ETS2 HCT): tyre 385/65 Michelin X Multi HL
  Z (2020) 2,320 -> 385/55 Michelin X Multi T 2,370: "Refunds -1,392, Total 978" (60% of 2,320);
  paint: no refund, full price.
- Copy checks: ATS fleet save (145 trailers, B-doubles, triples, 5-unit road trains): Bravery Red
  on 29 Lode King/scs.box sets ($221,000; 116 other models skipped), Vortex on axle 2 of 104
  ($301,950; 183 axle units), 0 rule problems, reloads. ETS2 autosave copy (3,558 scs.box, 1,186
  triples): 10th Anniversary on all = 3 units per triple, axle-2 tyres skip the 1-axle trailers.
  Test: `test_trailer_swap`. 413 checks pass.

## Trailer sets: allowed countries / states (built 2026-12-06)
- User: doubles / triples / HCT only work fully in some regions - they drive fine anywhere, but in a
  garage outside them the game refuses any change ("Currently selected Chain Type HCT cannot be
  purchased in the current garage. Trailer must be located in Finland, Sweden.").
- Where it lives: the trailer definition's `country_validity[]` (game: def/vehicle/trailer_defs/*.sii;
  the SAVE copies it into each trailer's trailer_definition unit - an HCT: finland, sweden). Empty =
  anywhere (all single trailers seen). ETS2: 1,010 lines (Finland 185, Sweden 175, Germany 115,
  ...); ATS: states (Utah, Nevada, Montana, Idaho 140 each, ...). trailer_chain_types/*.sii hold
  only names and icons.
- Garage -> country: def/city/*.sui `country:`; map key "city_country" (ETS2 399 cities, ATS 297).
- fleet: `trailer_countries`, `garage_country`, `region_problem(save, trailers, garage, source)`;
  `plan_trailers(..., outside_region=False)` leaves such garages out (Order.region_skipped), or with
  outside_region places them anyway (Order.region_outside). Used for Buy trailers, Used trailers
  and Copy from save (one shared switch "Also put trailer sets in garages outside the countries
  the game allows them in", asks first with a warning). The preview lists both. CLI asks.
  A city the map doesn't know (mod map) isn't judged.
- Swap parts (trailers): the preview says how many sets are parked outside their countries - the
  game itself wouldn't let you change them there; the app can (user: they keep working).
- Copy check (ETS2 autosave copy, 237 owned garages): HCT -> 27 Nordic garages, 210 left out; with
  the switch 237. That older copy already has 1,050 HCT sets outside Finland/Sweden.
  Test: `test_trailer_region` (ATS double limited to idaho, montana, nevada, oregon, ...); the older
  trailer copy tests pass outside_region=True. 419 checks pass.

## Trailer body swaps (built 2026-12-06)
- "Body" in the Swap parts tab's trailer slots (after Paint job). "Which trailer" is locked to Whole
  set: one trailer definition per set.
- The game's trailer configurator data (def/vehicle/trailer_owned/<model>/configurations):
  `<config>.sii` = trailer_configuration (chain_type, chassis[] per unit, e.g. HCT hct_4_2s_4:
  ch_4_hook + dolly_conv_sp + ch_4); `<config>/<set>.sii` = trailer_body_set (name, body[] per unit,
  "" = a dolly, and trailer_definition: trailer_def.scs.box.hct_4_2s_4.reefer_s). The def files
  (def/vehicle/trailer_defs) hold gross weight, chassis/body mass, length, axles, volume, body_type,
  chain_type, country_validity[], mass_ratio[] - the save copies them into a `trailer_def` unit with
  source_name (whole numbers plain, others &hex floats - `_save_num`).
- Map keys (build_price_table --compat-only): "trailer_configs" {model: {config: {name, chain,
  chassis, sets: {set: {name, def, body}}}}}, "trailer_defs" {def id: fields}, "bodies" {trailer
  body / chassis path: {defaults, require}}; trailer extras (accessory/*) now have English names.
  ETS2 208 configurations / 508 body sets / 514 defs; ATS 288 / 562 / 562. Check: every set in the
  ETS2 autosave copy (3,558) and 144 of 145 in the ATS fleet save match chassis, bodies and the
  saved definition field for field (1 ATS set has an old def name, scs.flatbed.double.flatbed - its
  layout is still found by chassis).
- trailer_def units are SHARED (all 1,186 HCTs of the copy -> one unit): a swap points the set's
  head unit at a unit with the new definition (an identical one if the save has it, else new).
- **The PLAYER OWNS them: `player.trailer_defs[]`** - a trailer's trailer_definition is only a
  link. First in-game try (user, 2026-12-06, one HCT -> curtainsider) was refused: game.log.txt
  "<ERROR> [unit] There are multiple unit trees in the file ... game.sii" / "Unable to create
  economy unit!" - the new trailer_def wasn't in player.trailer_defs. Fix: `own_trailer_def`
  (also used by Copy from save's `_shared_unit`, which had the same gap); a definition no trailer
  uses any more is taken out of the list and the file. `validate` now reports trailer_def units
  not in player.trailer_defs. The game writes them as a block after the trailer_utilization_logs;
  units the app adds at the file's end load fine (loans, events, clones) - position isn't the issue.
  Repair of a save already written this way: add its new trailer_def to player.trailer_defs.
- CHECKED IN GAME after that fix (user, 2026-12-06): restored the backup, redid the swap, the save
  loads and the game's trailer configurator shows the set fine.
- Preview NOTE (user asked): extras taken off are left empty - the app doesn't pick new ones; the
  game's configurator can add e.g. a toolbox / fire extinguisher where the cooling unit was.
- Extras (`_body_verdict`): a part that stops fitting the new body (reefer cooling unit f_body
  tk_a_500 needs a reefer body; markers are per body; B-double cables bd_*) -> the new body's
  default in that slot; else, for a slot that must stay filled (model require[], body require[],
  or a slot the chassis fills by default: cables, bumper), the cheapest that fits; else taken off.
  A slot the new body requires (reefer: f_body) gets its default (tk_a_360). A part that already
  broke the rules before is left alone (mods). A non-extra part that stops fitting -> set skipped.
- Skips: another model / no such body for that chassis / already has it / needs DLC x / cargo
  loaded / a mod trailer the map doesn't know.
- Money - CHECKED IN GAME (user, ETS2, HCT XKL 758 reefer side door -> curtainsider, the cart):
  "Price 10,880, Refunds -119,484, Total -108,604" = the app exactly: 2 curtain bodies 5,000 + 2
  Standard markers 440; 60% back on 2 x reefers 62,000, 2 x TK A-500 36,000, 2 x US style double
  markers 1,520 and the 'long' rear banner 100.
- Stricter rule for body changes (`_body_misfit`, found with that check): an extra whose
  suitable_for[] names bodies must name the NEW body - the banner r_banner/long.sii lists ch_4 and
  the box bodies; with the plain any-match it would stay on the ch_4 back trailer, the game took it
  off (no curtain banner added). The wind deflector (chassis only) stays, as in the game.
- fleet: BODY_SLOT, trailer_model, trailer_model_name, trailer_config, body_set_name, body_options,
  plan_body_swap (SwapOrder.region_out = sets then outside the new def's countries), body_extras,
  apply_swap -> _apply_body. gui: fill_body_list (Price = the bodies of one set, a range when the
  picked layouts differ), describe_body, swap_new_name.
- Copy checks: ETS2 3,558 sets reefer -> curtainsider (cooling unit off x 4,744, markers -> Standard,
  B-double cables -> bd_curtain) and back to reefer (TK A-360 added), 0 rule problems, reloads; ATS
  28 bottom dumpers vertical -> horizontal and back. Test: `test_trailer_body`. 431 checks pass.

## Mod check on copies inside one save (bug fix 2026-12-07)
- User's ETS2 MaeLing: copied "your truck" (FH6 AH-133-EV, Reims) with Buy trucks; its paint fh6_xxl_0 is from the Frieren VOLVO FH5/FH6 Pack, which is not on in that profile (0 mods active). The app said nothing; in the game's configurator the copy showed "Missing MOD detected... eligible for a refund" and refunded the paint's 10,000.
- Cause: `unknown_parts` skipped every part already used in the target save, so a copy inside one save was never checked.
- Fix: `unknown_parts(source, target, ...)` with source is target checks every part not in the game's list. GUI: `copy_mod_needs` / `copy_mod_lines` use `order.source or self.save`; for this save nothing is shown when all its mods are on. The ModDialog moved from do_copy into `_apply` (`ask_mods`), so Buy trucks, Used trucks, Buy trailers, Used trailers and Copy from save all ask, and "Switch them on" queues the mods for Write save. Buy-tab previews show the MODS lines.
- Test: in test_copy_from_save (same-save flag).

## Cabin and chassis swaps for trucks (built 2026-12-07)
- Defs: def/vehicle/truck/<model>/cabin/*.sii (accessory_cabin_data) and chassis/*.sii (accessory_chassis_data).
  - A cabin has suitable_for[] = the chassis it fits, and defaults[] = parts it comes with (door handles, mirrors, paint, interior, front fenders/intakes/logo...).
  - A chassis has defaults[] (its default cabin, paint, bumpers, fenders, mudflaps, side skirts, cables), tank_size, kerb_weight[] and powered_axle[] per axle.
  - Interiors and paint jobs have suitable_for[] = cabins (FH 2012: 140 of 352 paints fit the 8x4 cabin), so a cabin change can force a new interior / paint.
- Cabin and chassis limit each other: ATS VNL 6x4_l and W900 8x6_long only take the cabin they have now (part_choices strict=False = 1 cabin), so a cabin change can need a chassis change too.
- A chassis change can change the axle count (W900 8x6 -> 6x4 drops the rear axle at wheel offset 4) -> wheel units per axle must be added/removed, and wheels_wear[] / wheels_wear_unfixable[] are per wheel (VNL fleet trucks have them empty, W900 has 4).
  - It also breaks chassis-bound extras (W900 8x6 -> 6x4_100y: the triple fender, the long tank, the cables).
- Hooked addons (vehicle_addon_accessory with slot_name/slot_hookup not 0: W900 cab flares, horns, top flares) hang on the cabin model's slots - a cabin change may leave them with no slot.
- First in-game data (ETS2 MaeLing autosave + slots 4-6, 2026-12-07; diffed on copies):
  - FH6 AH-133-EV (8x4, l2h3_8x4_aero, interior gt_xl_100y) -> its copy AH-902-EV changed in game to 6x2_taglift + l2h1_aero (l2h3_8x4_aero fits only the 8x4 chassis, so both had to change).
  - FH5 BT-762-CA (l2h1) vs BT-283-CA (l2h2): cabin only.
  - The game's rule = the trailer body swap rule:
    - a part that no longer fits gets the new cabin's / chassis' default for that slot: interior gt_xl_100y -> slp_dyn, filter -> plastic_sleeper / plastic_h2, r_fender + sideskirt 8x -> 6x, trlr_cables 8x -> stock (cabin default);
    - no default for that slot -> removed: decals fh16_xl (XL cabins only), intlight_bgr 100y_white (fits only the gt_xl_100y interior: a knock-on from the interior change);
    - a default of the new cabin / chassis whose slot is EMPTY is added: r_chs_cover stock_6x + tank 6x4_small (6x2 chassis), decals globetrotter_h2 (l2h2 cabin);
    - fitting parts stay even when the new part's default differs (bumper, mirror, logo kept).
  - Axles: 8x4 (front 0+2, rear 0+2) -> 6x2 (front 0, rear 0+2): the 2nd front axle's wheel parts (f_* offset 2) were removed. wheels_wear[] / wheels_wear_unfixable[] kept their 4 entries.
- ATS in-game data (profile testing001 autosave, 2026-12-07; copy in test_saves/ats_cab_swap): the user bought the base truck in each of 3 garages, then a cab-swapped one from the dealer configurator.
  - Picking a cabin the chassis doesn't take: the game says "Accessory '860' is not compatible with '6x2 190" Midlift'. To install it, '6x2 190" Midlift' needs to be removed. Would you like to remove it?" -> Yes puts on THE NEW CABIN'S OWN DEFAULT CHASSIS (its defaults[] names one): VNL dc_190_6x2m -> 74_246_6x2m, W900 6x2_short -> 6x2_long, T680 day_179_6x4 -> s76_224_6x4. A chassis' defaults[] names a cabin too (used the other way round; FH 8x4 -> 6x2_taglift took l2h1_aero).
  - Defaults CASCADE: every part that goes on brings its own defaults[] - the new interior brings its codrv_seat / roof_window (W900 cloth_gray -> s86_cloth_gray, daycab -> sleeper roof window), the new chassis its doorstep (aluminium_235b), the new sideskirt its tank (T680 short_165 -> long_220) and sideskirt bar (VNL aero_dc -> aero_74). The first default named for a slot wins.
  - No default and nothing else: the part comes off (T680 cabflares day_slots1, VNL cabdefl standard_lights_dc - neither had any fitting alternative).
  - Hooked addons that still fit stay with their slots (W900 cabflares shape01, slot_name/slot_hookup arrays unchanged on the sleeper).
  - A NEW axle (W900 6x2_long -> 8x6_long): rear wheel units at offset 4 = copies of the last rear axle's (same tyre, disc, hub, nuts; paint_color copied). wheels_wear stays as it was.
  - Configurator totals = the sum of the new truck's part prices (T680 $166,295, VNL $159,885 / $161,185 - all equal to the save's refunds). The configurator shows no refund line, so the owned-truck shop charge (new price - 60% of the old, paint nothing back) is assumed from the other part swaps, not checked for a cabin.
  - Small unknowns: the W900's "Original price" in the configurator was 400 more than the save's part sum (121,925 vs 121,525; the T680 also 400) - something the dealer counts that the save doesn't hold. A paint that doesn't fit the new cabin with no paint default (VNL dc color10_a -> 74h): the app picks the same-named paint for the new cabin (color10_d) else the cheapest - not seen in game. A steered tag axle (DAF 6x2s, steerable_axle true false true) is counted as a rear axle - no save with one to check.
- Built: fleet.CAB_SLOTS ("cabin", "chassis") in SWAP_SLOTS; plan_swap / swap_options / apply_swap hand them to plan_cab_swap / cab_options / _apply_cab. `_cab_verdict` (per distinct truck): new part; the other one of the pair if it no longer fits -> the new part's default; then loop: misfits -> default from the pool (cascading), interior / paint / required slots -> same name then cheapest, addons -> off; empty slots a pool default fits -> added. Axles from the parts map "axles" (front = leading steerable axles). `cab_extras` feeds the preview (gui.describe_cab).
- Parts map: tools/build_price_table.py now keeps defaults[] for every truck part that has them (in "bodies", with the trailer ones) and "axles" {truck chassis: [front, rear]}. Rebuilt with --compat-only; the old entries were unchanged.
- Checked part for part against the game: T680 day -> s76h, W900 day -> s86, W900 6x2_long -> 8x6_long (ATS); FH5 l2h1 -> l2h2, FH6 8x4 -> 6x2_taglift (ETS2 MaeLing - only the mod paint differs, which the game refunded as a missing mod). tests: test_cab_swap.

## CLI catch-up (2026-12-07)
- The text menu now has every tab of the window except editing the mod list: [1] Buy trucks, [2] Buy trailers, [3] garages, [4] Used trucks, [5] Used trailers, [6] Copy from save (pick a profile save or type a folder; same game; opened with the open save's tool), [7] Swap parts (trucks / trailers, every slot incl. body, cabin, chassis; axle and which-trailer pickers; extras listed as in the window), [8] Sell, [9] Drivers (pair + hire in garages, dismiss, relocate - only to garages with enough free seats), [O] Mods list (read-only: the profile's active mods and any queued to switch on), [U]/[A]/[C] unlocks, [B] Open bank, [M] Free/Charge, [W] write, [R] restore.
- Buying / copying trucks asks "Hire a driver for each new truck?" (plan_drivers_for, as the window's tick box).
- Every copy (buy, used, copy from save) gets the mod check: the code moved out of the window into `mods.copy_needs` / `mods.copy_lines` / `mods.copy_off` (the window keeps only its cache). Choice [E] switch them back on and copy / [C] copy without / [Q] cancel; [E] only when the save is in a profile folder. [W] reports the mods switched on in profile.sii and its backup.
- Vehicle lists show the game's names (fleet.truck_name / trailer_name: "Kenworth W900 86" Studio Sleeper"), and the swap / sell pickers group identical vehicles (fleet.group_identical) or take every one in chosen garages ('g').
- Bug fixed: output piped to a file used the Windows code page and crashed on 'Łódź' (UnicodeEncodeError); the CLI now writes UTF-8 when stdout isn't a console (errors='replace' on a console).
- Tested on copies (ATS testing001, ETS2 MaeLing + a copy of its profile.sii): cabin / chassis swaps, sell, hire / dismiss / relocate, open bank, the mod check with switch-on (profile.sii got the Frieren pack), write + reload with no rule problems.

## Stray profile folder "whitevamp472" (ATS, checked 2026-12-07)
- game.log: "Invalid profile detected: whitevamp472" - the folder holds only save/1/game.sii.20261130-223454.bak, written by the OLD script scripting_folder/ats_fleet_editor.py (it saved game.sii.<time>.bak beside the save; same minute as the script file). Deleting the profile in game left that unknown file, so the folder stayed without profile.sii. Not the Fleet Manager: its backups go to backups\<game>\... only.
- Folder deleted 2026-12-07 at the user's request (it held only that .bak).

## Mod check across saves: parts this save already uses (bug fix 2026-12-07)
- Gap: on Copy from save, `unknown_parts` skipped every part the TARGET save already used ("it has it, so its mod must be on"). Not true when this save's own copies use a mod that is off now: MaeLing (Frieren pack off) copying AH-133-EV from maeling_auto said nothing, because MaeLing already held a copy with the fh6_xxl_0 paint.
- Fix: `unknown_parts(..., every=True)` lists them anyway; `mods.copy_needs` (window and CLI) uses it and, after `find_mods`, drops the target-used parts that no installed mod holds (those are most likely DLC / old game parts the save is fine with, so no new noise). A target-used part that IS in an installed mod gets the normal "NOT on in this profile" line and switch-on offer.
- Also fixed: `_used_paths` is cached on the save and was never cleared, so after a copy or a part swap the list was stale (a 2nd copy in the same session could flag parts the 1st brought in). `fleet.apply` and `apply_swap` now clear it.
- Checked on a copy of MaeLing's profile: AH-133-EV now shows the Frieren pack with switch-on; AH-902 / BT-762 show nothing; 0.8 s. Test: test_copy_from_save (plain check skips target-used parts after a copy, every=True still lists them).

## CLI: trailer sets (built 2026-12-07)
- [2] Buy trailers and [6] Copy from save (trailers) take several numbers / ranges ("1,3,5-7") or 'each' (= the window's "One of each kind I own", fleet.one_of_each) and order them as a set: each chosen garage gets the whole set (fleet.plan_trailers with a list of units, as the window's multi-select). The order line reads "N trailers - a set of K per garage ($... a set)". The outside-region replan keeps the set.
- Tested on a copy of scripting_folder/Decrypted_larger_save (145 trailers, 15 kinds): 'each' -> a set of 15; 2 kinds from another save -> a set of 2; written and reloaded: 162 trailers, no rule problems. The mod check flagged scs.box accessory f_body/tk_a_360.sii (in no installed mod and not in the current game files - a real flag).

## Buses and cars - how the save stores them (looked at 2026-12-07)
- Data: ATS testing001 autosave (Ford F-150 2023, bought at the Hays car garage) and ETS2 MaeLing autosave (Volvo 9700 2023 coach, Reims coach garage); both no mods. Read from copies.
- The vehicle is an ordinary `vehicle` unit with the same fields as a truck (wear, accessories[], odometer, license_plate) plus `license_plate_type: car` / `bus`. The car's plate uses the car format (font scale tags) - not the truck plate.
- Owned list: player.cars[] (ATS: 1) / player.buses[] (ETS2: 1), next to player.trucks[]. NOT in any garage's vehicles[] - no garage slot, no driver, no profit log.
- Where it stands: player.my_vehicles[3] = one player_vehicles unit per mode - [0] truck, [1] bus, [2] car (null when none) - with vehicle, stored_vehicle_placement (world position), stored_vehicle_city (hays / reims). assigned_vehicles = the one in use now (mode in assigned_vehicles_mode / my_vehicles_mode).
- Parts: data.sii, chassis, cabin, interior, engine, transmission, head_light, paint_job, addons under /def/vehicle/car|bus/<model>/; wheels: cars use x_tire / x_disc / x_hub / x_nuts, the bus the truck a_/b_ wheel parts. The bus codrv_seat is a vehicle_drv_plate_accessory, as on trucks.
- The price table (parts_*.json.gz), parts map (compat) and part names already cover them (ATS 949 car paths, ETS2 2,133 bus paths), so prices and swaps need no new extraction.
- The app today: validate() passes on both; Cloner.plate_sample already reads player.buses. Truck tabs use player.trucks only, so the car / bus are left alone.
- Owning several (user bought more in game, same autosaves, 2026-12-07): ATS now 4 cars (F-150, 2x Bronco 2024, Mustang 1967), ETS2 3 buses (Volvo 9700, Scania Touring, MAN Lion's Coach).
  - cars[] / buses[] just grow. The extra ones are named NOWHERE else: no garage, no my_vehicles parking record (my_vehicles[1]/[2] still point at the first bus / car). The game holds them at the car / coach garage until picked.
  - Buying added only: the vehicle unit + its accessory units (each with a fresh plate in the same format: car "<font ...>023 CJR</font>|kansas", bus "BA-737-FZ.<offset ...>|france"), and the bank money. No player field, info.sii count or other unit changed. validate() passes.
  - Price = the sum of the parts in the price table, to the unit: ATS 3 cars 67,440 + 99,460 + 69,825 = 236,725 = the bank drop; ETS2 2 buses 297,345 + 306,010 = 603,355 = the bank drop. No part missing from the table.
- So a copy = clone the vehicle (Cloner, new plate) and append to cars[] / buses[]; selling a car / bus that isn't the parked one in my_vehicles = drop it from the list (refund rule not checked in game yet).

## Cars & buses tab (built 2026-12-07)
- fleet: MOTOR_LISTS {"car": "cars", "bus": "buses"}, plural(), motor_kind, owned_motors, motor_status ('parked on the map' = in my_vehicles, 'in use' = assigned_vehicles), plan_motor(save, units, copies, source) -> Order(kind car / bus, placements = [None] * copies, set_items when several). apply(): kind car / bus clones each item per placement into player.cars / buses (ledger.note_bought with the kind); nothing else changes, as in the game.
- Selling: plan_sell / apply_sell take kind car / bus (list player.cars / buses, no log, no garage); the one parked on the map is skipped ("the car parked on the map"). Value = 60% of the price like trucks - the game's refund for cars / buses is NOT checked yet. (SUPERSEDED 2026-12-07: see "Selling = price without the paint job")
- validate(): player.cars / buses: no duplicates, every entry a vehicle unit.
- Window: "Cars & buses" tab (after Sell): list this save / the save loaded on Copy from save; Type, Vehicle (truck_name works for both), Price, Plate, status; Copies of each; Add the copies (the shared _apply: charge, loans, mod check, change list) and Sell highlighted (this save only, SellDialog). describe() has a car / bus branch (no garages). Info line shows Cars / Buses counts.
- Hover card (added 2026-12-08, user noticed it was missing): `MainFrame.motor_card(unit, save)` = Plate, Where (status), truck_details(..., None), Sells for; on the Cars & buses list and the Swap parts car / bus list. truck_details works for cars and buses as is (checked on test_saves/ats_cars + ets2_buses). The Condition stars use the truck rule - not checked in game for cars / buses.
- CLI: [V] Cars & buses: list, [C] copy, [F] copy from another save (pick_other_save, now shared with [6]), [S] sell; parse_numbers shared with pick_trailers.
- Tests: test_cars_buses on test_saves/ats_cars (testing001 autosave, 4 cars) and ets2_buses (MaeLing autosave, 3 buses): in-game prices, copy, charge, plates, no garage, parked one not sold, write + read back.
- Part swaps for cars / buses: built, see "Part swaps for cars and buses" below. Not tested in game yet: sell refund.
- CHECKED IN GAME (user, 2026-12-07, both games): a car copy (ATS) and a bus copy (ETS2) added with the app show up and work, no issues.
- Configurator prices seen in game for cars / buses (owned vehicle, no mods):
  - ETS2 bus transmission I-Shift AT2612F EUR 11,000 -> AT2612F + RET-TH 16,000: "Refunds -6,600, Total 9,400" = 60% back, same as trucks.
  - ATS Mustang 67 interior Deluxe Black $6,500 -> Deluxe Ivy Gold 8,300: "Refunds -6,500, Total 1,800" = **100% back**.
  - ATS Mustang 67 rims F70x14 Steel $600 -> F70x14 Wired 1,500: "Refunds -600, Total 900" = **100% back**.
  - Paint (both): nothing back, the new paint's full price - same as trucks.
  - Engines / tyres not seen (the test profiles' level is too low).
  - Truck check (user, 2026-12-07): ATS tyre Dynamix $910 -> Vortex 1,360: "Refunds -910, Total 450"; ATS rim Steel $580 -> Standard Chromed 645: "Refunds -580, Total 65" = **100% back in ATS trucks too**. ETS2 tyre 315/70 Trailmaster EUR 1,430 -> MultiWay 2,220: "Refunds -858" and rim Standard 1,200 -> Elite Rider Painted 3,300: "Refunds -720" = 60%. So the refund share is per GAME, not car vs truck: the app's Swap parts tab currently pays back only 60% for ATS tyres / rims (too little back). ATS engine / transmission: see "ATS part swaps pay back 100%" below.
  - (Earlier thought) the ATS 100% may be ATS-wide (ATS truck part swaps were never checked in game - the 60% there is assumed from ETS2) or cars only. Check one ATS truck part swap (e.g. rims or tyres) in the configurator before building car / bus swaps. All ATS car part refunds in the save equal the price table (checked for the 4 cars).

## ATS part swaps pay back 100% (checked in game, user, 2026-12-07)
- ATS truck shop: engine Cummins X12 350 $37,950 -> Paccar MX-13 485 44,690: "Refunds -37,950, Total 6,740"; gearbox Eaton FM-15E310B-LAS 8,750 -> Allison 4500 RDS R 15,770: "Refunds -8,750, Total 7,020"; tyres and rims also 100% (above); car interior / rims 100%.
- ETS2 truck shop: engine OM 471 350 EUR 17,040 -> OM 473 425 21,840: "Refunds -10,224, Total 11,616"; gearbox G281-12 R 16,000 -> G330-12 R 17,000: "Refunds -9,600, Total 7,400" = 60% (and tyres, rims, bus gearbox).
- Paint: nothing back in both games.
- Code: fleet.SWAP_REFUND {"ATS": 1.0, "ETS2": 0.6}, swap_share(game); swap_refund uses it and so do every truck / trailer / body / cab swap cost. The window's and CLI's money line show the game's share. test_swap checks both games' in-game numbers.
- ATS trailer part swaps pay back 100% (checked 2026-12-07: trailer tyres Dynamix $1,800 -> Roadmaster 2,250: "Refunds -1,800, Total 450"; truck rims Steel 580 -> Standard Chromed 645: "Refunds -580, Total 65"). ETS2 truck tyres / rims rechecked at 60% (Trailmaster 1,430 -> Elemental 1,625: -858; rims Standard 1,200 -> Standard Gloss 1,875: -720). ATS trailer BODY swaps: assumed 100%, not checked. Selling: see below.
- README has a "Fun facts about ATS and ETS2" section (user asked) - add new findings like this there.

## Part swaps for cars and buses (built 2026-12-07)
- Parts map rebuilt (`build_price_table.py --compat-only`): car wheel folders p_ / q_ / x_ / y_ (cover|disc|hub|nuts|rim|tire|wheel) added to COMPAT_WHEELS and NAMED_PARTS - before, car tyres / rims had no choices. Only additions (52 ATS parts + names / DLC marks); ETS2 unchanged. fleet.is_wheel_slot takes [abfpqrxy].
- Wheel letters: bus a_ = steering axles (front + tag on a 6x2/4), b_ = the other (drive) axle; a car uses ONE letter for both axles (F150 / Bronco x_, Mustang 67 p_), offset 0 = front, 2 = rear.
- fleet: MOTOR_SWAP_SLOTS (engine, gearbox, headlights, interior, paint - no cabin / chassis, each car / bus model has one), motor_wheel_label ('Steering axle tyres', 'Drive axle rims', 'Tyres'), motor_swap_slots(save, units) (wheel slots they have; models named when two letters share a label: 'Rims (Ford Mustang 1967 Fastback)'), slot_label, vehicle_word ('a different car model'). axle_label: car 'Front axle' / 'Rear axle', bus 'Steering axle N' / 'Drive axle N'. _unit_slots accepts any wheel slot. plan_swap / swap_options / apply_swap unchanged.
- Window: Swap parts '1. Change: Trucks / Trailers / Cars' (the third radio reads Cars in ATS, Buses in ETS2), a plain list (sw_motor_tv, filled by fill_swap_motors from fill_motor); the slot box is refilled from the highlighted vehicles (fill_motor_slots). 'Highlight all in ticked garages' is greyed for it. Preview: '1 car gets rims on front axle', money line says 'as the game's shops'.
- CLI: Cars & buses menu [P] change parts -> swap_parts(save, state, kind, units).
- Checked against the user's in-game numbers: Mustang front rims Steel 600 -> Wired 1,500 = 900 (the game showed exactly that, so the configurator figure was one axle); ETS2 Volvo 9700 gearbox AT2612F+RET 16,000 -> AT2612F 11,000 = 1,400; drive tyres on 3 buses = 3 x (4,160 - 60% of 3,640). Window and CLI run on copies, written + reloaded, validate []. Test: test_motor_swap.
- Many car parts have one choice only in these saves (F150 / Bronco engines, gearboxes, tyres: the tyre size is tied to the rim, so only a matching pair would change - not offered, as for trucks). Not tried in game yet.

## Selling = price without the paint job (checked in game by the user, 2026-12-07)
The app used to sell trucks / cars / buses for 60% of the price (economy_data `truck_refund: 0.6`).
WRONG. The game's sell dialogs and vehicle cards (new vehicles, 0 km), against the saves read-only:
- ETS2 MaeLing: Mercedes New Actros GigaSpace 182,215, paint 3,510 -> "sell for EUR 178,705";
  Volvo 9700 DD 4.0m bus 481,310, paint 6,600 -> card "Current value EUR 474,710";
  Wooden Floor Flatbed 30,700, paint 2,600 -> "sell for EUR 28,100".
- ATS testing001: Kenworth T680 76" Sleeper 166,295, paint 4,500 -> "sell for $161,795";
  Ford F150 2023 75,450, paint 4,400 -> card "Current value $71,050"; Flatbed 30,700 -> $28,100.
- So: sale value = price - paint, the same rule as trailers (trailer_value), both games, all four kinds.
  The card's "Current value" is the sale value. `truck_refund: 0.6` is the ETS2 part-swap share only
  (renamed SELL_REFUND -> PART_REFUND; SWAP_REFUND uses it).
- Code: fleet.sell_value: trailers -> trailer_value; others -> (price - paint) x (1 - km / 1,250,000).
  km and wear: checked 2026-12-08, see "Used trucks: sell value = the trailer rule" below.
  plan_sell: Charge-mode purchases now sell for sell_value too (was 60% of what was paid). Free = 0.
- Window, CLI and ledger wording updated. Tests: test_sell checks price - paint less km.
- Checked since: trucks with km and wear (ETS2, 4 used trucks).

## Used trucks: sell value = the trailer rule (checked in game by the user, 2026-12-08)
- An earlier report (2026-12-07) said an app-bought used truck sold for its offer price; the user
  then said they hadn't remembered the price paid. Superseded by this test: ETS2 MaeLing, 4 used
  trucks bought at the game's dealer, then the sell dialog right away:

  | truck | km | paid | game sells for | app (rule) |
  |---|---|---|---|---|
  | Volvo FH3 Sleeper | 74,238 | 85,866 | 94,769 | 94,749 |
  | DAF NGD XF | 29,780 | 90,154 | 107,163 | 107,140 |
  | Mercedes New Actros StreamSpace | 82,424 | 95,857 | 106,110 | 106,091 |
  | DAF XF105 Space | 54,343 | 99,326 | 107,435 | 107,421 |

- Rule (fleet.trailer_value, now used by sell_value for every kind): parts without paint
  x (1 - km / 1,250,000) - 2 x worn-in wear x price of the engine / transmission / chassis / cabin
  parts (WEAR_PARTS["vehicle"]); wheel wear doesn't count. Least squares on the 4: km limit
  1,252,400, wear factor 1.997 - so 1,250,000 and 2 (the trailer figures) kept; app 14-23 under.
- Repairable wear for trucks assumed x 1 like trailers (not checked).
- ATS checked too (user, 2026-12-08, testing001, 4 used trucks bought at the dealer):

  | truck | km (mi) | paid | game sells for | app (rule) |
  |---|---|---|---|---|
  | Mack Pinnacle Day Cab | 35,905 (22,310) | 89,620 | 108,466 | 108,446 |
  | Freightliner Cascadia 2019 Day Cab | 59,665 (37,074) | 108,503 | 103,266 | 103,250 |
  | Kenworth T680 2014 Day Cab | 5,960 (3,703) | 91,092 | 107,684 | 107,270 |
  | Kenworth W900 Day Cab | 31,761 (19,735) | 100,363 | 106,308 | 105,897 |

  Mack and Cascadia fit like the ETS2 trucks (+16..20). The two Kenworths are ~$410 short.
  SOLVED 2026-12-08 (see "Dug further" below). Earlier: every Kenworth part price in the save = the def in dlc_kenworth_*.scs (all 59
  checked; the 7 W900 parts not found are packed in .sui files); wear and km look like the others';
  nothing changed between buying and the sell check. Taking off the ~19 everyone shares, the gap
  is ~400 before the km cut in both = like a part that doesn't wear, worth ~400 more to the game.
  A new Kenworth sold at 0 km matched exactly (T680 76" Sleeper 161,795), so it shows up only with
  km / wear. Per-part least squares on all 8 doesn't fit better (residuals up to 62).
  Idea to check: a used Kenworth with repairable damage 0 vs a new Kenworth driven a little.
  Dug further (2026-12-08, user wants it solved):
  - All 162 parts of the 6 used trucks in testing001's autosave: the price in the LIVE archives
    (dlc_kenworth_t680.scs / dlc_kenworth_w900.scs, read with hashfs) = the app's table. Not a price.
  - km and integrity_odometer agree; wear fields look like the Mack / Cascadia ones.
  - The gap doesn't follow any part's wear (dividing it by 2 x wear gives a different "price"
    for every part on each truck) - it is flat, ~395-400 before the km cut, on both.
  - Shared by both used Kenworths, not by the trucks that fit: the Cummins ISX12 engine (37,650,
    same price as the Mack MP8 / Cascadia DD13) and a factory paint with `stock: true` +
    `base_color_locked` (Cascadia's color3_a is stock too, so stock alone isn't it). The new
    Kenworth that matched exactly (T680 76" Sleeper) is the t680_2022 with an X12 350 engine.
  - Test save "Kenworth sell TEST" (testing001 autosave copy, scratchpad make_kw_test.py),
    every part refund 0 like a dealer truck, plates KW 01..12; app sell values:
    T680 2014 Day Cab: 01 0 km 113,345 / 02 200k km 95,210 / 03 worn-in 10% 96,925 /
    04 engine mx13_405 115,105 / 12 200k + 10% 78,790. W900 Day Cab: 05 0 km 118,725 /
    06 200k 99,729 / 07 10% 102,305 / 08 engine mx13_405 120,485. Mack (control): 09 0 km
    117,375 / 10 200k 98,595 / 11 10% 100,955. Waiting for the game's figures.
    Reading them: 01/05 off by ~400 -> a flat Kenworth extra (not km / wear); 04/08 fit while
    01/05 don't -> the ISX12; 02/06 gap grows or shrinks with km -> part of the km cut; 03/07
    -> part of the wear deduction.
  - RESULT (user, 2026-12-08, in game):

    | plate | setup | app before | game |
    |---|---|---|---|
    | KW 01 | T680 0 km | 113,345 | 113,745 |
    | KW 02 | T680 200k km | 95,210 | 95,556 |
    | KW 03 | T680 worn-in 10% | 96,925 | 97,325 |
    | KW 04 | T680 engine mx13_405 | 115,105 | 115,505 |
    | KW 05 | W900 0 km | 118,725 | 119,125 |
    | KW 06 | W900 200k km | 99,729 | 100,074 |
    | KW 07 | W900 worn-in 10% | 102,305 | 102,705 |
    | KW 08 | W900 engine mx13_405 | 120,485 | 120,885 |
    | KW 09 | Mack 0 km | 117,375 | 117,375 |
    | KW 10 | Mack 200k km | 98,595 | 98,601 |
    | KW 11 | Mack worn-in 10% | 100,955 | 100,955 |
    | KW 12 | T680 200k + 10% | 78,790 | 79,136 |

    => a flat +400 on both old Kenworths, with any engine (not the ISX12), cut by km like a part
    (400 x 0.84 = 336; +10 left = the km error the Mack shows too) and NOT by wear.
    Searched and ruled out: paint (live color1 / color9 = 2,800), trailer cables (no price in
    common_trlr_cables*.sui), interior .sui includes, multi-unit defs. Not in any file: the game adds it.
  - SUPERSEDED the same day - it was the cab-flare LIGHTS, see "Hookups" below. (Was: BUILT:
    fleet.MODEL_EXTRA {"kenworth.t680": 400, "kenworth.w900": 400}, added to the base in
    trailer_value (vehicles only). App now = game on KW 01/03/04/05/07/08 to the dollar; 200k km
    +6..10 under (all brands); the user's two used Kenworths +16 / +22 like the Mack / Cascadia.
    Test: test_sell (W900 sells for 400 x km factor more). Not checked: Peterbilt 389 / 579 (same
    era, same engines - may have it too), and whether the dealer's NEW price includes the 400.
- Game-bought used trucks are saved like the app's copies: km and worn-in wear kept, every part
  refund 0. The garage list shows 0 km for them (user saw it), but the value uses the odometer.
- Dealer prices are random: 45 offers run 0.74-1.14 x the value without paint, unrelated to km /
  wear / fuel (least squares, errors to 0.21); 3 identical Scania R Normal Roof: 114,049 / 91,966 /
  87,760. So a used truck can sell for more than it cost (DAF NGD +17,009). The price is not stored
  after buying (searched as text and hex float).
- Predicted, not checked: app-bought ETS2 Scania R Normal Roof (99,536 km) EUR 105,095; ATS Volvo
  VNL 2014 300 (97,284 km) - see the app's Sell tab.
- Test: test_used checks a used truck's sell value against the rule (with wear).

## "Sells for" columns (built 2026-12-08)
- fleet.sale_values(save, units) -> {unit: value}: sell_value, 0 for ledger "free" (same as plan_sell;
  test_sell checks they agree). UsedOffer.sell = sell_value(offer truck) (used_offers).
- Window: Sell tab lists (template_tree(sells=True): column "value" between Price and Parked in;
  your / in-use vehicles show "-"; a group row shows one figure or "min - max"; sortable);
  Used trucks (column "Sells for" after Used price; rows where sell > price in green, tag "deal");
  Cars & buses ("Sells for" after Price). Used trailers: no column - the app's used price IS the
  sell value; a note under the list says so.
- CLI: used-truck list has "sells for" (+ "<- sells for more"), the car / bus list too.
- Checked on copies of the 2026-12-07 backups (ETS2 MaeLing, ATS testing001): the window shows the
  same figures the game gave for the user's 8 used trucks (+-25, Kenworths ~410 under - open).
  Tests: test_used (offer.sell), test_sell (sale_values = plan_sell).

## Truck condition stars - test 1 (user, ETS2 MaeLing "Truck stars TEST", 2026-12-08)
Built by scratchpad make_stars_test.py on a copy of the MaeLing autosave (user copied it into the
profile). Only worn-in (`*_wear_unfixable`) wear set, repairable 0, plates STAR 01..16.

| plate | worn-in wear | km | stars |
|---|---|---|---|
| 01-04 | all parts 0 / 2 / 5 / 8% | 0 | 5 |
| 05-06 | all 12 / 16% | 0 | 4 |
| 07-08 | all 20 / 25% | 0 | 3 |
| 09 | all 30% | 0 | 2 |
| 10-12 | all 40 / 55 / 75% | 0 | 1 |
| 13 / 14 / 15 | engine only / cabin only / wheels only 30% | 0 | 5 |
| 16 | none | 600,000 | 4 |

- Stars = 5 - floor(wear / 10%), at least 1, where wear is an AVERAGE over the parts (one part at 30%
  -> still 5; with 5 parts a plain average is 6%). Trailers fit (10% chassis/body/wheels -> 4).
- km counts too (600,000 km, no wear -> 4), unknown how. Test 2 to pin km, part weights, repairable.
- The game's truck list showed a red "!" status for STAR 09-15 (30% and up / any part at 30%?) - see test 2.

## Truck condition stars - test 2 + the rule (user, ETS2 "Truck stars TEST 2", 2026-12-08)
| plate | set | stars |
|---|---|---|
| 01-04 | 100k / 200k / 300k / 400k km, no wear | 5 |
| 05-06 | 500k / 800k km | 4 |
| 07-08 | 1,000,000 / 1,250,000 km | 3 |
| 09-13 | ONE part worn-in 45%: engine / transmission / chassis / cabin / wheels | 5 |
| 14 | all parts worn-in exactly 10% | 4 |
| 15 | all parts REPAIRABLE 25%, worn-in 0 | 5 |
| 16 | 300,000 km + all worn-in 8% | 4 |

RULE (fits all 32 trucks of tests 1+2):
  loss  = average worn-in wear of the 5 parts (engine, transmission, chassis, cabin, wheels;
          wheels = average of the wheel entries) + km / 5,000,000
  stars = 5 - floor(loss * 10), at least 1
- Repairable wear does NOT count (STAR 15). Every part weighs the same; wheels count
  (one part at 45% = 9% average -> 5; with 4 parts it would be 11.25% -> 4).
- km factor: the data allow 1/5,000,000 .. 1/4,166,667 per km (500k -> 4, 400k -> 5,
  1.25M -> 3); 1/5,000,000 picked (= km fraction of the 1,250,000 sell limit / 4).
- Exactly 10% gives 4 (STAR 14), so the step is floor, not round.
- Trailers: same rule over chassis/body/wheels assumed (one data point: 10% -> 4); km on
  trailers not tested.
- Red "!" status in the game's truck list: any of engine/transmission/chassis/cabin worn-in
  >= somewhere in (20%, 25%] (test 1 STAR 08 at 25% yes, STAR 07 at 20% no). Wheels, km and
  repairable wear don't trigger it.
- Sell prices for these trucks not reported yet (high km/wear sell check still open).
- BUILT 2026-12-08: fleet.condition_stars / stars_for / star_text (STAR_KM, STAR_PARTS). Shown as a
  "Condition" row on the truck and trailer hover cards (truck_details / trailer_details), a
  "Condition" column in Used trucks (UsedOffer.stars, sortable), the used-trailer card (from the
  offer's km + worn) and the CLI used list. test_used checks the rule on the test-save cases.
- CHECKED IN THE WINDOW (user, 2026-12-08): STAR 08 (1,250,000 km) shows 3 stars, STAR 06 (800,000 km) 4,
  as in the game.
- No repair-price column for used trucks / trailers ever existed (user asked): only the used-trailer
  card's "Total Restore" line. Truck Total Restore price not measured in game.
- Total Restore columns (built 2026-12-08, user asked): Used trucks ("Total Restore" after Condition,
  UsedOffer.restore = restore_price(offer truck), sortable; also a line on the used-truck card) and
  Used trailers (one price per kind = restore_price(template), sortable). restore_price works on a
  truck unchanged (no slave_trailer -> one unit). Trucks CHECKED IN GAME later the same day (13
  trucks exact, without hookups, rounded down - see "Hookups" below). Test: test_used, test_sell.

## Hookups: the "Kenworth 400" solved (2026-12-08)
- User's Peterbilt test (ATS testing001, new from the dealer, then the sell dialog):

  | truck | dealer | app parts (before) | game sells | app sells (before) |
  |---|---|---|---|---|
  | 579 Day Cab | 112,906 | 112,506 | 110,106 | 109,706 |
  | 389 Day Cab | 118,615 | 118,215 | 115,715 | 115,315 |
  | 389 Low Roof Sleeper | 141,125 | 140,725 | 138,225 | 137,825 |
  | 579 Stand Up Sleeper | 139,341 | 139,341 | 136,441 | 136,441 |
  | 389 Day Cab used, 60,060 km | - | - | 106,078 | 105,678 |

  The dealer price is 400 high too, so it's a part the app prices wrong. Only part slot all the
  400 trucks share (T680 2014, W900, 579 Day, 389 Day / Low Roof) and the Mack / Cascadia / 579
  Stand Up Sleeper lack: accessory/cabflares ("light adapter", 50). Its unit in the save carries
  `slot_hookup[]: "light2.addon_hookup"` x 5 (slot_name[] slot_0..8); light2 = "Lumen Mark I",
  price 80 in def/vehicle/addon_hookups/light.sui -> 5 x 80 = 400.
- Hookups are units `accessory_hookup_data` / `accessory_hookup_int_data` (dashboard toys) /
  `accessory_horn_hookup_data` with a price, in /def/vehicle/addon_hookups/*.sui (base + DLC).
  A part's `refund` NEVER includes them (52 refunded parts with hookups in the ATS saves: refund =
  the part's own price every time), so the app adds them on top of refund or list price.
- BUILT: tools/build_price_table.py build_hookups (also `--hookups-only`) reads them straight from
  the installed games' .scs (no extract) -> fleet_manager/data/hookups_<game>.json.gz (ATS 110,
  ETS2 252). savegame.hookup_prices / hookup_price(game, part); price_detail and fleet._part_price
  add them (so buy price, sell value, Total Restore and the ledger all include them). An unknown
  hookup (mod) counts 0. MODEL_EXTRA removed.
- CHECKED IN GAME (user, 2026-12-08): trucks with stored refunds AND hookups - testing001 W900 86"
  Studio Sleepers 572715 sells for 147,145 and 103945 for 156,725, exactly the app's figures, so
  hookups go on top of refunds too.
- TOTAL RESTORE on trucks (user, testing001, 2026-12-08, 13 trucks): same rule as trailers
  (1000 + 1.1 x part price, paint included per part) but WITHOUT hookups - every cab-flare truck was
  440-441 high with them (1.1 x 400), the rest within 1. Rounded DOWN (round() was 1 high on 8 of
  13; floor exact on all 13). Game figures: T680 2014 Day Cab 156,759; W900 Day Cab 179,677; Mack
  Pinnacle Day Cab 170,302; Cascadia 2019 Day Cab 169,854; Volvo VNL 2014 300 163,939; Peterbilt 389
  Day Cab (684224) 163,036. BUILT: _part_price(..., hookups=False) in restore_price, math.floor.

## Per-part rounding up (2026-12-08)
- The leftover km error (app 6-22 under on every brand with km, 0 at 0 km; trailers 3 under) fits
  the game rounding UP each part's km-cut value: trailer_value sums ceil(price x (1 - km/1.25M))
  per part (guard 1e-6 so whole values stay whole). Now: ETS2 trailer TEST1-4 exact; ATS trucks
  at 0 km exact (12 KW + 4 Peterbilts, buy and sell); with km +0..+6 (KW 10 exact, KW 02 / 06 / 12
  +4, Mack 35,905 km +2, Cascadia +2, Peterbilt 60,060 km +6). Rounding each part normally or
  down, or 32-bit floats, fit worse. Remaining +0..6 not explained.


## Damage test, first try (user, testing001, 2026-12-08, W900 86" Studio Sleeper 572715)
- Total Restore stayed 212,499 at 3%, 2%, 42%, 53% and 57% damage = the app's figure exactly:
  damage / wear don't change the restore price (all parts priced as new).
- One sell price, 69,108 - taken AFTER the truck hit 100% damage (user), and no save has that
  state (latest saves: autosave / 12 at ~57%, app 64,683; autosave_drive_1 at ~53%, app 69,900).
  So the game paid MORE at 100% than the app says at 57%: damage counts for less than the app's
  x 1 on trucks, or is capped. Can't fit without a save. NEXT: a clean test - service screen + sell
  dialog + a manual save, no driving in between, at 2-3 damage levels (one light).
- Update (user): the "100%" was the IN-CAB gauge; the service screen said 57% at the same time,
  so the sale was most likely at the saved ~57% state (autosave / 12; the list's 2 mi = odometer 4 km
  without its float part). The cab gauge looks like the WORST part (chassis_wear .9955 -> 100%),
  the service bar an overall figure. If so: game 69,108, app 64,683 = app 4,425 too LOW.
  Deductions there: repairable d x price 75,381, worn-in 2w x price 7,083 (worn-in = 4% of each hit's
  damage). Fits tried, none exact: d x 0.941; worn x 1; d only; displayed (floored) %. Needs the
  clean test (light + heavy damage separates the repairable and worn-in factors).
- Wheel wear lives in wheels_wear[] / wheels_wear_unfixable[] (one per axle); _wear_of("wheels")
  reads nothing (field name is wheels_wear).
- Volvo VNL 860 (200217, testing001): Total Restore 222,303 at 1% and 6% damage = app exactly. At 0%
  the game offers no restore ("Your vehicle is in perfect condition"). In-cab gauge 1% when the
  worst part was 1%, 9% when chassis showed 8% (service floors, gauge rounds?) - more support for
  gauge = worst part. No save / sell price at those states, so no damage data yet.
- Save 13 (testing001, 14:53) HAS the damaged Volvos: 200217 VNL 860 (engine .0387, gearbox .0232,
  chassis .0881, cabin .0705; worn-in ~4% of that) app sells 149,211; 103204 VNL 300 (.046 / .0276 /
  .0921 / .0737) app sells 130,200, restore 200,852. Waiting for the game's sell prices from save 13.
- RESULTS from save 13 (user, game sell dialog, no driving): 504577 VNL 300 (no damage, 6 km) 134,975 =
  app exactly; 103204 VNL 300 (light damage) 130,205, app 130,200 (+5); 200217 VNL 860 (light) 149,147,
  app 149,211 (-64). Deduction / (repairable x price + 2 x worn-in x price) = 0.999 and 1.009, so
  the trailer rule (repairable x 1, worn-in x 2) holds for LIGHT truck damage. The W900 heavy sale
  (save 12 state; its "2 mi" = odometer 4 km without the float part, and its cab gauge 100% = chassis
  .9955) gives 0.946: heavy damage costs less than linear. A cap on chassis at ~0.83 would fit but is
  a guess from one point. Wheel damage doesn't fit consistently (103204 says no, 200217 maybe).
  App left as is (x 1); heavy damage on trucks off by up to ~6%. To pin the curve: sales at ~25% and
  ~75% damage with a save each.
- MORE SALES (user, save 15, 2026-12-08): 347761 VNL 300 at ~13% (Woodward - relocating to another
  state gives the truck a new plate; was 507183) 112,374; 220232 VNL 300 at ~46% 77,079. Both
  Total Restore 187,366 = app.
- FITTED (all 5 damaged sales + every earlier check): truck part value = ceil(price x (1 - km/1.25M)
  - price x loss); loss = min(repairable + 2 x worn-in, 0.9) for engine / gearbox / chassis / cabin;
  tyres + hubs + nuts (not the disc = rim) lose min(wheels repairable damage, 0.9) - worn-in wheel
  wear does NOT count (KW 03/07/11/12 + the dealer trucks have 10% worn wheels and match exactly
  without it). Results: 347761 -4, 220232 -5, 200217 -3, W900 572715 -10 (the 90% cap explains its
  "6% too little" - chassis .9955 + 2 x .0498 capped at .9), 504577 0. Equally good: tyres only x
  1.12 x damage (same wheels on all 5 trucks, can't tell apart). Outlier: 103204 +69 (app 69 under) -
  maybe its save didn't match the sale. Trailers keep their own rule (no cap / wheels; checked
  before). BUILT: fleet.trailer_value truck branch, TRUCK_WHEEL_PARTS, TRUCK_MAX_LOSS; test_sell.

## Cars checked in game (user, ATS testing001 saves 15 / 16, 2026-12-08)
- Ford F150 2023 Lariat SuperCrew (showroom 75,450, paint 4,400): new 71,050 = app exactly (the
  garage's "Current value" = the sell price); crashed (023 CJR, engine .338 / gearbox .203 / chassis
  .695 / cabin .556 / wheels .104, gauge "Damage report 72%") 51,470, app 51,482 (+12 high); 493 UJV
  (damage report 29%) 63,025, app 63,030 (+5) - the truck rules hold for cars, same small error as the
  crashed trucks. Total Restore 118,994 at 12% and 40% damage: app was 118,995 with floor(total) ->
  now each part's (1000 + 1.1 x price) is floored: F150 exact, the 13 trucks still exact.
- Condition stars: all 5 stars in these tests (as the app says); not tested with worn-in wear.
- Buses: see below.

## Bus checked in game (user, ETS2 profile 4D61654C696E67 save 12, 2026-12-08)
- Volvo 9700 DD 4.0m (showroom 481,310, paint 6,600): new 474,710 = app exactly; Total Restore
  573,439 = app exactly (at 29% and 40% damage). Crashed BA-737-FZ (engine .312 / gearbox .187 /
  chassis .721 / cabin .577 / wheels .108 + .0073 worn-in; garage "Damage report 75%") 258,201.
  (The 42% sale, 352,174, has no save.) Old rule (tyres + hubs + nuts x damage) gave 257,882 =
  319 low: the bus's hubs / nuts are dear (1,875 + 1,950 vs 6,500 of tyres), so it settled the open
  question above - only the tyres lose, x ~1.13 x damage. Fit over all 9 crashed vehicles
  (6 trucks, 2 F150s, bus; 103204 left out): x1.12 -6..+4, x1.135 +0..+6 -> TRUCK_TYRE_LOSS = 1.13:
  bus -1 (258,200), F150s +4 / +1, trucks -1..+2, dealer / KW trucks +0..+5. Tried tyres x
  (d + 2 x worn-in) = .1227 - fits the bus exactly but KW 03/07/11/12 go 910 low again, so no.
- Stars: 5 on all (as the app says).

## Repair and Replace prices (service screen, user, 2026-12-08: bus BA-737-FZ save 12, F150s 023 CJR / 493 UJV save 16)
- Repair (per row) = sum over that group's parts of floor(part price x its repairable damage), price
  without hookups. Groups: engine, gearbox, chassis, cabin, and wheels = the TYRES only (no hubs /
  nuts / discs), each tyre with its own axle's wheels_wear. All 15 rows exact, e.g. bus tyres
  floor(1430 x .1081) x 2 + floor(3640 x .1081) = 154 + 154 + 393 = 701. Worn-in wear isn't repaired.
- Replace (per row) = the group's full part price (bus 13,440 / 16,000 / 128,000 / 168,000 / tyres
  6,500; F150 12,200 / 6,800 / 10,800 / 8,600 / tyres 1,200). Bus "Total to pay" = the plain sum
  (repair all 196,974, replace all 331,940).
- Cars (ATS, "?" next to Total to pay) pay less than the rows add up to: F150 repair rows 17,916 ->
  pays 1,791; replace 39,600 -> 3,959; 493 UJV repair rows 7,345 -> pays 1,000. Looks like 10% with a
  1,000 minimum (guess; the "?" tooltip should say). Bus (ETS2) has no "?" and pays in full.
- What each does (the bar shows "now -> after"): Repair clears the repairable damage only, the
  worn-in wear stays (F150 40% -> 2%, 493 UJV 17% -> 1%, bus 40% -> 2%); Replace clears both
  (-> 0%) for the full part price. So Replace (or Total Restore) is the only way to get rid of
  worn-in wear, which is what costs condition stars and 2x sale value.
- The service bar = ceil(mean over the 5 groups of (repairable + worn-in)) in %, wheels = worst axle.
  All 6 values exact: bus 39.90 -> 40, after repair 1.82 -> 2; 023 CJR 39.73 -> 40, 1.80 -> 2;
  493 UJV 16.28 -> 17, 0.73 -> 1. (The in-cab gauge is a different thing: worst single part.)
- BUILT (2026-12-08): fleet.service_prices(save, unit) -> ServicePrices(repair{group},
  replace{group}, damage %, after_repair %), SERVICE_GROUPS; tyres matched to wheels_wear by index
  (worst axle if the counts differ); the bar rounds off float32 noise first (0.05 reads
  0.0500000007). gui.service_rows -> "Repair all" / "Replace all" on the truck card (Trucks tab) and
  motor_card (cars / buses), plus the unconfirmed ATS-car 10% / $1,000 line. Not on used offers
  (nothing to repair; only worn-in wear) or trailers (not checked). test_sell checks it.

## Truck + trailer service screen (user, ATS testing001 autosave 2026-12-08 16:23, VNL 300 504577 + flatbed 704187)
- Truck: all 10 rows (repair 5,765 / 842 / 5,259 / 3,457 / 177; replace 45,570 / 11,100 / 20,200 /
  16,600 / 4,550) and the bar 15% -> 1% = fleet.service_prices exactly.
- Trailer: same rules, groups body / chassis / wheels (tyres only, per axle): repair 913 / 7,042 /
  204, replace 3,000 / 18,500 / 3,600 - exact. Its bar 26% -> 1% does NOT fit the vehicle rule
  (ceil(mean of 3 groups) = 26.01 -> 27, after 1.27 -> 2; plain round fits the trailer but not the
  red F150's 16.28 -> 17). Left out of trailer cards. Mean of the floored row %s fails the black F150.
- "Total to pay" in ATS = ~10% for trucks and trailers too: repair rows 23,659 -> 2,365, replace
  123,120 -> 12,311 (and the F150s; 7,345 -> 1,000 = a minimum?). ETS2 bus paid in full. Why is still
  open: the "?" next to Total to pay (hover it) should say. Cards show a note on ATS units.
- In-cab HUD: truck 27%, trailer 39% = worst single part (chassis 26 + 1, 38 + 1) - as found before.
- BUILT: service_prices handles trailers (TRAILER_SERVICE_GROUPS, whole coupled chain, damage None);
  the trailer card (Trucks tab trailer list) shows Repair all / Replace all.

## Coinsurance (the "?" next to Total to pay, user, 2026-12-08)
- Tooltip: "Vehicle damage: $39,600 / Coinsurance: $1,000 / 10%". Save: bank block
  coinsurance_fixed: 1000, coinsurance_ratio: &3dcccccd (0.1), accident_severity: &4060eceb (3.51;
  ETS2 profile 0.73 - meaning unknown, maybe raises the terms after crashes). Same 1000 / 0.1 in the
  ETS2 profile, but ETS2 charges in full: the bus (no "?") and a truck + trailer (its "?" says only
  "Vehicle damage: 30,267 / Trailer damage: 3,714", pays 33,981). -> "You pay" is ATS only.
- To pay = min(bill, max(fixed, ceil(bill x ratio) - 1)) with the ratio rounded to 6 places: 5 bills
  exact (39,600 -> 3,959; 17,916 -> 1,791; 7,345 -> 1,000; 23,659 -> 2,365; 123,120 -> 12,311). The
  "- 1" = the game sums the rows x 0.1 in float32 and floors, landing 1 under on exact multiples.
- Truck + trailer serviced together are ONE bill (23,659 -> 2,365); the app's cards price each unit
  on its own, so the 1,000 minimum can apply twice there.
- BUILT: fleet.coinsurance / service_to_pay; the card's "You pay" line (ATS only). test_sell.

## ETS2 truck + trailer service (user, profile 4D61654C696E67 autosave 2026-12-08 16:47)
- Volvo FH6 Aero Globetrotter XL 8x4 AH-133-EV + FLB Wooden Floor Flatbed BL-499-FQ: all 16 repair /
  replace rows exact (truck repair 2,504 / 1,117 / 16,603 / 9,745 / 298, replace 25,560 / 19,000 /
  84,720 / 62,160 / 10,140 = 4 axles' tyres; trailer 313 / 3,331 / 70 and 2,000 / 17,000 / 2,400),
  truck bar 12% -> 1% exact (trailer bar 14% -> 1% shown). No coinsurance (see above).
- Total Restore: trailer 49,770 = app exactly. Truck 387,167 but app 393,591 = 6,424 HIGH (first
  ETS2 truck checked; the ETS2 bus and 13 ATS trucks are exact). 6,424 = 1.1 x 5,840 exactly, so every
  part's 1,000 counts and 5,840 of part price is missing - many subsets of parts add up to that, so
  the price total alone doesn't show which. No odd fields on the accessories (all have refund =
  table price).
- SOLVED (user, same session): the game's sale price 260,523 = app exactly, so prices are right. The
  paint job fh6_xxl_0 (refund 10,000) is from a MOD no longer installed (not in the game's defs; the
  configurator says "Missing MOD detected... eligible for a refund", Refunds -10,000, stock paint
  color1 "Black Knight" 4,160, stock: true). Total Restore prices the missing part as the model's
  stock paint: 10,000 - 4,160 = 5,840 = the gap. Selling still pays the save's refund.
  App not changed (edge case: only trucks still carrying a removed mod's part). Second ETS2 truck
  STAR 09 Mercedes New Actros StreamSpace (engine 45% worn-in): restore 234,970 = app exactly.

## Fleet repair / replace (built 2026-12-08)
- fleet.plan_repair(save, mode, units=None) / apply_repair(save, order, charge): Repair tab in
  the window, [F] in the text menu. Units = trucks, cars, buses and the FIRST unit of each
  trailer set (rear units billed with it, as service_prices does).
- "repair": bill = service_prices().repair_all; clears engine/transmission/chassis/cabin/
  wheels(_wear) (trailer: trailer_body/chassis/wheels) on every unit of the set; _unfixable stays.
- "replace": bill = replace[g] only for groups with damage or worn-in wear (ETS2 STAR 09
  CK-247-FM: engine worn 45%, others 0 -> 17,040 = the engine row; the other rows showed 0).
  Clears both fields. Whether the game's Replace all also replaces a 0%-wear group: not checked
  (the screenshot showed only the engine selected).
- ATS: to pay = service_to_pay per bill. The game bills truck + trailer as ONE bill, so with the
  1,000 minimum a set can cost a bit more here than in game. ETS2: full bill.
- After repair the damage bar = service_prices().after_repair (checked on all real saves in
  memory); after replace 0. Odometer, stars and anything else are not touched.

## Total Restore resets integrity_odometer (user, ETS2 MaeLing saves 15 -> 16, 2026-12-08)
- After the app's fleet Replace, STAR 05-08 still showed 4/4/3/3 stars: all wear was 0, the stars
  came from km (the stars-test trucks, 500k-1.25M km). Repair / Replace never touch km.
- The user Total Restored STAR 08 in game: the ONLY change to the truck unit was
  integrity_odometer 1,250,000 -> 0 (odometer stays 1,250,000). Bank 833,555 -> 562,473 =
  271,082 = fleet.restore_price exactly (no coinsurance - ETS2 anyway; ATS untested).
- So the condition stars count integrity_odometer: fleet.integrity_km(u) (falls back to odometer).
  STAR 08 now 5 stars in the app.
- Built: fleet repair mode "restore" (Repair tab third option, text menu [T]): bill = restore_price,
  clears all wear + _unfixable and sets integrity_odometer (+ float part) to 0.
- SELL value counts integrity_odometer too: STAR 08 after restore, game "sell for EUR 202,930"
  = the app with integrity_odometer exactly (with the odometer it would be 0: 1.25M = the sell
  limit). trailer_value uses integrity_km. The hover card's Mileage line keeps the odometer.

## Fleet overview (built 2026-12-08, user asked)
- fleet.fleet_rows(save) -> [FleetRow]: one per truck, car, bus and FIRST unit of each trailer set
  (_repair_units). Columns reuse checked numbers: sale_values (ledger: free = 0), restore_price,
  service_prices (damage bar, repair_all), condition_stars (integrity km), save.price; km = the
  real odometer; where = template garage, or motor_status for cars / buses.
- Window: "Fleet" tab after Repair. Filled lazily on <<NotebookTabChanged>> and on refresh_all
  only while the tab is showing; stamp (id(save), fleet_gen) with fleet_gen += 1 per refresh_all,
  so writing the save (changes list emptied) can't leave stale rows. Sortable headings, filters
  (all / trucks / trailers / cars & buses / needs repair / below 5 stars), totals, hover card
  (vehicle_card / motor_card by kind).
- Speed: 0.06 s for 23 vehicles, 3.9 s for the ETS2 profile with 4,747 trailers.
- Text menu: [L] Fleet list, sort by name / sells for / repair / condition / restore.

## Trailer body swaps checked in game (user, 2026-12-08)
- ATS (testing001, bought A-PLO-18 Flatbed $30,700 + A-KRB-18 Dry Van $41,380): Flatbed $3,000 ->
  Sliding Tarp $15,000: Price 15,880, Refunds -3,880, Total 12,000; -> Aluminum Flatbed 7,000:
  Refunds -3,000, Total 4,000; Dry Van $20,000 -> Insulated 30,000: Refunds -20,000, Total 10,000;
  -> Reefer 40,000: Price 64,000, Refunds -22,000, Total 42,000. = 100% back (the assumption).
- ETS2 (MaeLing, bought STD Insulated EUR 88,310): Insulated 50,000 -> Curtainsider 5,000: Price
  5,440, Refunds -30,264 (60% of 50,440), Total -24,824.
- plan_body_swap gave all 5 totals exactly (12,000 / 4,000 / 10,000 / 42,000 / -24,824).
- Names: ATS sets are named "Curtainsider" / "Dry Freighter" / "Refrigerated" in the trailer
  config, the configurator lists the BODY PART names "Sliding Tarp" / "Dry Van" / "Reefer".
  body_set_name now uses the body part's name (ETS2 names unchanged by this).
- Fleet tab: user found "Needs repair" empty on a repaired fleet while every row has a Total
  Restore price -> filters renamed "Damaged (Repair)" / "Worn or has km (Total Restore)", an
  explainer line, "like new" in the restore column (FleetRow.like_new: no damage, no worn-in, no
  integrity km), and an empty filter says why.
- ATS Total Restore: NO coinsurance (user, testing001, KW 03 Kenworth T680 2014, 2026-12-08;
  before = a copied autosave). Dialog $156,759 = fleet.restore_price exactly; bank 8,627,141,267 ->
  8,626,984,508 = -156,759 (with coinsurance it would be 15,675). The restore set all five
  *_wear_unfixable (10% each) to 0; stars 4 -> 5. The app's "restore" mode was already right.
- Not testable as asked: "Replace all on one worn part" (a bump always damages 3+ parts); 
  "Maintenance +%" only shows on dealer offers, not owned trucks.

## Fleet tab actions (built 2026-12-08, user asked)
- Buttons under the list for the highlighted rows: Repair / Replace worn parts / Total Restore
  (fleet.plan_repair(save, mode, [(unit, kind)]) + apply_repair, same confirm and money check as
  the Repair tab; clean ones skipped and counted) and Sell... (plan_sell per kind, one SellDialog
  each). A blue line shows the highlighted rows' repair bill, restore price and sale value.
- The bottom frame is packed side="bottom" before the list so the list can expand.
- Tested on a copy of testing001 (repair 2 + 1 clean, restore 2, sell a truck + a car: 42 -> 40).
- User asked why 2 Volvo 9700 buses (BA-867-FZ, BA-964-FZ) sold for 0 while BA-737-FZ didn't: they
  are FREE copies in the purchase record (sale_values -> 0, by design). The Sell tab said "(added
  free)", the Fleet tab, Cars & buses list and motor card just said 0. Now: fleet.free_units,
  FleetRow.free, "0  (added free)" in both lists, and the card adds what the game would pay.
- Sell tab: third choice "Cars / buses" (user asked; before, only the Cars & buses tab sold them).
  Its own Treeview (sell_motor_tv: type, vehicle, sells for, plate, status), filled by
  fill_sell_motor from refresh_all and on switching; plan_sell maps "motor" to motor_kind of the
  first unit. sell_word() = plural(motor_word()) - NOTE motor_word() is an existing method, don't
  shadow it with an attribute (did once: TypeError). Tested on copies: ATS 6 cars sold, parked one
  kept; ETS2 4 buses sold, parked one kept.
- Fleet CSV export (2026-12-08): fleet.write_fleet_csv(save, rows, path) + fleet_csv_name(save);
  utf-8-sig so Excel reads accents/euro; plain numbers, ATS distance in miles. GUI exports
  self.fleet_shown (set in show_fleet = current filter + sort); CLI [L] asks after printing.
  Tested on copies: rows and order equal the list (ATS 21 worn, ETS2 12 worn).

## Fleet map (built 2026-12-08, user asked; user's idea: real-world positions)
- Google Maps rejected: its terms forbid storing tiles offline and it needs a billed API key.
- fleetmap.py writes ONE self-contained HTML page (cache/fleet_map_<game>.html, opened with
  webbrowser): SVG outline map, pan/zoom, search, side panel per garage, "not in a garage" list.
  Optional Street map = Leaflet 1.9.4 + OSM tiles from unpkg/openstreetmap.org (online only).
- data/map_<game>.json.gz = {land rings, state lines (ATS), cities {token: [lat, lon]}} built by
  tools/build_map_data.py from GeoNames cities1000 (CC BY) + Natural Earth 50m (public domain).
  Match: game city name or token, by country (ATS: by US state); biggest town wins. Every match
  was checked to lie in / within 40 km of its country. 30 placed by hand (HAND in the tool);
  ATS pajarito + pedro (rest area / truck stop, no garage) left out. ATS 295/297, ETS2 399/399.
- Projection: x = lon * cos(mid lat), y = -lat (equirectangular). Real geography, so ETS2 dots
  differ from the in-game (distorted) map.
- Garage city = the garage unit's token (garage.<city>). Driver per truck = drivers[i] for
  vehicles[i]; the player slot shows "you".
- Checked in the browser pane (served over http: file:// there is a static snapshot):
  ATS testing001 124 garages, ETS2 MaeLing 10; click, search, wheel zoom, street map (10 markers).
- Street map showed OSM's "403 Access blocked" tiles for the user: the page was opened as file://,
  which sends no Referer, and OSM's tile policy blocks that. (My first check passed only because I
  served the page over http.) Fix: fleetmap._serve runs a ThreadingHTTPServer on 127.0.0.1:<random>
  (daemon thread, started once) serving ONLY cache/fleet_map_*.html (anything else 404); open_map
  opens that URL (falls back to file:// if the server can't start). On file:// the Street map
  button shows an explanation instead. Checked: tiles 200 image/png, 10 markers; pickle,
  ../settings.json and other names 404.

- "Whole map" with Street map on hid the garage dots: the page CSS rule `svg {width/height:100%}`
  also hit Leaflet's overlay SVG, so after a zoom its dots were drawn off place. Rule scoped to #map.

## Offline street map (built 2026-12-08, user asked)
- OSM forbids bulk tile downloads, so: Protomaps' daily planet build (build.protomaps.com,
  ~140 GB, basemap schema v4; list at build-metadata.protomaps.dev/builds.json) cut to a region.
  fleet_manager/pmtiles.py = own PMTiles v3 reader/writer (range requests; directories, Hilbert
  tile ids, leaf dirs when the root passes 16 KB). Checked: spec's z12 id 19078479, dir round trip.
- tools/get_street_map.py GAME [--zoom N] [--yes] -> maps/<game>.pmtiles (gitignored). Sizes
  measured from the directories: ATS box (-126, 24.5, -84, 50.5) z10 = 236 MB (z11 503, z12
  1189); ETS2 box (-25, 34.5, 32, 71.5) z9 = 472 MB (full Europe box z10 was 1432). Both
  downloaded in about a minute each.
- Drawing: Leaflet 1.9.4 + protomaps-leaflet 5.1.0 (UMD, global protomapsL) shipped in
  data/web/ with licences; neither fetches anything but the pmtiles file. maxDataZoom = the
  file's max zoom (header byte 101), else it asks for z15 tiles that aren't there.
- Local server (_served_file): fleet_map_*.html from cache, /lib/<3 names> from data/web,
  /maps/ats|ets2.pmtiles with HTTP Range (206). Everything else 404 (tested).
- Page: Street map uses the offline layer if street_map_info() finds the file, with a layers
  switch (collapsed:false: the collapsed icon needs images/layers.png, not shipped) to
  OpenStreetMap online; light/dark flavor follows the browser.
- Checked in the browser: ATS testing001 124 markers, Hays roads at z11; ETS2 MaeLing 10 markers,
  Reims at z10; zero requests outside 127.0.0.1.
- User (offline map, 150% Windows scaling): white lines. Street map: 256 px canvas tiles at
  devicePixelRatio 1.5 sit on part pixels -> hairline gaps showing Leaflet's #ddd background.
  Fix: tiles drawn 257 px (overlap) + container background = --land. Outline map: lines while
  dragging = the browser redrawing the SVG on every move; now the svg slides with a CSS
  translate during the drag and the viewBox is redrawn once on pointerup.
- "Whole map" was read as "back to the outline map" (Street stayed lit): buttons are now an
  Outline map | Street map switch plus "Show all" (zoom out).
- Street names: protomaps-leaflet labels highway/major_road names from display zoom 12 and minor
  streets from 16, but our z9 / z10 files carry no names (none at z13 over Ancona). Street-level
  data z11-15 for a ~30 km square: Hays 2 MB, Ancona 7.4 MB, Reims 12 MB -> doable for garage
  towns only (second file + layer from zoom 11; must check how missing tiles draw). Not built.
- Street detail around garage towns (built 2026-12-08): get_street_map.py --detail [--profile X]
  [--zoom N] [--km K] -> maps/<game>_detail.pmtiles, zoom 11-15 (default) in a +-17 km box per
  owned garage town (garage_towns reads each profile's newest save, read only). pmtiles.plan_ids
  takes any id set (bisect for the leaf walk); header minzoom written. Page: second
  protomaps-leaflet layer, minZoom 11, maxDataZoom 15, backgroundColor = null (no fill) so the
  base shows outside the boxes (checked: Ancona, not a MaeLing town, still drawn), grouped with
  the base in the layer switch. Names checked by recording canvas fillText at Reims z16: "Rue
  Lesage", "Avenue Brebant", ...
- Sizes measured: ETS2 all profiles 237 towns z11-15 = 4,827 MB; MaeLing 10 towns = 110 MB
  (downloaded), z14 = 51 MB; all 237 at z14 +-8 km = 916 MB. ATS 124 towns z11-15 = 1,234 MB;
  testing001 z14 = 507 MB; z14 +-8 km = 228 MB. ATS detail: user chose --zoom 14 --km 8, downloaded 228 MB (349 s); Hays z16
  names checked (East 19th Street, General Custer Road, ...).
- ETS2 detail redone for ALL profiles (user's whitevamp47 HQ Kiel had no names: the first file
  was MaeLing-only). --zoom 14 --km 8, 237 towns, 916 MB (replaces the 110 MB file). Checked:
  Kiel z16 (Holstenstrasse, Falckstrasse...) and Reims still named. Profiles: whitevamp47,
  testing001-003 own 237 garages each.
- Street maps from the app (2026-12-08): Fleet tab "Download offline street map..." (renamed 12-09) -> StreetMapDialog
  (gui.py, not modal, one at a time). Shared code moved to fleet_manager/streetmaps.py
  (REGION, DETAIL levels standard=(z14, 8 km) / full=(z15, 17 km), latest_build, plan_base,
  plan_detail, towns_of(save), towns_all_profiles, download(plan, progress, cancel) via a .part
  file, installed()). tools/get_street_map.py is now a thin wrapper (--detail, --profile, --full,
  --zoom; --km dropped). Each map gets a <name>.json (build, zoom, date, bytes, towns) so the
  window can say what you have and warn when a new names file drops towns; written by hand for
  the 4 files downloaded before this. pmtiles.write now collects tiles in a temp file on disk
  (was ~1 GB in memory for ETS2 names). Window tested on MaeLing with files redirected to the
  scratchpad: check 23 MB, Stop leaves nothing, download + "You have" updated.
- Save as image (2026-12-09), all in the page JS (fleetmap.py): header button -> #imgdlg.
  Street: a hidden Leaflet map (position:fixed off screen) the size of the picture at one zoom,
  offline protomaps layers (detail layer only if z >= its minzoom), wait for each layer's "load"
  (5 min cap), then drawImage every canvas.leaflet-tile at its getBoundingClientRect offset.
  Normal zoom = the closest <= 10 where the garages + PAD fit in 3000 px; Large = that + 1
  (<= 11). Outline: drawn on the canvas from D.land / D.lines / D.towns with P(), 2600 / 5200
  px. Then overlay(): dots, names placed right / left / above / below where they don't hit
  another name or dot (else right), title box, legend, credit. Street image only from the
  offline map (bulk-loading OSM's own tiles is against their tile policy). libs() loads
  Leaflet + protomaps once for both. D.profile added for the default title. Checked:
  MaeLing 1538x2427 / 2826x4664, whitevamp47 2959x2903 / 5667x5616 (9 MB, ~4 s), ATS
  testing001 1863x1464; outline 1621x2600 and 5200x4053.
- BUG FIXED 2026-12-09 (user found it in a saved image: garages stacked east of the map):
  build_map_data.norm() strips non-Latin names to "", so every town whose def/city name is
  Cyrillic or Greek (Russia, Bulgaria, Serbia, Bosnia, Montenegro, N. Macedonia, Greece: 48)
  matched the biggest GeoNames town with an all-non-Latin name in that country (Moscow, Sofia,
  Athens...). Now empty normalized names are skipped both when indexing and matching, so the
  token (petersburg, plovdiv...) is used. veli_tarnovo added to HAND. 43 towns moved, none
  stacked any more; ATS unchanged. Check after a rebuild: no two towns at the same position.
  The ETS2 street-names file downloaded before this has boxes at the wrong places for those
  towns: download it again.
- ETS2 street names re-downloaded 2026-12-09 after the town fix (all profiles, standard): 947 MB,
  883 s. Checked z16: Plovdiv, Saint Petersburg, Thessaloniki named. Streets with no English
  name in OSM show in the local script (Greek / Cyrillic) - that's the map data, lang "en"
  falls back to the local name.
- Save as image: vehicle counts (2026-12-09). Radio icount: none / names (counts in muted text
  after the bold name, same placement search) / list (drawList: a panel right of the map,
  canvas W + listLayout().w; rows of 21 px, columns as needed, sorted by vehicles; footer with
  totals, vehicles elsewhere, cars/buses). Default: names if <= 30 placed garages, else list.
  D.motors {car, bus} from fleet.owned_motors (cars/buses have no garage) -> title subtitle and
  list footer. Checked whitevamp47: list 3290x2903 (2 columns), names Large 5002x5616.
- UPDATING.md (2026-12-09): the step-by-step guide for game updates / DLC (extract defs ->
  unlock mods -> build_price_table -> build_map_data -> street maps -> tests -> commit), linked
  from README. Added `--map-only` to scripting_folder\ATS_SRC_Files_Plus_DLC\extract_scs.py
  (keep_only ["map"]) so the map extraction needs no CONFIG edit. extract_scs re-extracts only
  archives whose size/mtime changed. build_price_table's default run already does compat +
  hookups.

- Licence + privacy (2026-12-09): LICENSE.md = PolyForm Noncommercial 1.0.0, official text
  unchanged, with "Required Notice: Copyright 2026 whitevamp (repo URL)" on top; README
  "Licence" section lists the parts under their own terms. Docs use ~\Documents\... instead
  of the Windows user path (user's wish: no account name in public files).
  tools/ets2-decrypt.exe rebuilt from ..\ets2-decrypt with `go build -trimpath -buildvcs=false
  -ldflags="-s -w"`: the old build carried its build folder (C:\Users\<name>\Downloads\...).
  Same output as the old build on 8 real saves (ETS2 + ATS, ScsC + plain). Rebuild the same way
  if the tool is ever updated. The old exe stays in the first commit's history.
- Private repo: the parent TruckSimTools folder is its own (private) git repo; its .gitignore
  leaves out this folder, ets2-decrypt/, "New folder/", decoded saves and build/ folders.
- Career tab + text menu [P] (2026-12-09, idea from the to_look_at editors; no code taken):
  fleet_manager/career.py. Everything is on economy (experience_points, long_dist, heavy,
  fragile, urgent, mechanical 0-6, adr = bit mask of classes 1,2,3,4,6,8; coach skills
  long_duty, tight_schedule, satisfaction_decrease, low_acceleration, satisfaction_increase,
  ecodriving 0-3 and bus_experience_points, in saves from 1.62) and bank (money_account, loans).
  Level tables: parts_info["_levels"] = {"truck": {"xp": [...30], "names": [[lvl, name]]},
  "bus": ...(ETS2 only)} from def/economy_data_xp.sii / bus_economy_data_xp.sii + locale
  (build_price_table.py, or --names-only, which also adds _cargo / _companies). ATS and ETS2
  tables differ (ATS last step 7,300, ETS2 6,800). Level 0 at 0 XP; past the table each level
  costs the last step. Checked against the game's profile screens for 13 profiles (user's
  screenshots, 2026-12-09). ATS rank names come from locale/en_us/local.override.sii
  (Professional at 20, not Master): read_locale reads override files last so they win.
  info.sii info_players_experience = truck XP + coach XP (Leon Larsson's notes).
  Quick fixes: pay off loans (removes the bank_loan units; Charge takes the owed amount),
  refuel (fuel_relative = 1 on the player's trucks/buses/cars; may be a hex float), clear
  cargo damage (trailer.cargo_damage = 0). Fuel and cargo are free in both modes.
- Profit per truck / driver and Statistics tab + text menu [S] (2026-12-09, user asked;
  fleet_manager/stats.py, only reads): player.truck_profit_logs[i] belongs to player.trucks[i],
  driver_ai.profit_log per hired driver; profit_log.stats_data[] -> profit_log_entry (revenue,
  wage, maintenance, fuel, distance, cargo_count, timestamp_day). Profit = revenue - wage -
  maintenance - fuel. How far back the game keeps the log is unknown: the UI says "from the
  game's profit log". Fleet CSV has a Profit column.
  Delivery log (economy.delivery_log -> entries[].params, from Leon Larsson's notes, checked
  on the large ATS save): 0 end minute, 1/2 company.volatile.<co>.<city> from / to, 3
  cargo.<tok>, 4 XP, 5 income, 6 km, 7 cargo damage 0-1, 15 start minute, 16
  vehicle.<brand>.<model>, 18 kind (quick, compn, on_compn, freerm, spec_oversize). Free-roam
  entries have no cargo and are left out (large ATS save: 11,925 of them, 11 deliveries).
  Special transport has empty companies. Cargo / company names: parts_info _cargo (def/cargo
  *.sui) and _companies (def/company *.sui).
- "Your day" on the Career tab + text menu [P] R/C/T/H (2026-12-09, user asked): rest =
  player.driving_time and time_since_mandatory_break to 0. Police record =
  economy.police_offence_log: detailed_history_entries[] units removed, offence_total_counts[]
  / offence_total_fines[] zeroed (fines paid stay paid). Clock = economy.game_time in minutes
  (0 = Monday 00:00), forward only to the next 08/12/18/22:00; info.sii "time" follows it.
  HQ = player.hq_city; in every save looked at (13 profiles, both games) the HQ garage holds the
  player's seat (driver_player in drivers[]) with the player's truck in the same vehicles[]
  slot, so set_hq moves that seat + truck into an empty slot (no truck, no driver) of the new
  garage. Clock and HQ not yet checked in game.
- Skills button greyed (user, ETS2 MaeLing, 2026-12-09): after XP was changed outside the game
  the game greyed out its Skills button until one level was earned in game. Skills maxed by the
  app on a profile that had levelled in game (testing006) show "All skills unlocked" (ETS2 and
  ATS). Nothing found in game.sii, info.sii or profile.sii that records it (MaeLing and testing006
  match). WRONG first guess: screen_access_list is not "seen" markers (see below).
  User's follow-up test: a brand-new ETS2 profile has Skills greyed out before any edit; it
  unlocked after one level-up in game (XP mod in free roam), then app-maxed skills loaded fine.
  ATS profile levelled to 3 in game with an XP booster: never locked. So the lock is the
  game's "first in-game level-up" gate, not caused by the edit; XP set outside the game
  doesn't trigger it.
- Locked game screens (2026-12-09, idea from Leon Larsson's truck-save-editor, MIT, crates/save/
  src/screens.rs; our own code): economy.screen_access_list = the screens a career has NOT
  unlocked yet (an entry there = greyed out in game); the game takes one off when it is first
  earned while playing. Confirmed on the user's saves: MaeLing (greyed Skills) has
  screen.skills there, testing006 (after an in-game level-up) and the maxed ATS profiles don't;
  every profile's list matches what it owns (no trailers -> screen.trailerman locked, no agency
  -> screen.recruit locked). career.unlock_earned_screens takes off: screen.skills (any XP,
  ADR or truck skill), screen.bus.skills (coach XP / skill), screen.truckman + truck.upgrades +
  truck.diag + jobs.company (a truck in player.trucks), screen.trailerman + trailer.upgrades
  (player.trailers), screen.driverman (a driver_ai in player.drivers), screen.recruit
  (unlocked_recruitments). Leon's notes: an agency unlocked by an editor gave a black screen /
  refused online hiring until screen.recruit came off. storage.write_save runs it on every write
  (save.screens_unlocked lists them for the message); Career quick fix / text menu [U] does it
  alone. Not touched: screen.bank, trailer.config, bus/car screens, the job markets (unknown
  what earns them). Leon: buying trucks online (truck.eshop) opens at 5 trucks ETS2 / 3 ATS
  regardless of the list.

## Ideas from other save editors (to_look_at/, reviewed 2026-12-09)

Ideas and game facts only, no code. Licences: TSSaveEditor MIT (its TruckLib is GPL: stay away),
ts-se-tool-next MIT, TruckCraft Apache-2.0, truck-save-editor (Leon Larsson) MIT,
ets2-ats-save-editor (Yasser5711) NO licence (ideas only). to_look_at/ is in .gitignore.

Done:
- Career tab: money, XP / level, skills, ADR, coach skills (all of them have it).
- Quick fixes: pay off loans, refuel, clear cargo damage.
- Profit per truck / driver; Statistics tab + delivery log (truck-save-editor, TruckCraft).
- Your day: rest, police record, clock, HQ (truck-save-editor).
- Unlock earned game screens on Write save (truck-save-editor, screens.rs).
- CSV export's default folder now uses storage._documents() (OneDrive-moved Documents).
- Fill tanks to 150% (career.FUEL_LEVELS; written as the hex float &3fc00000).
- Write as new save (storage.write_new_slot): next free number, other files copied, info.sii
  name "<name> (edited)", read back, removed if it failed; save.slot_dir / path move to it.
  Refused for Steam Cloud (storage.is_cloud: userdata + remote in the path).
  Checked in game (user, 2026-12-09): a new profile created with Steam Cloud sync off, saved in
  game, edited, Write as new save -> listed and loaded. Cloud message reworded to say plainly it
  doesn't work with cloud saves and needs a profile with cloud sync off. An existing profile
  can be switched in game: edit profile > Connectivity > "Steam cloud synchronisation" (user's
  screenshot); the app then finds it in the local profiles folder. Confirmed in game twice by
  the user (2026-12-09): untick it, close the game, open the save in the app again, Write as new
  save -> listed and loads. No need to load the profile and save in game after unticking.
- Check: one truck / trailer in assigned_/adopted_ of two drivers (player counts). None of the
  user's 30 real saves had it. Slot-count mismatch and dangling links were already checked.
- Mods tab Show "Fits this game version" (Yasser's idea): hides mods with a version problem
  (mods.wrong_version). New: a manifest's compatible_versions are read for mods without a
  versions.sii. mods._fits matches "1.62.*", "1.36.X*" (X = any) and ranges "1.44-1.49"
  (major.minor), also used by pick_build. User's PC: hides 6 of 228 ETS2 mods, 5 of 68 ATS.
- Diagnose (ts-se-tool-next's idea): diagnose.py report() -> window button "Diagnose..." (bottom
  bar, Copy to clipboard wraps it in ``` for GitHub), text menu [D], --diagnose. scrub() takes out
  the home folder (-> ~), the user name, userdata\<steam id> and profiles\<hex name>. game.log.txt:
  last 25 <WARNING>/<ERROR> lines + last 10 lines.
- App version: fleet_manager/__init__.py __version__, started at 0.9.0 (2026-12-09, beta; 1.0.0
  when out of beta). Shown in the window title, --version, the text menu banner and Diagnose.
  Bump it with each release: PATCH for fixes, MINOR for features.
- Free quick travel (Leon's finding, in game 2026-11-22): career.schedule_quick_travel sets
  player.schedule_quick_travel true and schedule_transfer_to_hq false (the HQ one did nothing
  in his test). Game: "Game change detected", vehicles to a safe place, its quick travel map
  once per vehicle (truck, then coach), any visited city, free; a city written into
  stored_vehicle_city is ignored, so none is written. Refused during a job (it would be
  cancelled) and for saves without the field. Confirmed in ETS2 by the user (2026-12-09):
  "Game change detected" popup, the map twice (truck, then coach), both vehicles moved.
  ATS not tried yet.
- Current job (career.current_job / job_kind / job_summary / cancel_job / remove_deadline).
  Kinds from player_job: special != null -> special transport; company_truck set -> quick job;
  company_trailer null -> cargo market (own trailer); else freight market / external contract.
  The user's 370 saves (read-only scan 2026-12-09) had all four, plus ATS player_car_job (left alone).
  Freight: Leon's in-game-tested way - current_job null, unhitch the company trailer (older
  saves: player.assigned_trailer + assigned_trailer_connected; newer: player_vehicles.trailer,
  stored_trailer_attached, stored_trailer_placements), then remove what is no longer reachable
  from the economy unit (_reachable before minus after; the game refuses a second unit tree:
  "There are multiple unit trees"). On an ATS copy: 26 units (job, 3 trailers, their parts).
  Every real save scanned was exactly one tree. Other kinds: schedule_quick_travel (the game's
  "Game change detected" cancels unfinished deliveries without penalty). Deadline: time_upper_limit
  4294967295. User's ATS test (2026-12-09): direct cancel removed the freight job, but its GPS
  route stayed on the GPS and map. Fixed: economy.stored_gps_behind_waypoints and
  stored_gps_ahead_waypoints emptied (every save without a job has them at 0); avoid and
  stored_gps_waypoints_history kept. Route fix, quick-job cancel and deadline not yet checked in game.

Still open, smaller first:
- Game's own map for the fleet map, from ts-map (to_look_at/ts-map, Dario Wouters, MIT: code may
  be ported with credit and the licence notice). C#, ~8,200 lines; reads the game's .scs map
  sectors (.base/.aux items, versioned: min 825, changes at 891...), prefabs (.ppd), road looks,
  cities, companies, ferries, overlays; maintained (last commit 2026-11-10, Iceland DLC guards);
  loads map mods (ProMods etc.). We already read HashFS v1/v2 (fleet_manager/hashfs.py).
  Stages: 1) city + company + ferry positions in game coordinates (fixes dots sitting off: ours
  are real-world GeoNames positions); 2) roads and prefabs as polylines (Leaflet CRS.Simple),
  built once per game version into cache/; 3) map mods. Big; each stage needs game updates
  followed (ts-map's commits show what changed).
  User's idea (2026-12-10): two map modes, Game map (game coordinates, Leaflet CRS.Simple) and
  Real map (as now), plus a see-through overlay of the game's map on the real one with an opacity
  slider. Alignment: "rubber-sheet" the game coordinates onto lat/lon using cities known in both
  (game position from stage 1, real one from GeoNames) - Delaunay triangles, one affine each, so
  every city lines up exactly and roads between them roughly; the drift between cities IS the
  comparison (the game squeezes distances). A cheap first overlay after stage 1: each city's game
  spot vs its real one, joined by a line. Nobody else's map does this.
  Seen 2026-12-10 (user's download of the TruckSim GPS phone app, Europe 1.61; looked at only,
  nothing taken): a Unity asset bundle of 178 MB (6.3 GB unpacked) holding one pre-made coloured
  triangle mesh per game sector (same grid as the game's sec+XXXX+YYYY files). Lesson only: make
  the map once per game version, per sector, compressed, load what's in view. For us: vector tiles
  in a PMTiles file (we already read PMTiles for the street map) of road centre lines, built on
  the user's PC from their own game files - smaller than meshes, works with map mods and game
  updates, and ships no SCS map data (the game's map is SCS's; ours stays GeoNames/Natural Earth).
  Rebuilding (user's idea, 2026-12-10): a Settings tab with a Maps section - "Rebuild game map"
  button (shows what the current one was built from and when), and "Download offline street
  map..." moved there from the Fleet tab. Plus an automatic check when the map opens (game
  version, map DLC, active map mods with file dates vs what the build recorded) that OFFERS a
  rebuild, never starts one on its own (it can take minutes).
  STAGE 1 EXPERIMENT DONE (2026-12-10): tools/game_map_probe.py + tools/game_map_compare.py (read-only).
  Shortcut works - no full item parser needed for positions: find items by type number, check by
  decoding their name tokens (base 38) against known cities/companies. Map file version 907.
  City (type 12): token +0x39, area w/h +0x41/+0x45, spot = middle of its largest area.
  Company (type 6): city token +0x39, company token +0x49 (ts-map's older layout had them the
  other way round, at +0x39 company / +0x41 city). ETS2 392/399 cities, 1,886 depots; ATS 290/297,
  2,186 depots; 1.3 s per game (base_map + all DLC archives).
  Game vs real: scale 1:19.4 (ETS2) / 1:19.6 (ATS) - matches the game's known scale, so the data is
  right. One affine stretch leaves cities median 109 km (ETS2) / 63 km (ATS) off, worst Iceland
  ~900 km (placed nearer the mainland) and Seattle area / New Orleans ~200 km - so the overlay
  needs the rubber-sheet (per-triangle) fit, as planned.
  ts-map itself only supports up to game 1.59 (user, 2026-12-10); we read v907 (1.62). The missing
  cities were checked by searching every .base for their name token: NOT a layout problem.
  europoort / ijmuiden occur only in ferry items (type 19, ports), kapikule only in a map overlay
  (type 18, a label), the other 11 (artand, giurgiu, nadlac, hamzabeyli; ATS carlsbad, ehrenberg,
  holbrook, hornbrook, oakdale, pajarito, san_rafael) nowhere in the map files: in the game's city
  list but not placed. After a game update, check the "base versions" line the probe prints; a
  new number can move offsets (as the company tokens did after 1.59).
  GAME MAP MODE BUILT (2026-12-10): fleet_manager/gamemap.py (scan = the probe's method; cached in
  cache/game_map_<game>.json keyed by CACHE_VERSION + each archive's name/size/mtime; None when
  < 10 cities found, i.e. a layout we don't know -> no Game map button). RubberSheet: real
  lat/lon -> local km plane -> Delaunay (Bowyer-Watson) over the shared cities + a frame of 16
  anchors placed by the least-squares affine, grid index for point lookup; pins exact (0.00 m).
  fleetmap.game_map() turns game (x, z) into page "degrees" (GM_SCALE 5700 game m each:
  lat = -z/S, lon = x/S) so the page draws it with its existing code; page flag GMODE from
  location.hash "#game" (the page reloads on switching; Street map is real-world only, so off
  in Game map, also in Save as image). Checked in the browser on ETS2 + ATS save copies.
  Next: game-vs-real lines overlay on the real map (the RubberSheet's pins), company depots
  on the Game map, the Settings "Rebuild game map" button, map mods.
  ROADS + FERRIES BUILT (stage 2, 2026-12-10): gamemap.roads() / scan_roads(), own cache
  cache/game_roads_<game>.json (ROADS_VERSION + the archive key). v907 facts found here (ts-map's
  1.59 layout was wrong for these): NODE records are 0x38 bytes (not 0x34): u64 id, i32 x/y/z
  /256 at +8, quaternion at +0x14, back item +0x24, forward item +0x2C, 4 more bytes. After the
  items: u32 node count + nodes, then u32 count + u64 ids to EOF. Finding the table: from the
  end (count vc with 8*vc bytes after), walk back over records whose quaternion is unit length,
  take the LONGEST run whose count matches (a shorter match is a number inside the table: that
  bug left whole sectors empty). Roads/junctions aren't walked by layout: items of type 3 / 4
  are found by pattern and kept only when nodes name their uid (node back/forward item) - a
  road has exactly 2 such nodes, a prefab 2+. Flag byte +0x37 bit 0x02: set on ~55% of roads;
  looks like town streets / depot spurs vs through roads -> "local" (shown when zoomed in) /
  "main". Junctions = spokes from the prefab's spot to its nodes (< 400 m away). Ferries: port
  token at +0x39 of type 19 items (ports = def/ferry/*.sui names in def.scs + dlc archives);
  lines = port, def/ferry/connection/*.sii connection_positions (/256), port. ETS2: 835k nodes,
  258k roads, 75k junctions, 92 port items, 69 ferry lines; ATS: 903k / 225k / 85k / 4 lines;
  ~6.5 s per game, cached 0.02 s. Page data: roads joined into lines (_chains), Douglas-Peucker
  4 m (_thin), SVG path text in whole metres with relative steps (_svg_path): ETS2 main 1.5 MB +
  local 2.0 MB, ATS 1.3 + 2.1 MB; the page draws them as 2 paths in a <g scale(1/5700)>, local
  hidden until px < 0.012, town names (GMODE only) at px < 0.006. Save as image: Path2D of the
  same text (main + ferries). Checked in the browser on ETS2 + ATS save copies, overview, close
  up and picture. Not done: curves (roads are Hermite curves between nodes using node rotation;
  we draw straight lines), map overlays/labels from the game, map mods.
  SPEED FIX (2026-12-10, the user: "like a video game running at 1fps"): measured 300-1,200 ms a
  frame, because the browser repainted every road on each move. Now (ROADS_VERSION 3): main
  roads in 3 levels - "over" one path thinned 300 m (px >= 0.05), "mid" squares thinned 40 m
  (down to px 0.008), "main" squares at 4 m; town streets "local" squares at px < 0.01. Squares
  are 8 km (CELL; ETS2 ~310 per level, ATS ~245, biggest ~35 KB), each a <path> shown only when
  its box is in view (+25% margin) at its level (roadsInView in draw()). Wheel zoom redraws once
  per frame (drawSoon, requestAnimationFrame); dragging sets will-change: transform. Measured
  after: ~12 ms a frame at every zoom at 1020 px wide. Page ~5.5 MB (all levels inside).
  Dragging (the user: edges stay empty until it "catches up"): the page used to slide the
  finished picture (CSS translate) while dragging and redraw on letting go, so the edges coming
  in were blank. Now the view moves and draw() runs once per frame while dragging (drawSoon):
  6-11 ms a frame, worst 25, at 1400x900, all zooms; Outline map drags the same way. If it's
  ever not enough: the two online maps the user found (to_look_at/maps, ideas only, unknown
  licences) both use ready-made 256 px tiles - Leaflet + PNG tiles, and MapLibre (WebGL) +
  raster tiles - drawn once and then only slid. Our version of that: a Leaflet GridLayer with
  CRS.Simple whose createTile draws the road squares into a canvas (Leaflet ships already).
  The user (2026-12-10): "better, not perfect" - look at later (the tiles idea above).

  ICONS + TOGGLES PLAN (asked 2026-12-10; the user may draw the icons while the sub is off):
  pins like the online maps (to_look_at/maps), one Show/Hide toggle per kind with its count.
  Easy - in the files we already read:
   - map overlay items (type 18): icon token at +0x39, node uid at +0x41 (keep only if the node
     is real), type byte at +0x36 (bit 0 + no token = parking, bit 4 = landmark/photo?).
     ETS2 counts: toll_ico 368, border_ico 164 (per lane/direction: group nearby ones; the
     online map has 58), weigh_ico 32; ATS: toll_ico 37, agri_check 15. Road number shields
     (d_a7, fr_e15, us20, is80...) ~1,500+ per game: a "road numbers" layer.
   - cities (labels done), company depots (scan() has 1,886 ETS2 / 2,186 ATS), ferry ports
     (92 / 9), the player's garages (done), secret roads (road flag byte +0x36 bit 0, ~1,200).
  Medium - need the prefab definitions (.ppd, like ts-map's TsPrefab spawn points): every
  garage, service, truck dealer, recruitment agency, fuel station, rest/parking; bus stations
  (bus stop items); viewpoints (cutscene items); photo trophies (check the landmark bit first).
  Page: a group per kind, drawn only when zoomed in enough (like town names), toggles in the
  side panel remembered in localStorage. Icons: one SVG per kind in fleet_manager/data/web/icons/
  (names: toll, border, weigh, agri_check, ferry, company, garage, service, dealer, recruit,
  fuel, parking, bus, viewpoint, photo, secret_road, city, capital). Our own drawings or a
  permissive icon set (Lucide ISC, Material Symbols Apache 2.0) - not MapGenie's icons.
  Lucide picks, FIRST PICKS APPROVED by the user 2026-12-10 (repo in to_look_at/lucide, ISC: ship its LICENSE text with the icons; preview
  page to_look_at/icon_preview.html, both gitignored), first pick / other choices:
  city building (houses, building-complex); capital landmark (crown, star); garage warehouse
  (house, map-pin-house); company factory (package, container, forklift); ferry ship (anchor,
  ship-cargo); tunnel train-front-tunnel; bus bus-front; photo camera (aperture); viewpoint
  binoculars (scan-eye, mountain); toll badge-euro / ATS badge-dollar-sign (ticket, coins);
  border shield-check (flag, stamp); weigh scale (weight, gauge); agri_check wheat (sprout,
  tractor); fuel fuel; parking bed-single (parking-meter, coffee); service wrench (hammer, cog);
  dealer truck (store, handshake); recruit user-search (user-round-plus, users); secret_road
  route (key-round, lock-keyhole, eye-off). Pin colours per group: locations #3b82c4,
  collectibles #e08a2e, facilities #8b5cf6, services #3f9e6a, other #9aa0a6.
  EASY PINS BUILT (2026-12-10, ROADS_VERSION 5): scan_roads also reads map overlay items
  (type 18, kept when the node at +0x41 is real) -> points toll/border/weigh/agri (OVERLAY_KINDS,
  grouped by _merge: border 300 m, others 100 m) and road numbers (road_number(): d_a7 -> A7,
  is80 -> I-80, us20 -> US 20; grouped per text within 3 km); ferry ports from port_at; secret
  roads = road flag byte +0x36 bit 0, chained, a pin per stretch, grouped within 4 km.
  ETS2: toll 358 (online map 357), border 75 (58), weigh 29 (29), ferry 92, secret 238 (120:
  stretches still break at junctions), road numbers 1,200; ATS: toll 34, agri 15, ferry 9,
  secret 217, road numbers 1,209; ATS weigh stations aren't overlay items (prefabs, later).
  Company depots from positions()["companies"] (1,886 / 2,186). fleetmap PIN_KINDS + _pins();
  icons (Lucide svgs + LICENSE-lucide.txt) in fleet_manager/data/web/icons - the Nuitka build
  must include that folder. Page: <symbol> pin per kind + <use> per point, sized in screen px
  only when the zoom changes (pinsInView); shown below px 0.03 (depots 0.004, road numbers
  0.008); "Show on the map" box (#layers) with counts, saved in localStorage fm_layers.
  Also fixed: fit/resize/draw now wait for the map to have a size (a page opened in a
  background tab got a NaN view). Not in Save as image yet. Next: the medium kinds (.ppd).
  ROAD SHAPE BUGS (the user's screenshot, 2026-12-10, close zoom): (1) SPIKES = our junction
  spokes: we draw prefab item spot -> each of its nodes; for big prefabs the item's spot is the
  prefab's origin (a corner), not its middle, so spokes stick out and back. Fix: draw the real
  lanes from the prefab definitions (.ppd curves / nav nodes, ts-map TsPrefab) - same reader the
  medium pins need. Stopgap: skip spokes longer than ~30 m (gaps instead of spikes). (2) ANGULAR
  bends: roads drawn straight node to node. Fix: Hermite curve per road using each node's
  heading (quaternion at node +0x14; ts-map TsRoadLook.Hermite, tangent length = node distance),
  a few points per road before _thin. Check the quaternion order against neighbouring nodes.
  DONE same day (ROADS_VERSION 6): _heading() reads the quaternion as (w, x, y, z) - lines up
  with the road 95% vs 66% for (x, y, z, w); _curve() draws each road as a Hermite curve from
  the two nodes' headings (tangent length = node distance, a point per 25 m, max 10, then
  _thin); spokes only when < SPOKE_MAX 40 m. Interchanges look right; big junctions now show
  small gaps until their lanes are read from the .ppd files. Road build ~12 s for ETS2 (was 7).
  ROADS_VERSION 7 (the user still saw small V "flags" and polygon bends at the closest zoom):
  spokes now go to the MIDDLE of the junction's nodes (the item's spot is its origin, often a
  corner) and up to 60 m; curves sampled every 8 m (max 24) and "main"/"local" thinned at 1.5 m
  (was 4). ETS2 main 1.76 MB + local 2.47 MB, page ~6.3 MB, first build ~18 s.
  Still ours, not the game's (the user checked against the online map): (a) a sharp ">" where a
  connector meets a road = 3 road ends joined at a junction's middle; (b) company depot pins sit
  ~100-200 m off the yard (Euroacres, Travemunde): the company item (type 6) links its prefab
  at +0x41 (within ~15 m), but a prefab's spot is its ORIGIN (entrance/corner), while the online
  map centres the logo on the yard. Both need the .ppd reader (prefab lanes + its outline /
  spawn points): then pin = middle of the prefab's drawn area, junctions = real lanes.
  FERRY CHECK (2026-12-10): the user saw the Helsinki/Liepaja-Travemunde line cross "land"
  between Rostock and Travemunde. The data is right (an online game map draws the same line):
  the routes' last way point is off Rostock and points straight at the Travemunde quay; the
  "land" is our stretched real coast, which between game towns is only rough. Checked all ETS2
  lines: way points scale /256 matches the port items (one item per port); lines with far ends
  just have few way points (Gdansk-Nynashamn has 1). Shared stretches made the dashes look
  solid: ferry_path() now draws each stretch once. Idea: the game's own coast (that online map's
  coast looks like it comes from the game's map picture) instead of the stretched real one.
  Next: (a) fleetmap Game map mode with these positions (Leaflet CRS.Simple, z down), (b) the
  game-vs-real lines overlay, (c) cache per game version + map DLC (the Settings rebuild button),
  (d) map mods: their .scs/folders hold sectors too (needs the active mod list, mods.py has it).
- "What will change" list before writing + a dry-run for the text menu (Yasser). The bottom bar
  and Write save dialog already list changes; a dry run is the new part.
- Game settings in config.cfg: developer console, convoy size up to 128, with a backup first
  (truck-save-editor, TruckCraft).
- Profile tools: back up a whole profile, copy one under a new name.
- Plate editing: text and colour. truck-save-editor tested: colours work, except on the truck
  with the World of Trucks plate (the game puts that back).
- Viewpoints and photo trophies: found / left, from the game's own list.
- Reveal the whole map (fog): Yasser counts ~181,000 items for ETS2 with all DLC. Needs our own
  reader for the map-sector files (the existing ones are GPL or unlicensed). Large: own project.

Probably not for this app: live telemetry map (needs a game plugin), "Wrapped" videos, making new
freight-market jobs, undo/redo of everything, building a save from nothing, themes.

## Building the exe for a GitHub release (2026-12-09)

- Build folder (outside the repo): `~\Documents\TruckSimTools\FleetManager-build`. It holds a copy of
  `fleet_manager\` (no __pycache__), `tools\ets2-decrypt.exe` + licence, LICENSE.md, README.md,
  `FleetManager.py` (one line: `import fleet_manager.__main__`) and `build.ps1`.
- Each release: bump `__version__`, copy `fleet_manager\` into the build folder again, run
  `.\build.ps1`. Nuitka 4.4.2, Python 3.14, MSVC (cl 14.3). Output:
  `build\ATS-ETS2-Fleet-Manager-<version>-windows.zip` (0.9.0: 25 MB zip, 59 MB folder).
- Standalone FOLDER, not onefile: APP_DIR (backups, settings, purchases.sqlite) is the exe's
  folder; onefile would run from a temp folder and lose backups. Users should unzip it to a
  folder of their own, not Program Files.
- `--windows-console-mode=attach`: no console window from Explorer; from PowerShell --version and
  --diagnose print (the text may appear after the prompt). Diagnose shows "commit unknown" in
  the exe (no .git); the version identifies it.
- README "Antivirus and verifying the download" lists SHA-256 of the zip and FleetManager.exe for
  the current version: update them each release (`Get-FileHash` on both). 0.9.0: two
  heuristic engines (Bkav Pro, DeepInstinct) flagged the zip, the major ones were clean (user).
  The VirusTotal links (README top badge + one per file) are virustotal.com/gui/file/<sha256>:
  new hashes each release, so update the badge link and its count (2/72 for 0.9.0) too.

## Future plan: move to C# + Avalonia (user, 2026-12-10) - NOT started
Python + tkinter was the testing / prototyping platform; the app has grown big enough that a
port is worth it later. Not now: finish features first, port when the design is settled
(around 1.0), so it is a straight port with the tests as the check.
- How: a NEW repo for the C# app; this Python repo gets archived on GitHub (Settings, General,
  "Archive this repository": read-only, still public and downloadable).
- Why C#, not C/C++: a ready UI framework (Avalonia, which the user has used a little), memory
  safety for code that writes saves, near-C speed.
- Gains: a modern UI; speed (map build 12-18 s -> seconds); compile-time type checks (bugs
  caught before they reach a user's save); real multi-core work and a UI that stays smooth during
  long jobs; less memory for the map data; better editor tools (refactor, find uses, debugger);
  one self-contained .exe (fewer antivirus false alarms than PyInstaller); easy Windows / Steam
  / registry access and the game's telemetry SDK (live truck data); same language as most truck
  sim tools (ts-map is MIT C#: can be ported with credit); the map could be drawn in the app
  window (GPU) instead of a browser tab.
- Costs: a full rewrite (save read/write, decryption, HashFS, map, every tab, the tests); the
  save code must earn trust again against real saves; slower to experiment than Python.
- Port order idea: file layer first (SII parse/write, decrypt, HashFS, tokens) checked against
  the Python output on the same saves, then read-only views, then the tools that write saves.
  docs/GAME_FILE_FORMATS.md is the spec for the file layer.
