"""Download the offline street map for the fleet map (one file per game, in the app's maps folder).

    python tools/get_street_map.py ATS
    python tools/get_street_map.py ETS2
    python tools/get_street_map.py ETS2 --zoom 10      (more detail, a much bigger file)
    python tools/get_street_map.py ATS --detail        (street names around your garage towns)

--detail adds street-level detail (zoom 11-15: every street, with its name) in a box about 35 km
across around each town where you own a garage, in any profile of that game (each profile's
newest save is read, never changed). Run it again after buying garages in new towns.

It cuts the game's region out of Protomaps' daily OpenStreetMap build (build.protomaps.com) with
range requests, so only that region is downloaded. Map data (c) OpenStreetMap contributors (ODbL).
The size is shown before anything big is downloaded. Run it again any time for newer map data.
"""

import argparse
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fleet_manager import fleetmap, pmtiles, storage      # noqa: E402

# lon / lat box around each game's map (with a margin) and the default zoom
REGION = {"ATS": ((-126, 24.5, -84, 50.5), 10),     # ~240 MB
          "ETS2": ((-25, 34.5, 32, 71.5), 9)}       # ~450 MB (zoom 10: ~1.1 GB)


DETAIL_ZOOMS = (11, 15)
DETAIL_KM = 17          # half the box around each garage town


def garage_towns(game, profile=None):
    """{town name: (lat, lon)} for every town with an owned garage, over all of this game's
    profiles (each profile's newest save, read only)."""
    from fleet_manager.savegame import SaveGame
    coords = fleetmap.map_data(game)["cities"]
    out = {}
    for prof in storage.find_profiles(game):
        if profile and profile.lower() not in (prof.name.lower(), prof.folder.name.lower()):
            continue
        slots = list(prof.slots())
        if not slots:
            continue
        try:
            s = SaveGame(max(slots, key=lambda x: x.stat().st_mtime), game)
        except Exception as e:      # a save that won't open: skip that profile, say why
            print(f"  (skipped profile {prof.name}: {e})")
            continue
        for g in s.garages():
            if g.owned and g.city in coords:
                out[g.label] = tuple(coords[g.city])
    return out


def latest_build():
    req = urllib.request.Request("https://build-metadata.protomaps.dev/builds.json",
                                 headers={"User-Agent": pmtiles.UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        builds = json.load(r)
    return "https://build.protomaps.com/" + builds[-1]["key"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game", choices=sorted(REGION), type=str.upper)
    ap.add_argument("--zoom", type=int, help="most detailed zoom level to keep (default: ATS 10, ETS2 9)")
    ap.add_argument("--yes", action="store_true", help="don't ask before downloading")
    ap.add_argument("--detail", action="store_true", help="street-level detail around your garage towns")
    ap.add_argument("--profile", help="--detail: only this profile's garage towns (its name)")
    ap.add_argument("--km", type=float, default=DETAIL_KM,
                    help=f"--detail: box size around each town, km from the middle (default {DETAIL_KM})")
    a = ap.parse_args()
    bbox, zoom = REGION[a.game]
    zoom = a.zoom or zoom
    minzoom = 0
    url = latest_build()
    if a.detail:
        towns = garage_towns(a.game, a.profile)
        if not towns:
            sys.exit("No owned garages found in this game's profiles.")
        minzoom, zoom = DETAIL_ZOOMS[0], a.zoom or DETAIL_ZOOMS[1]
        want = set()
        lons, lats = [], []
        for lat, lon in towns.values():
            dlat, dlon = a.km / 111, a.km / (111 * math.cos(math.radians(lat)))
            box = (lon - dlon, lat - dlat, lon + dlon, lat + dlat)
            want |= pmtiles.wanted_ids(box, zoom, minzoom)
            lons += [box[0], box[2]]
            lats += [box[1], box[3]]
        bbox = (min(lons), min(lats), max(lons), max(lats))
        print(f"{len(towns)} garage towns: {', '.join(sorted(towns))}")
        print(f"Reading the map index ({url.rsplit('/', 1)[1]})...")
        src, h, meta, found = pmtiles.plan_ids(url, want)
        what = f"{a.game} street detail (zoom {minzoom}-{zoom}) around {len(towns)} towns"
    else:
        print(f"Reading the map index ({url.rsplit('/', 1)[1]})...")
        src, h, meta, found = pmtiles.plan(url, bbox, zoom)
        what = f"{a.game} street map up to zoom {zoom}"
    size = sum(ln for _, ln in set(found.values()))
    print(f"{what}: {len(found):,} tiles, {size / 1e6:,.0f} MB to download.")
    if not a.yes and input("Download it? (y/N): ").strip().lower()[:1] != "y":
        return
    out = fleetmap.street_map_file(a.game, detail=a.detail)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")
    t0 = time.time()

    def progress(done, total):
        print(f"\r  {done / 1e6:,.0f} of {total / 1e6:,.0f} MB  ({done * 100 // max(total, 1)}%)",
              end="", flush=True)
    pmtiles.write(tmp, src, h, meta, found, bbox, zoom, progress, minzoom=minzoom)
    tmp.replace(out)
    print(f"\nSaved {out} ({out.stat().st_size / 1e6:,.0f} MB, {time.time() - t0:.0f}s).")
    print("Open the fleet map again from the app: Street map now works without internet.")


if __name__ == "__main__":
    main()
