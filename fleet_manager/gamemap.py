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


# ------------------------------------------------------------------ roads and ferries
# Map file version 907, after the items: u32 node count, then nodes of 0x38 bytes each
#   u64 id, i32 x, y, z (1/256 m) at +0x08, rotation (4 floats, a unit quaternion) at +0x14,
#   u64 backward item at +0x24, u64 forward item at +0x2C
# then u32 count and that many u64 ids, to the end of the file. A road (item type 3) joins the
# two nodes that name it; a junction (type 4, prefab) is drawn as spokes from its spot to its
# nodes; a ferry port (type 19) has its port token at +0x39. Ferry lines: the ports, with the
# way points between them from def/ferry/connection/*.sii (1/256 m).
# Instead of following the item layouts (each a different, versioned size), roads and junctions
# are found by their type number and kept only when nodes name them, which a stray match never is.
ROADS_VERSION = 7
SPOKE_MAX = 60     # junction spokes (to the middle of its road ends) longer than this are left out
OVERLAY_KINDS = {"toll_ico": "toll", "border_ico": "border", "weigh_ico": "weigh", "agri_check": "agri"}
CELL = 8000           # road detail comes in squares of 8 km, so the page draws only those in view
OVER_TOL = 300        # main roads for the zoomed-out map: points within 300 m dropped
MID_TOL = 40          # ... and for half way in
NODE_SIZE = 0x38


def _sector_files(game):
    """(archive, name, bytes) for every map sector file of the game."""
    from .hashfs import HashFS
    mapname = "europe" if game == "ETS2" else "usa"
    for a in _archives(game):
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
                if n.endswith(".base"):
                    b = fs.read(f"map/{mapname}/{n}")
                    if b and len(b) >= 0x20:
                        yield a, n, b


def _is_node(b, r):
    if r < 0x18 or r + NODE_SIZE > len(b):
        return False
    q = struct.unpack_from("<4f", b, r + 0x14)
    return abs(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3] - 1) < 0.01


def node_table(b):
    """(offset of the node count, count) in a sector file, found from its end, or None."""
    L = len(b)
    for vc in range(0, 100000):
        p = L - 4 - 8 * vc
        if p < 0x18:
            break
        if struct.unpack_from("<i", b, p)[0] != vc:
            continue
        k = 0
        while _is_node(b, p - NODE_SIZE * (k + 1)):
            k += 1
        for n in range(k, -1, -1):     # the longest run whose count matches (a shorter
            o = p - NODE_SIZE * n - 4  # match is a number inside the table)
            if o >= 0x14 and struct.unpack_from("<i", b, o)[0] == n:
                return o, n
    return None


def _chains(segs):
    """Join segments (pairs of keys) into lines through the points only two of them share."""
    adj = {}
    for i, (a, b) in enumerate(segs):
        adj.setdefault(a, []).append(i)
        adj.setdefault(b, []).append(i)
    used = [False] * len(segs)

    def walk(n, i):
        line = [n]
        while True:
            used[i] = True
            a, b = segs[i]
            n = b if a == n else a
            line.append(n)
            if len(adj[n]) != 2:
                return line
            nxt = [j for j in adj[n] if not used[j]]
            if not nxt:
                return line
            i = nxt[0]
    out = []
    for n, ids in adj.items():
        if len(ids) != 2:
            for i in ids:
                if not used[i]:
                    out.append(walk(n, i))
    for i in range(len(segs)):            # loops
        if not used[i]:
            out.append(walk(segs[i][0], i))
    return out


def _thin(pts, tol):
    """Douglas-Peucker: drop points closer than tol to the line through their neighbours."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i0, i1 = stack.pop()
        (x0, z0), (x1, z1) = pts[i0], pts[i1]
        dx, dz = x1 - x0, z1 - z0
        L = math.hypot(dx, dz) or 1e-9
        best, bi = -1.0, 0
        for i in range(i0 + 1, i1):
            e = abs((pts[i][0] - x0) * dz - (pts[i][1] - z0) * dx) / L
            if e > best:
                best, bi = e, i
        if best > tol:
            keep[bi] = True
            stack += [(i0, bi), (bi, i1)]
    return [p for p, k in zip(pts, keep) if k]


def _svg_path(lines):
    """Lines of [x, z] -> SVG path text in whole metres, steps relative ("M1 2l3-4 5 6")."""
    out = []
    for ln in lines:
        if len(ln) < 2:
            continue
        x, z = round(ln[0][0]), round(ln[0][1])
        s = [f"M{x} {z}l"]
        steps = []
        for p in ln[1:]:
            nx, nz = round(p[0]), round(p[1])
            if nx != x or nz != z:
                steps.append(f"{nx - x} {nz - z}".replace(" -", "-"))
                x, z = nx, nz
        if steps:
            out.append(s[0] + " ".join(steps).replace(" -", "-"))
    return "".join(out)


def _cells(lines):
    """Lines -> [[x0, z0, x1, z1, svg path], ...]: one per square they (mostly) fall in, with
    the box around what's in it, so the page can show only the squares on screen."""
    groups = {}
    for ln in lines:
        if len(ln) >= 2:
            x, z = ln[len(ln) // 2]
            groups.setdefault((int(x // CELL), int(z // CELL)), []).append(ln)
    out = []
    for key in sorted(groups):
        g = groups[key]
        xs = [p[0] for ln in g for p in ln]
        zs = [p[1] for ln in g for p in ln]
        out.append([math.floor(min(xs)), math.floor(min(zs)), math.ceil(max(xs)), math.ceil(max(zs)),
                    _svg_path(g)])
    return out


def ferry_path(ferries):
    """Ferry lines -> SVG path text, each stretch drawn once: routes that share way points
    (Helsinki and Liepaja to Travemunde) would lie on top of each other and their dashes
    fill each other's gaps, so the line looks solid."""
    seen, lines = set(), []
    for f in ferries:
        cur = []
        for a, b in zip(f, f[1:]):
            a, b = tuple(a), tuple(b)
            if (a, b) in seen or (b, a) in seen or a == b:
                if len(cur) > 1:
                    lines.append(cur)
                cur = []
                continue
            seen.add((a, b))
            cur = cur or [a]
            cur.append(b)
        if len(cur) > 1:
            lines.append(cur)
    return _svg_path(lines)


def _merge(pts, dist):
    """Points closer than dist to one already kept are dropped (a border crossing has an icon
    per lane / direction; a road number repeats along its road)."""
    kept, grid = [], {}
    for p in pts:
        gx, gz = int(p[0] // dist), int(p[1] // dist)
        near = [q for dx in (-1, 0, 1) for dz in (-1, 0, 1) for q in grid.get((gx + dx, gz + dz), ())]
        if any(abs(q[0] - p[0]) < dist and abs(q[1] - p[1]) < dist and q[2:] == p[2:] for q in near):
            continue
        kept.append(p)
        grid.setdefault((gx, gz), []).append(p)
    return kept


def road_number(tok):
    """A road number icon's token -> its text: d_a7 -> A7, fr_e15 -> E15, is80 -> I-80,
    us20 -> US 20, mt200 -> MT 200. None if it doesn't look like one."""
    import re
    m = re.fullmatch(r"(?:[a-z]{1,4}_)?([a-z]{1,3})(\d{1,4}[a-z]?)", tok or "")
    if not m or tok.endswith("_ico"):
        return None
    if "_" in tok:
        return (m.group(1) + m.group(2)).upper()
    pre = {"is": "I-", "us": "US "}.get(m.group(1), m.group(1).upper() + " ")
    return pre + m.group(2).upper()


def _heading(q):
    """A node's rotation (quaternion w, x, y, z) -> the way it faces on the map (x, z)."""
    w, x, y, z = q
    vx, vz = -2 * (x * z + w * y), -(1 - 2 * (x * x + y * y))
    L = math.hypot(vx, vz)
    return (vx / L, vz / L) if L > 1e-6 else None


def _curve(line, pts, heads):
    """A chain of node keys -> points, each road between two nodes drawn as the game does:
    a Hermite curve leaving and arriving along the nodes' headings."""
    out = [pts[line[0]]]
    for a, b in zip(line, line[1:]):
        (ax, az), (bx, bz) = pts[a], pts[b]
        dx, dz = bx - ax, bz - az
        L = math.hypot(dx, dz)
        ha, hb = heads.get(a), heads.get(b)
        n = min(24, int(L / 8))
        if ha and hb and n:
            if ha[0] * dx + ha[1] * dz < 0:
                ha = (-ha[0], -ha[1])
            if hb[0] * dx + hb[1] * dz < 0:
                hb = (-hb[0], -hb[1])
            for i in range(1, n + 1):
                s = i / (n + 1)
                h00, h10, h01, h11 = 2*s**3 - 3*s*s + 1, s**3 - 2*s*s + s, -2*s**3 + 3*s*s, s**3 - s*s
                out.append((h00 * ax + h10 * L * ha[0] + h01 * bx + h11 * L * hb[0],
                            h00 * az + h10 * L * ha[1] + h01 * bz + h11 * L * hb[1]))
        out.append(pts[b])
    return out


def _ferry_defs(game):
    """Ferry port names and connections ([port a, port b, [[x, z] way points]]) from the def files."""
    from .hashfs import HashFS
    import re
    root = _game_root(game)
    archives = [root / "def.scs"] + sorted(root.glob("dlc_*.scs")) if root else []
    ports, conns = set(), {}
    for a in archives:
        try:
            fs = HashFS(a)
        except (OSError, ValueError):
            continue
        with fs:
            try:
                names = fs.listdir("def/ferry")
            except (OSError, ValueError, KeyError):
                continue
            ports |= {n.split(".")[0] for n in names if not n.startswith("/")}
            try:
                files = fs.listdir("def/ferry/connection")
            except (OSError, ValueError, KeyError):
                continue
            for n in files:
                text = (fs.read("def/ferry/connection/" + n) or b"").decode("utf-8", "replace")
                m = re.search(r"ferry_connection\s*:\s*conn\.(\w+)\.(\w+)", text)
                if not m:
                    continue
                pts = {}
                for i, x, z in re.findall(r"connection_positions\[(\d+)\]\s*:\s*\(\s*(-?[\d.]+)\s*,\s*-?[\d.]+\s*,\s*(-?[\d.]+)", text):
                    pts[int(i)] = [float(x) / 256, float(z) / 256]
                pair = tuple(sorted(m.groups()))
                way = [pts[i] for i in sorted(pts)]
                if m.groups() != pair:
                    way.reverse()
                if pair not in conns or len(way) > len(conns[pair]):
                    conns[pair] = way
    return ports, [[a, b, w] for (a, b), w in conns.items()]


def scan_roads(game):
    """{'over': svg path, 'mid': cells, 'main': cells, 'local': cells, 'ferries': [[[x, z], ...]]}
    in game metres. 'main' are the roads the map file marks as such (flag bit), 'local' the
    rest; cells as _cells() makes them. 'over' (zoomed out) and 'mid' (half way in) are the
    main roads with fewer points, bits shorter than the tolerance left out."""
    secs = list(_sector_files(game))
    if not secs:
        raise OSError(f"{storage.GAMES[game]['title']} isn't installed (base_map.scs not found)")
    nodes, links, heads = {}, {}, {}
    for _, _, b in secs:
        nt = node_table(b)
        if not nt:
            continue
        o, cnt = nt
        for i in range(cnt):
            r = o + 4 + NODE_SIZE * i
            uid = struct.unpack_from("<Q", b, r)[0]
            x, _, z = struct.unpack_from("<iii", b, r + 8)
            back, fwd = struct.unpack_from("<QQ", b, r + 0x24)
            nodes[uid] = (x / 256, z / 256)
            heads[uid] = _heading(struct.unpack_from("<4f", b, r + 0x14))
            for it in (back, fwd):
                if it:
                    links.setdefault(it, set()).add(uid)
    ferry_ports, ferry_conns = _ferry_defs(game)
    roads, junctions, port_at, secret = [], [], {}, []
    pats = {t: struct.pack("<I", t) for t in (3, 4, 18, 19)}
    points = {k: [] for k in ("toll", "border", "weigh", "agri")}
    shields = []
    for _, _, b in secs:
        L = len(b)
        for t, pat in pats.items():
            i = b.find(pat, 0x14)
            while i != -1 and i + 0x60 < L:
                if t == 18:
                    if struct.unpack_from("<Q", b, i + 0x41)[0] in nodes:
                        tok = token(struct.unpack_from("<Q", b, i + 0x39)[0])
                        x, _, z = struct.unpack_from("<fff", b, i + 0x0C)
                        kind = OVERLAY_KINDS.get(tok)
                        if kind:
                            points[kind].append([round(x), round(z)])
                        elif road_number(tok):
                            shields.append([round(x), round(z), road_number(tok)])
                elif t == 19:
                    port = token(struct.unpack_from("<Q", b, i + 0x39)[0])
                    if port in ferry_ports and port not in port_at:
                        x, _, z = struct.unpack_from("<fff", b, i + 0x0C)
                        if abs(x) < 1e6 and abs(z) < 1e6:
                            port_at[port] = [x, z]
                else:
                    ns = links.get(struct.unpack_from("<Q", b, i + 4)[0])
                    if ns:
                        if t == 3 and len(ns) == 2:
                            roads.append((*ns, bool(b[i + 0x37] & 2)))
                            if b[i + 0x36] & 1:          # a secret road
                                secret.append(tuple(ns))
                        elif t == 4:
                            x, _, z = struct.unpack_from("<fff", b, i + 0x0C)
                            junctions.append(((x, z), ns))
                i = b.find(pat, i + 1)
    local_node = {}
    for a, c, loc in roads:
        for n in (a, c):
            local_node[n] = local_node.get(n, True) and loc
    segs = {False: [], True: []}
    for a, c, loc in roads:
        segs[loc].append((a, c))
    pts = dict(nodes)
    for k, ((x, z), ns) in enumerate(junctions):
        key = ("j", k)
        # the junction's spot is its origin, often a corner: join its road ends at their middle
        x = sum(nodes[n][0] for n in ns) / len(ns)
        z = sum(nodes[n][1] for n in ns) / len(ns)
        pts[key] = (x, z)
        for n in ns:
            nx, nz = nodes[n]
            if math.hypot(nx - x, nz - z) < SPOKE_MAX:     # a big junction's spot is a corner
                segs[local_node.get(n, True)].append((key, n))
    out = {}
    for loc, name in ((False, "main"), (True, "local")):
        full = [_curve(ln, pts, heads) for ln in _chains(segs[loc])]
        out[name] = _cells([_thin(ln, 1.5) for ln in full])
        if not loc:
            def size(ln):
                return max(abs(p[0] - ln[0][0]) + abs(p[1] - ln[0][1]) for p in ln)
            out["over"] = _svg_path([_thin(ln, OVER_TOL) for ln in full if size(ln) > OVER_TOL])
            out["mid"] = _cells([_thin(ln, MID_TOL) for ln in full if size(ln) > MID_TOL])
    ferries = []
    for a, c, way in ferry_conns:
        if a in port_at and c in port_at:
            ferries.append([[round(v) for v in p] for p in [port_at[a]] + way + [port_at[c]]])
    out["ferries"] = ferries
    for k in points:
        points[k] = _merge(points[k], 300 if k == "border" else 100)
    points["ferry"] = [[round(x), round(z), name] for name, (x, z) in sorted(port_at.items())]
    points["secret"] = []
    for ln in _chains(secret):      # one pin in the middle of each secret stretch
        x, z = nodes[ln[len(ln) // 2]]
        points["secret"].append([round(x), round(z)])
    points["secret"] = _merge(points["secret"], 4000)
    out["points"] = points
    out["shields"] = _merge(shields, 3000)
    out["counts"] = {"nodes": len(nodes), "roads": len(roads), "junctions": len(junctions),
                     "ports": len(port_at)}
    return out


def _roads_file(game):
    return sii.APP_DIR / "cache" / f"game_roads_{game.lower()}.json"


_RMEM = {}


def roads(game, rebuild=False):
    """scan_roads() result, cached like positions(). None when the game files can't be read."""
    key = [ROADS_VERSION] + _key(_archives(game))
    if not rebuild and game in _RMEM and _RMEM[game]["key"] == key:
        return _RMEM[game]
    f = _roads_file(game)
    if not rebuild:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if d.get("key") == key:
                _RMEM[game] = d
                return d
        except (OSError, ValueError):
            pass
    try:
        d = scan_roads(game)
    except OSError:
        return None
    if d["counts"]["roads"] < 100:       # a map file layout we don't know: no roads
        return None
    d["key"] = key
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
    except OSError:
        pass
    _RMEM[game] = d
    return d
