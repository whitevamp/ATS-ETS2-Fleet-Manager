"""Downloading the fleet map's offline street maps (the window's "Download offline street map..." and
tools/get_street_map.py use this).

Two files per game in maps/: <game>.pmtiles, the roads and towns of the whole game region, and
<game>_detail.pmtiles, every street with its name in a box around each garage town. Both are cut
from Protomaps' daily OpenStreetMap build (build.protomaps.com, ~140 GB) with range requests, so
only what is needed is downloaded (pmtiles.py). A small .json next to each file says what it holds.
Map data (c) OpenStreetMap contributors (ODbL).
"""

import json
import math
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime

from . import fleetmap, pmtiles, storage

# lon / lat box around each game's map (with a margin) and its default zoom
REGION = {"ATS": ((-126, 24.5, -84, 50.5), 10),     # ~240 MB
          "ETS2": ((-25, 34.5, 32, 71.5), 9)}       # ~470 MB (zoom 10: ~1.1 GB)
DETAIL_MINZOOM = 11
# street names around garage towns: (max zoom, km from the town to the box edge)
DETAIL = {"standard": (14, 8), "full": (15, 17)}


class Cancelled(Exception):
    pass


@dataclass
class Plan:
    """One file to download: what the map index says is in it."""
    game: str
    detail: bool
    build: str
    src: object
    header: dict
    meta: bytes
    found: dict
    bbox: tuple
    minzoom: int
    zoom: int
    towns: list = field(default_factory=list)
    km: float = 0

    @property
    def size(self):
        return sum(ln for _, ln in set(self.found.values()))


def latest_build():
    """The URL of Protomaps' newest daily world map."""
    req = urllib.request.Request("https://build-metadata.protomaps.dev/builds.json",
                                 headers={"User-Agent": pmtiles.UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        builds = json.load(r)
    return "https://build.protomaps.com/" + builds[-1]["key"]


def plan_base(game, zoom=None, url=None):
    bbox, z = REGION[game]
    zoom = zoom or z
    url = url or latest_build()
    src, h, meta, found = pmtiles.plan(url, bbox, zoom)
    return Plan(game, False, url.rsplit("/", 1)[1], src, h, meta, found, bbox, 0, zoom)


def towns_of(save):
    """{town name: (lat, lon)} for the save's owned garages."""
    coords = fleetmap.map_data(save.game)["cities"]
    return {g.label: tuple(coords[g.city]) for g in save.garages() if g.owned and g.city in coords}


def towns_all_profiles(game, profile=None, progress=None):
    """towns_of() over the newest save of every profile of the game (or just `profile`, by name
    or folder). Saves are only read. progress(text) is told which profile is being read."""
    from .savegame import SaveGame
    out = {}
    for prof in storage.find_profiles(game):
        if profile and profile.lower() not in (prof.name.lower(), prof.folder.name.lower()):
            continue
        slots = list(prof.slots())
        if not slots:
            continue
        if progress:
            progress(f"Reading the garages of {prof.name}...")
        try:
            out.update(towns_of(SaveGame(max(slots, key=lambda x: x.stat().st_mtime), game)))
        except Exception as e:          # a save that won't open: leave that profile out
            if progress:
                progress(f"(skipped {prof.name}: {e})")
    return out


def plan_detail(game, towns, level="standard", url=None):
    """The street-names file for these towns ({name: (lat, lon)}) at a DETAIL level."""
    zoom, km = DETAIL[level]
    want, lons, lats = set(), [], []
    for lat, lon in towns.values():
        dlat, dlon = km / 111, km / (111 * math.cos(math.radians(lat)))
        box = (lon - dlon, lat - dlat, lon + dlon, lat + dlat)
        want |= pmtiles.wanted_ids(box, zoom, DETAIL_MINZOOM)
        lons += [box[0], box[2]]
        lats += [box[1], box[3]]
    url = url or latest_build()
    src, h, meta, found = pmtiles.plan_ids(url, want)
    return Plan(game, True, url.rsplit("/", 1)[1], src, h, meta, found,
                (min(lons), min(lats), max(lons), max(lats)), DETAIL_MINZOOM, zoom, sorted(towns), km)


def download(plan, progress=None, cancel=None):
    """Download and save the file (via a .part, so a stopped download leaves the old file).
    progress(done, total) in bytes; cancel() returning True stops it (raises Cancelled)."""
    out = fleetmap.street_map_file(plan.game, detail=plan.detail)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")

    def step(done, total):
        if cancel and cancel():
            raise Cancelled()
        if progress:
            progress(done, total)
    try:
        pmtiles.write(tmp, plan.src, plan.header, plan.meta, plan.found, plan.bbox, plan.zoom, step,
                      minzoom=plan.minzoom)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(out)
    info = {"build": plan.build, "zoom": plan.zoom, "downloaded": datetime.now().strftime("%Y-%m-%d"),
            "bytes": out.stat().st_size}
    if plan.detail:
        info.update(towns=plan.towns, km=plan.km)
    out.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def installed(game, detail=False):
    """What is downloaded: {'bytes', 'downloaded', 'zoom', 'towns'...} or None."""
    f = fleetmap.street_map_file(game, detail=detail)
    if not f.is_file():
        return None
    try:
        info = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):     # downloaded before the .json was written
        info = {"downloaded": time.strftime("%Y-%m-%d", time.localtime(f.stat().st_mtime))}
    info["bytes"] = f.stat().st_size
    return info
