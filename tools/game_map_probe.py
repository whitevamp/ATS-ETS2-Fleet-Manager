"""EXPERIMENT (stage 1 of the game map, 2026-12-10): read every city and company depot position
from the installed game's own map files. Read-only; writes a JSON file you name.

    python tools/game_map_probe.py "<app folder>" ETS2 ets2_positions.json
    python tools/game_map_probe.py "<app folder>" ATS  ats_positions.json

How: the map is split into sectors, map/<europe|usa>/sec+XXXX+YYYY.base, in base_map.scs and the
map DLC archives. Every map item starts: u32 type, u64 id, f32 x, y, z (the item's spot), ...,
flags at +0x34. Instead of reading every kind of item (about 40, versioned), this looks for the
two it needs by their type number and checks each hit by decoding the name tokens it carries
(a token is a name of up to 12 letters packed in base 38: '0'-'9', 'a'-'z', '_'), which must be a
city / company the game knows (part_info _cities / _companies). Map file version 907 (game 1.62):
  type 12 city:    city token at +0x39, area width, height (f32) at +0x41, +0x45; the city's spot
                   is the middle of its LARGEST area (big cities have many areas).
  type 6 company:  city token at +0x39, company token at +0x49 (older versions differ: see ts-map).
Results 2026-12-10: ETS2 392/399 cities, 1,886 depots; ATS 290/297 cities, 2,186 depots; 1.3 s each.
Missing ones are border crossings, ports and a few small towns.

The item layout is learned from ts-map by Dario Wouters (MIT licence,
https://github.com/dariowouters/ts-map). See PROJECT_NOTES.md, "Game's own map".
"""
import sys, struct, time
sys.path.insert(0, sys.argv[1])
from fleet_manager import mods, storage
from fleet_manager.hashfs import HashFS
from fleet_manager.savegame import part_info

L = "\0" + "0123456789abcdefghijklmnopqrstuvwxyz_"
def tok(v):
    s = ""
    while v:
        v, r = divmod(v, 38); s += L[r]
    return s

game = sys.argv[2]
title = storage.GAMES[game]["title"]
mapname = "europe" if game == "ETS2" else "usa"
root = next(lib / "steamapps" / "common" / title for lib in mods._libraries()
            if (lib / "steamapps" / "common" / title / "base_map.scs").is_file())
cities_known = part_info(game).get("_cities", {})
comps_known = part_info(game).get("_companies", {})
archives = [root / "base_map.scs"] + sorted(root.glob("dlc_*.scs"))
t0 = time.time()
cities, comps, versions, nsec = {}, {}, set(), 0
for a in archives:
    try:
        fs = HashFS(a)
    except Exception as e:
        continue
    with fs:
        try:
            names = fs.listdir(f"map/{mapname}")
        except Exception:
            continue
        for n in names:
            if not n.endswith(".base"):
                continue
            b = fs.read(f"map/{mapname}/{n}")
            if not b:
                continue
            nsec += 1
            versions.add(struct.unpack_from("<i", b, 0)[0])
            for typ, store in ((12, cities), (6, comps)):
                pat = struct.pack("<I", typ)
                i = b.find(pat, 0x14)
                while i != -1 and i + 0x60 < len(b):
                    x, y, z = struct.unpack_from("<fff", b, i + 0x0C)
                    if typ == 12:
                        name = tok(struct.unpack_from("<Q", b, i + 0x39)[0])
                        if name in cities_known and abs(x) < 1e6 and abs(z) < 1e6:
                            w, h = struct.unpack_from("<ff", b, i + 0x41)
                            store.setdefault(name, []).append((x + w / 2, z + h / 2, a.name, w * h))
                    else:
                        ci = tok(struct.unpack_from("<Q", b, i + 0x39)[0])
                        co = tok(struct.unpack_from("<Q", b, i + 0x49)[0])
                        if ci in cities_known and co in comps_known and abs(x) < 1e6:
                            store.setdefault((co, ci), []).append((x, z))
                    i = b.find(pat, i + 1)
print(f"{game}: {len(archives)} archives, {nsec} sectors, base versions {sorted(versions)}, {time.time()-t0:.1f} s")
print(f"cities found {len(cities)} of {len(cities_known)} known; companies {len(comps)}")
missing = sorted(set(cities_known) - set(cities))
print("cities not found:", len(missing), missing[:15])
for c in ("berlin", "paris", "london", "warszawa", "reykjavik", "sacramento", "los_angeles", "dallas"):
    if c in cities: print(" ", c, [(round(x), round(z), f) for x, z, f, _ in cities[c]])
import json
json.dump({"cities": {k: max(v, key=lambda e: e[3])[:2] for k, v in cities.items()},
           "companies": {f"{a}.{b}": v for (a, b), v in comps.items()}},
          open(sys.argv[3], "w"))
