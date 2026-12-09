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
                money="$" if g == "ATS" else "€", miles=(g == "ATS"),
                title=f"{'American Truck Simulator' if g == 'ATS' else 'Euro Truck Simulator 2'}"
                      f"{' - ' + prof if prof else ''}",
                made=datetime.now().strftime("%Y-%m-%d %H:%M"), offline=street_map_info(g))
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return (_PAGE.replace("%%TITLE%%", html.escape(data["title"]))
            .replace("%%DATA%%", blob))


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
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #16181b; --panel: #1f2226; --ink: #e8e6e3; --muted: #9aa0a6; --line: #33373d;
      --sea: #172028; --land: #24272b; --border: #4a4f56; --state: #34383e;
      --dot: #6aa6ff; --hq: #fb923c; --warn: #f59e0b; --town: #50555c; --sel: #ffffff;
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
  .gar { fill: var(--dot); fill-opacity: .85; stroke: var(--panel); stroke-width: 1.5;
         vector-effect: non-scaling-stroke; cursor: pointer; }
  .gar.hq { fill: var(--hq); }
  .gar.warn { stroke: var(--warn); stroke-width: 3; }
  .gar.sel { stroke: var(--sel); stroke-width: 3; }
  .gar.dim { fill-opacity: .15; }
  .lbl { font-size: 12px; fill: var(--ink); paint-order: stroke; stroke: var(--land); stroke-width: 3px;
         pointer-events: none; }
  #osm { position: absolute; inset: 0; display: none; }
  /* street map tiles are 256 px; on a 125% / 150% screen they land on part pixels and leave
     hairline gaps. Drawing each 1 px bigger makes neighbours overlap, and the background
     behind them is the map's own colour instead of Leaflet's light grey. */
  #osm .leaflet-tile-container .leaflet-tile { width: 257px !important; height: 257px !important; }
  #osm.leaflet-container { background: var(--land); }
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
    </span>
  </div>
</header>
<div id="mapwrap">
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
const lat0 = (Math.min(...lats) + Math.max(...lats)) / 2, k = Math.cos(lat0 * Math.PI / 180);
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
const townG = add("g", {});
for (const [lat, lon, name] of D.towns) {
  const [x, y] = P(lat, lon);
  const c = add("circle", {cx: x, cy: y, class: "town"}, townG);
  c.dataset.name = name;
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
  const xs = pts.map(p => P(p[0], p[1])[0]), ys = pts.map(p => P(p[0], p[1])[1]);
  const pad = 0.6, w = Math.max(...xs) - Math.min(...xs) + 2 * pad, h = Math.max(...ys) - Math.min(...ys) + 2 * pad;
  const r = svg.clientWidth / svg.clientHeight, W = Math.max(w, h * r), H = W / r;
  view = {x: (Math.min(...xs) + Math.max(...xs)) / 2 - W / 2, y: (Math.min(...ys) + Math.max(...ys)) / 2 - H / 2, w: W, h: H};
  draw();
}
function draw() {
  svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
  const px = view.w / svg.clientWidth;               // degrees per screen pixel
  for (const c of townG.children) c.setAttribute("r", 1.6 * px);
  const showLbl = px < 0.012;                          // names once zoomed in a bit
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
  draw();
}, {passive: false});
let drag = null;
svg.addEventListener("pointerdown", ev => { drag = {x: ev.clientX, y: ev.clientY, v: {...view}, moved: false};
                                            svg.setPointerCapture(ev.pointerId); });
svg.addEventListener("pointermove", ev => {
  if (!drag) return;
  const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
  if (Math.abs(dx) + Math.abs(dy) > 3) { drag.moved = true; svg.classList.add("drag"); }
  // slide the finished picture while dragging (redrawing every move makes the browser show
  // seams), then draw it once at the new place when the button is let go
  svg.style.transform = `translate(${dx}px, ${dy}px)`;
  drag.dx = dx; drag.dy = dy;
});
svg.addEventListener("pointerup", () => {
  svg.classList.remove("drag");
  if (drag && drag.moved) {
    const s = view.w / svg.clientWidth;
    view = {...drag.v, x: drag.v.x - drag.dx * s, y: drag.v.y - drag.dy * s};
    svg.style.transform = ""; draw();
  }
  setTimeout(() => drag = null, 0);
});
svg.addEventListener("click", () => { if (!drag || !drag.moved) show(null); });
window.addEventListener("resize", () => {     // keep the middle where it was
  if (!view || !svg.clientWidth) return;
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
    <div class="foot">Dots are at the real towns' positions, so a few sit a little off from the game's own map.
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
$("#street").addEventListener("click", () => mode(true));
$("#outline").addEventListener("click", () => mode(false));
function loadOsm() {
  if (location.protocol === "file:") {   // OpenStreetMap blocks tiles for pages opened as a file
    $("#osm").innerHTML = '<div style="padding:20px;max-width:520px">The street map only works when the ' +
      'page is opened from the app (Fleet tab: <b>Open fleet map</b>). The outline map works either way.</div>';
    return;
  }
  // Leaflet and the offline map's drawing code come from the app itself (no internet needed)
  const css = document.createElement("link");
  css.rel = "stylesheet"; css.href = "/lib/leaflet.css";
  document.head.appendChild(css);
  const load = src => new Promise((ok, bad) => {
    const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = bad;
    document.head.appendChild(s);
  });
  load("/lib/leaflet.js").then(() => D.offline ? load("/lib/protomaps-leaflet.js") : null).then(() => {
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

window.show = show;
fit(placed.length ? placed.map(g => [g.lat, g.lon]) : D.towns);
overview();
</script>
</body>
</html>
"""
