"""Download the offline street map for the fleet map from the command line. The app does the
same from the Fleet tab: "Download offline street map...".

    python tools/get_street_map.py ATS
    python tools/get_street_map.py ETS2
    python tools/get_street_map.py ETS2 --zoom 10      (more detail, a much bigger file)
    python tools/get_street_map.py ATS --detail        (street names around your garage towns)

--detail adds every street with its name around each town where you own a garage, in any
profile of that game (each profile's newest save is read, never changed) or one --profile.
--full makes that sharper close up, in a bigger box (about 4x the size).
Run it again after buying garages in new towns.

Only the game's region is downloaded from Protomaps' daily OpenStreetMap build
(build.protomaps.com). Map data (c) OpenStreetMap contributors (ODbL).
The size is shown before anything big is downloaded.
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fleet_manager import streetmaps      # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("game", choices=sorted(streetmaps.REGION), type=str.upper)
    ap.add_argument("--zoom", type=int, help="street map: most detailed zoom to keep (default: ATS 10, ETS2 9)")
    ap.add_argument("--detail", action="store_true", help="street names around your garage towns")
    ap.add_argument("--profile", help="--detail: only this profile's garage towns (its name)")
    ap.add_argument("--full", action="store_true", help="--detail: sharper close up, bigger box (~4x the size)")
    ap.add_argument("--yes", action="store_true", help="don't ask before downloading")
    a = ap.parse_args()
    url = streetmaps.latest_build()
    if a.detail:
        towns = streetmaps.towns_all_profiles(a.game, a.profile, progress=print)
        if not towns:
            sys.exit("No owned garages found.")
        print(f"{len(towns)} garage towns. Reading the map index ({url.rsplit('/', 1)[1]})...")
        plan = streetmaps.plan_detail(a.game, towns, "full" if a.full else "standard", url=url)
        what = f"{a.game} street names around {len(towns)} towns"
    else:
        print(f"Reading the map index ({url.rsplit('/', 1)[1]})...")
        plan = streetmaps.plan_base(a.game, a.zoom, url=url)
        what = f"{a.game} street map up to zoom {plan.zoom}"
    print(f"{what}: {plan.size / 1e6:,.0f} MB to download.")
    if not a.yes and input("Download it? (y/N): ").strip().lower()[:1] != "y":
        return
    t0 = time.time()
    out = streetmaps.download(plan, progress=lambda d, t: print(
        f"\r  {d / 1e6:,.0f} of {t / 1e6:,.0f} MB  ({d * 100 // max(t, 1)}%)", end="", flush=True))
    print(f"\nSaved {out} ({out.stat().st_size / 1e6:,.0f} MB, {time.time() - t0:.0f}s).")
    print("Open the fleet map again from the app to use it.")


if __name__ == "__main__":
    main()
