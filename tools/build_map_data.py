"""Rebuild fleet_manager/data/map_ats.json.gz and map_ets2.json.gz (the fleet map's data).

Run it after a DLC adds cities. It reads each installed game's city list (def/city in def.scs and
the dlc_*.scs archives), looks every city up in GeoNames by name + country (ATS: + state), and
writes the town positions together with a country outline cut to the game's region.

Download these first into one folder (public data, once):
  https://download.geonames.org/export/dump/cities1000.zip                                (CC BY 4.0)
  https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson
  https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_1_states_provinces_lines.geojson
                                                                                          (public domain)
Then:   python tools/build_map_data.py <that folder>

Towns it can't find are printed: add them to HAND below (lat, lon from any map) and run it again.
Truck stops and rest areas have no garages, so they can stay out.
"""

import csv
import gzip
import io
import json
import re
import sys
import unicodedata
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fleet_manager import mods, storage            # noqa: E402
from fleet_manager.hashfs import HashFS            # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "fleet_manager" / "data"

ISO = dict(uk="GB", netherlands="NL", belgium="BE", germany="DE", switzerland="CH", slovakia="SK", czech="CZ",
           france="FR", austria="AT", luxembourg="LU", italy="IT", poland="PL", romania="RO", bulgaria="BG",
           turkey="TR", bosnia="BA", serbia="RS", montenegro="ME", macedonia="MK", albania="AL", slovenia="SI",
           croatia="HR", kosovo="XK", latvia="LV", finland="FI", russia="RU", lithuania="LT", estonia="EE",
           hungary="HU", greece="GR", spain="ES", portugal="PT", iceland="IS", denmark="DK", norway="NO",
           sweden="SE")
STATES = dict(california="CA", arkansas="AR", arizona="AZ", colorado="CO", iowa="IA", idaho="ID", illinois="IL",
              kansas="KS", louisiana="LA", missouri="MO", montana="MT", nebraska="NE", nevada="NV",
              new_mexico="NM", oklahoma="OK", oregon="OR", south_dakota="SD", texas="TX", utah="UT",
              washington="WA", wyoming="WY",
              # not in the game yet, here so a new state DLC just works
              north_dakota="ND", minnesota="MN", wisconsin="WI", michigan="MI", indiana="IN", ohio="OH",
              kentucky="KY", tennessee="TN", mississippi="MS", alabama="AL", georgia="GA", florida="FL")
# towns GeoNames' 1000+ list doesn't have (or names it differently), placed by hand
HAND = {"ATS": {"hilt": (41.997, -122.633), "hornbrook": (41.910, -122.556), "san_simon": (32.268, -109.226),
                "east_st_loui": (38.6245, -90.151), "port_fourcho": (29.106, -90.198),
                "st_joseph": (39.7675, -94.8467), "primm": (35.6105, -115.3883),
                "st_george": (37.1041, -113.5841)},
        "ETS2": {"europoort": (51.95, 4.13), "veli_tarnovo": (43.076, 25.617), "artand": (47.12, 21.95), "hamzabeyli": (41.96, 26.55),
                 "kapikule": (41.72, 26.36), "olkiluoto": (61.236, 21.44), "civaux": (46.447, 0.667),
                 "golfech": (44.11, 0.85), "lacq": (43.41, -0.62), "paluel": (49.84, 0.63),
                 "corticadas": (38.77, -8.38), "port_sagunt": (39.65, -0.23), "vandellos": (40.99, 0.83),
                 "blonduos": (65.66, -20.28), "holmavik": (65.71, -21.68), "patreksfjord": (65.60, -23.99),
                 "thorshofn": (66.20, -15.33), "vik": (63.42, -19.01), "gedser": (54.575, 11.93),
                 "kapellskar": (59.72, 19.06), "karesuando": (68.44, 22.49)}}
BOX = {"ATS": (-170, 10, -50, 75), "ETS2": (-30, 25, 60, 75)}   # lon/lat region the outline keeps


def game_cities(game):
    """{token: (name, country)} from the installed game's def/city files."""
    cities = {}
    for lib in mods._libraries():
        d = lib / "steamapps" / "common" / storage.GAMES[game]["title"]
        if not d.is_dir():
            continue
        for f in [d / "def.scs"] + sorted(d.glob("dlc_*.scs")):
            try:
                with HashFS(f) as fs:
                    if not fs.exists("def/city"):
                        continue
                    for x in fs.listdir("def/city"):
                        if x.startswith("/") or not x.endswith(".sui"):
                            continue
                        txt = fs.read("def/city/" + x).decode("utf-8", "replace")
                        tok = re.search(r"city_data\s*:\s*city\.(\w+)", txt)
                        name = re.search(r'city_name:\s*"([^"]*)"', txt)
                        cty = re.search(r"country:\s*(\w+)", txt)
                        if tok:
                            cities[tok.group(1)] = (name.group(1) if name else "", cty.group(1).lower() if cty else "")
            except (OSError, ValueError, KeyError, NotADirectoryError):
                pass
        if cities:
            break
    return cities


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def geonames_index(folder):
    """(country, US state or '', name) -> (lat, lon): the main or alternate name; the biggest town wins."""
    idx = {}
    with zipfile.ZipFile(folder / "cities1000.zip") as z:
        rows = csv.reader(io.TextIOWrapper(z.open("cities1000.txt"), encoding="utf-8"),
                          delimiter="\t", quoting=csv.QUOTE_NONE)
        for row in rows:
            cc, a1, pop = row[8], row[10], int(row[14] or 0)
            names = {row[1], row[2]} if cc == "US" else {row[1], row[2], *row[3].split(",")}
            for n in names:
                if not norm(n):      # Cyrillic / Greek etc. only: nothing left to match on
                    continue
                k = (cc, a1 if cc == "US" else "", norm(n))
                score = (n in (row[1], row[2]), pop)
                if k not in idx or score > idx[k][0]:
                    idx[k] = (score, float(row[4]), float(row[5]))
    return idx


def rnd(pts):
    out = []
    for x, y in pts:
        p = [round(x, 2), round(y, 2)]
        if not out or out[-1] != p:
            out.append(p)
    return out


def in_box(pts, b):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return max(xs) >= b[0] and min(xs) <= b[2] and max(ys) >= b[1] and min(ys) <= b[3]


def main(folder):
    folder = Path(folder)
    idx = geonames_index(folder)
    countries = json.loads((folder / "ne_50m_admin_0_countries.geojson").read_text(encoding="utf-8"))
    states = json.loads((folder / "ne_50m_admin_1_states_provinces_lines.geojson").read_text(encoding="utf-8"))
    for game, box in BOX.items():
        cities, missing = {}, []
        for tok, (name, country) in game_cities(game).items():
            cc, a1 = ("US", STATES.get(country, "?")) if game == "ATS" else (ISO.get(country, "?"), "")
            hit = next((idx[k] for k in ((cc, a1, norm(n)) for n in (name, tok.replace("_", " ")) if norm(n)) if k in idx), None)
            if tok in HAND[game]:
                cities[tok] = list(HAND[game][tok])
            elif hit:
                cities[tok] = [round(hit[1], 4), round(hit[2], 4)]
            else:
                missing.append(f"{tok} ({name}, {country})")
        land = [r for f in countries["features"] for poly in
                (f["geometry"]["coordinates"] if f["geometry"]["type"] == "MultiPolygon" else [f["geometry"]["coordinates"]])
                for r in [rnd(poly[0])] if len(r) > 3 and in_box(r, box)]
        lines = []
        if game == "ATS":
            for f in states["features"]:
                if f["properties"]["ADM0_A3"] in ("USA", "CAN", "MEX"):
                    g = f["geometry"]
                    for ln in (g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]):
                        r = rnd(ln)
                        if len(r) > 1 and in_box(r, box):
                            lines.append(r)
        data = {"land": land, "lines": lines, "cities": cities,
                "source": "Outline: Natural Earth (public domain). Town positions: GeoNames (CC BY 4.0)."}
        with gzip.open(OUT / f"map_{game.lower()}.json.gz", "wt", encoding="utf-8") as fh:
            json.dump(data, fh, separators=(",", ":"))
        print(f"{game}: {len(cities)} towns placed, {len(missing)} not found")
        for m in missing:
            print("   ", m)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
