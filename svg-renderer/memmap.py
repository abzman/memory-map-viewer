#!/usr/bin/env python3
"""memmap.py - draw vector memory maps and I/O port maps in the style of
late-1970s computer technical manuals.

    memmap.py sorcerer.yaml                    one SVG per figure
    memmap.py sorcerer.yaml -f svg,pdf,png     other formats too
    memmap.py sorcerer.yaml --check            validate only
    memmap.py sorcerer.yaml --to-json          print the same file as JSON

Input is YAML (needs PyYAML) or JSON (standard library only).
docs/format.md describes the format.
"""
import argparse
import difflib
import glob
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

# Helvetica advance widths for characters 32-126, in 1/1000 em.
W_BOLD = [int(n) for n in """278 333 474 556 556 889 722 238 333 333 389 584 278
333 278 278 556 556 556 556 556 556 556 556 556 556 333 333 584 584 584 611 975
722 722 722 722 667 611 778 722 278 556 722 611 833 722 778 667 778 722 667 611
722 667 944 667 667 611 333 278 333 584 556 333 556 611 556 611 556 333 611 611
278 278 556 278 889 611 611 611 611 389 556 333 611 556 778 556 556 500 389 280
389 584""".split()]
W_REG = [int(n) for n in """278 278 355 556 556 889 667 191 333 333 389 584 278
333 278 278 556 556 556 556 556 556 556 556 556 556 278 278 584 584 584 556 1015
667 667 722 722 667 611 778 722 278 500 667 556 833 722 778 667 778 722 667 611
722 667 944 667 667 611 278 278 278 469 556 333 556 556 500 556 556 278 556 556
222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500 334 260
334 584""".split()]

SPACES = {                      # address bits, number base, default layout
    "memory": (16, 16, "scale"),
    "ports": (8, 16, "even"),
    "bits": (3, 10, "even"),
}

FIGURE_KEYS = {"id", "title", "space", "address_bits", "range", "height",
               "columns", "groups", "style", "spacing", "description"}
COLUMN_KEYS = {"id", "heading", "footer", "space", "address_bits", "range",
               "layout", "blocks", "gaps", "gap_label", "addresses", "zoom",
               "inset_in", "top", "below", "width", "row_height", "align", "cells",
               "notes", "notes_side", "note_width",
               # used by memmap_html.py only
               "name", "description", "option", "bank", "same_at"}
BLOCK_KEYS = {"range", "start", "end", "size", "label", "read", "write",
              "cells", "style", "fill", "note", "to", "arrow", "repeat",
              "height", "description"}
ADDR_KEYS = {"style", "step", "offset", "prefix", "suffix"}
ZOOM_KEYS = {"of", "connector", "offset"}
STYLE_KEYS = {"font", "ink", "paper", "stroke", "label_size", "address_size"}


class MapError(Exception):
    pass


# ------------------------------------------------------------------ input

def load(path):
    text = Path(path).read_text(encoding="utf-8")
    if Path(path).suffix.lower() == ".json":
        doc = json.loads(text)
    else:
        try:
            import yaml
        except ImportError:
            raise MapError("YAML input needs PyYAML (pip install pyyaml); "
                           "JSON input works without it")

        # Keep every plain scalar as text. Otherwise YAML reads 1000 as a
        # decimal number, 0100 as octal and 1E00 as text: all bad for hex.
        class TextLoader(yaml.SafeLoader):
            pass
        TextLoader.yaml_implicit_resolvers = {
            "<": [("tag:yaml.org,2002:merge", re.compile(r"^<<$"))],
            **{c: [("tag:yaml.org,2002:null", re.compile(r"^(~|null)$"))]
               for c in "~n"}}
        try:
            doc = yaml.load(text, Loader=TextLoader)
        except yaml.YAMLError as e:
            raise MapError(f"not valid YAML: {e}")
    if not isinstance(doc, dict):
        raise MapError("the file must contain a mapping at the top level")
    # keys starting with x- are free for the author (YAML anchors, comments)
    doc = {k: v for k, v in doc.items() if not k.startswith("x-")}
    if "figures" in doc:
        extra = set(doc) - {"figures", "machine", "sources"}
        if extra:
            raise MapError(f"unknown top-level key: {sorted(extra)[0]}")
        return as_list(doc["figures"]), doc
    fig = {k: v for k, v in doc.items() if k not in ("machine", "sources")}
    return [fig], {**{k: doc[k] for k in ("machine", "sources")
                      if k in doc}, "figures": [fig]}


def as_list(v):
    return [] if v is None else v if isinstance(v, list) else [v]


def check_keys(d, allowed, where):
    if not isinstance(d, dict):
        raise MapError(f"{where}: expected a mapping, got {d!r}")
    for k in d:
        if k not in allowed:
            near = difflib.get_close_matches(k, allowed, 1)
            hint = f" (did you mean '{near[0]}'?)" if near else ""
            raise MapError(f"{where}: unknown key '{k}'{hint}")


def choice(v, options, where):
    if v not in options:
        raise MapError(f"{where}: '{v}' is not one of {', '.join(options)}")
    return v


def number(v, where):
    try:
        return float(v)
    except (TypeError, ValueError):
        raise MapError(f"{where}: '{v}' is not a number")


def parse_addr(v, base, where):
    """E000, $E000, 0xE000 and E000H all mean the same address."""
    if not isinstance(v, str):
        raise MapError(f"{where}: write addresses as text, e.g. \"{v}\" "
                       "(a bare JSON number would be read as decimal)")
    s = v.strip().replace("_", "")
    sign = -1 if s.startswith("-") else 1
    s = s.lstrip("+-")
    if base == 16:
        s = re.sub(r"^(\$|0[xX])", "", s)
        s = re.sub(r"[hH]$", "", s)
    try:
        if not re.fullmatch(r"[0-9A-Fa-f]+", s):
            raise ValueError
        return sign * int(s, base)
    except ValueError:
        raise MapError(f"{where}: '{v}' is not a valid address")


def parse_size(v, where):
    """4K, 1M, 112 (decimal) or 0x70."""
    m = re.fullmatch(r"\s*(?:(0[xX][0-9A-Fa-f]+)|(\d+)\s*([KkMm]?)[Bb]?)\s*",
                     str(v))
    if not m:
        raise MapError(f"{where}: '{v}' is not a valid size")
    if m[1]:
        n = int(m[1], 16)
    else:
        n = int(m[2]) * {"": 1, "k": 1 << 10, "m": 1 << 20}[m[3].lower()]
    if n <= 0:
        raise MapError(f"{where}: size must be more than zero")
    return n


def parse_range(v, base, where):
    if not isinstance(v, str):
        parse_addr(v, base, where)
    parts = re.split(r"\s*(?:-|\.\.|\u2013)\s*", v.strip())
    if len(parts) > 2:
        raise MapError(f"{where}: '{v}' is not a valid range")
    ends = [parse_addr(p, base, where) for p in parts]
    lo, hi = ends[0], ends[-1]
    if lo > hi:
        if base == 10:                       # bit ranges are written 7-4
            lo, hi = hi, lo
        else:
            raise MapError(f"{where}: range '{v}' runs backwards")
    return lo, hi


# --------------------------------------------------------------- text help

def text_w(s, size, bold=True):
    table = W_BOLD if bold else W_REG
    return sum(table[ord(c) - 32] if 32 <= ord(c) < 127 else 600
               for c in s) * size / 1000


def wrap(s, width, size, bold=True):
    out = []
    for para in str(s).split("\n"):
        line = ""
        for word in para.split():
            trial = f"{line} {word}".strip()
            if line and text_w(trial, size, bold) > width:
                out.append(line)
                line = word
            else:
                line = trial
        out.append(line)
    return out


def wrap_even(s, width, size):
    """Wrap to the same number of lines as wrap(), but of similar length."""
    out = []
    for para in str(s).split("\n"):
        lines = wrap(para, width, size)
        w = width
        while len(lines) > 1 and w > 10:
            w -= 4
            trial = wrap(para, w, size)
            if (len(trial) > len(lines)
                    or max(text_w(t, size) for t in trial) > width):
                break
            lines = trial
        out += lines
    return out


def longest_word(s, size):
    return max([text_w(w, size) for w in str(s).split()] or [0])


def spread(items, lo, hi):
    """items: (wanted centre, height, position to sort by). Return centres that do not overlap,
    each as near its wanted position as the crowding allows."""
    order = sorted(range(len(items)), key=lambda i: items[i][2])
    clusters = []                 # [members, total height, centre]
    for i in order:
        cur = [[i], items[i][1], items[i][0]]
        while clusters and (clusters[-1][2] + clusters[-1][1] / 2
                            > cur[2] - cur[1] / 2 + 1e-9):
            p = clusters.pop()
            n, m = len(p[0]), len(cur[0])
            cur = [p[0] + cur[0], p[1] + cur[1],
                   (p[2] * n + cur[2] * m) / (n + m)]
        c = cur[2]
        c = min(max(c, lo + cur[1] / 2), hi - cur[1] / 2)
        cur[2] = c
        clusters.append(cur)
    # clamping at the bottom can push a cluster back onto its neighbour
    for k in range(len(clusters) - 2, -1, -1):
        a, b = clusters[k], clusters[k + 1]
        a[2] = min(a[2], b[2] - b[1] / 2 - a[1] / 2)
    out = [0.0] * len(items)
    for members, total, c in clusters:
        y = c - total / 2
        for i in members:
            out[i] = y + items[i][1] / 2
            y += items[i][1]
    return out


# ------------------------------------------------------------------- model

class Block:
    def __init__(self, spec, col, where, lo, hi, label, cells):
        self.lo, self.hi, self.label, self.cells = lo, hi, label, cells
        self.style = choice(spec.get("style", "solid"),
                            ("solid", "dashed", "hatched", "blank"), where)
        self.fill = spec.get("fill")
        self.note = spec.get("note")
        self.description = spec.get("description")
        self.to = as_list(spec.get("to"))
        self.arrow = choice(spec.get("arrow", "auto"),
                            ("auto", "solid", "dashed", "none"), where)
        self.height = (number(spec["height"], where)
                       if "height" in spec else None)
        self.where = where


class Column:
    def __init__(self, spec, fig, index):
        name = str(spec.get("id", index + 1)) if isinstance(spec, dict) else "?"
        self.where = f"{fig.where}, column {name}"
        check_keys(spec, COLUMN_KEYS, self.where)
        self.id, self.fig, self.spec = name, fig, spec
        self.space = choice(spec.get("space", fig.space), SPACES, self.where)
        bits, self.base, layout = SPACES[self.space]
        inherited = fig.bits if self.space == fig.space else bits
        self.bits = int(number(spec.get("address_bits", inherited), self.where))
        self.zooms = [self._zoom(z) for z in as_list(spec.get("zoom"))]
        self.inset_in = spec.get("inset_in")
        self.below = spec.get("below")
        if self.inset_in and self.below:
            raise MapError(f"{self.where}: use inset_in or below, not both")
        if self.zooms or self.inset_in:
            layout = "even"
        self.layout = choice(spec.get("layout", layout), ("scale", "even"),
                             self.where)
        self.cells = as_list(spec.get("cells"))
        self.blocks = []
        for n, b in enumerate(as_list(spec.get("blocks"))):
            self._add_block(b, n)
        if not self.blocks:
            raise MapError(f"{self.where}: has no blocks")
        if not self.cells and any(b.cells for b in self.blocks):
            self.cells = (["READ", "WRITE"] if self.space == "memory"
                          else ["IN", "OUT"])
        for b in self.blocks:
            if b.cells and len(b.cells) != len(self.cells):
                raise MapError(f"{b.where}: needs {len(self.cells)} cells")
        self._set_range()
        self.gaps = choice(spec.get("gaps", "none" if self.inset_in
                                    else "dashed"),
                           ("dashed", "solid", "none"), self.where)
        self.gap_label = spec.get("gap_label")
        self.heading = spec.get("heading")
        self.footer = spec.get("footer")
        self.notes = []
        for n in as_list(spec.get("notes")):
            check_keys(n, {"at", "text"}, f"{self.where}, note")
            if "at" not in n or "text" not in n:
                raise MapError(f"{self.where}: a note needs 'at' and 'text'")
            r = parse_range(n["at"], self.base, f"{self.where}, note")
            self.notes.append((*r, n["text"]))
        self.sides = set()        # sides on which connectors attach

    def _zoom(self, z):
        if isinstance(z, str):
            z = {"of": z}
        check_keys(z, ZOOM_KEYS, f"{self.where}, zoom")
        if "of" not in z:
            raise MapError(f"{self.where}: zoom needs 'of'")
        target, _, rng = z["of"].partition("@")
        con = choice(z.get("connector", "funnel" if rng else "arrows"),
                     ("arrows", "funnel", "none"), f"{self.where}, zoom")
        if con == "funnel" and not rng:
            raise MapError(f"{self.where}: a funnel zoom needs a range, "
                           f"e.g. \"{target}@0000-03FF\"")
        return {"target": target, "range": rng, "connector": con,
                "offset": z.get("offset", "0")}

    def _add_block(self, spec, n):
        where = f"{self.where}, block {n + 1}"
        check_keys(spec, BLOCK_KEYS, where)
        if spec.get("label"):
            where += f" ({' '.join(str(spec['label']).split())})"
        if "range" in spec:
            lo, hi = parse_range(spec["range"], self.base, where)
        elif "start" in spec and ("size" in spec or "end" in spec):
            lo = parse_addr(spec["start"], self.base, where)
            hi = (parse_addr(spec["end"], self.base, where) if "end" in spec
                  else lo + parse_size(spec["size"], where) - 1)
        else:
            raise MapError(f"{where}: needs 'range', or 'start' with "
                           "'size' or 'end'")
        if hi < lo:
            raise MapError(f"{where}: ends before it starts")
        cells = spec.get("cells")
        if cells is None and ("read" in spec or "write" in spec):
            cells = [spec.get("read"), spec.get("write")]
        rep = spec.get("repeat")
        if rep is None:
            self.blocks.append(Block(spec, self, where, lo, hi,
                                     spec.get("label"), cells))
            return
        check_keys(rep, {"count", "step", "first"}, f"{where}, repeat")
        if "count" not in rep:
            raise MapError(f"{where}: repeat needs 'count'")
        step = (parse_size(rep["step"], where) if "step" in rep
                else hi - lo + 1)
        first = int(number(rep.get("first", 1), where))
        for i in range(int(number(rep["count"], where))):
            def fill(t):
                try:
                    return None if t is None else str(t).format(n=first + i)
                except (KeyError, IndexError, ValueError):
                    raise MapError(f"{where}: only {{n}} can be used in "
                                   "the label of a repeated block")
            one = dict(spec, note=spec.get("note") if i == 0 else None,
                       description=fill(spec.get("description")))
            self.blocks.append(Block(one, self, where, lo + i * step,
                                     hi + i * step, fill(spec.get("label")),
                                     cells and [fill(c) for c in cells]))

    def _set_range(self):
        limit = (1 << self.bits) - 1
        hull = (min(b.lo for b in self.blocks), max(b.hi for b in self.blocks))
        self.own_range = "range" in self.spec
        if self.own_range:
            self.lo, self.hi = parse_range(self.spec["range"], self.base,
                                           self.where)
        elif self.space == "bits":
            self.lo, self.hi = 0, limit
        elif self.inset_in or self.zooms and self.layout == "even":
            self.lo, self.hi = hull
        elif self.space == self.fig.space and self.bits == self.fig.bits:
            self.lo, self.hi = self.fig.lo, self.fig.hi
        else:
            self.lo, self.hi = 0, limit
        if self.hi > limit:
            raise MapError(f"{self.where}: {self.hi:X} does not fit in "
                           f"{self.bits} address bits")
        for b in self.blocks:
            if b.lo < self.lo or b.hi > self.hi:
                raise MapError(f"{b.where}: {self.fmt(b.lo)}-{self.fmt(b.hi)} "
                               f"is outside the column's range "
                               f"{self.fmt(self.lo)}-{self.fmt(self.hi)}")
        if self.layout == "even":
            seq = sorted(self.blocks, key=lambda b: b.lo)
            for a, b in zip(seq, seq[1:]):
                if b.lo <= a.hi:
                    raise MapError(f"{b.where}: overlaps {a.where}. Blocks "
                                   "may overlap only when layout is 'scale'")

    def fmt(self, a):
        if self.base == 10:
            return str(a)
        return f"{a:0{max(1, math.ceil(self.bits / 4))}X}"

    def free(self):
        """Address ranges that no block covers."""
        out, at = [], self.lo
        for b in sorted(self.blocks, key=lambda b: b.lo):
            if b.lo > at:
                out.append((at, b.lo - 1))
            at = max(at, b.hi + 1)
        if at <= self.hi:
            out.append((at, self.hi))
        return out

    def visible(self, i):
        """Parts of block i that no later block hides."""
        parts = [(self.blocks[i].lo, self.blocks[i].hi)]
        for c in self.blocks[i + 1:]:
            nxt = []
            for lo, hi in parts:
                if c.hi < lo or c.lo > hi:
                    nxt.append((lo, hi))
                    continue
                if lo < c.lo:
                    nxt.append((lo, c.lo - 1))
                if hi > c.hi:
                    nxt.append((c.hi + 1, hi))
            parts = nxt
        return parts

    # piecewise-linear address -> y; address a means the *bottom* edge of a
    pieces = None

    def y(self, a):
        if self.pieces is None:
            raise MapError(f"{self.where}: columns zoom or inset each other "
                           "in a loop")
        for lo, hi, ytop, ybot in self.pieces:
            if lo <= a <= hi + 1:
                return ybot - (a - lo) / (hi + 1 - lo) * (ybot - ytop)
        lo, hi, ytop, ybot = self.pieces[0]
        raise MapError(f"{self.where}: address {self.fmt(a)} is not shown here")

    def mid(self, lo, hi):
        lo, hi = max(lo, self.lo), min(hi, self.hi)
        if lo > hi:
            raise MapError(f"{self.where}: a connector points outside the "
                           "range shown here")
        return (self.y(lo) + self.y(hi + 1)) / 2


class Figure:
    def __init__(self, spec, n):
        self.where = f"figure {n + 1}"
        check_keys(spec, FIGURE_KEYS, self.where)
        self.id = str(spec.get("id", ""))
        if self.id:
            self.where = f"figure '{self.id}'"
        self.title = spec.get("title")
        self.space = choice(spec.get("space", "memory"), SPACES, self.where)
        bits, base, _ = SPACES[self.space]
        self.bits = int(number(spec.get("address_bits", bits), self.where))
        self.lo, self.hi = (parse_range(spec["range"], base, self.where)
                            if "range" in spec else (0, (1 << self.bits) - 1))
        self.height = number(spec.get("height",
                                      900 if self.space == "memory" else 200),
                             self.where)
        self.spacing = number(spec.get("spacing", 34), self.where)
        st = spec.get("style") or {}
        check_keys(st, STYLE_KEYS, f"{self.where}, style")
        self.font = st.get("font",
                           "Helvetica, Arial, 'Liberation Sans', sans-serif")
        self.ink = st.get("ink", "#000")
        self.paper = st.get("paper", "#fff")
        self.stroke = number(st.get("stroke", 1.6), self.where)
        self.fs = number(st.get("label_size", 12.5), self.where)
        self.as_ = number(st.get("address_size", 11), self.where)
        self.columns = [Column(c, self, i)
                        for i, c in enumerate(as_list(spec.get("columns")))]
        if not self.columns:
            raise MapError(f"{self.where}: has no columns")
        self.by_id = {}
        for c in self.columns:
            if c.id in self.by_id:
                raise MapError(f"{c.where}: this id is used twice")
            self.by_id[c.id] = c
        self.groups = as_list(spec.get("groups"))
        self.warnings = []
        self.links = []
        self._resolve()

    def find(self, name, where):
        if name not in self.by_id:
            raise MapError(f"{where}: there is no column '{name}'")
        return self.by_id[name]

    def root(self, c):
        """The column whose horizontal position c shares."""
        seen = {c.id}
        while c.inset_in or c.below:
            c = self.find(c.inset_in or c.below, c.where)
            if c.id in seen:
                raise MapError(f"{c.where}: is placed relative to itself")
            seen.add(c.id)
        return c

    def _resolve(self):
        tops = []
        for c in self.columns:
            if c.inset_in:
                r = self.find(c.inset_in, c.where)
                if r.inset_in or r.below:
                    raise MapError(f"{c.where}: must be inset in a normal "
                                   "column")
                if "top" not in c.spec:
                    raise MapError(f"{c.where}: an inset needs 'top', the "
                                   f"address in {r.id} where it starts")
            elif not c.below:
                tops.append(c)
        self.stacks = {}
        for c in self.columns:
            if c.below:
                r = self.root(c)
                if r.layout != "even" or c.layout != "even":
                    raise MapError(f"{c.where}: 'below' needs both columns "
                                   "to use layout even")
                self.stacks.setdefault(r.id, [r]).append(c)
        self.tops = tops
        pos = {c.id: tops.index(self.root(c)) for c in self.columns}

        def sides(a, b, nth):
            if pos[a.id] == pos[b.id]:      # inset pointing at its own column
                s = "left" if nth == 0 else "right"
                return s, s
            return (("right", "left") if pos[a.id] < pos[b.id]
                    else ("left", "right"))

        self.funnels = []
        for c in self.columns:
            for k, z in enumerate(c.zooms):
                t = self.find(z["target"], c.where)
                s1, s2 = sides(c, t, k)
                if z["connector"] == "funnel":
                    r = parse_range(z["range"], t.base, c.where)
                    self.funnels.append((c, s1, t, s2, r))
                elif z["connector"] == "arrows":
                    if (c.space, c.bits) != (t.space, t.bits):
                        raise MapError(f"{c.where}: arrows need the same "
                                       f"address space as {t.id}; name the "
                                       "range to zoom instead, e.g. "
                                       f"\"{t.id}@FE\"")
                    off = parse_addr(z["offset"], c.base, c.where)
                    n = 0
                    for b in sorted(c.blocks, key=lambda b: -b.hi):
                        if b.arrow == "none":
                            continue
                        dash = (n % 2 == 1 if b.arrow == "auto"
                                else b.arrow == "dashed")
                        n += 1
                        self.links.append((c, s1, b, t, s2, b.lo + off,
                                           b.hi + off, dash))
                if z["connector"] != "none":
                    c.sides.add(s1)
                    t.sides.add(s2)
            n = 0
            for b in c.blocks:
                for ref in b.to:
                    name, _, rng = str(ref).partition("@")
                    t = self.find(name, b.where)
                    s1, s2 = sides(c, t, 0)
                    lo, hi = (parse_range(rng, t.base, b.where) if rng
                              else (b.lo, b.hi))
                    dash = n % 2 == 1 if b.arrow == "auto" \
                        else b.arrow == "dashed"
                    if b.arrow != "none":
                        self.links.append((c, s1, b, t, s2, lo, hi, dash))
                        c.sides.add(s1)
                        t.sides.add(s2)
                n += bool(b.to)
        for c in self.columns:
            self._addresses(c)
        # width of each channel between neighbouring columns
        self.busy = set()
        for a, b in ([(x[0], x[3]) for x in self.links]
                     + [(x[0], x[2]) for x in self.funnels]):
            i, j = sorted((pos[a.id], pos[b.id]))
            self.busy.update(range(i, j))

    def _addresses(self, c):
        spec = c.spec.get("addresses", "auto")
        if spec == "auto":
            spec = ("left" if "left" not in c.sides else
                    "right" if "right" not in c.sides else "left")
            if c.sides == {"left"}:
                spec = "right"
        if isinstance(spec, str):
            choice(spec, ("left", "right", "both", "none"),
                   f"{c.where}, addresses")
            spec = {s: {} for s in ("left", "right")
                    if spec in (s, "both")}
        check_keys(spec, {"left", "right"}, f"{c.where}, addresses")
        c.addr = {}
        for side, a in spec.items():
            w = f"{c.where}, addresses"
            a = {} if a in (None, "") else a
            check_keys(a, ADDR_KEYS, w)
            style = choice(a.get("style", "ruler" if "step" in a else
                                 "boundary" if c.space == "memory"
                                 else "range"),
                           ("boundary", "range", "ruler"), w)
            if style == "ruler" and "step" not in a:
                raise MapError(f"{w}: a ruler needs 'step'")
            c.addr[side] = {
                "style": style,
                "step": (parse_addr(a["step"], c.base, w)
                         if "step" in a else 0),
                "offset": parse_addr(a.get("offset", "0"), c.base, w),
                "prefix": a.get("prefix", ""), "suffix": a.get("suffix", "")}
            if style == "ruler" and c.addr[side]["step"] <= 0:
                raise MapError(f"{w}: 'step' must be more than zero")
        other = {"left": "right", "right": "left"}
        side = c.spec.get("notes_side", "auto")
        choice(side, ("auto", "left", "right"), c.where)
        if side == "auto":
            have = next(iter(c.addr), "left")
            side = other[have] if other[have] not in c.sides else have
        c.note_side = side

    # ------------------------------------------------------------ geometry

    def layout(self):
        fs = self.fs
        for c in self.columns:
            c.note_w = number(c.spec.get("note_width", 150), c.where)
            pad = 16
            if c.cells:
                n = len(c.cells)
                need = max([longest_word(t, fs) for b in c.blocks if b.cells
                            for t in b.cells if t] + [0]) + pad
                c.cell_w = max(118, need)
                c.w = c.cell_w * n
            else:
                c.w = max([118] + [longest_word(b.label or "", fs) + pad
                                   for b in c.blocks])
            if "width" in c.spec:
                c.w = number(c.spec["width"], c.where)
                c.cell_w = c.w / max(1, len(c.cells))
        for _, c in ((i, c) for i in (0, 1)       # columns that share a
                     for c in self.columns):
            if c.inset_in or c.below:             # position share a width
                r = self.root(c)
                c.w = r.w = max(c.w, r.w)
                for k in (c, r):
                    k.cell_w = k.w / max(1, len(k.cells))

        # row heights in "even" columns, and the height the figure needs
        self.H = self.height
        for c in self.columns:
            if c.layout != "even":
                continue
            base = number(c.spec.get("row_height",
                                     46 if c.space == "memory" else 34),
                          c.where)
            c.rows = []
            for b in c.blocks:
                lines = max([len(wrap(t, w - 12, fs)) for t, w in
                             self._texts(c, b)] + [1])
                h = max(base, lines * fs * 1.18 + 12)
                if b.note:
                    n = len(wrap(b.note, c.note_w, 11, False))
                    h = max(h, n * 13.5 + 8)
                c.rows.append((b.lo, b.hi, b.height or h, False))
            c.rows += [(lo, hi, 46, True) for lo, hi in c.free()]
            c.rows.sort(key=lambda r: -r[0])
            c.need = sum(r[2] for r in c.rows)
            if not c.inset_in:
                self.H = max(self.H, c.need)

        stacked = {}
        for group in self.stacks.values():
            total, n = sum(c.need for c in group), len(group) - 1
            self.H = max(self.H, total + 74 * n)
            y, gap = 0.0, (self.H - total) / n
            for c in group:
                stacked[c.id] = y
                y += c.need + gap
        self.stacked, done = stacked, set()

        def place(c):
            if c.id in done:
                return
            done.add(c.id)               # set first: guards against loops
            top, bot = 0.0, self.H
            if c.layout == "scale":
                if c.inset_in:
                    raise MapError(f"{c.where}: an inset must use layout even")
                c.pieces = self._scale(c, top, bot)
                return
            # gaps take up spare height, except in a blown-up section
            stretch = [r for r in c.rows if r[3]] if not any(
                z["range"] for z in c.zooms) else []
            spare = self.H - c.need
            if c.inset_in:
                r = self.root(c)
                place(r)
                top = r.y(parse_addr(c.spec["top"], r.base, c.where) + 1)
                spare = 0
            elif c.id in stacked:
                top, spare = stacked[c.id], 0
            elif not stretch:
                align = choice(c.spec.get("align", "center"),
                               ("top", "center", "bottom"), c.where)
                at = {"top": 0, "center": spare / 2, "bottom": spare}[align]
                if c.zooms and "align" not in c.spec:
                    z = c.zooms[0]
                    t = self.find(z["target"], c.where)
                    place(t)
                    off = parse_addr(z["offset"], c.base, c.where)
                    r = (parse_range(z["range"], t.base, c.where)
                         if z["range"] else (c.lo + off, c.hi + off))
                    at = t.mid(*r) - c.need / 2
                top = min(max(0, at), spare)
            c.pieces, y = [], top
            for lo, hi, h, free in c.rows:
                if free and spare > 0 and stretch:
                    h += spare / len(stretch)
                c.pieces.append((lo, hi, y, y + h))
                y += h
        for c in self.columns:
            place(c)

        for c in self.columns:
            c.labels = {s: self._address_labels(c, a)
                        for s, a in c.addr.items()}
            c.note_items = self._notes(c)

        # horizontal positions
        def zone(c, side):
            w = 0
            if side in c.addr:
                w = max([text_w(t, self.as_) for it in c.labels[side]["items"]
                         for t in it["lines"]] + [0])
                w += c.labels[side]["off"] + 6
            c.zone[side] = w
            if c.note_items and c.note_side == side:
                w += 22 + max(text_w(t, 11, False)
                              for n in c.note_items for t in n["lines"])
            return w

        x = 24.0
        for i, c in enumerate(self.tops):
            family = [k for k in self.columns if self.root(k) is c]
            for k in family:
                k.zone = {}
            left = max(zone(k, "left") for k in family)
            right = max(zone(k, "right") for k in family)
            for k in family:
                k.head = []
                if k.heading and not k.inset_in:
                    size = 17 if len(k.heading) <= 2 else 13
                    room = max(k.w + 50, longest_word(k.heading, size))
                    k.head = [(t, size) for t in wrap(k.heading, room, size)]
            over = max([text_w(t, s) for k in family for t, s in k.head]
                       + [text_w(c.footer or "", 11)]) - c.w
            left, right = max(left, over / 2), max(right, over / 2)
            c.xl = x
            for k in family:
                k.x = x + left
            x += left + c.w + right
            c.xr = x
            if i < len(self.tops) - 1:
                x += 80 if i in self.busy else self.spacing
        self.W = x + 24

    def _scale(self, c, top, bot, least=4.5):
        """Linear mapping, except that tiny blocks get a visible height.
        In a run of tiny blocks the roundest address keeps its true place."""
        cuts = sorted({c.lo, c.hi + 1}
                      | {e for b in c.blocks for e in (b.lo, b.hi + 1)})
        ys = [bot - (a - c.lo) / (c.hi + 1 - c.lo) * (bot - top)
              for a in cuts]
        i = 0
        while i < len(cuts) - 1:
            j = i
            while j < len(cuts) - 1 and ys[j] - ys[j + 1] < least:
                j += 1
            if j > i:
                k = max(range(i, j + 1),
                        key=lambda n: (n == 0 or n == len(cuts) - 1,
                                       cuts[n] & -cuts[n] or 1 << 40))
                for n in range(k + 1, j + 1):
                    ys[n] = ys[n - 1] - least
                for n in range(k - 1, i - 1, -1):
                    ys[n] = ys[n + 1] + least
            i = max(j, i + 1)
        if any(a <= b for a, b in zip(ys, ys[1:])):
            raise MapError(f"{c.where}: too many tiny blocks for this height; "
                           "raise 'height' or use layout: even")
        return [(cuts[n], cuts[n + 1] - 1, ys[n + 1], ys[n])
                for n in range(len(cuts) - 2, -1, -1)]

    def _texts(self, c, b):
        if b.cells:
            return [(t, c.cell_w) for t in b.cells if t]
        return [(b.label, c.w)] if b.label else []

    def _address_labels(self, c, a):
        def f(v):
            return f"{a['prefix']}{c.fmt(v + a['offset'])}{a['suffix']}"
        items, h2, h1 = [], self.as_ * 2 + 5, self.as_ + 4
        if a["style"] == "range":
            spans = [(b.lo, b.hi) for b in c.blocks]
            if c.gaps != "none":
                spans += c.free()
            for lo, hi in spans:
                if c.base == 10 and lo != hi:       # bits read 7-4
                    lo, hi = hi, lo
                t = f(lo) if lo == hi else f"{f(lo)}\u2013{f(hi)}"
                lo, hi = min(lo, hi), max(lo, hi)
                y = c.mid(lo, hi)
                items.append({"lines": [t], "y": y, "h": h1, "edge": y})
        else:
            free = set()
            if c.gaps == "none":
                free = {e for lo, hi in c.free() for e in (lo, hi + 1)}
            if a["style"] == "ruler":
                s = a["step"]
                cuts = set(range(-(-c.lo // s) * s, c.hi + 1, s))
                cuts |= {c.lo, c.hi + 1}
                free = set()
            else:
                cuts = {e for b in c.blocks for e in (b.lo, b.hi + 1)}
                if c.gaps != "none":
                    cuts |= {c.lo, c.hi + 1}
            starts = {b.lo for b in c.blocks}
            for v in cuts:
                y = c.y(v)
                if v == c.hi + 1 or (v in free and v not in starts):
                    it = {"lines": [f(v - 1)], "y": y + 7, "h": h1}
                elif v == c.lo or v in free:
                    it = {"lines": [f(v)], "y": y - 7, "h": h1}
                else:
                    it = {"lines": [f(v), f(v - 1)], "y": y, "h": h2}
                items.append(dict(it, edge=y))
        got = spread([(i["y"], i["h"], i["edge"]) for i in items], -12, self.H + 12)
        moved = False
        for it, y in zip(items, got):
            it["at"], it["moved"] = y, abs(y - it["y"]) > 2.5
            moved |= it["moved"]
        return {"items": items, "off": 22 if moved else 9}

    def _notes(self, c):
        raw = [(b.lo, b.hi, b.note) for b in c.blocks if b.note]
        items = []
        for lo, hi, text in raw + c.notes:
            lines = wrap(text, c.note_w, 11, False)
            items.append({"lines": lines, "y": c.mid(lo, hi),
                          "h": len(lines) * 13.5 + 6})
        got = spread([(i["y"], i["h"], i["y"]) for i in items], -20, self.H + 20)
        for it, y in zip(items, got):
            it["at"] = y
        return items

    # ------------------------------------------------------------- drawing

    def text(self, x, y, s, size, anchor="middle", bold=True):
        w = ' font-weight="bold"' if bold else ""
        self.out.append(f'<text x="{x:.1f}" y="{y + size * .355:.1f}" '
                        f'font-size="{size:g}" text-anchor="{anchor}"{w}>'
                        f'{escape(s)}</text>')

    def path(self, d, width=None, dash=None, fill="none"):
        ds = f' stroke-dasharray="{dash}"' if dash else ""
        self.out.append(f'<path d="{d}" fill="{fill}" stroke="{self.ink}" '
                        f'stroke-width="{width or self.stroke:g}"{ds}/>')

    def line(self, x1, y1, x2, y2, width=None, dash=None):
        self.path(f"M{x1:.1f} {y1:.1f}L{x2:.1f} {y2:.1f}", width, dash)

    def label(self, cx, cy, w, h, text, backed=False):
        """Centre text in a w x h box. Shrink it if needed; False if it
        still does not fit."""
        for size in (self.fs, self.fs - 1.5, self.fs - 3):
            if size < 7:
                break
            lines = wrap_even(text, w - 10, size)
            if (len(lines) * size * 1.16 <= h - 2
                    and max(text_w(t, size) for t in lines) <= w - 4):
                if backed:
                    tw = max(text_w(t, size) for t in lines) + 8
                    th = len(lines) * size * 1.16 + 2
                    self.out.append(
                        f'<rect x="{cx - tw / 2:.1f}" y="{cy - th / 2:.1f}" '
                        f'width="{tw:.1f}" height="{th:.1f}" '
                        f'fill="{self.paper}"/>')
                for i, t in enumerate(lines):
                    self.text(cx, cy + (i - (len(lines) - 1) / 2) * size * 1.16,
                              t, size)
                return True
        return False

    def zoomed(self, c, b):
        """Does some other column show this block in more detail?"""
        for z in self.columns:
            for q in z.zooms:
                if q["target"] != c.id:
                    continue
                if not q["range"]:
                    return True
                lo, hi = parse_range(q["range"], c.base, z.where)
                if lo <= b.hi and hi >= b.lo:
                    return True
        return False

    def draw_column(self, c):
        x, w = c.x, c.w
        if c.gaps != "none":
            dash = "9 6" if c.gaps == "dashed" else None
            free = c.free()
            for lo, hi in free:
                t, b = c.y(hi + 1), c.y(lo)
                self.line(x, t, x, b, dash=dash)
                self.line(x + w, t, x + w, b, dash=dash)
                if lo == c.lo:
                    self.line(x, b, x + w, b, dash=dash)
                if hi == c.hi:
                    self.line(x, t, x + w, t, dash=dash)
            if c.gap_label and free:
                lo, hi = max(free, key=lambda g: c.y(g[0]) - c.y(g[1] + 1))
                self.label(x + w / 2, c.mid(lo, hi), w,
                           c.y(lo) - c.y(hi + 1), c.gap_label)
        order = sorted(range(len(c.blocks)),
                       key=lambda i: c.blocks[i].style != "dashed")
        for i in order:
            b = c.blocks[i]
            parts = c.visible(i)
            dash = "9 6" if b.style in ("dashed", "blank") else None
            for lo, hi in parts:
                t, bt = c.y(hi + 1), c.y(lo)
                fill = b.fill or ("url(#hatch)" if b.style == "hatched"
                                  else None)
                if fill:
                    self.out.append(f'<rect x="{x:.1f}" y="{t:.1f}" '
                                    f'width="{w:.1f}" height="{bt - t:.1f}" '
                                    f'fill="{escape(fill)}"/>')
                self.line(x, t, x, bt, dash=dash)
                self.line(x + w, t, x + w, bt, dash=dash)
                if hi == b.hi:
                    self.line(x, t, x + w, t, dash=dash)
                if lo == b.lo:
                    self.line(x, bt, x + w, bt, dash=dash)
            if not parts:
                self.warnings.append(f"{b.where}: completely hidden by "
                                     "later blocks")
                continue
            lo, hi = max(parts, key=lambda p: c.y(p[0]) - c.y(p[1] + 1))
            t, bt = c.y(hi + 1), c.y(lo)
            cy, h, ok = (t + bt) / 2, bt - t, True
            backed = b.style == "hatched"
            if b.cells:
                for k, s in enumerate(b.cells):
                    cx = x + c.cell_w * (k + .5)
                    if k:
                        self.line(x + c.cell_w * k, t, x + c.cell_w * k, bt,
                                  self.stroke * .7)
                    if s:
                        ok &= self.label(cx, cy, c.cell_w, h, s, backed)
                    else:
                        self.text(cx, cy, "\u2014", self.fs, bold=False)
            elif b.label:
                ok = self.label(x + w / 2, cy, w, h, b.label, backed)
            if not ok and not self.zoomed(c, b):
                self.warnings.append(
                    f"{b.where}: too small to label; add a zoom column, or "
                    "use layout: even")

        for side, lab in c.labels.items():
            s = -1 if side == "left" else 1
            edge = x if side == "left" else x + w
            items = lab["items"]
            tw = max([text_w(t, self.as_) for it in items
                      for t in it["lines"]] + [0])
            cx = edge + s * (lab["off"] + tw / 2)
            for it in items:
                y = it["at"]
                if len(it["lines"]) == 2:
                    self.text(cx, y - self.as_ * .62, it["lines"][0], self.as_)
                    self.text(cx, y + self.as_ * .62, it["lines"][1], self.as_)
                    self.line(cx - tw / 2 - 2, y, cx + tw / 2 + 2, y, .9)
                else:
                    self.text(cx, y, it["lines"][0], self.as_)
                if it["moved"]:
                    near = edge + s * (lab["off"] - 3)
                    self.path(f"M{edge + s * 2:.1f} {it['edge']:.1f}"
                              f"L{edge + s * 6:.1f} {it['edge']:.1f}"
                              f"L{near - s * 4:.1f} {y:.1f}"
                              f"L{near:.1f} {y:.1f}", .7)

        if c.note_items:
            s = -1 if c.note_side == "left" else 1
            nx = (x if s < 0 else x + w) + s * (c.zone[c.note_side] + 8)
            for it in c.note_items:
                y, h = it["at"], it["h"] / 2 - 1
                d = s * 4
                self.path(f"M{nx + d:.1f} {y - h:.1f}"
                          f"Q{nx:.1f} {y - h:.1f} {nx:.1f} {y - h + 4:.1f}"
                          f"L{nx:.1f} {y - 3:.1f}L{nx - s * 3:.1f} {y:.1f}"
                          f"L{nx:.1f} {y + 3:.1f}L{nx:.1f} {y + h - 4:.1f}"
                          f"Q{nx:.1f} {y + h:.1f} {nx + d:.1f} {y + h:.1f}", .9)
                for i, t in enumerate(it["lines"]):
                    self.text(nx + s * 9,
                              y + (i - (len(it["lines"]) - 1) / 2) * 13.5, t,
                              11, "end" if s < 0 else "start", False)

        top = c.pieces[0][2]
        if c.cells:
            for k, t in enumerate(c.cells):
                self.text(x + c.cell_w * (k + .5), top - 9, t, 10.5)
        if not c.inset_in:
            y = top - (20 if c.cells else 0) - 18
            if c.layout == "scale" or c.free() and (
                    c.id not in self.stacked and top == 0):
                y = -(20 if c.cells else 0) - 18
            for t, size in reversed(c.head):
                self.text(x + w / 2, y, t, size)
                y -= size * 1.2
            self.top = min(self.top, y)
            if c.footer:
                self.text(x + w / 2, self.H + 28, c.footer, 11)

    def port(self, c, side):
        """x just outside the column's address labels on this side."""
        z = c.zone.get(side, 0)
        return c.x - z if side == "left" else c.x + c.w + z

    def reach(self, c, side, y):
        """How near a connector at height y can get to the column: its edge,
        unless an address label is in the way."""
        for it in c.labels.get(side, {"items": []})["items"]:
            if abs(it["at"] - y) <= it["h"] / 2 + 3:
                return self.port(c, side) + (2 if side == "right" else -2)
        return c.x if side == "left" else c.x + c.w

    def draw_connectors(self):
        for c, s1, b, t, s2, lo, hi, dash in self.links:
            y1, y2 = c.mid(b.lo, b.hi), t.mid(lo, hi)
            e1, e2 = self.reach(c, s1, y1), self.reach(t, s2, y2)
            x1 = self.port(c, s1)
            d1, d2 = (1 if s == "right" else -1 for s in (s1, s2))
            tip = e2 + d2 * 1.5
            back = tip + d2 * 8
            end = self.port(t, s2)
            end = max(end, back) if d2 > 0 else min(end, back)
            if s1 == s2:
                out = 46 if s1 == "right" else -46
                far = (max if out > 0 else min)(x1, end) + out
                curve = (f"C{far:.1f} {y1:.1f} {far:.1f} {y2:.1f} "
                         f"{end:.1f} {y2:.1f}")
            else:
                k = max(28, abs(end - x1) * .55)
                curve = (f"C{x1 + d1 * k:.1f} {y1:.1f} {end + d2 * k:.1f} "
                         f"{y2:.1f} {end:.1f} {y2:.1f}")
            self.path(f"M{e1:.1f} {y1:.1f}H{x1:.1f}{curve}H{back:.1f}", 1.2,
                      "5 3.5" if dash else None)
            self.out.append(f'<path d="M{tip:.1f} {y2:.1f}l{d2 * 10} -3.6'
                            f'v7.2z" fill="{self.ink}"/>')
        for c, s1, t, s2, (lo, hi) in self.funnels:
            a, b = self.port(t, s2), self.port(c, s1)
            e1 = t.x if s2 == "left" else t.x + t.w
            e2 = c.x if s1 == "left" else c.x + c.w
            t.mid(lo, hi)
            yt, yb = t.y(min(hi, t.hi) + 1), t.y(max(lo, t.lo))
            ct, cb = c.pieces[0][2], c.pieces[-1][3]
            for p, q in ((yt, ct), (yb, cb)):
                # skip the stretch that address labels occupy
                self.path(f"M{a:.1f} {p:.1f}L{b:.1f} {q:.1f}", 1, "5 3.5")
                if s2 in t.addr:
                    self.line(e1, p, a, p, 1, "5 3.5")
                if s1 in c.addr:
                    self.line(b, q, e2, q, 1, "5 3.5")

    def render(self):
        self.layout()
        self.out, self.top = [], 0.0
        for c in self.columns:
            self.draw_column(c)
        self.draw_connectors()
        y = self.H + 16
        if any(c.footer for c in self.columns):
            y = self.H + 40
        low = y
        for g in self.groups:
            where = f"{self.where}, group"
            check_keys(g, {"columns", "label"}, where)
            cols = [self.root(self.find(str(n), where))
                    for n in as_list(g.get("columns"))]
            if not cols:
                raise MapError(f"{where}: needs 'columns'")
            a = min(c.xl for c in cols) + 4
            b = max(c.xr for c in cols) - 4
            m = (a + b) / 2
            self.path(f"M{a:.1f} {y:.1f}q0 9 9 9L{m - 9:.1f} {y + 9:.1f}"
                      f"q9 0 9 9q0 -9 9 -9L{b - 9:.1f} {y + 9:.1f}q9 0 9 -9",
                      1.8)
            for i, t in enumerate(wrap(g.get("label", ""), b - a + 20, 12)):
                self.text(m, y + 32 + i * 15, t, 12)
                low = max(low, y + 32 + i * 15 + 12)
        if self.title:
            low += 26
            for t in wrap(self.title, self.W - 40, 16):
                self.text(self.W / 2, low, t, 16)
                low += 20
        top = self.top - 14
        h = low + 14 - top
        for a in self.warnings:
            print(f"warning: {a}", file=sys.stderr)
        return "\n".join([
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.W:.0f}" '
            f'height="{h:.0f}" viewBox="0 {top:.1f} {self.W:.1f} {h:.1f}" '
            f'font-family="{escape(self.font, {chr(34): "&quot;"})}" '
            f'fill="{self.ink}" stroke-linecap="square">',
            f"<title>{escape(str(self.title or self.id or 'Memory map'))}"
            "</title>",
            '<defs><pattern id="hatch" width="7" height="7" '
            'patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            f'<path d="M0 0V7" stroke="{self.ink}" stroke-width="1.1" '
            'stroke-opacity=".55"/></pattern></defs>',
            f'<rect x="0" y="{top:.1f}" width="{self.W:.1f}" '
            f'height="{h:.1f}" fill="{self.paper}"/>',
            *self.out, "</svg>", ""])


# ------------------------------------------------------------------ output

def convert(svg, out, fmt):
    if shutil.which("rsvg-convert"):
        cmd = ["rsvg-convert", "-f", fmt, "-o", str(out), str(svg)]
        if fmt == "png":
            cmd[1:1] = ["-z", "2"]
    elif shutil.which("inkscape"):
        cmd = ["inkscape", str(svg), f"--export-filename={out}"]
        if fmt == "png":
            cmd.append("--export-dpi=192")
    else:
        try:
            import cairosvg
        except ImportError:
            raise MapError(f"{fmt} output needs rsvg-convert, Inkscape or "
                           "the cairosvg package")
        if fmt == "pdf":
            cairosvg.svg2pdf(url=str(svg), write_to=str(out))
        else:
            cairosvg.svg2png(url=str(svg), write_to=str(out), scale=2)
        return
    subprocess.run(cmd, check=True)


def expand(names):
    """Expand wildcards here, because Windows shells do not."""
    out = []
    for n in names:
        out += (sorted(glob.glob(n)) or [n]) if glob.has_magic(n) \
            and not Path(n).exists() else [n]
    return out


def main():
    ap = argparse.ArgumentParser(
        description="Draw memory maps and port maps as vector graphics.")
    ap.add_argument("files", nargs="+", help="YAML or JSON map files")
    ap.add_argument("-o", "--outdir", default=".", help="output folder")
    ap.add_argument("-f", "--format", default="svg",
                    help="comma-separated: svg, pdf, png (default svg)")
    ap.add_argument("--figure", help="draw only the figure with this id")
    ap.add_argument("--check", action="store_true",
                    help="check the files without writing anything")
    ap.add_argument("--to-json", action="store_true",
                    help="print the input as JSON")
    a = ap.parse_args()
    fmts = [f.strip().lower() for f in a.format.split(",")]
    for f in fmts:
        if f not in ("svg", "pdf", "png"):
            ap.error(f"unknown format '{f}'")
    failed, drawn = False, 0
    for name in expand(a.files):
        try:
            specs, doc = load(name)
            if a.to_json:
                print(json.dumps(doc, indent=2, ensure_ascii=False))
                drawn += 1
                continue
            seen = set()
            for n, spec in enumerate(specs):
                fig = Figure(spec, n)
                if a.figure and fig.id != a.figure:
                    continue
                svg = fig.render()
                drawn += 1
                tail = f"-{fig.id or n + 1}" if len(specs) > 1 else ""
                stem = re.sub(r"[^\w.-]+", "_", Path(name).stem + tail)
                if stem in seen:
                    raise MapError(f"two figures share the id '{fig.id}'")
                seen.add(stem)
                if a.check:
                    print(f"{name}: {fig.where} is valid")
                    continue
                out = Path(a.outdir)
                out.mkdir(parents=True, exist_ok=True)
                path = out / f"{stem}.svg"
                path.write_text(svg, encoding="utf-8")
                for f in fmts:
                    if f != "svg":
                        convert(path, path.with_suffix("." + f), f)
                    print(path.with_suffix("." + f))
                if "svg" not in fmts:
                    path.unlink()
        except (MapError, OSError, json.JSONDecodeError,
                subprocess.CalledProcessError) as e:
            print(f"{name}: error: {e}", file=sys.stderr)
            failed = True
    if not drawn and not failed:
        print(f"error: no figure has the id '{a.figure}'", file=sys.stderr)
        failed = True
    return failed


if __name__ == "__main__":
    sys.exit(main())
