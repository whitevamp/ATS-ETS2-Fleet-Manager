"""Read files out of an SCS HashFS v2 archive (.scs) by path - no file list needed.

The game's locale.scs has no top-level file list, so the usual extractors give up on it, but
every file and folder is stored under CityHash64(path), so a known path can be looked up
directly, and folders carry their own listings.

    from fleet_manager.hashfs import HashFS   # CityHash 1.0.3, as SCS uses
    with HashFS(r"...\\locale.scs") as fs:
        fs.listdir("locale/en_us")      # names in that folder ("/x" = a subfolder)
        fs.read("locale/en_us/local.sii")

Format (version 2, hash "CITY"): header, then a zlib entry table of 16-byte entries
(uint64 hash, uint32 metadata index, uint16 metadata count, uint16 flags; flags & 1 = folder),
and a zlib metadata table of uint32 words: per entry a word (type << 24 | index), and for
plain files / folders 4 words at index: (packed size | method << 28, size, 0, offset / 16).

Version 1 (older mods): header magic, version, salt, "CITY", entry count, table offset; then
32-byte entries (uint64 hash, uint64 offset, uint32 flags, crc, size, packed size); flags & 2 =
zlib. Same path hashes.
"""

import struct
import zlib

M64 = (1 << 64) - 1
K0, K1, K2 = 0xc3a5c85c97cb3127, 0xb492b66fbe98f273, 0x9ae16a3b2f90404f
KMUL = 0x9ddfea08eb382d69


# ------------------------------------------------------------------- CityHash64 (v1.0.3)
# SCS hashes paths with the original CityHash 1.0 (the 1.1 formulas give different hashes).
K3 = 0xc949d7c7509e6557


def _f64(s, i):
    return struct.unpack_from("<Q", s, i)[0]


def _f32(s, i):
    return struct.unpack_from("<I", s, i)[0]


def _rot(v, s):
    return v if s == 0 else ((v >> s) | (v << (64 - s))) & M64


def _smix(v):
    return v ^ (v >> 47)


def _h16(u, v):
    a = ((u ^ v) * KMUL) & M64
    a ^= a >> 47
    b = ((v ^ a) * KMUL) & M64
    b ^= b >> 47
    return (b * KMUL) & M64


def _len0to16(s):
    n = len(s)
    if n > 8:
        a, b = _f64(s, 0), _f64(s, n - 8)
        return _h16(a, _rot((b + n) & M64, n)) ^ b
    if n >= 4:
        return _h16((n + (_f32(s, 0) << 3)) & M64, _f32(s, n - 4))
    if n > 0:
        y = s[0] + (s[n >> 1] << 8)
        z = n + (s[n - 1] << 2)
        return (_smix((y * K2 ^ z * K3) & M64) * K2) & M64
    return K2


def _len17to32(s):
    n = len(s)
    a = (_f64(s, 0) * K1) & M64
    b = _f64(s, 8)
    c = (_f64(s, n - 8) * K2) & M64
    d = (_f64(s, n - 16) * K0) & M64
    return _h16((_rot((a - b) & M64, 43) + _rot(c, 30) + d) & M64,
                (a + _rot(b ^ K3, 20) - c + n) & M64)


def _wh32(w, x, y, z, a, b):
    a = (a + w) & M64
    b = _rot((b + a + z) & M64, 21)
    c = a
    a = (a + x + y) & M64
    b = (b + _rot(a, 44)) & M64
    return (a + z) & M64, (b + c) & M64


def _wh32s(s, i, a, b):
    return _wh32(_f64(s, i), _f64(s, i + 8), _f64(s, i + 16), _f64(s, i + 24), a, b)


def _len33to64(s):
    n = len(s)
    z = _f64(s, 24)
    a = (_f64(s, 0) + (n + _f64(s, n - 16)) * K0) & M64
    b = _rot((a + z) & M64, 52)
    c = _rot(a, 37)
    a = (a + _f64(s, 8)) & M64
    c = (c + _rot(a, 7)) & M64
    a = (a + _f64(s, 16)) & M64
    vf = (a + z) & M64
    vs = (b + _rot(a, 31) + c) & M64
    a = (_f64(s, 16) + _f64(s, n - 32)) & M64
    z = _f64(s, n - 8)
    b = _rot((a + z) & M64, 52)
    c = _rot(a, 37)
    a = (a + _f64(s, n - 24)) & M64
    c = (c + _rot(a, 7)) & M64
    a = (a + _f64(s, n - 16)) & M64
    wf = (a + z) & M64
    ws = (b + _rot(a, 31) + c) & M64
    r = _smix(((vf + ws) * K2 + (wf + vs) * K0) & M64)
    return (_smix((r * K0 + vs) & M64) * K2) & M64


def cityhash64(data: bytes) -> int:
    s = data
    n = len(s)
    if n <= 16:
        return _len0to16(s)
    if n <= 32:
        return _len17to32(s)
    if n <= 64:
        return _len33to64(s)
    x = _f64(s, 0)
    y = _f64(s, n - 16) ^ K1
    z = _f64(s, n - 56) ^ K0
    v = _wh32s(s, n - 64, n, y)
    w = _wh32s(s, n - 32, (n * K1) & M64, K0)
    z = (z + _smix(v[1]) * K1) & M64
    x = (_rot((z + x) & M64, 39) * K1) & M64
    y = (_rot(y, 33) * K1) & M64
    left = (n - 1) & ~63
    i = 0
    while True:
        x = (_rot((x + y + v[0] + _f64(s, i + 16)) & M64, 37) * K1) & M64
        y = (_rot((y + v[1] + _f64(s, i + 48)) & M64, 42) * K1) & M64
        x ^= w[1]
        y ^= v[0]
        z = _rot(z ^ w[0], 33)
        v = _wh32s(s, i, (v[1] * K1) & M64, (x + w[0]) & M64)
        w = _wh32s(s, i + 32, (z + w[1]) & M64, y)
        z, x = x, z
        i += 64
        left -= 64
        if left == 0:
            break
    return _h16((_h16(v[0], w[0]) + _smix(y) * K1 + z) & M64, (_h16(v[1], w[1]) + x) & M64)


def path_hash(path: str) -> int:
    """SCS hashes the path without the leading slash, lower case ('' = the root)."""
    return cityhash64(path.strip("/").lower().encode("utf-8"))


# ------------------------------------------------------------------- the archive
class HashFS:
    def __init__(self, path):
        self.f = open(path, "rb")
        head = self.f.read(64)
        self.v1 = None
        magic, ver, _salt, method = struct.unpack_from("<4sHH4s", head)
        if magic == b"SCS#" and ver == 1 and method == b"CITY":
            n, start = struct.unpack_from("<II", head, 12)
            self.f.seek(start)
            table = self.f.read(n * 32)
            self.v1 = {}
            for i in range(n):
                h, off, flags, _crc, size, zsize = struct.unpack_from("<QQIIII", table, i * 32)
                self.v1[h] = (off, flags, size, zsize)
            self.entries = self.v1
            return
        (magic, ver, _salt, method, n, etl, _nmeta, mtl, ets, mts) = struct.unpack_from("<4sHH4sIIIIQQ", head)
        if magic != b"SCS#" or ver != 2 or method != b"CITY":
            raise ValueError(f"{path}: not a HashFS v1/v2 CityHash archive ({magic} v{ver} {method})")
        self.f.seek(ets)
        et = zlib.decompress(self.f.read(etl))
        self.f.seek(mts)
        self.meta = zlib.decompress(self.f.read(mtl))
        self.entries = {}
        for i in range(n):
            h, mi, mc, flags = struct.unpack_from("<QIHH", et, i * 16)
            self.entries[h] = (mi, mc, flags)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.f.close()

    def _word(self, i):
        return struct.unpack_from("<I", self.meta, i * 4)[0]

    def _raw(self, h):
        if self.v1 is not None:
            off, flags, size, zsize = self.v1[h]
            self.f.seek(off)
            data = self.f.read(zsize)
            if flags & 2:
                data = zlib.decompress(data)
            return data, bool(flags & 1)
        mi, mc, flags = self.entries[h]
        for k in range(mc):
            head = self._word(mi + k)
            kind, idx = head >> 24, head & 0xFFFFFF
            if kind in (0x80, 0x81):  # plain file / folder listing
                packed, size, _, block = (self._word(idx + j) for j in range(4))
                method = packed >> 28
                packed &= 0x0FFFFFFF
                size &= 0x0FFFFFFF
                self.f.seek(block * 16)
                data = self.f.read(packed)
                if method == 1:
                    data = zlib.decompress(data)
                elif method != 0:
                    raise ValueError(f"unknown compression {method}")
                return data, bool(flags & 1)
        raise ValueError("no plain data for this entry")

    def exists(self, path):
        return path_hash(path) in self.entries

    def read(self, path):
        return self._raw(path_hash(path))[0]

    def listdir(self, path):
        data, is_dir = self._raw(path_hash(path))
        if not is_dir:
            raise NotADirectoryError(path)
        if self.v1 is not None:  # v1 folders: one name per line ("*" prefix = subfolder)
            return ["/" + x[1:] if x.startswith("*") else x
                    for x in data.decode("utf-8", "replace").splitlines() if x]
        count = struct.unpack_from("<I", data, 0)[0]
        lens = data[4:4 + count]
        out, pos = [], 4 + count
        for ln in lens:
            out.append(data[pos:pos + ln].decode("utf-8", "replace"))
            pos += ln
        return out
