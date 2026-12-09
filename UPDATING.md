# Updating after a game update or a new DLC

The app ships with tables built from the games' own files: part prices and names, which parts
fit what, lights / toys / horns, recruitment-agency towns and the fleet map's town list. They live
in `fleet_manager\data\`. When SCS changes the game, these tables can go out of date. This guide
says what to run, in what order, and how to check it worked.

The commands assume the tools live in `Documents\TruckSimTools` (`~` is your own user
folder in PowerShell); change the paths if yours are somewhere else.

Everything here only **reads** the game folders and your saves; nothing in the game is changed.
Everything it writes in the app is in git, so if something goes wrong you can throw the changes
away in Git Desktop (right-click the file, *Discard changes*) and you are back where you were.

---

## 0. What kind of update is it?

| The update | What to do |
|---|---|
| A small patch (1.62.3.3 → 1.62.3.4) | Usually nothing. Do step 1 and step 9 (check). |
| A new game version (1.62 → 1.63) | Steps 1–4, then 8–10. |
| A new truck, trailer or tuning DLC | Steps 1–4, then 8–10. |
| A new map DLC (new towns / country / state) | All steps, 1–10. |

If you are not sure, doing all the steps never hurts; it just takes longer.

The two unlock mods on the Workshop (step 5) need rebuilding after **every** new game version
and map DLC, because they carry a copy of the game's new-profile template.

---

## 1. Get the game ready

1. Let Steam finish updating the game(s).
2. Start the game, load a profile, **save once** (a normal save, not just autosave), and quit.
   This gives you a save made by the new version (steps 5 and 9 use it).
3. Make sure the game is **closed** before going on.

The app shows the installed game version on the **Mods** tab, read from the game's own
`version.scs`. That is the version you are updating to.

---

## 2. Re-extract the game's definitions (ETS2)

The tables are built from the game's `def` files, which are packed inside the `.scs` archives.
The extractor unpacks only those (a few hundred MB). Open PowerShell in the extractor's folder:

```powershell
cd ~\Documents\TruckSimTools\scripting_folder\ATS_SRC_Files_Plus_DLC
```

Move the old copy aside (kept as a fallback; delete it once everything works):

```powershell
Rename-Item C:\ets2_src ets2_src_old
```

Extract. The two `--exclude` skip old 2025 DLC copies in your ETS2 folder:

```powershell
python extract_scs.py --defs-only --game "C:\SteamApps\steamapps\common\Euro Truck Simulator 2" --out C:\ets2_src --exclude "New folder" --exclude old
```

It prints each archive as it goes. At the end `C:\ets2_src` has `def`, `locale` and `version.sii`.
Check the version is the new one:

```powershell
Get-Content C:\ets2_src\version.sii
```

---

## 3. Re-extract the game's definitions (ATS)

Same in the same folder. ATS keeps the definitions **and** the map in one folder (`C:\ats_src`),
because the ATS unlock-mod builder reads both from there.

```powershell
Rename-Item C:\ats_src ats_src_old
```

```powershell
python extract_scs.py --defs-only --game "C:\SteamApps\steamapps\common\American Truck Simulator" --out C:\ats_src
```

Only if it is a new game version or a map DLC (step 5 needs the map; about 2.5 GB, a while):

```powershell
python extract_scs.py --map-only --game "C:\SteamApps\steamapps\common\American Truck Simulator" --out C:\ats_src
```

```powershell
Get-Content C:\ats_src\version.sii
```

---

## 4. (ETS2, map DLC / new version) Extract the ETS2 map

Only for a new game version or a map DLC. The ETS2 unlock-mod builder reads the compiled map
from its own folder, `C:\ets2_map_src` (about 2.6 GB):

```powershell
Rename-Item C:\ets2_map_src ets2_map_src_old
```

```powershell
python extract_scs.py --map-only --game "C:\SteamApps\steamapps\common\Euro Truck Simulator 2" --out C:\ets2_map_src --exclude "New folder" --exclude old
```

For a truck / trailer DLC only, skip steps 4 and 5 and go to step 6.

---

## 5. Rebuild the two unlock mods (Workshop)

The builders also need **one decoded save from the new version**, for the list of garages
(it is only read). Take the save from step 1:

1. Find the save folder: `Documents\Euro Truck Simulator 2\profiles\<profile>\save\<slot>`
   (or `steam_profiles` for Steam Cloud profiles; ATS is the same under
   `Documents\American Truck Simulator`). Use the slot you saved in step 1.
2. Decode its `game.sii` into a scratch folder (the save itself is not changed):

```powershell
New-Item -ItemType Directory -Force C:\decoded_saves
```

```powershell
~\Documents\TruckSimTools\ATS-ETS2-Fleet-Manager\tools\ets2-decrypt.exe -o C:\decoded_saves "<the save folder>\game.sii"
```

   This writes `C:\decoded_saves\game.decoded.sii`.
3. Point the builder at it: open the builder script, and in `CONFIG` set
   `garage_reference_save` to `C:\decoded_saves\game.decoded.sii`. Also raise `version`
   (for example `"1.2"` → `"1.3"`) so Workshop users can see it is the new build.

**ETS2** (`scripting_folder\ETS2_Unlock_Mod\build_unlock_mod_ets2.py`):

```powershell
cd ~\Documents\TruckSimTools\scripting_folder\ETS2_Unlock_Mod
```

```powershell
python build_unlock_mod_ets2.py
```

```powershell
python check_unlock_mod_ets2.py
```

The check must end without errors. It compares the mod with the game data.

**ATS** (`scripting_folder\ATS_Unlock_Mod\build_unlock_mod.py`); do the decode again with an ATS
save first, and set its `garage_reference_save`:

```powershell
cd ~\Documents\TruckSimTools\scripting_folder\ATS_Unlock_Mod
```

```powershell
python build_unlock_mod.py
```

Both builders print how many cities, agencies and garages they found. Compare with the last
build (ETS2 1.62: 388 cities, 139 agencies, 237 garages; ATS 1.62: 289 cities, 81 agencies). A
map DLC should make them go **up**; a big drop means something was not extracted.

The built mod is copied into your `Documents\<game>\mod` folder. Make a **new profile** in game
with it, check that the cities, dealers and agencies are unlocked, then upload the new build to
the Workshop.

---

## 6. Rebuild the app's part tables

This reads `C:\ets2_src` and `C:\ats_src` (steps 2–3), the installed games, and the agency towns
from the unlock mods built in step 5. One command does both games and all tables (prices, part
names and details, which parts fit what, lights / toys / horns, agency towns, and the XP each
level needs for the Career tab):

```powershell
cd ~\Documents\TruckSimTools\ATS-ETS2-Fleet-Manager
```

```powershell
python tools\build_price_table.py
```

It prints one block per game with counts, for example `ETS2: 12,345 parts (...)`. The numbers
should be about the same as before, or a little higher after a DLC. If it says
`... not found - keeping N agency cities`, step 5 was skipped; that's fine for a truck DLC.

Only one game changed? Give the game and its folder:

```powershell
python tools\build_price_table.py ATS C:\ats_src
```

---

## 7. (Map DLC) Rebuild the fleet map's town list

Only when a DLC adds towns. The tool reads the installed games' city lists and looks the towns up
in two free data files. Download these three into one folder that you keep, for example
`C:\map_data_src` (only needed once; get them again now and then for newer data):

- https://download.geonames.org/export/dump/cities1000.zip
- https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson
- https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_1_states_provinces_lines.geojson

```powershell
python tools\build_map_data.py C:\map_data_src
```

It ends with, for example:

```
ATS: 295 towns placed, 2 not found
    pajarito (Pajarito Rest Area, new_mexico)
    pedro (Fusion Travel Plaza, new_mexico)
ETS2: 399 towns placed, 0 not found
```

Rest areas and truck stops have no garages, so those two can stay unfound. A **real town** that
is not found needs to be placed by hand: open `tools\build_map_data.py`, find `HAND = {` and add
it to the game's list as `"town_id": (latitude, longitude),` (look the town up on any map;
the `town_id` is the first word on the line it printed). Run the tool again.

If the DLC adds a whole new area (a new country or state), the offline street map may not reach
it: `fleet_manager\streetmaps.py`, `REGION`, holds the box (west, south, east, north) it covers.
Make it bigger if the new towns fall outside, and download the street map again (step 8).

---

## 8. (Map DLC) Street maps

Only if you use the offline street map and either bought garages in new towns or changed
`REGION`. In the app: **Fleet** tab → **Download offline street map...** → tick what you need →
*Check size* → *Download*. Street names need "the garage towns of every profile" to cover all
your profiles.

---

## 9. Check that it worked

1. Run the app's tests (about a minute). It must end with `ALL PASSED`:

```powershell
python tests\test_core.py
```

2. Start the app and open the save from step 1. Then check:
   - **Mods** tab: the game version shown is the new one.
   - **Buy / Swap parts**: a truck from the new DLC (if there is one) shows real part prices
     and names, not 0 and not a file path. Before the rebuild, new DLC parts count as 0 and the
     preview warns about them.
   - **Fleet** tab → **Open fleet map**: garages in new towns have a dot (a town the list doesn't
     know is listed in the side panel with a `*`, but not drawn).
3. If the app can't open a save at all after an update ("decrypt tool failed" or a parse error),
   SCS changed the save format. Don't write to saves until that is fixed; it needs a new
   `tools\ets2-decrypt.exe` or a change in the app.

---

## 10. Commit

In Git Desktop you should see changes in some of these (only the ones you rebuilt):

| File | Made by |
|---|---|
| `fleet_manager\data\parts_<game>.json.gz` | step 6 |
| `fleet_manager\data\parts_info_<game>.json.gz` | step 6 |
| `fleet_manager\data\compat_<game>.json.gz` | step 6 |
| `fleet_manager\data\hookups_<game>.json.gz` | step 6 |
| `fleet_manager\data\map_<game>.json.gz` | step 7 |
| `tools\build_map_data.py` | step 7, if you added towns by hand |

A file can show as changed with the same contents (the gzip date is new). That's harmless.
A commit message like:

```
Game data: rebuilt for ETS2 1.63 / ATS 1.63

Part prices, names, fit and hookups rebuilt from the new game files;
town list rebuilt for <DLC name>.
```

When everything works, delete the `_old` folders from steps 2–4.

Add a line to `PROJECT_NOTES.md` (Game data) with the new versions and the counts the tools
printed, so the next update has numbers to compare against.

---

## Folders used

| Folder | What | Made in |
|---|---|---|
| `C:\ets2_src` | ETS2 definitions (`def`, `locale`, `version.sii`) | step 2 |
| `C:\ats_src` | ATS definitions + map | step 3 |
| `C:\ets2_map_src` | ETS2 compiled map | step 4 |
| `C:\decoded_saves` | decoded copies of saves, for the unlock-mod builders | step 5 |
| `C:\map_data_src` | GeoNames / Natural Earth files for the town list | step 7 |
| `scripting_folder\ATS_SRC_Files_Plus_DLC` | `extract_scs.py` + SCS's `scs_extractor.exe` | — |
