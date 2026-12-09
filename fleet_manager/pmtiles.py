"""Cut a region out of a PMTiles v3 map (https://github.com/protomaps/PMTiles) over HTTP.

The fleet map's offline street map is one .pmtiles file per game (OpenStreetMap data, built by
Protomaps). Their daily world map is ~140 GB, but the format lets a reader fetch only the parts it
needs with HTTP range requests: the directories, then the tiles inside a box up to a zoom level.
This writes those tiles as a small PMTiles file of its own. Pure Python, no extra tools.

Tile ids follow the spec: tiles of all lower zooms first, then a Hilbert curve over the zoom's
2^z x 2^z grid.
"""

import bisect
import gzip
import json
import math
import shutil
import struct
import tempfile
import urllib.request
from pathlib import Path

HEADER_LEN = 127
UA = "ATS-ETS2-Fleet-Manager (offline map extract)"


# ------------------------------------------------------------------ tile ids
def _rotate(n, x, y, rx, ry):
    if ry == 0:
        if rx == 1:
            x, y = n - 1 - x, n - 1 - y
        x, y = y, x
    return x, y


def zxy_to_id(z, x, y):
    acc = (4 ** z - 1) // 3          # tiles in all lower zooms
    n = 1 << z
    d, s = 0, n >> 1
    tx, ty = x, y
    while s > 0:
        rx = 1 if tx & s else 0
        ry = 1 if ty & s else 0
        d += s * s * ((3 * rx) ^ ry)
        tx, ty = _rotate(n, tx, ty, rx, ry)
        s >>= 1
    return acc + d


def lonlat_to_xy(z, lon, lat):
    n = 1 << z
    x = int((lon + 180) / 360 * n)
    lat = max(min(lat, 85.0511), -85.0511)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def wanted_ids(bbox, maxzoom, minzoom=0):
    """Tile ids inside bbox (min_lon, min_lat, max_lon, max_lat) for zooms minzoom..maxzoom."""
    out = set()
    for z in range(minzoom, maxzoom + 1):
        x0, y0 = lonlat_to_xy(z, bbox[0], bbox[3])
        x1, y1 = lonlat_to_xy(z, bbox[2], bbox[1])
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                out.add(zxy_to_id(z, x, y))
    return out


# ------------------------------------------------------------------ format
def _varint(buf, pos):
    shift = result = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def _put_varint(out, v):
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)


def read_header(b):
    if b[:7] != b"PMTiles" or b[7] != 3:
        raise ValueError("not a PMTiles v3 file")
    q = struct.unpack_from("<11Q", b, 8)
    h = dict(zip(("root_off", "root_len", "meta_off", "meta_len", "leaf_off", "leaf_len", "data_off",
                  "data_len", "addressed", "entries", "contents"), q))
    h.update(clustered=b[96], icomp=b[97], tcomp=b[98], ttype=b[99], minzoom=b[100], maxzoom=b[101])
    return h


def _decompress(data, comp):
    return gzip.decompress(data) if comp == 2 else data


def parse_dir(data):
    """[(tile_id, offset, length, run_length)] (run_length 0 = a leaf directory)."""
    n, pos = _varint(data, 0)
    ids, runs, lens, offs = [], [], [], []
    last = 0
    for _ in range(n):
        d, pos = _varint(data, pos)
        last += d
        ids.append(last)
    for _ in range(n):
        v, pos = _varint(data, pos)
        runs.append(v)
    for _ in range(n):
        v, pos = _varint(data, pos)
        lens.append(v)
    for i in range(n):
        v, pos = _varint(data, pos)
        offs.append(offs[i - 1] + lens[i - 1] if v == 0 and i > 0 else v - 1)
    return list(zip(ids, offs, lens, runs))


def build_dir(entries):
    out = bytearray()
    _put_varint(out, len(entries))
    last = 0
    for e in entries:
        _put_varint(out, e[0] - last)
        last = e[0]
    for e in entries:
        _put_varint(out, e[3])
    for e in entries:
        _put_varint(out, e[2])
    for i, e in enumerate(entries):
        if i > 0 and e[1] == entries[i - 1][1] + entries[i - 1][2]:
            _put_varint(out, 0)
        else:
            _put_varint(out, e[1] + 1)
    return bytes(out)


# ------------------------------------------------------------------ reading over HTTP
class Remote:
    def __init__(self, url):
        self.url = url
        self.fetched = 0

    def get(self, off, length):
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={off}-{off + length - 1}",
                                                        "User-Agent": UA})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
                if r.status != 206 or len(data) != length:
                    raise OSError(f"range request gave {r.status}, {len(data)} of {length} bytes")
                self.fetched += length
                return data
            except OSError:
                if attempt == 3:
                    raise


def plan(url, bbox, maxzoom):
    """Read the source's directories. Returns (remote, header, metadata bytes,
    {tile_id: (offset, length)}) for the tiles inside the box."""
    return plan_ids(url, wanted_ids(bbox, maxzoom))


def plan_ids(url, want):
    """plan() for any set of tile ids (e.g. several small boxes, some zooms only)."""
    src = Remote(url)
    head = src.get(0, 16384)
    h = read_header(head)
    order = sorted(want)
    top = order[-1]
    found = {}

    def walk(entries):
        for i, (tid, off, ln, run) in enumerate(entries):
            nxt = entries[i + 1][0] if i + 1 < len(entries) else None
            if tid > top:
                break
            if run == 0:   # leaf directory covering ids tid .. next entry's id
                if nxt is None or _near(order, tid, nxt):
                    walk(parse_dir(_decompress(src.get(h["leaf_off"] + off, ln), h["icomp"])))
            else:
                for t in range(tid, tid + run):
                    if t in want:
                        found[t] = (off, ln)

    root = head[h["root_off"]:h["root_off"] + h["root_len"]]
    walk(parse_dir(_decompress(root, h["icomp"])))
    meta = src.get(h["meta_off"], h["meta_len"]) if h["meta_len"] else b""
    return src, h, meta, found


def _near(order, lo, hi):
    """Is any wanted id (sorted list) in [lo, hi)? Decides which leaf directories to read."""
    i = bisect.bisect_left(order, lo)
    return i < len(order) and order[i] < hi


def write(path, src, h, meta, found, bbox, maxzoom, progress=None, minzoom=0):
    """Download the found tiles and write a PMTiles file. Returns bytes downloaded."""
    # unique contents in source order, fetched in merged ranges
    uniq = sorted(set(found.values()))
    chunks, cur = [], None
    for off, ln in uniq:
        if cur and off <= cur[1] + 65536 and off + ln - cur[0] <= 8 << 20:
            cur[1] = max(cur[1], off + ln)
            cur[2].append((off, ln))
        else:
            cur = [off, off + ln, [(off, ln)]]
            chunks.append(cur)
    with tempfile.TemporaryFile(dir=Path(path).parent) as data:   # on disk: these can be ~1 GB
        new_off = {}
        total = sum(c[1] - c[0] for c in chunks)
        done = 0
        for a, b, items in chunks:
            blob = src.get(h["data_off"] + a, b - a)
            for off, ln in items:
                new_off[(off, ln)] = data.tell()
                data.write(blob[off - a:off - a + ln])
            done += b - a
            if progress:
                progress(done, total)
        tiles_len = data.tell()

        # directory: one entry per tile, runs merged where the next id has the same content
        entries = []
        for tid in sorted(found):
            o = new_off[found[tid]]
            ln = found[tid][1]
            if entries and entries[-1][0] + entries[-1][3] == tid and entries[-1][1] == o:
                e = entries[-1]
                entries[-1] = (e[0], e[1], e[2], e[3] + 1)
            else:
                entries.append((tid, o, ln, 1))
        root, leaves = _dirs(entries)
        meta_c = meta if meta else gzip.compress(json.dumps({}).encode())

        root_off = HEADER_LEN
        meta_off = root_off + len(root)
        leaf_off = meta_off + len(meta_c)
        data_off = leaf_off + len(leaves)
        cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
        head = bytearray(b"PMTiles\x03")
        head += struct.pack("<11Q", root_off, len(root), meta_off, len(meta_c), leaf_off, len(leaves),
                            data_off, tiles_len, len(found), len(entries), len(new_off))
        head += bytes([1, 2, h["tcomp"], h["ttype"], minzoom, maxzoom])
        head += struct.pack("<4i", *(round(v * 1e7) for v in bbox))
        head += bytes([max(minzoom, min(maxzoom, 4))])
        head += struct.pack("<2i", round(cx * 1e7), round(cy * 1e7))
        assert len(head) == HEADER_LEN
        with open(path, "wb") as fh:
            fh.write(head)
            fh.write(root)
            fh.write(meta_c)
            fh.write(leaves)
            data.seek(0)
            shutil.copyfileobj(data, fh, 4 << 20)
    return total


def _dirs(entries):
    """(root, leaves) gzip-compressed; leaves only when the root would not fit the first 16 KB."""
    root = gzip.compress(build_dir(entries))
    if HEADER_LEN + len(root) <= 16384:
        return root, b""
    size = 4096
    while True:
        leaves, pointers = bytearray(), []
        for i in range(0, len(entries), size):
            part = gzip.compress(build_dir(entries[i:i + size]))
            pointers.append((entries[i][0], len(leaves), len(part), 0))
            leaves += part
        root = gzip.compress(build_dir(pointers))
        if HEADER_LEN + len(root) <= 16384:
            return root, bytes(leaves)
        size *= 2
