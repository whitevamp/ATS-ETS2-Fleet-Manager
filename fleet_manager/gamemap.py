"""The game's own map positions, for the fleet map's Game map mode.

Positions: every city (and company depot) read from the installed game's map sectors,
map/<europe|usa>/sec+XXXX+YYYY.base in base_map.scs and the map DLC archives. Instead of reading
every kind of map item (about 40, versioned), the two needed are found by their type number and
checked by decoding the name tokens they carry, which must be a city / company the game knows.
Map file version 907 (game 1.62):
  every item: u32 type, u64 id, f32 x, y, z (its spot) ..., flags at +0x34
  type 12 city:    city token +0x39, area width / height (f32) +0x41 / +0x45; the city's spot is
                   the middle of its largest area (big cities have many)
  type 6 company:  city token +0x39, company token +0x49
The layout is learned from ts-map by Dario Wouters (MIT, github.com/dariowouters/ts-map), which
supports up to game 1.59; the company tokens swapped places since. About 1.3 s per game; the
result is cached in cache/game_map_<game>.json until the game's map archives change.

Outlines: the fleet map's real-world country / state outlines are "rubber-sheeted" onto the
game's layout: the cities found both in the game and in the real-world town list are pins; the
plane is cut into triangles between them (Delaunay) and each triangle is stretched on its own,
so every city lands exactly on its game spot and the coasts and borders between follow. Beyond
the outermost cities a frame of anchor points, placed by the best single stretch (affine),
lets the warp fade into that stretch instead of flinging far coasts away.
"""
import json
import math
import struct
from pathlib import Path

from . import sii, storage

_L = "\0" + "0123456789abcdefghijklmnopqrstuvwxyz_"
CACHE_VERSION = 1


def token(v):
    """An SCS token (a name of up to 12 letters packed in base 38) -> text."""
    s = ""
    while v:
        v, r = divmod(v, 38)
        s += _L[r]
    return s


def _game_root(game):
    from .mods import _libraries
    title = storage.GAMES[game]["title"]
    for lib in _libraries():
        d = lib / "steamapps" / "common" / title
        if (d / "base_map.scs").is_file():
            return d
    return None


def _archives(game):
    root = _game_root(game)
    return [root / "base_map.scs"] + sorted(root.glob("dlc_*.scs")) if root else []


def _key(archives):
    """What the cache was made from: each archive's name, size and date."""
    out = []
    for a in archives:
        try:
            st = a.stat()
            out.append([a.name, st.st_size, int(st.st_mtime)])
        except OSError:
            pass
    return out


def scan(game):
    """Read the positions from the game files: {'versions', 'cities': {token: [x, z]},
    'companies': {'<company>.<city>': [[x, z], ...]}}. Raises OSError without the game."""
    from .hashfs import HashFS
    from .savegame import part_info
    known_cities = part_info(game).get("_cities", {})
    known_comps = part_info(game).get("_companies", {})
    mapname = "europe" if game == "ETS2" else "usa"
    archives = _archives(game)
    if not archives:
        raise OSError(f"{storage.GAMES[game]['title']} isn't installed (base_map.scs not found)")
    areas, comps, versions = {}, {}, set()
    c_pat, k_pat = struct.pack("<I", 12), struct.pack("<I", 6)
    for a in archives:
        try:
            fs = HashFS(a)
        except (OSError, ValueError):
            continue
        with fs:
            try:
                names = fs.listdir(f"map/{mapname}")
            except (OSError, ValueError, KeyError):
                continue
            for n in names:
                if not n.endswith(".base"):
                    continue
                b = fs.read(f"map/{mapname}/{n}")
                if not b or len(b) < 0x20:
                    continue
                versions.add(struct.unpack_from("<i", b, 0)[0])
                i = b.find(c_pat, 0x14)
                while i != -1 and i + 0x50 < len(b):
                    name = token(struct.unpack_from("<Q", b, i + 0x39)[0])
                    if name in known_cities:
                        x, _, z = struct.unpack_from("<fff", b, i + 0x0C)
                        w, h = struct.unpack_from("<ff", b, i + 0x41)
                        if abs(x) < 1e6 and abs(z) < 1e6 and 0 < w < 1e5 and 0 < h < 1e5:
                            best = areas.get(name)
                            if best is None or w * h > best[2]:
                                areas[name] = (x + w / 2, z + h / 2, w * h)
                    i = b.find(c_pat, i + 1)
                i = b.find(k_pat, 0x14)
                while i != -1 and i + 0x58 < len(b):
                    ci = token(struct.unpack_from("<Q", b, i + 0x39)[0])
                    if ci in known_cities:
                        co = token(struct.unpack_from("<Q", b, i + 0x49)[0])
                        if co in known_comps:
                            x, _, z = struct.unpack_from("<fff", b, i + 0x0C)
                            if abs(x) < 1e6 and abs(z) < 1e6:
                                comps.setdefault(f"{co}.{ci}", []).append([round(x, 1), round(z, 1)])
                    i = b.find(k_pat, i + 1)
    return {"versions": sorted(versions),
            "cities": {k: [round(v[0], 1), round(v[1], 1)] for k, v in areas.items()},
            "companies": comps}


def _cache_file(game):
    return sii.APP_DIR / "cache" / f"game_map_{game.lower()}.json"


_MEM = {}


def positions(game, rebuild=False):
    """scan() result plus the warped outlines, cached until the game's map archives change.
    None when the game files can't be read (the fleet map then has no Game map mode)."""
    archives = _archives(game)
    key = [CACHE_VERSION] + _key(archives)
    if not rebuild and game in _MEM and _MEM[game]["key"] == key:
        return _MEM[game]
    f = _cache_file(game)
    if not rebuild:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if d.get("key") == key:
                _MEM[game] = d
                return d
        except (OSError, ValueError):
            pass
    try:
        d = scan(game)
    except OSError:
        return None
    if len(d["cities"]) < 10:          # a map file layout we don't know: no Game map
        return None
    d["key"] = key
    d.update(_warp_outlines(game, d["cities"]))
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
    except OSError:
        pass
    _MEM[game] = d
    return d


# ------------------------------------------------------------------ rubber sheet
def _plane(lat0):
    """Real (lat, lon) -> km on a flat local map."""
    k = math.cos(math.radians(lat0))
    return lambda lat, lon: (lon * 111.32 * k, -lat * 110.57)   # y down, like the game's z


def _affine(src, dst):
    """Least-squares (a, b, c, d, e, f): x' = a x + b y + c, y' = d x + e y + f."""
    def solve(vals):
        M = [[0.0] * 3 for _ in range(3)]
        v = [0.0] * 3
        for (x, y), t in zip(src, vals):
            r = (x, y, 1.0)
            for i in range(3):
                v[i] += r[i] * t
                for j in range(3):
                    M[i][j] += r[i] * r[j]
        for i in range(3):
            p = max(range(i, 3), key=lambda r: abs(M[r][i]))
            M[i], M[p], v[i], v[p] = M[p], M[i], v[p], v[i]
            for r in range(3):
                if r != i and M[i][i]:
                    f = M[r][i] / M[i][i]
                    M[r] = [a - f * b for a, b in zip(M[r], M[i])]
                    v[r] -= f * v[i]
        return [v[i] / M[i][i] for i in range(3)]
    return solve([p[0] for p in dst]) + solve([p[1] for p in dst])


def _delaunay(pts):
    """Bowyer-Watson: triangles (i, j, k) over pts (a few hundred: plain is fast enough)."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    d = max(max(xs) - min(xs), max(ys) - min(ys)) * 20 + 1
    P = list(pts) + [(mx - d, my - d), (mx + d, my - d), (mx, my + d)]
    n = len(pts)
    tris = [(n, n + 1, n + 2)]

    def circ(t):
        (ax, ay), (bx, by), (cx, cy) = P[t[0]], P[t[1]], P[t[2]]
        D = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
        if abs(D) < 1e-12:
            return (0.0, 0.0, float("inf"))
        ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / D
        uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / D
        return (ux, uy, (ax - ux) ** 2 + (ay - uy) ** 2)
    cc = {tris[0]: circ(tris[0])}
    for i in range(n):
        x, y = P[i]
        bad = [t for t in tris if (x - cc[t][0]) ** 2 + (y - cc[t][1]) ** 2 < cc[t][2]]
        edges = {}
        for t in bad:
            for e in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                k = tuple(sorted(e))
                edges[k] = edges.get(k, 0) + 1
        bad_set = set(bad)
        tris = [t for t in tris if t not in bad_set]
        for t in bad:
            cc.pop(t, None)
        for (a, b), c in edges.items():
            if c == 1:
                t = (a, b, i)
                tris.append(t)
                cc[t] = circ(t)
    return [t for t in tris if max(t) < n]


class RubberSheet:
    """Maps real (lat, lon) to game (x, z): exact at the pins, smooth in between."""

    def __init__(self, real, game):
        """real: {city: (lat, lon)}, game: {city: (x, z)}; the cities in both are the pins."""
        both = sorted(c for c in game if c in real)
        lat0 = sum(real[c][0] for c in both) / len(both)
        self.plane = _plane(lat0)
        src = [self.plane(*real[c]) for c in both]
        dst = [tuple(game[c]) for c in both]
        self.aff = _affine(src, dst)
        # a frame of anchors well outside, placed by the single best stretch
        xs, ys = [p[0] for p in src], [p[1] for p in src]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        w, h = x1 - x0, y1 - y0
        frame = []
        for f in (0.0, 0.25, 0.5, 0.75):
            frame += [(x0 - w + 3 * w * f, y0 - h), (x1 + w, y0 - h + 3 * h * f),
                      (x1 + w - 3 * w * f, y1 + h), (x0 - w, y1 + h - 3 * h * f)]
        src += frame
        dst += [self._aff(p) for p in frame]
        self.src, self.dst = src, dst
        self.tris = _delaunay(src)
        # grid index: cell -> triangles touching it
        self.cell = max(w, h) / 40 or 1.0
        self.grid = {}
        for t in self.tris:
            tx = [src[i][0] for i in t]
            ty = [src[i][1] for i in t]
            for gx in range(int(min(tx) // self.cell), int(max(tx) // self.cell) + 1):
                for gy in range(int(min(ty) // self.cell), int(max(ty) // self.cell) + 1):
                    self.grid.setdefault((gx, gy), []).append(t)

    def _aff(self, p):
        a = self.aff
        return (a[0] * p[0] + a[1] * p[1] + a[2], a[3] * p[0] + a[4] * p[1] + a[5])

    def __call__(self, lat, lon):
        p = self.plane(lat, lon)
        for t in self.grid.get((int(p[0] // self.cell), int(p[1] // self.cell)), ()):
            (ax, ay), (bx, by), (cx, cy) = (self.src[i] for i in t)
            det = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if not det:
                continue
            l1 = ((by - cy) * (p[0] - cx) + (cx - bx) * (p[1] - cy)) / det
            l2 = ((cy - ay) * (p[0] - cx) + (ax - cx) * (p[1] - cy)) / det
            l3 = 1 - l1 - l2
            if l1 >= -1e-9 and l2 >= -1e-9 and l3 >= -1e-9:
                (gx1, gz1), (gx2, gz2), (gx3, gz3) = (self.dst[i] for i in t)
                return (l1 * gx1 + l2 * gx2 + l3 * gx3, l1 * gz1 + l2 * gz2 + l3 * gz3)
        return self._aff(p)          # beyond the frame: the single stretch


def _warp_outlines(game, cities):
    """The real-world outlines (fleetmap's map data) on the game's layout, as game (x, z)."""
    from .fleetmap import map_data
    m = map_data(game)
    if not m["cities"]:
        return {"land": [], "lines": []}
    rs = RubberSheet(m["cities"], cities)

    def ring(r):   # map data points are [lon, lat]
        return [[round(c, 1) for c in rs(p[1], p[0])] for p in r]
    return {"land": [ring(r) for r in m["land"]], "lines": [ring(r) for r in m["lines"]]}
