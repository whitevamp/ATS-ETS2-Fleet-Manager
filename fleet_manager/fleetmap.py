"""The fleet map: one HTML page (opens in any browser, works offline) with every garage on an
outline map of the game's region, and what is parked in each.

City positions are the REAL towns' positions (GeoNames, CC BY 4.0), the outline is Natural Earth
(public domain); both are in data/map_<game>.json.gz, built by tools/build_map_data.py. The game's
own map is drawn a little differently (ETS2's is squashed in places), so dots can sit a bit off
from where the in-game map has them. A city the table doesn't know (mod map, new DLC) is listed
under the map instead of drawn.
An optional "Street map" switch loads OpenStreetMap in the browser (needs internet).

OpenStreetMap's tile servers refuse requests that don't say which page they come from (they
answer with an "Access blocked" tile), and a page opened as a file:// can't say. So the app shows
the page from a tiny web server of its own on 127.0.0.1 (this PC only; it serves the map pages
and nothing else, and stops when the app closes)."""

import gzip
import html
import http.server
import json
import re
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

from . import fleet, sii, storage
from .savegame import city_name

_DATA = {}


def map_data(game):
    """{'land': [rings], 'lines': [lines], 'cities': {token: [lat, lon]}, 'source': text}."""
    if game not in _DATA:
        f = Path(__file__).resolve().parent / "data" / f"map_{game.lower()}.json.gz"
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                _DATA[game] = json.load(fh)
        except OSError:
            _DATA[game] = {"land": [], "lines": [], "cities": {}, "source": ""}
    return _DATA[game]


def fleet_map_data(save, rows=None):
    """What the page shows: the garages (owned ones, with their vehicles) and the rest of the fleet."""
    rows = rows if rows is not None else fleet.fleet_rows(save)
    by_unit = {r.unit: r for r in rows}
    coords = map_data(save.game)["cities"]
    hq = save.player.get("hq_city")

    def row(r, driver=""):
        return {"kind": r.kind, "name": r.name, "plate": r.plate, "km": r.km, "stars": r.stars,
                "damage": r.damage, "repair": r.repair, "sells": r.sells, "free": r.free,
                "restore": r.restore, "likeNew": r.like_new, "driver": driver}

    garages, placed = [], set()
    for g in save.garages():
        if not g.owned:
            continue
        trucks, trailers = [], []
        for i, v in enumerate(g.vehicles):
            if v in by_unit:
                d = g.drivers[i] if i < len(g.drivers) else "null"
                who = "you" if i == g.player_slot else "" if d in ("null", "") else fleet.driver_name(save, d)
                trucks.append(row(by_unit[v], who))
                placed.add(v)
        for v in g.trailers:
            if v in by_unit and v not in placed:
                trailers.append(row(by_unit[v]))
                placed.add(v)
        pos = coords.get(g.city)
        garages.append({"city": g.city, "label": g.label, "size": g.size_name, "hq": g.city == hq,
                        "slots": len(g.vehicles), "used": g.used_slots(),
                        "drivers": sum(1 for d in g.drivers if d not in ("null", "")),
                        "lat": pos[0] if pos else None, "lon": pos[1] if pos else None,
                        "trucks": trucks, "trailers": trailers})
    elsewhere = [dict(row(r), where=r.where or "") for r in rows if r.unit not in placed]
    towns = [[lat, lon, city_name(save.game, t)] for t, (lat, lon) in coords.items()]
    return {"game": save.game, "garages": garages, "elsewhere": elsewhere, "towns": towns}


def build_html(save, rows=None):
    """The whole page as one string (data and outline inside it: no other files needed)."""
    g = save.game
    data = fleet_map_data(save, rows)
    m = map_data(g)
    prof = storage.profile_name_of(save.slot_dir) or ""
    data.update(land=m["land"], lines=m["lines"], source=m.get("source", ""),
                money="$" if g == "ATS" else "€", miles=(g == "ATS"), profile=prof,
                motors={k: sum(1 for _, kk in fleet.owned_motors(save) if kk == k) for k in ("car", "bus")},
                title=f"{'American Truck Simulator' if g == 'ATS' else 'Euro Truck Simulator 2'}"
                      f"{' - ' + prof if prof else ''}",
                made=datetime.now().strftime("%Y-%m-%d %H:%M"), offline=street_map_info(g),
                gm=game_map(save, data))
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return (_PAGE.replace("%%TITLE%%", html.escape(data["title"]))
            .replace("%%DATA%%", blob))


GM_SCALE = 5700   # game metres per page "degree" on the Game map (similar size to the real map)


# Game map pins: kind -> (label, group colour, Lucide icon file in data/web/icons)
PIN_KINDS = {"toll": ("Toll gates", "#8b5cf6", "badge-euro"), "border": ("Border crossings", "#8b5cf6", "shield-check"),
             "weigh": ("Weigh stations", "#8b5cf6", "scale"), "agri": ("Agri checks", "#8b5cf6", "wheat"),
             "ferry": ("Ferry ports", "#3b82c4", "ship"), "company": ("Company depots", "#3b82c4", "factory"),
             "secret": ("Secret roads", "#9aa0a6", "route")}


def _icon(name):
    """A Lucide icon's drawing (the inside of its <svg>)."""
    import re
    try:
        s = (WEB / "icons" / f"{name}.svg").read_text(encoding="utf-8")
    except OSError:
        return ""
    return re.sub(r"(?s)^.*?<svg[^>]*>|</svg>\s*$", "", s).strip()


def _pins(save, gp, rd):
    """{kind: {'label', 'color', 'icon', 'pts': [[x, y, name], ...]}} in page units, and the
    road numbers [[x, y, text]]."""
    from . import gamemap
    S = GM_SCALE
    raw = {k: [[x, z, ""] for x, z, *_ in v] for k, v in rd.get("points", {}).items()}
    raw["ferry"] = [[x, z, n.replace("_", " ").title()]
                    for x, z, n in rd.get("points", {}).get("ferry", [])]
    raw["company"] = []
    for key, spots in gp.get("companies", {}).items():
        co, _, city = key.partition(".")
        name = f"{co.replace('_', ' ').title()} - {city_name(save.game, city)}"
        raw["company"] += [[x, z, name] for x, z in spots]
    out = {}
    for k, (label, color, icon) in PIN_KINDS.items():
        pts = raw.get(k) or []
        if pts:
            if k == "toll" and save.game == "ATS":
                icon = "badge-dollar-sign"
            out[k] = {"label": label, "color": color, "icon": _icon(icon),
                      "pts": [[round(x / S, 4), round(z / S, 4), n] for x, z, n in pts]}
    shields = [[round(x / S, 4), round(z / S, 4), s] for x, z, s in rd.get("shields", [])]
    return out, shields


def game_map(save, data):
    """The Game map mode's data: towns, garages and the warped outlines in the game's own layout,
    as page coordinates ([lat, lon]-shaped, so the page draws them like the real map). None when
    the game's map files can't be read."""
    from . import gamemap
    try:
        gp = gamemap.positions(save.game)
    except Exception:          # the fleet map must open anyway
        gp = None
    if not gp:
        return None
    S = GM_SCALE

    def ll(x, z):
        return [round(-z / S, 4), round(x / S, 4)]

    def ring(r):   # outline points are [lon, lat]
        return [[round(x / S, 4), round(-z / S, 4)] for x, z in r]
    cities = gp["cities"]
    try:
        rd = gamemap.roads(save.game)
    except Exception:
        rd = None
    roads, pins, shields = None, {}, []
    if rd:
        pins, shields = _pins(save, gp, rd)
        roads = {"scale": S, "over": rd["over"], "mid": rd["mid"], "main": rd["main"],
                 "local": rd["local"], "ferry": gamemap.ferry_path(rd["ferries"])}
    return {"roads": roads, "pins": pins, "shields": shields, "towns": [ll(*xz) + [city_name(save.game, c)] for c, xz in cities.items()],
            "garages": {gar["city"]: ll(*cities[gar["city"]]) for gar in data["garages"] if gar["city"] in cities},
            "land": [ring(r) for r in gp["land"]], "lines": [ring(r) for r in gp["lines"]],
            "version": gp.get("versions", [])}


def write_map(save, rows=None, path=None):
    """Write the page (default: the app's cache folder) and return its path."""
    path = Path(path) if path else sii.APP_DIR / "cache" / f"fleet_map_{save.game.lower()}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_html(save, rows), encoding="utf-8")
    return path


def _pm_info(f):
    try:
        with open(f, "rb") as fh:
            head = fh.read(127)
    except OSError:
        return None
    if len(head) < 127 or head[:7] != b"PMTiles":
        return None
    return {"url": f"/maps/{f.name}", "minzoom": head[100], "zoom": head[101]}


def street_map_info(game):
    """{'url', 'zoom', 'detail'} for the page when the game's offline street map is there, else
    None. 'detail' is the street-level file around the garage towns (or None)."""
    base = _pm_info(street_map_file(game))
    if base:
        base["detail"] = _pm_info(street_map_file(game, detail=True))
    return base


def street_map_file(game, detail=False):
    """Where tools/get_street_map.py puts the game's offline street map: maps/<game>.pmtiles,
    and the street-level detail around the garage towns: maps/<game>_detail.pmtiles."""
    return sii.APP_DIR / "maps" / f"{game.lower()}{'_detail' if detail else ''}.pmtiles"


_SERVER = None


WEB = Path(__file__).resolve().parent / "data" / "web"   # Leaflet + protomaps-leaflet (BSD)
_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
          ".html": "text/html; charset=utf-8", ".pmtiles": "application/octet-stream"}


def _served_file(folder, path):
    """The file a request may have, or None: the map pages, the bundled map code, the street maps.
    Nothing else (the cache folder also holds other things) is served."""
    name = path.split("?", 1)[0].lstrip("/")
    parts = name.split("/")
    if any(x in ("", ".", "..") or "\\" in x for x in parts):
        return None
    if len(parts) == 1 and name.startswith("fleet_map_") and name.endswith(".html"):
        f = Path(folder) / name
    elif len(parts) == 2 and parts[0] == "lib" and parts[1] in ("leaflet.js", "leaflet.css", "protomaps-leaflet.js"):
        f = WEB / parts[1]
    elif len(parts) == 2 and parts[0] == "maps" and parts[1] in (
            "ats.pmtiles", "ets2.pmtiles", "ats_detail.pmtiles", "ets2_detail.pmtiles"):
        game, _, rest = parts[1].split(".")[0].partition("_")
        f = street_map_file(game, detail=bool(rest))
    else:
        return None
    return f if f.is_file() else None


def _serve(folder):
    """Start (once) the local server for the map pages in `folder`; returns its port."""
    global _SERVER
    if _SERVER is None:

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                f = _served_file(folder, self.path)
                if f is None:
                    self.send_error(404)
                    return
                size = f.stat().st_size
                start, end, partial = 0, size - 1, False
                rng = self.headers.get("Range", "")
                m = re.fullmatch(r"bytes=(\d+)-(\d*)", rng.strip())
                if m:   # the street map reads its file in pieces
                    start = int(m.group(1))
                    end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
                    if start > end:
                        self.send_error(416)
                        return
                    partial = True
                with open(f, "rb") as fh:
                    fh.seek(start)
                    body = fh.read(end - start + 1)
                self.send_response(206 if partial else 200)
                self.send_header("Content-Type", _TYPES.get(f.suffix, "application/octet-stream"))
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Accept-Ranges", "bytes")
                if partial:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Cache-Control", "no-store" if f.suffix == ".html" else "max-age=3600")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (ConnectionError, OSError):   # the browser gave up on it
                    pass

            def log_message(self, *a):   # quiet
                pass

        _SERVER = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        _SERVER.daemon_threads = True
        threading.Thread(target=_SERVER.serve_forever, daemon=True).start()
    return _SERVER.server_address[1]


def open_map(save, rows=None):
    """Write the page and open it in the browser (from the local server, so the street map works;
    straight from the file if the server can't start)."""
    path = write_map(save, rows)
    try:
        url = f"http://127.0.0.1:{_serve(path.parent)}/{path.name}"
    except OSError:
        url = path.as_uri()
    webbrowser.open(url)
    return path


_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fleet map - %%TITLE%%</title>
<style>
  :root {
    --bg: #f4f2ee; --panel: #ffffff; --ink: #1f2328; --muted: #6a6f76; --line: #d9d5cc;
    --sea: #dfe8ee; --land: #f7f5f0; --border: #b9b2a3; --state: #d6d0c3;
    --dot: #1a5fb4; --hq: #c2410c; --warn: #b45309; --town: #b8b2a6; --sel: #111827;
    --road: #c9a56a; --road2: #d9d3c6; --ferry: #4a86b8;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #16181b; --panel: #1f2226; --ink: #e8e6e3; --muted: #9aa0a6; --line: #33373d;
      --sea: #172028; --land: #24272b; --border: #4a4f56; --state: #34383e;
      --dot: #6aa6ff; --hq: #fb923c; --warn: #f59e0b; --town: #50555c; --sel: #ffffff;
      --road: #8a7444; --road2: #3c4046; --ferry: #5b8fbf;
    }
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; }
  body { font: 14px/1.45 "Segoe UI", system-ui, sans-serif; background: var(--bg); color: var(--ink);
         display: grid; grid-template-columns: 1fr 380px; grid-template-rows: auto 1fr; }
  header { grid-column: 1 / -1; display: flex; gap: 16px; align-items: center; flex-wrap: wrap;
           padding: 10px 16px; border-bottom: 1px solid var(--line); background: var(--panel); }
  header h1 { font-size: 16px; margin: 0; font-weight: 600; }
  header .sum { color: var(--muted); }
  header .tools { margin-left: auto; display: flex; gap: 8px; align-items: center; }
  input[type=search] { font: inherit; padding: 5px 9px; border: 1px solid var(--line); border-radius: 6px;
                       background: var(--bg); color: var(--ink); width: 220px; }
  button { font: inherit; padding: 5px 11px; border: 1px solid var(--line); border-radius: 6px;
           background: var(--bg); color: var(--ink); cursor: pointer; }
  button:hover { border-color: var(--muted); }
  button.on { background: var(--dot); color: #fff; border-color: var(--dot); }
  #mapwrap { position: relative; overflow: hidden; background: var(--sea); }
  #map { width: 100%; height: 100%; display: block; cursor: grab; touch-action: none; }
  #map.drag { cursor: grabbing; }
  .land { fill: var(--land); stroke: var(--border); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .state { fill: none; stroke: var(--state); stroke-width: 1; vector-effect: non-scaling-stroke; }
  .town { fill: var(--town); }
  .rd { fill: none; stroke-linejoin: round; stroke-linecap: round; vector-effect: non-scaling-stroke; }
  .rd.main { stroke: var(--road); stroke-width: 1.4; }
  .rd.local { stroke: var(--road2); stroke-width: 1; }
  .rd.ferry { stroke: var(--ferry); stroke-width: 1.4; stroke-dasharray: 5 4; }
  .tname { font-size: 11px; fill: var(--muted); paint-order: stroke; stroke: var(--land); stroke-width: 3px;
           pointer-events: none; }
  .gar { fill: var(--dot); fill-opacity: .85; stroke: var(--panel); stroke-width: 1.5;
         vector-effect: non-scaling-stroke; cursor: pointer; }
  .gar.hq { fill: var(--hq); }
  .gar.warn { stroke: var(--warn); stroke-width: 3; }
  .gar.sel { stroke: var(--sel); stroke-width: 3; }
  .gar.dim { fill-opacity: .15; }
  .lbl { font-size: 12px; fill: var(--ink); paint-order: stroke; stroke: var(--land); stroke-width: 3px;
         pointer-events: none; }
  #osm { position: absolute; inset: 0; display: none; }
  #layers { position: absolute; left: 10px; top: 10px; z-index: 5; background: var(--panel); border: 1px solid var(--line);
            border-radius: 8px; padding: 6px 10px; font-size: 13px; max-width: 230px; }
  #layers summary { cursor: pointer; font-weight: 600; }
  #layers label { display: flex; gap: 6px; align-items: center; margin: 3px 0; cursor: pointer; }
  #layers .n { margin-left: auto; color: var(--muted); }
  .pin { cursor: pointer; }
  .shield { font-size: 10px; font-weight: 700; fill: #fff; paint-order: stroke; stroke: #2f6b3a; stroke-width: 3px;
            pointer-events: none; text-anchor: middle; }
  /* street map tiles are 256 px; on a 125% / 150% screen they land on part pixels and leave
     hairline gaps. Drawing each 1 px bigger makes neighbours overlap, and the background
     behind them is the map's own colour instead of Leaflet's light grey. */
  #osm .leaflet-tile-container .leaflet-tile { width: 257px !important; height: 257px !important; }
  #osm.leaflet-container { background: var(--land); }
  .dlg { position: absolute; top: 10px; right: 10px; z-index: 1500; width: 350px; background: var(--panel);
         border: 1px solid var(--line); border-radius: 8px; padding: 12px 14px; box-shadow: 0 4px 16px rgba(0,0,0,.25); }
  .dlg .opt { margin-top: 10px; }
  .dlg .muted { color: var(--muted); font-size: 12.5px; margin-top: 3px; }
  .dlg input[type=text] { font: inherit; width: 100%; margin-top: 4px; padding: 4px 8px; border: 1px solid var(--line);
                          border-radius: 6px; background: var(--bg); color: var(--ink); }
  .dlg label.off { color: var(--muted); }
  #istatus { margin-top: 8px; font-size: 13px; }
  .seg { display: inline-flex; }
  .seg button { border-radius: 0; }
  .seg button:first-child { border-radius: 6px 0 0 6px; }
  .seg button:last-child { border-radius: 0 6px 6px 0; border-left: 0; }
  #tip { position: absolute; pointer-events: none; background: var(--panel); border: 1px solid var(--line);
         border-radius: 6px; padding: 4px 8px; font-size: 13px; display: none; white-space: nowrap;
         box-shadow: 0 2px 8px rgba(0,0,0,.15); z-index: 1000; }
  .legend { position: absolute; left: 10px; bottom: 10px; background: var(--panel); border: 1px solid var(--line);
            border-radius: 6px; padding: 6px 10px; font-size: 12px; color: var(--muted); z-index: 500; }
  .legend i { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin: 0 4px 0 10px;
              vertical-align: -1px; }
  .legend i:first-child { margin-left: 0; }
  aside { border-left: 1px solid var(--line); background: var(--panel); overflow: auto; padding: 14px 16px; }
  aside h2 { font-size: 16px; margin: 0 0 2px; }
  aside h3 { font-size: 13px; margin: 16px 0 6px; color: var(--muted); font-weight: 600;
             text-transform: uppercase; letter-spacing: .04em; }
  .meta { color: var(--muted); margin-bottom: 8px; }
  .veh { border-top: 1px solid var(--line); padding: 7px 0; }
  .veh .n { font-weight: 600; }
  .veh .d { color: var(--muted); font-size: 13px; }
  .veh .w { color: var(--warn); }
  .stars { color: #d4a017; letter-spacing: 1px; }
  .list .row { display: flex; justify-content: space-between; gap: 8px; padding: 5px 0;
               border-top: 1px solid var(--line); cursor: pointer; }
  .list .row:hover { color: var(--dot); }
  .list .row span:last-child { color: var(--muted); white-space: nowrap; }
  .foot { color: var(--muted); font-size: 12px; margin-top: 18px; }
  .foot a { color: inherit; }
  @media (max-width: 800px) { body { grid-template-columns: 1fr; grid-template-rows: auto 55vh auto; }
                              aside { border-left: 0; border-top: 1px solid var(--line); } }
</style>
</head>
<body>
<header>
  <h1 id="title"></h1>
  <span class="sum" id="sum"></span>
  <div class="tools">
    <input type="search" id="q" placeholder="Find a city, truck or plate">
    <button id="fit" title="Zoom out to show the whole map">Show all</button>
    <span class="seg">
      <button id="outline" class="on" title="The outline map (states / countries)">Outline map</button>
      <button id="street" title="A street map (offline when downloaded, else OpenStreetMap online)">Street map</button>
      <button id="game" title="The game's own layout: towns where the game has them, read from your game's map files">Game map</button>
    </span>
    <button id="img" title="Save a picture of all your garages with their names, to share">Save as image</button>
  </div>
</header>
<div id="mapwrap">
  <details id="layers" hidden open><summary>Show on the map</summary><div id="layerlist"></div></details>
  <div id="imgdlg" class="dlg" hidden>
    <b>Save the map as an image</b>
    <div class="muted">A PNG of all your garages with their names, to post or share.</div>
    <div class="opt">Map:
      <label><input type="radio" name="imap" value="street"> Street map</label>
      <label><input type="radio" name="imap" value="outline"> Outline map</label></div>
    <div class="muted" id="imapnote"></div>
    <div class="opt">Size:<br>
      <label><input type="radio" name="isize" value="normal" checked> Normal <span class="muted" id="szn"></span></label><br>
      <label><input type="radio" name="isize" value="large"> Large <span class="muted" id="szl"></span></label></div>
    <div class="opt">Vehicle counts per garage:<br>
      <label><input type="radio" name="icount" value="none"> None (names only)</label><br>
      <label><input type="radio" name="icount" value="names"> Next to each name</label><br>
      <label><input type="radio" name="icount" value="list"> A list beside the map</label></div>
    <div class="muted">Cars and buses aren't kept in garages, so they're counted in the title.</div>
    <div class="opt"><label><input type="checkbox" id="ititle" checked> Title:</label><br>
      <input type="text" id="ititletext" maxlength="80"></div>
    <div class="muted">The title shows your profile name; change it or untick it if you'd rather not.</div>
    <div class="opt"><button id="isave" class="on">Save image</button> <button id="iclose">Close</button></div>
    <div id="istatus"></div>
  </div>
  <svg id="map" xmlns="http://www.w3.org/2000/svg"><g id="vp"></g></svg>
  <div id="osm"></div>
  <div id="tip"></div>
  <div class="legend"><i style="background:var(--dot)"></i>garage <i style="background:var(--hq)"></i>HQ
    <i style="background:transparent;border:2px solid var(--warn)"></i>something to repair
    &nbsp;- dot size = vehicles parked</div>
</div>
<aside id="side"></aside>
<script id="data" type="application/json">%%DATA%%</script>
<script>
"use strict";
const D = JSON.parse(document.getElementById("data").textContent);
const $ = s => document.querySelector(s);
// Game map mode (#game): the same picture from the game's own positions, before anything is drawn
const GMODE = location.hash === "#game" && !!D.gm;
if (GMODE) {
  D.towns = D.gm.towns; D.land = D.gm.land; D.lines = D.gm.lines;
  for (const g of D.garages) { const p = D.gm.garages[g.city]; g.lat = p ? p[0] : null; g.lon = p ? p[1] : null; }
}
const NS = "http://www.w3.org/2000/svg";
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const money = n => D.money + Math.round(n).toLocaleString("en-US");
const dist = km => (D.miles ? Math.round(km * 0.621371).toLocaleString("en-US") + " mi"
                            : km.toLocaleString("en-US") + " km");
const stars = n => "★".repeat(n) + "☆".repeat(5 - n);
const count = g => g.trucks.length + g.trailers.length;
const needs = g => g.trucks.concat(g.trailers).some(v => v.repair > 0);

$("#title").textContent = "Fleet map - " + D.title;
const placed = D.garages.filter(g => g.lat !== null);
const nT = D.garages.reduce((a, g) => a + g.trucks.length, 0);
const nR = D.garages.reduce((a, g) => a + g.trailers.length, 0);
$("#sum").textContent = `${D.garages.length} garages, ${nT} trucks and ${nR} trailers in them` +
  (D.elsewhere.length ? `, ${D.elsewhere.length} elsewhere` : "") + ` - made ${D.made}`;

// ---- projection: degrees, x squeezed by cos(middle latitude) so shapes look right
const lats = D.towns.map(t => t[0]), lons = D.towns.map(t => t[1]);
const lat0 = (Math.min(...lats) + Math.max(...lats)) / 2, k = GMODE ? 1 : Math.cos(lat0 * Math.PI / 180);
const P = (lat, lon) => [lon * k, -lat];

const svg = $("#map"), vp = $("#vp");
function path(pts, close) {
  let s = "";
  pts.forEach((p, i) => { const [x, y] = P(p[1], p[0]); s += (i ? "L" : "M") + x.toFixed(3) + " " + y.toFixed(3); });
  return close ? s + "Z" : s;
}
const add = (tag, attrs, parent = vp) => {
  const e = document.createElementNS(NS, tag);
  for (const a in attrs) e.setAttribute(a, attrs[a]);
  parent.appendChild(e); return e;
};
add("path", {d: D.land.map(r => path(r, true)).join(""), class: "land"});
if (D.lines.length) add("path", {d: D.lines.map(l => path(l, false)).join(""), class: "state"});
// Game map: the game's roads (game metres, so drawn scaled down to page degrees) and ferries.
// Drawing every road at every move is far too slow, so: zoomed out, one path of the main roads
// with few points; closer, squares of more detail, and only the squares on screen are shown.
const RD = GMODE && D.gm.roads;
const cells = [];          // {el, box (page units), lvl, on}
let overRd = null;
// main roads: "over" while px >= LV.mid, "mid" squares down to LV.main, then full "main";
// town streets ("local") below LV.local
const LV = {mid: 0.05, main: 0.008, local: 0.01};
if (RD) {
  const rg = add("g", {transform: `scale(${1 / RD.scale})`}), S = RD.scale;
  const addCells = (list, lvl, cls) => { for (const [x0, z0, x1, z1, d] of list) {
    const el = add("path", {d, class: "rd " + cls}, rg);
    el.style.display = "none";
    cells.push({el, box: [x0 / S, z0 / S, x1 / S, z1 / S], lvl, on: false});
  } };
  addCells(RD.local, "local", "local");
  overRd = add("path", {d: RD.over, class: "rd main"}, rg);
  addCells(RD.mid, "mid", "main");
  addCells(RD.main, "main", "main");
  if (RD.ferry) add("path", {d: RD.ferry, class: "rd ferry"}, rg);
}
function roadsInView(px) {
  if (!RD) return;
  const lvl = px >= LV.mid ? "over" : px >= LV.main ? "mid" : "main";
  overRd.style.display = lvl === "over" ? "" : "none";
  const m = view.w * 0.25;   // a margin, so a short drag shows roads at the edges too
  const x0 = view.x - m, x1 = view.x + view.w + m, y0 = view.y - m, y1 = view.y + view.h + m;
  for (const c of cells) {
    const want = (c.lvl === "local" ? px < LV.local : c.lvl === lvl) &&
                 c.box[2] >= x0 && c.box[0] <= x1 && c.box[3] >= y0 && c.box[1] <= y1;
    if (want !== c.on) { c.on = want; c.el.style.display = want ? "" : "none"; }
  }
}
const townG = add("g", {}), tnameG = add("g", {});
for (const [lat, lon, name] of D.towns) {
  const [x, y] = P(lat, lon);
  const c = add("circle", {cx: x, cy: y, class: "town"}, townG);
  c.dataset.name = name;
  if (GMODE) { const t = add("text", {x: x, y: y, class: "tname"}, tnameG); t.textContent = name; }
}
// Game map pins (toll gates, borders, ...) and road numbers, each kind with its own toggle.
// Sizes are in screen pixels, so they're set again only when the zoom changes.
const pinKinds = [], PIN_MAX = {company: 0.004, shield: 0.008}, PIN_DEF = 0.03;
let shieldG = null, pinPx = 0;
const layersOn = (() => { try { return JSON.parse(localStorage.getItem("fm_layers")) || {}; } catch (e) { return {}; } })();
if (GMODE && D.gm.pins) {
  const defs = add("defs", {});
  const list = [];
  for (const [k, v] of Object.entries(D.gm.pins)) {
    const sym = add("symbol", {id: "pin-" + k, viewBox: "0 0 40 50"}, defs);
    sym.innerHTML = `<path d="M20 49C20 49 3 30 3 19A17 17 0 1 1 37 19C37 30 20 49 20 49Z" fill="${v.color}" stroke="#0006" stroke-width="1.5"/>` +
      `<g transform="translate(9 8) scale(0.92)" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${v.icon}</g>`;
    const g = add("g", {class: "pin"});
    for (const [x, y, name] of v.pts) {
      const u = add("use", {href: "#pin-" + k}, g);
      u.dataset.x = x; u.dataset.y = y; u.dataset.name = name ? v.label.replace(/s$/, "") + ": " + name : v.label.replace(/s$/, "");
    }
    g.addEventListener("mousemove", ev => ev.target.dataset.name && tip(ev, esc(ev.target.dataset.name)));
    g.addEventListener("mouseleave", () => tip(null));
    pinKinds.push({k, g, max: PIN_MAX[k] || PIN_DEF});
    list.push([k, v.label, v.pts.length, v.color]);
  }
  if (D.gm.shields.length) {
    shieldG = add("g", {class: "shield"});      // sizes go on the group, so not on each text
    for (const [x, y, s] of D.gm.shields) { const t = add("text", {x, y}, shieldG); t.textContent = s; }
    pinKinds.push({k: "shield", g: shieldG, max: PIN_MAX.shield});
    list.push(["shield", "Road numbers", D.gm.shields.length, "#2f6b3a"]);
  }
  if (list.length) {
    $("#layers").hidden = false;
    $("#layerlist").innerHTML = list.map(([k, label, n, col]) => `<label><input type="checkbox" data-k="${k}"` +
      `${layersOn[k] === false ? "" : " checked"}><span style="color:${col}">&#9679;</span> ${esc(label)}<span class="n">${n}</span></label>`).join("") +
      '<div class="meta" style="font-size:11px">Shown when zoomed in. Icons: Lucide (ISC).</div>';
    for (const cb of document.querySelectorAll("#layerlist input")) cb.addEventListener("change", () => {
      layersOn[cb.dataset.k] = cb.checked;
      try { localStorage.setItem("fm_layers", JSON.stringify(layersOn)); } catch (e) {}
      pinPx = 0; draw();
    });
  }
}
function pinsInView(px) {
  for (const p of pinKinds) {
    const show = layersOn[p.k] !== false && px < p.max;
    p.g.style.display = show ? "" : "none";
    if (!show || p.px === px) continue;
    p.px = px;
    if (p.k === "shield") {
      p.g.style.fontSize = 10 * px + "px"; p.g.style.strokeWidth = 3 * px + "px";
      continue;
    }
    const w = 22 * px, h = 27.5 * px;
    for (const u of p.g.children) {
      u.setAttribute("x", u.dataset.x - w / 2); u.setAttribute("y", u.dataset.y - h);
      u.setAttribute("width", w); u.setAttribute("height", h);
    }
  }
}
const garG = add("g", {}), lblG = add("g", {});
const dots = new Map();
for (const g of placed.sort((a, b) => count(b) - count(a))) {
  const [x, y] = P(g.lat, g.lon);
  const c = add("circle", {cx: x, cy: y, class: "gar" + (g.hq ? " hq" : "") + (needs(g) ? " warn" : "")}, garG);
  c.dataset.base = 4 + Math.sqrt(count(g)) * 2.2;
  const t = add("text", {x: x, y: y, class: "lbl"}, lblG);
  t.textContent = g.label;
  dots.set(g.city, {c, t, g});
  c.addEventListener("click", ev => { ev.stopPropagation(); show(g); });
  c.addEventListener("mousemove", ev => tip(ev, `<b>${esc(g.label)}</b> - ${g.size} garage<br>` +
    `${g.trucks.length} trucks, ${g.trailers.length} trailers` + (needs(g) ? "<br>something to repair" : "")));
  c.addEventListener("mouseleave", () => tip(null));
}
townG.addEventListener("mousemove", ev => ev.target.dataset.name && tip(ev, esc(ev.target.dataset.name)));
townG.addEventListener("mouseleave", () => tip(null));

// ---- pan and zoom (the viewBox, in projected degrees)
let view;
function fit(pts) {
  if (!svg.clientWidth || !svg.clientHeight) { requestAnimationFrame(() => fit(pts)); return; }
  const xs = pts.map(p => P(p[0], p[1])[0]), ys = pts.map(p => P(p[0], p[1])[1]);
  const pad = 0.6, w = Math.max(...xs) - Math.min(...xs) + 2 * pad, h = Math.max(...ys) - Math.min(...ys) + 2 * pad;
  const r = svg.clientWidth / svg.clientHeight, W = Math.max(w, h * r), H = W / r;
  view = {x: (Math.min(...xs) + Math.max(...xs)) / 2 - W / 2, y: (Math.min(...ys) + Math.max(...ys)) / 2 - H / 2, w: W, h: H};
  draw();
}
let drawPending = false;
function drawSoon() {        // many wheel steps come per frame: draw once, at the next frame
  if (drawPending) return;
  drawPending = true;
  requestAnimationFrame(() => { drawPending = false; draw(); });
}
function draw() {
  svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
  if (!svg.clientWidth || !svg.clientHeight || !view) return;   // not shown yet (a background tab)
  const px = view.w / svg.clientWidth;               // degrees per screen pixel
  for (const c of townG.children) c.setAttribute("r", 1.6 * px);
  const showLbl = px < 0.012;                          // names once zoomed in a bit
  roadsInView(px);
  pinsInView(px);
  const showTown = px < 0.006;
  tnameG.style.display = showTown ? "" : "none";
  if (showTown) for (const t of tnameG.children) {
    t.style.fontSize = 11 * px + "px"; t.style.strokeWidth = 3 * px + "px";
    t.setAttribute("dx", 4 * px); t.setAttribute("dy", -4 * px);
  }
  for (const {c, t, g} of dots.values()) {
    const r = c.dataset.base * px;
    c.setAttribute("r", r);
    t.setAttribute("x", +c.getAttribute("cx") + r + 3 * px);
    t.setAttribute("y", +c.getAttribute("cy") + 4 * px);
    t.style.fontSize = 12 * px + "px"; t.style.strokeWidth = 3 * px + "px";
    t.style.display = showLbl || c.classList.contains("sel") ? "" : "none";
  }
}
svg.addEventListener("wheel", ev => {
  ev.preventDefault();
  const f = Math.exp(ev.deltaY * 0.0015), b = svg.getBoundingClientRect();
  const mx = view.x + (ev.clientX - b.left) / b.width * view.w, my = view.y + (ev.clientY - b.top) / b.height * view.h;
  const w = Math.min(Math.max(view.w * f, 0.3), 200), s = w / view.w;
  view = {x: mx - (mx - view.x) * s, y: my - (my - view.y) * s, w: w, h: view.h * s};
  drawSoon();
}, {passive: false});
let drag = null;
svg.addEventListener("pointerdown", ev => { drag = {x: ev.clientX, y: ev.clientY, v: {...view}, moved: false};
                                            svg.setPointerCapture(ev.pointerId); });
svg.addEventListener("pointermove", ev => {
  if (!drag) return;
  const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
  if (Math.abs(dx) + Math.abs(dy) > 3) { drag.moved = true; svg.classList.add("drag"); }
  if (!drag.moved) return;
  // draw the map at its new place, once per frame, so the edges coming in are drawn too
  // (sliding the finished picture instead left them empty until the button was let go)
  const s = drag.v.w / svg.clientWidth;
  view = {...drag.v, x: drag.v.x - dx * s, y: drag.v.y - dy * s};
  drawSoon();
});
svg.addEventListener("pointerup", () => {
  svg.classList.remove("drag");
  setTimeout(() => drag = null, 0);
});
svg.addEventListener("click", () => { if (!drag || !drag.moved) show(null); });
window.addEventListener("resize", () => {     // keep the middle where it was
  if (!view || !svg.clientWidth || !svg.clientHeight || !isFinite(view.w)) return;
  const cx = view.x + view.w / 2, cy = view.y + view.h / 2, r = svg.clientWidth / svg.clientHeight;
  const w = Math.max(view.w, view.h * r), h = w / r;
  view = {x: cx - w / 2, y: cy - h / 2, w, h}; draw();
});

function tip(ev, text) {
  const t = $("#tip");
  if (!ev) { t.style.display = "none"; return; }
  const b = $("#mapwrap").getBoundingClientRect();
  t.innerHTML = text; t.style.display = "block";
  t.style.left = Math.min(ev.clientX - b.left + 14, b.width - t.offsetWidth - 6) + "px";
  t.style.top = (ev.clientY - b.top + 14) + "px";
}

// ---- side panel
function veh(v) {
  const bits = [];
  if (v.plate) bits.push(esc(v.plate));
  if (v.driver) bits.push("driver: " + esc(v.driver));
  bits.push(dist(v.km));
  const money2 = [`sells for ${money(v.sells)}${v.free ? " (added free)" : ""}`];
  if (v.repair) money2.push(`<span class="w">repair ${money(v.repair)} (${v.damage ?? "?"}% damage)</span>`);
  money2.push(v.likeNew ? "like new" : `Total Restore ${money(v.restore)}`);
  return `<div class="veh"><div class="n">${esc(v.name)}</div>
    <div class="d"><span class="stars">${stars(v.stars)}</span> - ${bits.join(" - ")}</div>
    <div class="d">${money2.join(" - ")}</div></div>`;
}
function show(g) {
  for (const {c} of dots.values()) c.classList.remove("sel");
  const side = $("#side");
  if (!g) { overview(); draw(); return; }
  const d = dots.get(g.city);
  if (d) d.c.classList.add("sel");
  const value = g.trucks.concat(g.trailers).reduce((a, v) => a + v.sells, 0);
  side.innerHTML = `<h2>${esc(g.label)}${g.hq ? " (HQ)" : ""}</h2>
    <div class="meta">${esc(g.size)} garage - ${g.used} of ${g.slots} truck slots used -
    ${g.drivers} driver${g.drivers === 1 ? "" : "s"}
    ${g.lat === null ? "<br>Not on the map: this town isn't in the app's town list (mod map or new DLC)." : ""}
    <br>Parked here sells for ${money(value)}</div>
    <h3>Trucks (${g.trucks.length})</h3>${g.trucks.map(veh).join("") || '<div class="meta">none</div>'}
    <h3>Trailers (${g.trailers.length})</h3>${g.trailers.map(veh).join("") || '<div class="meta">none</div>'}
    <p><button onclick="show(null)">Back to all garages</button></p>`;
  draw();
}
function overview() {
  const q = $("#q").value.trim().toLowerCase();
  const hit = g => !q || g.label.toLowerCase().includes(q) ||
    g.trucks.concat(g.trailers).some(v => (v.name + " " + v.plate + " " + v.driver).toLowerCase().includes(q));
  const list = D.garages.filter(hit).sort((a, b) => count(b) - count(a) || a.label.localeCompare(b.label));
  for (const {c, g} of dots.values()) c.classList.toggle("dim", !!q && !hit(g));
  const rows = list.map(g => `<div class="row" data-city="${esc(g.city)}"><span>${esc(g.label)}${g.hq ? " (HQ)" : ""}` +
    `${g.lat === null ? " *" : ""}</span><span>${g.trucks.length} trucks, ${g.trailers.length} trailers</span></div>`).join("");
  const away = D.elsewhere.filter(v => !q || (v.name + " " + v.plate).toLowerCase().includes(q));
  $("#side").innerHTML = `<h2>Garages</h2><div class="meta">Click a dot or a row for what's parked there.
    Scroll to zoom, drag to move.</div><div class="list">${rows || '<div class="meta">No match.</div>'}</div>
    ${list.some(g => g.lat === null) ? '<div class="meta">* not on the map (town not in the list)</div>' : ""}
    ${away.length ? `<h3>Not in a garage (${away.length})</h3>` + away.map(v => veh(v) +
      (v.where ? `<div class="d" style="margin-top:-6px">${esc(v.where)}</div>` : "")).join("") : ""}
    <div class="foot">${GMODE ? "Game map: towns, garages, roads and ferries (dashed) are where the game has " +
      "them, read from your game's own map files; zoom in for town streets and names. The coasts and borders are the real ones, stretched to fit the game's " +
      "layout town by town, so they're only roughly the game's. Map file layout learned from " +
      '<a href="https://github.com/dariowouters/ts-map" target="_blank" rel="noopener">ts-map</a> (Dario Wouters).<br>'
      : "Dots are at the real towns' positions, so a few sit a little off from the game's own map. "}
    ${esc(D.source)} <a href="https://www.geonames.org/" target="_blank" rel="noopener">GeoNames</a>,
    <a href="https://www.naturalearthdata.com/" target="_blank" rel="noopener">Natural Earth</a>.</div>`;
  for (const r of document.querySelectorAll(".list .row"))
    r.addEventListener("click", () => {
      const g = D.garages.find(x => x.city === r.dataset.city);
      if (g.lat !== null) zoomTo(g);
      show(g);
    });
}
function zoomTo(g) {
  const [x, y] = P(g.lat, g.lon), w = Math.min(view.w, 8), h = w * svg.clientHeight / svg.clientWidth;
  view = {x: x - w / 2, y: y - h / 2, w, h}; draw();
  if (osm) osm.setView([g.lat, g.lon], Math.max(osm.getZoom(), 7));
}
$("#q").addEventListener("input", () => {
  overview(); draw();
  const q = $("#q").value.trim().toLowerCase(), only = placed.filter(g => g.label.toLowerCase() === q);
  if (only.length === 1) zoomTo(only[0]);
});
$("#fit").addEventListener("click", () => { fit(D.towns); if (osm) osm.fitBounds(D.towns.map(t => [t[0], t[1]])); });

// ---- optional street map (OpenStreetMap through Leaflet; only loaded when asked, needs internet)
let osm = null;
function mode(street) {
  $("#street").classList.toggle("on", street);
  $("#outline").classList.toggle("on", !street);
  $("#osm").style.display = street ? "block" : "none";
  svg.style.visibility = street ? "hidden" : "";
  if (street && !osm) loadOsm();
  if (street && osm) osm.invalidateSize();
}
function setGame(on) {   // the Game map uses other positions for everything: draw the page again
  if (on === GMODE) { if (!on) mode(false); return; }
  location.hash = on ? "#game" : "";
  location.reload();
}
$("#street").addEventListener("click", () => GMODE ? (sessionStorage.street = "1", setGame(false)) : mode(true));
$("#outline").addEventListener("click", () => setGame(false));
$("#game").addEventListener("click", () => setGame(true));
if (!D.gm) { $("#game").disabled = true; $("#game").title = "The game's map files couldn't be read"; }
if (GMODE) { $("#game").classList.add("on"); $("#outline").classList.remove("on"); }
if (!GMODE && sessionStorage.street) { delete sessionStorage.street; setTimeout(() => mode(true), 0); }
let libsP = null;
function libs() {   // Leaflet and the offline map's drawing code come from the app itself (no internet needed)
  if (!libsP) {
    const css = document.createElement("link");
    css.rel = "stylesheet"; css.href = "/lib/leaflet.css";
    document.head.appendChild(css);
    const load = src => new Promise((ok, bad) => {
      const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = bad;
      document.head.appendChild(s);
    });
    libsP = load("/lib/leaflet.js").then(() => D.offline ? load("/lib/protomaps-leaflet.js") : null);
  }
  return libsP;
}
function loadOsm() {
  if (location.protocol === "file:") {   // OpenStreetMap blocks tiles for pages opened as a file
    $("#osm").innerHTML = '<div style="padding:20px;max-width:520px">The street map only works when the ' +
      'page is opened from the app (Fleet tab: <b>Open fleet map</b>). The outline map works either way.</div>';
    return;
  }
  libs().then(() => {
    osm = L.map("osm", {worldCopyJump: true, maxZoom: 16});
    const OSM = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
    const online = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {maxZoom: 18, attribution: OSM});
    if (D.offline) {
      const dark = matchMedia("(prefers-color-scheme: dark)").matches;
      const off = protomapsL.leafletLayer({url: D.offline.url, flavor: dark ? "dark" : "light", lang: "en",
        maxDataZoom: D.offline.zoom, attribution: OSM + ', <a href="https://protomaps.com">Protomaps</a>'});
      let offline = off;
      const det = D.offline.detail;
      if (det) {   // street-level detail around the garage towns, drawn over the base map
        const top = protomapsL.leafletLayer({url: det.url, flavor: dark ? "dark" : "light", lang: "en",
          maxDataZoom: det.zoom, minZoom: det.minzoom});
        top.backgroundColor = null;   // no fill: where there is no detail, the base map shows
        offline = L.layerGroup([off, top]);
      }
      offline.addTo(osm);
      L.control.layers({"Offline map (this PC)": offline, "OpenStreetMap (online)": online}, null,
                       {position: "topright", collapsed: false}).addTo(osm);
    } else {
      online.addTo(osm);
    }
    const css = getComputedStyle(document.documentElement);
    for (const g of placed) {
      L.circleMarker([g.lat, g.lon], {radius: 4 + Math.sqrt(count(g)) * 2.2, weight: needs(g) ? 3 : 1.5,
        color: needs(g) ? css.getPropertyValue("--warn").trim() : "#fff",
        fillColor: css.getPropertyValue(g.hq ? "--hq" : "--dot").trim(), fillOpacity: .85})
        .bindTooltip(`${esc(g.label)}: ${g.trucks.length} trucks, ${g.trailers.length} trailers`)
        .on("click", () => show(g)).addTo(osm);
    }
    osm.fitBounds(placed.length ? placed.map(g => [g.lat, g.lon]) : D.towns.map(t => [t[0], t[1]]));
  }).catch(() => {
    $("#osm").innerHTML = '<div style="padding:20px">The street map could not be loaded. Close this page ' +
                          'and open it again from the app.</div>';
  });
}

// ---- save as image: every garage with its name on one picture (street map or outline map)
const PAD = {l: 50, r: 200, t: 120, b: 70};                 // room for names, title and legend
const GAME = D.game === "ATS" ? "American Truck Simulator" : "Euro Truck Simulator 2";
const MX = (lon, z) => (lon + 180) / 360 * 256 * 2 ** z;   // web map pixels at zoom z
const MY = (lat, z) => { const s = Math.sin(lat * Math.PI / 180);
                         return (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * 256 * 2 ** z; };
const imgPts = () => placed.length ? placed.map(g => [g.lat, g.lon]) : D.towns.map(t => [t[0], t[1]]);
const canStreet = () => !GMODE && location.protocol !== "file:" && !!D.offline;   // not on the Game map

function streetBox(z, minW, minH) {
  const pts = imgPts(), xs = pts.map(p => MX(p[1], z)), ys = pts.map(p => MY(p[0], z));
  const b = {z, x0: Math.min(...xs) - PAD.l, y0: Math.min(...ys) - PAD.t,
             W: Math.max(...xs) - Math.min(...xs) + PAD.l + PAD.r, H: Math.max(...ys) - Math.min(...ys) + PAD.t + PAD.b};
  if (b.W < minW) { b.x0 -= (minW - b.W) / 2; b.W = minW; }
  if (b.H < minH) { b.y0 -= (minH - b.H) / 2; b.H = minH; }
  for (const k of ["x0", "y0", "W", "H"]) b[k] = Math.round(b[k]);
  return b;
}
function streetPlan(large) {
  // Normal: the closest zoom (at most 10) where it fits in 3000 px; Large: one zoom closer
  let z = 10;
  while (z > 2 && Math.max(streetBox(z, 0, 0).W, streetBox(z, 0, 0).H) > 3000) z--;
  return large ? streetBox(Math.min(z + 1, 11), 2400, 1600) : streetBox(z, 1400, 1000);
}
function outlinePlan(large) {
  const L = large ? 5200 : 2600, pr = imgPts().map(p => P(p[0], p[1]));
  const xs = pr.map(p => p[0]), ys = pr.map(p => p[1]);
  const w = Math.max(Math.max(...xs) - Math.min(...xs), 4), h = Math.max(Math.max(...ys) - Math.min(...ys), 3);
  const cx = (Math.max(...xs) + Math.min(...xs)) / 2, cy = (Math.max(...ys) + Math.min(...ys)) / 2;
  const s = Math.min((L - PAD.l - PAD.r) / w, (L - PAD.t - PAD.b) / h);
  return {s, x0: cx - w / 2, y0: cy - h / 2, W: Math.round(w * s + PAD.l + PAD.r), H: Math.round(h * s + PAD.t + PAD.b)};
}
const imgMap = () => document.querySelector("input[name=imap]:checked").value;
const imgLarge = () => document.querySelector("input[name=isize]:checked").value === "large";
const plan = (map, large) => map === "street" ? streetPlan(large) : outlinePlan(large);
const imgCount = () => (document.querySelector("input[name=icount]:checked") || {}).value || "none";
const FONT = "Segoe UI, system-ui, sans-serif";
const many = (n, w, ws = w + "s") => `${n.toLocaleString("en-US")} ${n === 1 ? w : ws}`;
function countsText(g) {          // "5 trucks, 10 trailers" (the parts that aren't 0)
  const p = [];
  if (g.trucks.length) p.push(many(g.trucks.length, "truck"));
  if (g.trailers.length) p.push(many(g.trailers.length, "trailer"));
  return p.join(", ") || "empty";
}
const byCount = (a, b) => count(b) - count(a) || a.label.localeCompare(b.label);

// the garage list beside the map: as many columns as it takes to fit the picture's height
const LIST = {pad: 24, head: 64, foot: 40, row: 21, gap: 28};
function listLayout(ctx, H) {
  const gs = D.garages.slice().sort(byCount);
  ctx.font = `600 13px ${FONT}`;
  const nameW = Math.max(...gs.map(g => ctx.measureText(g.label + (g.hq ? " (HQ)" : "") + (g.lat === null ? " *" : "")).width));
  ctx.font = `13px ${FONT}`;
  const cntW = Math.max(...gs.map(g => ctx.measureText(countsText(g)).width));
  const colW = 16 + nameW + 14 + cntW;
  const rows = Math.max(1, Math.floor((H - LIST.head - LIST.foot - LIST.pad) / LIST.row));
  const cols = Math.ceil(gs.length / rows);
  const footW = ctx.measureText(listFoot()).width;      // (ctx.font is still the 13px one)
  return {gs, nameW, colW, rows, cols,
          w: Math.round(LIST.pad * 2 + Math.max(cols * colW + (cols - 1) * LIST.gap, footW))};
}
const measureCtx = document.createElement("canvas").getContext("2d");

function imgDialog() {
  const dlg = $("#imgdlg");
  dlg.hidden = !dlg.hidden;
  if (dlg.hidden) return;
  if (!$("#ititletext").value)
    $("#ititletext").value = (D.profile ? D.profile + "'s fleet" : "My fleet") + " - " + GAME;
  if (!document.querySelector("input[name=icount]:checked"))   // small fleets: by the names; big: a list
    document.querySelector(`input[name=icount][value=${placed.length <= 30 ? "names" : "list"}]`).checked = true;
  const street = $("#street").classList.contains("on") && canStreet();
  document.querySelector(`input[name=imap][value=${street ? "street" : "outline"}]`).checked = true;
  const sr = document.querySelector("input[name=imap][value=street]");
  sr.disabled = !canStreet();
  sr.parentElement.classList.toggle("off", !canStreet());
  $("#imapnote").textContent = canStreet() ? "" : location.protocol === "file:"
    ? "Street map: open the map from the app (Fleet tab: Open fleet map)."
    : "Street map: needs the offline street map (Fleet tab: Download offline street map...).";
  imgSizes();
}
function imgSizes() {
  const m = imgMap();
  for (const [id, large] of [["#szn", false], ["#szl", true]]) {
    const p = plan(m, large), W = p.W + (imgCount() === "list" ? listLayout(measureCtx, p.H).w : 0);
    $(id).textContent = `(${W.toLocaleString("en-US")} x ${p.H.toLocaleString("en-US")} px)`;
  }
  $("#istatus").textContent = "";
}
for (const r of document.querySelectorAll("#imgdlg input[type=radio]")) r.addEventListener("change", imgSizes);
$("#img").addEventListener("click", imgDialog);
$("#iclose").addEventListener("click", () => $("#imgdlg").hidden = true);
$("#isave").addEventListener("click", saveImage);

let imgBusy = false;
async function saveImage() {
  if (imgBusy) return;
  imgBusy = true; $("#isave").disabled = true;
  const st = $("#istatus"), map = imgMap(), p = plan(map, imgLarge());
  try {
    const cv = document.createElement("canvas"), mode = imgCount();
    const lay = mode === "list" ? listLayout(measureCtx, p.H) : null;
    cv.width = p.W + (lay ? lay.w : 0); cv.height = p.H;
    const ctx = cv.getContext("2d");
    let at, credit, note = "";
    if (map === "street") {
      st.textContent = "Drawing the street map...";
      const r = await streetImage(ctx, p, t => st.textContent = t);
      at = r.at; note = r.note;
      credit = "Map data © OpenStreetMap contributors · Protomaps";
    } else {
      outlineImage(ctx, p);
      at = g => { const [x, y] = P(g.lat, g.lon); return [PAD.l + (x - p.x0) * p.s, PAD.t + (y - p.y0) * p.s]; };
      credit = GMODE ? "Game map: roads, ferries and towns from the game's map files · Outline: Natural Earth (stretched)"
                     : "Outline: Natural Earth · Towns: GeoNames";
    }
    st.textContent = "Adding the garages...";
    overlay(ctx, p.W, p.H, at, credit, mode === "names");
    if (lay) drawList(ctx, p.W, p.H, lay);
    st.textContent = "Saving the picture...";
    const blob = await new Promise(ok => cv.toBlob(ok, "image/png"));
    if (!blob) throw new Error("the browser couldn't make a picture this big - try Normal");
    const a = document.createElement("a"), name = "fleet_map_" + D.game.toLowerCase() +
      (D.profile ? "_" + D.profile.replace(/[^\w-]+/g, "_") : "") + (imgLarge() ? "_large" : "") + ".png";
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    st.textContent = `Saved ${name} (${(blob.size / 1e6).toFixed(1)} MB) to your downloads.` + note;
  } catch (e) {
    st.textContent = "Couldn't make the image: " + (e && e.message || e);
  } finally {
    imgBusy = false; $("#isave").disabled = false;
  }
}

async function streetImage(ctx, p, say) {
  // a hidden street map the size of the picture, at the picture's zoom; when all its pieces
  // are drawn, they are copied onto the picture one by one
  await libs();
  const box = document.createElement("div");
  box.style.cssText = `position:fixed;left:-${p.W + 1000}px;top:0;width:${p.W}px;height:${p.H}px`;
  document.body.appendChild(box);
  const m = L.map(box, {zoomControl: false, attributionControl: false, fadeAnimation: false,
                        zoomAnimation: false, markerZoomAnimation: false, maxZoom: 16});
  try {
    m.setView(m.unproject(L.point(p.x0 + p.W / 2, p.y0 + p.H / 2), p.z), p.z, {animate: false});
    const dark = matchMedia("(prefers-color-scheme: dark)").matches, layers = [];
    layers.push(protomapsL.leafletLayer({url: D.offline.url, flavor: dark ? "dark" : "light", lang: "en",
                                         maxDataZoom: D.offline.zoom}));
    const det = D.offline.detail;
    if (det && p.z >= det.minzoom) {
      const top = protomapsL.leafletLayer({url: det.url, flavor: dark ? "dark" : "light", lang: "en",
                                           maxDataZoom: det.zoom, minZoom: det.minzoom});
      top.backgroundColor = null;
      layers.push(top);
    }
    let started = 0, done = 0;
    const waits = layers.map(l => new Promise(ok => {
      l.on("tileloadstart", () => { started++; say(`Drawing the street map: ${done} of ${started} pieces...`); });
      l.on("tileload tileerror", () => { done++; say(`Drawing the street map: ${done} of ${started} pieces...`); });
      l.once("load", ok);
      l.addTo(m);
    }));
    const finished = await Promise.race([Promise.all(waits).then(() => true),
                                         new Promise(ok => setTimeout(() => ok(false), 300000))]);
    const cs = getComputedStyle(document.documentElement);
    ctx.fillStyle = cs.getPropertyValue("--land").trim();
    ctx.fillRect(0, 0, p.W, p.H);
    const b0 = box.getBoundingClientRect();
    for (const t of box.querySelectorAll("canvas.leaflet-tile")) {
      const b = t.getBoundingClientRect();
      ctx.drawImage(t, Math.round(b.left - b0.left), Math.round(b.top - b0.top), Math.round(b.width), Math.round(b.height));
    }
    const at = g => { const q = m.latLngToContainerPoint([g.lat, g.lon]); return [q.x, q.y]; };
    const pts = placed.map(g => [g, at(g)]);       // worked out before the hidden map goes
    return {at: g => pts.find(x => x[0] === g)[1],
            note: finished ? "" : " Some map pieces took too long and may be blank."};
  } finally {
    m.remove(); box.remove();
  }
}

function outlineImage(ctx, p) {
  const cs = getComputedStyle(document.documentElement), v = n => cs.getPropertyValue(n).trim();
  const X = (lat, lon) => { const [x, y] = P(lat, lon); return [PAD.l + (x - p.x0) * p.s, PAD.t + (y - p.y0) * p.s]; };
  ctx.fillStyle = v("--sea"); ctx.fillRect(0, 0, p.W, p.H);
  const trace = (rings, close) => {
    ctx.beginPath();
    for (const r of rings) {
      r.forEach((pt, i) => { const [x, y] = X(pt[1], pt[0]); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
      if (close) ctx.closePath();
    }
  };
  trace(D.land, true);
  ctx.fillStyle = v("--land"); ctx.fill();
  ctx.lineJoin = "round";
  if (D.lines.length) { trace(D.lines, false); ctx.strokeStyle = v("--state"); ctx.lineWidth = 1; ctx.stroke(); }
  trace(D.land, true); ctx.strokeStyle = v("--border"); ctx.lineWidth = 1.2; ctx.stroke();
  if (RD) {   // the game's main roads and ferries (paths in game metres)
    ctx.save();
    const [ox, oy] = X(0, 0), f = p.s / RD.scale;
    ctx.setTransform(f, 0, 0, f, ox, oy);
    ctx.lineWidth = 1.2 / f; ctx.lineJoin = "round"; ctx.strokeStyle = v("--road");
    ctx.stroke(new Path2D(RD.main.map(c => c[4]).join("")));
    if (RD.ferry) { ctx.strokeStyle = v("--ferry"); ctx.setLineDash([5 / f, 4 / f]); ctx.stroke(new Path2D(RD.ferry)); }
    ctx.restore();
  }
  ctx.fillStyle = v("--town");
  for (const [lat, lon] of D.towns) {
    const [x, y] = X(lat, lon);
    ctx.beginPath(); ctx.arc(x, y, 2, 0, 2 * Math.PI); ctx.fill();
  }
}

function overlay(ctx, W, H, at, credit, withCounts) {
  const cs = getComputedStyle(document.documentElement), v = n => cs.getPropertyValue(n).trim();
  const font = FONT;
  const list = placed.slice().sort((a, b) => count(b) - count(a));
  const rad = g => 4 + Math.sqrt(count(g)) * 2.2;
  const boxes = [];
  for (const g of list) {          // biggest first, so small dots stay on top and visible
    const [x, y] = at(g), r = rad(g);
    ctx.beginPath(); ctx.arc(x, y, r, 0, 2 * Math.PI);
    ctx.globalAlpha = .9; ctx.fillStyle = v(g.hq ? "--hq" : "--dot"); ctx.fill(); ctx.globalAlpha = 1;
    ctx.lineWidth = needs(g) ? 3 : 1.5; ctx.strokeStyle = needs(g) ? v("--warn") : "#fff"; ctx.stroke();
    boxes.push([x - r, y - r, x + r, y + r]);
  }
  // names: right of the dot, else left, above or below - wherever they don't cover another name
  ctx.font = `600 13px ${font}`; ctx.textBaseline = "middle"; ctx.lineJoin = "round";
  const hit = b => b[0] < 2 || b[2] > W - 2 || b[1] < 2 || b[3] > H - 2 ||
    boxes.some(o => b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1]);
  for (const g of list) {
    // the name in bold, and with "counts next to names" the vehicles after it in plain text
    ctx.font = `600 13px ${font}`;
    const w1 = ctx.measureText(g.label).width, extra = withCounts ? "  " + countsText(g) : "";
    ctx.font = `13px ${font}`;
    const w2 = extra ? ctx.measureText(extra).width : 0;
    const [x, y] = at(g), r = rad(g), w = w1 + w2, h = 16;
    const tries = [[x + r + 4, y], [x - r - 4 - w, y], [x - w / 2, y - r - 3 - h / 2], [x - w / 2, y + r + 3 + h / 2]];
    const pick = tries.find(([tx, ty]) => !hit([tx, ty - h / 2, tx + w, ty + h / 2])) || tries[0];
    boxes.push([pick[0], pick[1] - h / 2, pick[0] + w, pick[1] + h / 2]);
    ctx.lineWidth = 3.5; ctx.strokeStyle = v("--land");
    ctx.font = `600 13px ${font}`; ctx.strokeText(g.label, pick[0], pick[1]);
    ctx.fillStyle = v("--ink"); ctx.fillText(g.label, pick[0], pick[1]);
    if (extra) {
      ctx.font = `13px ${font}`; ctx.strokeText(extra, pick[0] + w1, pick[1]);
      ctx.fillStyle = v("--muted"); ctx.fillText(extra, pick[0] + w1, pick[1]);
    }
  }
  const panel = (x, y, w, h) => {
    ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(x, y, w, h, 8); else ctx.rect(x, y, w, h);
    ctx.globalAlpha = .92; ctx.fillStyle = v("--panel"); ctx.fill(); ctx.globalAlpha = 1;
    ctx.lineWidth = 1; ctx.strokeStyle = v("--line"); ctx.stroke();
  };
  ctx.textBaseline = "alphabetic";
  if ($("#ititle").checked && $("#ititletext").value.trim()) {
    const t = $("#ititletext").value.trim();
    const sub = `${D.garages.length} garage${D.garages.length === 1 ? "" : "s"} · ${nT} truck${nT === 1 ? "" : "s"}` +
                ` · ${nR} trailer${nR === 1 ? "" : "s"}` + motorsText();
    ctx.font = `700 26px ${font}`; const w1 = ctx.measureText(t).width;
    ctx.font = `15px ${font}`; const w2 = ctx.measureText(sub).width;
    panel(20, 20, Math.max(w1, w2) + 32, 78);
    ctx.fillStyle = v("--ink"); ctx.font = `700 26px ${font}`; ctx.fillText(t, 36, 56);
    ctx.fillStyle = v("--muted"); ctx.font = `15px ${font}`; ctx.fillText(sub, 36, 84);
  }
  // legend (bottom left) and the map credit (bottom right)
  ctx.font = `13px ${font}`;
  const items = [["--dot", "garage"], ["--hq", "HQ"], [null, "something to repair"]];
  const tail = "  ·  dot size = vehicles parked";
  let lw = 16 + ctx.measureText(tail).width;
  for (const [, s] of items) lw += 22 + ctx.measureText(s).width;
  panel(20, H - 52, lw, 32);
  let lx = 34; const ly = H - 36;
  for (const [c, s] of items) {
    ctx.beginPath(); ctx.arc(lx + 5, ly, 6, 0, 2 * Math.PI);
    if (c) { ctx.fillStyle = v(c); ctx.fill(); } else { ctx.lineWidth = 2.5; ctx.strokeStyle = v("--warn"); ctx.stroke(); }
    ctx.fillStyle = v("--ink"); ctx.textBaseline = "middle"; ctx.fillText(s, lx + 16, ly + 1);
    lx += 22 + ctx.measureText(s).width;
  }
  ctx.fillStyle = v("--muted"); ctx.fillText(tail, lx - 6, ly + 1);
  ctx.font = `12px ${font}`;
  const cw = ctx.measureText(credit).width;
  panel(W - cw - 40, H - 46, cw + 20, 26);
  ctx.fillStyle = v("--muted"); ctx.fillText(credit, W - cw - 30, H - 32);
}

function motorsText() {   // " · 2 buses" - cars and buses aren't in any garage
  const m = D.motors || {};
  return (m.car ? " · " + many(m.car, "car") : "") + (m.bus ? " · " + many(m.bus, "bus", "buses") : "");
}

function drawList(ctx, x0, H, lay) {
  const cs = getComputedStyle(document.documentElement), v = n => cs.getPropertyValue(n).trim();
  ctx.fillStyle = v("--panel"); ctx.fillRect(x0, 0, lay.w, H);
  ctx.fillStyle = v("--line"); ctx.fillRect(x0, 0, 1, H);
  ctx.textBaseline = "alphabetic"; ctx.textAlign = "left";
  ctx.fillStyle = v("--ink"); ctx.font = `700 20px ${FONT}`;
  ctx.fillText(`Garages (${lay.gs.length})`, x0 + LIST.pad, 44);
  ctx.textBaseline = "middle";
  lay.gs.forEach((g, i) => {
    const c = Math.floor(i / lay.rows), x = x0 + LIST.pad + c * (lay.colW + LIST.gap);
    const y = LIST.head + (i % lay.rows) * LIST.row + LIST.row / 2;
    ctx.beginPath(); ctx.arc(x + 5, y, 5, 0, 2 * Math.PI);
    ctx.fillStyle = v(g.hq ? "--hq" : "--dot"); ctx.fill();
    if (needs(g)) { ctx.lineWidth = 2; ctx.strokeStyle = v("--warn"); ctx.stroke(); }
    ctx.fillStyle = v("--ink"); ctx.font = `600 13px ${FONT}`;
    ctx.fillText(g.label + (g.hq ? " (HQ)" : "") + (g.lat === null ? " *" : ""), x + 16, y);
    ctx.fillStyle = v("--muted"); ctx.font = `13px ${FONT}`; ctx.textAlign = "right";
    ctx.fillText(countsText(g), x + lay.colW, y);
    ctx.textAlign = "left";
  });
  ctx.fillStyle = v("--muted"); ctx.font = `13px ${FONT}`;
  ctx.fillText(listFoot(), x0 + LIST.pad, H - LIST.foot / 2 - 4);
}
function listFoot() {
  const away = D.elsewhere.length;
  return `In garages: ${many(nT, "truck")} · ${many(nR, "trailer")}` +
    (away ? ` · ${many(away, "vehicle")} elsewhere` : "") + motorsText() +
    (D.garages.some(g => g.lat === null) ? "   * not on the map" : "");
}

window.show = show;
fit(placed.length ? placed.map(g => [g.lat, g.lon]) : D.towns);
overview();
</script>
</body>
</html>
"""
