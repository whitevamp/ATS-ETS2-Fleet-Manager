"""Reading and writing SCS .sii save files (ATS / ETS2).

Plain-text saves start with "SiiN". Saves written by the game are usually encrypted ("ScsC")
or binary ("BSII"); those are decoded with ets2-decrypt.exe first. The game also loads a
plain-text game.sii, so edited saves are written back as plain text.
"""

import os
import re
import subprocess
import tempfile
from pathlib import Path

HEADER_RE = re.compile(r"^(\S+) : (\S+) \{$")
TOKEN_SPLIT = re.compile(r"[ ,();]+")
NAMELESS = "_nameless."

APP_DIR = Path(__file__).resolve().parent.parent
DEFAULT_TOOL = APP_DIR / "tools" / "ets2-decrypt.exe"


class Unit:
    """One block of a .sii file: `type : name { key: value ... }`."""

    __slots__ = ("type", "name", "fields")

    def __init__(self, utype, name, fields=None):
        self.type = utype
        self.name = name
        self.fields = fields if fields is not None else []

    def get(self, key, default=None):
        for k, v in self.fields:
            if k == key:
                return v
        return default

    def set(self, key, value):
        for i, (k, _) in enumerate(self.fields):
            if k == key:
                self.fields[i] = (k, value)
                return
        self.fields.append((key, value))

    @staticmethod
    def _is_elem(k, key):
        return k.startswith(key + "[") and k.endswith("]")

    def get_array(self, key):
        return [v for k, v in self.fields if self._is_elem(k, key)]

    def set_array(self, key, values):
        new, pos = [], None
        for k, v in self.fields:
            if k == key or self._is_elem(k, key):
                if pos is None:
                    pos = len(new)
                continue
            new.append((k, v))
        block = [(key, str(len(values)))] + [(f"{key}[{i}]", v) for i, v in enumerate(values)]
        if pos is None:
            pos = len(new)
        new[pos:pos] = block
        self.fields = new

    def lines(self):
        yield f"{self.type} : {self.name} {{"
        for k, v in self.fields:
            yield f" {k}: {v}"
        yield "}"


class SiiDoc:
    """A whole .sii file. Keeps everything outside the units verbatim, so an unedited
    file is written back byte for byte."""

    def __init__(self, text, label="save"):
        self.label = label
        self.eol = "\r\n" if "\r\n" in text[:4096] else "\n"
        if self.eol == "\r\n":
            text = text.replace("\r\n", "\n")
        self.segments = []  # raw str lines or Unit objects
        self.units = {}
        cur = None
        for line in text.split("\n"):
            if cur is None:
                m = HEADER_RE.match(line)
                if m:
                    cur = Unit(m.group(1), m.group(2))
                    if cur.name in self.units:
                        raise ValueError(f"{label}: duplicate unit name {cur.name}")
                    self.units[cur.name] = cur
                    self.segments.append(cur)
                else:
                    self.segments.append(line)
            else:
                if line == "}":
                    cur = None
                    continue
                s = line.strip()
                if not s:
                    continue
                k, sep, v = s.partition(": ")
                if not sep:  # "key:" with an empty value
                    k, v = s.rstrip(":"), ""
                cur.fields.append((k, v))
        if cur is not None:
            raise ValueError(f"{label}: unterminated unit {cur.name}")

    def text(self):
        out = []
        for seg in self.segments:
            if isinstance(seg, Unit):
                out.extend(seg.lines())
            else:
                out.append(seg)
        return self.eol.join(out)

    def __getitem__(self, name):
        return self.units[name]

    def __contains__(self, name):
        return name in self.units

    def add(self, unit):
        """Insert a new unit just before the file's final closing brace."""
        if unit.name in self.units:
            raise ValueError(f"unit {unit.name} already exists")
        self.units[unit.name] = unit
        idx = len(self.segments) - 1
        while idx >= 0 and self.segments[idx] != "}":
            idx -= 1
        if idx < 0:
            idx = len(self.segments)
        self.segments[idx:idx] = [unit, ""]

    def remove(self, name):
        """Delete a unit (and the blank line after it). References to it are the caller's job."""
        unit = self.units.pop(name)
        i = next(i for i, s in enumerate(self.segments) if s is unit)
        end = i + 1 if i + 1 < len(self.segments) and self.segments[i + 1] == "" else i
        del self.segments[i:end + 1]

    def remove_many(self, names):
        """Delete many units in one pass over the file (remove() searches the whole file each
        time - far too slow for thousands of units in a big save)."""
        doomed = {id(self.units.pop(n)) for n in set(names) if n in self.units}
        if not doomed:
            return
        out, skip_blank = [], False
        for s in self.segments:
            if skip_blank:
                skip_blank = False
                if isinstance(s, str) and s == "":
                    continue
            if id(s) in doomed:
                skip_blank = True
                continue
            out.append(s)
        self.segments = out

    def of_type(self, utype):
        return [u for u in self.units.values() if u.type == utype]

    def one(self, utype):
        found = self.of_type(utype)
        if len(found) != 1:
            raise ValueError(f"{self.label}: expected exactly one {utype} unit, found {len(found)}")
        return found[0]

    def refs(self, unit):
        """Names of other units this unit points at."""
        for _, v in unit.fields:
            if v in self.units:
                yield v
            elif " " in v or "(" in v:
                for tok in TOKEN_SPLIT.split(v):
                    if tok in self.units:
                        yield tok


class IdGen:
    """Creates new unique _nameless ids. The id is a 64-bit hex value (originally a memory
    address) printed in 16-bit groups; it only has to be unique inside the file. The game's
    ids are 16-byte aligned (always end in 8), so ours are too, under an unused high prefix."""

    def __init__(self, doc):
        self.used = set(doc.units)
        top = 0
        for n in doc.units:
            if n.startswith(NAMELESS):
                try:
                    top = max(top, int(n.split(".")[1], 16))
                except ValueError:
                    pass
        self.prefix = top + 1
        self.counter = 0

    def new(self):
        while True:
            low = (self.counter << 4) | 0x8
            self.counter += 1
            name = f"{NAMELESS}{self.prefix:x}.{(low >> 16) & 0xFFFF:04x}.{low & 0xFFFF:04x}"
            if self.counter >= 1 << 28:
                self.prefix += 1
                self.counter = 0
            if name not in self.used:
                self.used.add(name)
                return name


def file_signature(path):
    with open(path, "rb") as f:
        return f.read(4)


def read_text(path, tool=None):
    """Return the plain text of a .sii file, decrypting it if needed.
    Returns (text, how) where `how` describes the original format."""
    path = Path(path)
    sig = file_signature(path)
    if sig == b"SiiN":
        src, how = path, "plain text"
        with open(src, "r", encoding="utf-8", errors="surrogateescape", newline="") as f:
            return f.read(), how
    if sig not in (b"ScsC", b"BSII"):
        raise ValueError(f"{path}: unknown file signature {sig!r} (not a SII file?)")
    tool = Path(tool) if tool else DEFAULT_TOOL
    if not tool.is_file():
        raise FileNotFoundError(f"{path.name} is encrypted ({sig.decode()}) but the decrypt tool "
                                f"was not found at {tool}")
    with tempfile.TemporaryDirectory(prefix="fleetmgr_") as work:
        res = subprocess.run([str(tool), "-o", work, str(path)], capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"decrypt tool failed on {path}:\n{res.stdout}{res.stderr}")
        out = Path(work) / (path.stem + ".decoded" + path.suffix)
        with open(out, "r", encoding="utf-8", errors="surrogateescape", newline="") as f:
            return f.read(), f"{sig.decode()} (decrypted)"


def parse(text, label="save"):
    """Parse text and refuse files the parser can't reproduce exactly (whitespace aside)."""
    doc = SiiDoc(text, label)
    normalised = False
    if doc.text() != text:
        def norm(s):
            return [ln.strip() for ln in s.splitlines() if ln.strip()]
        if norm(doc.text()) != norm(text):
            raise RuntimeError(f"{label}: parser round-trip mismatch - refusing to edit this file")
        normalised = True
    return doc, normalised


def write_text_atomic(path, text):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(text)
    os.replace(tmp, path)
