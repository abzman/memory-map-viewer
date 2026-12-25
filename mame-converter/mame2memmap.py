#!/usr/bin/env python3
"""mame2memmap.py - turn a MAME driver into input files for memmap.py.

    mame2memmap.py src/mame/capcom/gng.cpp                  first machine in the file
    mame2memmap.py src/mame/capcom/gng.cpp --list           what the file contains
    mame2memmap.py src/mame/capcom/gng.cpp -m diamrun       a particular machine
    mame2memmap.py src/mame/capcom/gng.cpp -o maps --notes  keep the authors' comments

Reads the C++ source; MAME itself is not needed. Point it at a driver inside a
MAME source tree if you can, because maps that belong to devices (a 6522's
registers, say) are looked up in src/devices.
"""
import argparse
import ast
import bisect
import glob
import re
import sys
from collections import defaultdict
from pathlib import Path

ADDRESS_BITS = {        # program space; anything else is fitted to the map
    "M68000": 24, "M68008": 20, "M68010": 24, "M68EC020": 24, "M68020": 32,
    "I8086": 20, "I8088": 20, "I80186": 20, "V20": 20, "V30": 20, "V33": 20,
    "I80286": 24, "H6280": 21, "HUC6280": 21, "G65816": 24, "_5A22": 24,
    "HD64180RP": 20, "Z180": 20, "SCC68070": 24, "KONAMI": 16, "GAMEBOY": 16,
}
SIXTEEN_BIT = re.compile(r"Z80|M65(?!CE|816)|R65C?[01]|W65C|I808[05]|M680[0-9]|MC68(?:0[0-9]|HC)"
                         r"|M68HC|HD63|KONAMI|N2A03|RP2A03|LR35902|TMS9900")
SPACE_NAMES = {"AS_PROGRAM": "program", "0": "program", "AS_DATA": "data",
               "1": "data", "AS_IO": "io", "2": "io", "AS_OPCODES": "opcodes",
               "3": "opcodes"}
PLAIN_WORDS = {"READ", "WRITE", "R", "W", "READ8", "WRITE8", "READ16",
               "WRITE16", "RW", "REGISTER", "MAP", "AMAP", "DEVICE", "REGS",
               "REG", "8", "16", "ALT", "BYTE", "WORD", "SPACE"}


class ConvertError(Exception):
    pass


# --------------------------------------------------------------- C++ helpers

def blank(text):
    """Return (code, mask, comments). All offsets match the original text.
    code has comments blanked; mask has string contents blanked as well."""
    code, mask, comments = list(text), list(text), {}
    pat = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'
                     r"(?<![0-9A-Fa-f])'(?:\\.|[^'\\\n])+'", re.S)
    for m in pat.finditer(text):
        s = m.group()
        if s[0] == "/":
            for i in range(m.start(), m.end()):
                if text[i] != "\n":
                    code[i] = mask[i] = " "
            comments[m.start()] = " ".join(s.strip("/* \n\t").split())
        else:
            for i in range(m.start() + 1, m.end() - 1):
                mask[i] = " "
    code, mask = "".join(code), "".join(mask)
    for m in list(re.finditer(r"^[ \t]*#if 0\b.*?^[ \t]*#(?:else|endif)[^\n]*",
                              mask, re.S | re.M)):
        gap = re.sub(r"[^\n]", " ", m.group())
        code = code[:m.start()] + gap + code[m.end():]
        mask = mask[:m.start()] + gap + mask[m.end():]
    return code, mask, comments


def close(mask, i):
    """Index of the bracket matching the one at i, or -1."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    want, depth = pairs[mask[i]], 0
    for m in re.compile(re.escape(mask[i]) + "|" + re.escape(want)).finditer(
            mask, i):
        depth += 1 if m.group() == mask[i] else -1
        if not depth:
            return m.start()
    return -1


def split_top(s, sep=","):
    out, depth, quote, cur = [], 0, False, ""
    for ch in s:
        if ch == '"':
            quote = not quote
        if not quote:
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == sep and depth == 0:
                out.append(cur.strip())
                cur = ""
                continue
        cur += ch
    if cur.strip() or out:
        out.append(cur.strip())
    return out


def evaluate(expr, env):
    """Evaluate a C integer expression; raise ValueError if it is not one."""
    s = re.sub(r"(?<=[0-9A-Fa-f])'(?=[0-9A-Fa-f])", "", expr)
    s = re.sub(r"\b(0[xX][0-9A-Fa-f]+|0[bB][01]+|\d+)[uUlL]*\b", r"\1", s)
    s = re.sub(r"\b0+(\d)", r"0o\1", s) if re.search(r"\b0[0-7]+\b", s) else s
    s = re.sub(r"\(\s*(?:unsigned|int|offs_t|u?int\d+_t|[us]\d+)\s*\)", "", s)
    s = re.sub(r"\b\w+::", "", s).replace("/", "//")
    try:
        tree = ast.parse(s.strip(), mode="eval")
    except (SyntaxError, ValueError):
        raise ValueError(expr)
    ops = {ast.Add: int.__add__, ast.Sub: int.__sub__, ast.Mult: int.__mul__,
           ast.FloorDiv: int.__floordiv__, ast.Mod: int.__mod__,
           ast.LShift: int.__lshift__, ast.RShift: int.__rshift__,
           ast.BitOr: int.__or__, ast.BitAnd: int.__and__,
           ast.BitXor: int.__xor__}

    def go(n):
        if isinstance(n, ast.Expression):
            return go(n.body)
        if isinstance(n, ast.Constant) and type(n.value) is int:
            return n.value
        if isinstance(n, ast.Name) and isinstance(env.get(n.id), int):
            return env[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in ops:
            a, b = go(n.left), go(n.right)
            if isinstance(n.op, (ast.FloorDiv, ast.Mod)) and b == 0:
                raise ValueError(expr)
            if isinstance(n.op, ast.LShift) and b > 64:
                raise ValueError(expr)
            return ops[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -go(n.operand)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Invert):
            return ~go(n.operand)
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            a, b = go(n.left), go(n.comparators[0])
            return int({ast.Lt: a < b, ast.LtE: a <= b, ast.Gt: a > b,
                        ast.GtE: a >= b, ast.Eq: a == b,
                        ast.NotEq: a != b}[type(n.ops[0])])
        raise ValueError(expr)
    return go(tree)


def chain(s):
    """'a(b).c(d)->e(f)' -> ('a', ['b'], [('c', ['d']), ('e', ['f'])]).
    Returns None if s has another shape."""
    masked = re.sub(r'"[^"]*"', lambda m: '"' + "_" * (len(m[0]) - 2) + '"', s)
    i = masked.find("(")
    if i < 0:
        return None
    j = close(masked, i)
    if j < 0:
        return None
    head, args, calls = s[:i].strip(), split_top(s[i + 1:j]), []
    pat = re.compile(r"\s*(?:\.|->)\s*(\w+)\s*(?:<[^()]*?>)?\s*\(")
    while j + 1 < len(s) and s[j + 1:].strip():
        m = pat.match(masked, j + 1)
        if not m:
            return None
        k = close(masked, m.end() - 1)
        if k < 0:
            return None
        calls.append((m[1], split_top(s[m.end():k])))
        j = k
    return head, args, calls


class Func:
    def __init__(self, src, cls, name, params, tparams, start, end):
        self.src, self.cls, self.name = src, cls, name
        self.params, self.tparams = params, tparams
        self.start, self.end = start, end


class Source:
    """One C++ file, indexed."""

    def __init__(self, path):
        self.path = Path(path)
        text = self.path.read_text(encoding="utf-8", errors="replace")
        self.raw = text
        self.code, self.mask, self.comments = blank(text)
        self.funcs, self.bases = [], {}
        self.class_spans = []
        for m in re.finditer(r"\b(?:class|struct)\s+(\w+)(?:\s+final)?\s*"
                             r"(:[^;{}()]*)?\{", self.mask):
            self.bases[m[1]] = re.findall(
                r"(?:public|protected|private|virtual|,|:)\s+(?:virtual\s+)?"
                r"(\w+)(?=\s*(?:<[^{]*>)?\s*(?:,|$))", (m[2] or "").strip())
            e = close(self.mask, m.end() - 1)
            self.class_spans.append((m.start(), e, m[1]))
        pat = re.compile(r"\b(\w+)(?:<[^<>;(){}]*>)?::(\w+)\s*\(")
        pos = 0
        while m := pat.search(self.mask, pos):
            pos = m.end()
            e = close(self.mask, m.end() - 1)
            if e < 0:
                continue
            b = re.compile(r"\s*(?:const|override|noexcept|\s)*\{").match(
                self.mask, e + 1)
            if not b:
                continue
            end = close(self.mask, b.end() - 1)
            if end < 0:
                continue
            self._add(m[1], m[2], m.end(), e, m.start(), b.end(), end)
            pos = end
        # maps written inside the class body
        for m in re.finditer(r"\bvoid\s+(\w+)\s*\(\s*address_map\s*&\s*\w*\s*\)"
                             r"[\w\s]*\{", self.mask):
            for a, z, cls in self.class_spans:
                if a < m.start() < z:
                    self._add(cls, m[1], self.mask.index("(", m.start()) + 1,
                              self.mask.index(")", m.start()), m.start(),
                              m.end(), close(self.mask, m.end() - 1))
        self.env = self._constants()

    def _add(self, cls, name, p0, p1, head, start, end):
        before = self.mask[max(0, head - 200):head]
        t = re.search(r"template\s*<([^<>]*)>\s*(?:inline\s+)?[\w:<>\s*&]*$",
                      before)
        names = [p.split("=")[0].split()[-1] for p in split_top(t[1])
                 if p.split("=")[0].split()] if t else []
        self.funcs.append(Func(self, cls, name, self.code[p0:p1], names,
                               start, end))

    def _constants(self):
        env = {}
        for m in re.finditer(r"^[ \t]*#define\s+(\w+)[ \t]+([^\n]+)$|"
                             r"\bconstexpr\s+[\w:\s]+?\b(\w+)\s*=\s*([^;]+);",
                             self.code, re.M):
            try:
                env[m[1] or m[3]] = evaluate(m[2] or m[4], env)
            except ValueError:
                pass
        for m in re.finditer(r"\benum\b[^;{}()]*\{([^{}]*)\}", self.code):
            v = -1
            for part in split_top(m[1]):
                name, _, val = part.partition("=")
                name = name.strip()
                if not re.fullmatch(r"\w+", name):
                    continue
                try:
                    v = evaluate(val, env) if val else v + 1
                except ValueError:
                    break
                env.setdefault(name, v)
        return env

    def statements(self, start, end):
        """Yield ('stmt', text, position), ('for', header, (a, b)) and
        ('if', condition, (a, b), else span or None)."""
        i, mask = start, self.mask
        while True:
            while i < end and (mask[i].isspace() or mask[i] in ";}"):
                i += 1
            if i >= end:
                return
            if mask[i] == "#":                       # preprocessor line
                n = mask.find("\n", i)
                i = end if n < 0 else n
                continue
            if mask[i] == "{":
                e = close(mask, i)
                yield from self.statements(i + 1, e)
                i = e + 1
                continue
            m = re.compile(r"(for|if|while|switch)\s*(?:constexpr\s*)?\(").match(
                mask, i, end)
            if m:
                e = close(mask, m.end() - 1)
                head = self.code[m.end():e]
                span, i = self._body(e + 1, end)
                other = None
                if m[1] == "if":
                    n = re.compile(r"\s*else\b").match(mask, i, end)
                    if n:
                        other, i = self._body(n.end(), end)
                yield (m[1] if m[1] == "for" else "if", head, span, other)
                continue
            j, depth = i, 0
            while j < end:
                if mask[j] in "([{":
                    depth += 1
                elif mask[j] in ")]}":
                    depth -= 1
                elif mask[j] == ";" and depth == 0:
                    break
                j += 1
            yield ("stmt", " ".join(self.code[i:j].split()), j, i)
            i = j + 1

    def _body(self, i, end):
        while i < end and self.mask[i].isspace():
            i += 1
        if i < end and self.mask[i] == "{":
            e = close(self.mask, i)
            return (i + 1, e), e + 1
        m = re.compile(r"(?:for|if|while)\s*\(").match(self.mask, i, end)
        if m:                                   # nested one-liner
            _, e = self._body(close(self.mask, m.end() - 1) + 1, end)
            return (i, e), e
        j, depth = i, 0
        while j < end and not (self.mask[j] == ";" and depth == 0):
            depth += {"(": 1, "{": 1, ")": -1, "}": -1}.get(self.mask[j], 0)
            j += 1
        return (i, j + 1), j + 1

    def comment_after(self, pos):
        n = self.mask.find("\n", pos)
        for p, t in self.comments.items():
            if pos <= p < (n if n >= 0 else len(self.mask)):
                return t
        return None


def loop_values(head, env):
    m = re.match(r"\s*(?:[\w:]+\s+)+(\w+)\s*=\s*([^;]+);\s*\1\s*(<=?|!=)\s*"
                 r"([^;]+);\s*(?:\+\+\s*\1|\1\s*\+\+|\1\s*\+=\s*([^;]+))\s*$",
                 head)
    if not m:
        return None
    try:
        a, b = evaluate(m[2], env), evaluate(m[4], env)
        step = evaluate(m[5], env) if m[5] else 1
    except ValueError:
        return None
    if step <= 0:
        return None
    vals = range(a, b + (m[3] == "<="), step)
    return (m[1], vals) if len(vals) <= 256 else None


# ------------------------------------------------------------ the source set

class Project:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.sources, self.warnings, self._index = [], [], None
        self.root = next((p for p in self.path.parents
                          if (p / "src" / "devices").is_dir()), None)
        seen, todo = set(), [self.path]
        while todo:
            p = todo.pop(0)
            if p in seen or not p.is_file():
                continue
            seen.add(p)
            src = Source(p)
            self.sources.append(src)
            folder = p.parent
            stems = {p.stem} if p == self.path else set()
            for inc in re.findall(r'^[ \t]*#include\s+"([^"/]+\.(?:h|ipp))"',
                                  src.raw, re.M):
                if (folder / inc).is_file():
                    todo.append(folder / inc)
                    stems.add(Path(inc).stem)
            if p.suffix != ".cpp":
                todo += [folder / f"{s}.cpp" for s in sorted(stems)]
                continue
            for s in sorted(stems):
                todo += [folder / f"{s}.h", folder / f"{s}.cpp"]
                todo += sorted(folder.glob(f"{s}_*.cpp"))
        self.refresh()

    def refresh(self):
        self.funcs = defaultdict(list)
        self.bases, self.env = {}, {}
        for s in self.sources:
            for f in s.funcs:
                self.funcs[f.name].append(f)
            for c, b in s.bases.items():
                self.bases.setdefault(c, b)
            for k, v in s.env.items():
                self.env.setdefault(k, v)

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)

    def lineage(self, cls):
        out, todo = [], [cls]
        while todo:
            c = todo.pop(0)
            if c and c not in out:
                out.append(c)
                todo += self.bases.get(c, [])
        return out

    def find(self, cls, name, want=None):
        have = [f for f in self.funcs.get(name, ())
                if want is None or want in f.params]
        for c in self.lineage(cls):
            for f in have:
                if f.cls == c:
                    return f
        return None

    def find_map(self, cls, name):
        f = self.find(cls, name, "address_map")
        if f or not self.root:
            return f
        if self._index is None:             # one pass over the device tree
            self._index = {}
            for p in (self.root / "src" / "devices").rglob("*"):
                if p.suffix not in (".cpp", ".h", ".ipp"):
                    continue
                t = p.read_text(encoding="utf-8", errors="replace")
                if "address_map" in t or p.suffix == ".h":
                    for m in re.finditer(r"\b(\w+)::(\w+)\s*\(\s*address_map"
                                         r"\s*&\s*\w*\s*\)\s*\{", t):
                        self._index[m[1], m[2]] = p
                    for m in re.finditer(r"\bclass\s+(\w+)(?:\s+final)?\s*:"
                                         r"\s*([^{};]*)\{", t):
                        self.bases.setdefault(m[1], re.findall(
                            r"public\s+(\w+)", m[2]))
        for c in self.lineage(cls):
            if (c, name) in self._index:
                src = Source(self._index[c, name])
                self.sources.append(src)
                keep = dict(self.bases)
                self.refresh()
                self.bases = {**keep, **self.bases}
                return self.find(c, name, "address_map")
        return None

    def tag(self, cls, expr, env=None):
        """Turn m_maincpu, m_bank[1] or "maincpu" into a device tag."""
        expr = expr.strip().lstrip("*&").strip()
        m = re.search(r'"([^"]*)"', expr)
        if m:
            return m[1]
        m = re.fullmatch(r"(?:this->)?(\w+)((?:\[[^\]]+\])*)", expr)
        if not m:
            return expr
        name, idx = m[1], []
        for i in re.findall(r"\[([^\]]+)\]", m[2]):
            try:
                idx.append(evaluate(i, {**self.env, **(env or {})}))
            except ValueError:
                idx.append(i)
        lineage = self.lineage(cls) if cls else []
        hits = []
        for s in self.sources:
            for f in re.finditer(r"\b" + name + r"\s*\(\s*\*this\s*,\s*"
                                 r"([^;{}]*?)\)", s.code):
                a = s.code.index("(", f.start())
                args = split_top(s.code[a + 1:close(s.mask, a)])
                owner = next((c for x, y, c in s.class_spans
                              if x < f.start() < y), None)
                hits.append((lineage.index(owner) if owner in lineage else 99,
                             args[1:]))
            if hits and not idx:
                pass
        short = re.sub(r"^m_", "", name)
        if not hits or '"' not in hits[0][1][0] if hits else True:
            return short + "".join(f"_{i}" for i in idx)
        args = min(hits, key=lambda h: h[0])[1]
        fmt = args[0].strip().strip('"')
        if re.search(r"%0?\d*[uxXdc]", fmt):
            try:
                base = evaluate(args[1], self.env) if len(args) > 1 else 0
            except ValueError:
                base = (ord(args[1].strip("'"))
                        if re.fullmatch(r"'.'", args[1]) else 0)
            if idx and isinstance(idx[0], int):
                n = base + idx[0]
                return re.sub(r"%(0?\d*)([uxXdc])", lambda q: (
                    chr(n) if q[2] == "c" else format(
                        n, q[1] + {"u": "d"}.get(q[2], q[2]))), fmt, count=1)
            return short
        return fmt or short

    # ------------------------------------------------------------ machines

    def machines(self):
        out = []
        code = self.sources[0].code
        mask = self.sources[0].mask
        for m in re.finditer(r"^[ \t]*(GAMEL?|COMP|CONS|SYST)\s*\(", mask,
                             re.M):
            a = split_top(code[m.end():close(mask, m.end() - 1)])
            i = 3 if m[1].startswith("GAME") else 4
            if len(a) < i + 7 and len(a) <= 9:
                continue
            full = re.findall(r'"((?:\\.|[^"\\])*)"', a[9])
            maker = re.findall(r'"((?:\\.|[^"\\])*)"', a[8])
            out.append({"name": a[1], "parent": a[2], "config": a[i],
                        "class": a[i + 2], "init": a[i + 3], "year": a[0],
                        "title": full[0] if full else a[1],
                        "maker": maker[0] if maker else ""})
        return out

    def configure(self, machine):
        """Follow the machine configuration; return {tag: device}."""
        cfg = {"devices": {}, "overrides": [], "ram": {}}
        f = self.find(machine["class"], machine["config"], "machine_config")
        if not f:
            raise ConvertError(f"machine configuration {machine['class']}::"
                               f"{machine['config']} was not found in the "
                               "files read")
        self._config(f, machine["class"], cfg, {}, 0)
        return cfg

    def _config(self, f, cls, cfg, env, depth):
        if depth > 20:
            return
        local, devs = {}, cfg["devices"]

        def device(expr):
            expr = expr.strip()
            return local.get(expr) or self.tag(cls, expr, env)

        def run(span):
            for st in f.src.statements(*span):
                if st[0] == "for":
                    lv = loop_values(st[1], {**self.env, **env})
                    for v in lv[1] if lv else [None]:
                        if lv:
                            env[lv[0]] = v
                        run(st[2])
                    continue
                if st[0] == "if":
                    run(st[2])
                    continue
                s = st[1]
                m = re.match(r"MCFG_(?:MACHINE|VIDEO)_START_OVERRIDE\s*\(\s*"
                             r"(\w+)\s*,\s*(\w+)", s)
                if m:
                    cfg["overrides"].append((m[1], m[2]))
                    continue
                m = re.search(r'config\.device_remove\(\s*([^)]*)\)', s)
                if m:
                    devs.pop(device(m[1]), None)
                    continue
                m = re.fullmatch(r"(?:(\w+)::)?(\w+)\s*(?:<([^()]*)>)?\s*\(\s*"
                                 r"config\s*(?:,.*)?\)", s)
                g = m and self.find(m[1] or cls, m[2], "machine_config")
                if g:
                    sub = dict(env)
                    for p, v in zip(g.tparams, split_top(m[3] or "")):
                        try:
                            sub[p] = evaluate(v, {**self.env, **env})
                        except ValueError:
                            pass
                    self._config(g, cls, cfg, sub, depth + 1)
                    continue
                # z80_device &audiocpu(Z80(config, "audiocpu", ...));
                who = None
                d = re.search(r"\b([A-Z_][A-Z0-9_]*)\s*\(\s*config"
                              r"(?:\.replace\(\))?\s*,", s)
                if d:
                    a = s.index("(", d.start())
                    e = close(re.sub(r'"[^"]*"', lambda q: "_" * len(q[0]), s),
                              a)
                    args = split_top(s[a + 1:e])
                    who = device(args[1])
                    devs.pop(who, None)
                    devs[who] = {"type": d[1], "maps": {}, "options": []}
                    q = re.search(r'set_default_size\("(\d+)([KM]?)"\)', s)
                    if q:
                        cfg["ram"][who] = int(q[1]) << {
                            "": 0, "K": 10, "M": 20}[q[2]]
                    r = re.match(r"[\w:<>]+\s*&\s*(\w+)\s*[(=]", s)
                    if r:
                        local[r[1]] = who
                for c in re.finditer(r"(?:([\w\[\]]+|subdevice<\w+>"
                                     r"\(\"[^\"]+\"\))\s*(?:->|\.)\s*|"
                                     r"\)\s*\.\s*)(set_addrmap|set_map|"
                                     r"set_default_size|set_\w+_map|"
                                     r"set_options|set_addr_width|set_stride)"
                                     r"\s*\(", s):
                    e = close(re.sub(r'"[^"]*"', lambda q: "_" * len(q[0]), s),
                              c.end() - 1)
                    args = split_top(s[c.end():e])
                    t = device(c[1]) if c[1] else who
                    dev = devs.setdefault(t, {"type": "", "maps": {},
                                              "options": []})
                    if c[2] == "set_default_size":
                        q = re.fullmatch(r'"(\d+)([KM]?)"', args[0])
                        if q:
                            cfg["ram"][t] = int(q[1]) << {
                                "": 0, "K": 10, "M": 20}[q[2]]
                    elif c[2].endswith("map"):
                        n = re.fullmatch(r"&?\s*(\w+)::(\w+)(?:<(.*)>)?",
                                         args[-1])
                        if not n:
                            self.warn(f"{t}: map given as '{args[-1]}' is not "
                                      "a plain function, skipped")
                            continue
                        sp = (args[0].split("::")[-1]
                              if c[2] == "set_addrmap" else "banked"
                              if c[2] == "set_map" else
                              {"memory": "program", "m1": "opcodes"}.get(
                                  c[2][4:-4], c[2][4:-4]))
                        dev["maps"][SPACE_NAMES.get(sp, sp.lower())] = (
                            n[1], n[2], split_top(n[3] or ""), dict(env))
                    else:
                        dev["options"].append((c[2], args))
        run((f.start, f.end))

    def sizes(self, machine, cfg):
        """Bytes in each ROM region and RAM device, as shipped."""
        out = dict(cfg["ram"])
        for s in self.sources:
            for m in re.finditer(r"\bROM_START\s*\(\s*" + re.escape(
                    machine["name"]) + r"\s*\)", s.mask):
                body = s.code[m.end():s.mask.find("ROM_END", m.end())]
                for n in re.finditer(r"ROM_REGION\w*\(\s*([^,]+),"
                                     r"\s*\"([^\"]+)\"", body):
                    try:
                        out[n[2]] = evaluate(n[1], s.env)
                    except ValueError:
                        pass
        return out

    # --------------------------------------------------------------- banks

    def banks(self, machine, cfg):
        """{tag: {entry: (region, offset, kind)}, ...} from configure_entry
        and configure_entries calls this machine can reach."""
        cls, out = machine["class"], {}
        self.known = self.sizes(machine, cfg)
        roots = [self.find(cls, n) for n in
                 ("driver_start", "machine_start", "video_start",
                  machine["init"])]
        for c, n in cfg["overrides"]:
            roots += [g for s in self.sources
                      for g in self._override(s, c, n)]
        done, todo, live = set(), [r for r in roots if r], 0
        while todo:
            f = todo.pop(0)
            if id(f) in done:
                continue
            done.add(id(f))
            body = f.src.mask[f.start:f.end]
            live += len(re.findall(r"\binstall_\w+\s*\(", body))
            for m in re.finditer(r"\b(?:(\w+)::)?(\w+)\s*(?:<[^;()]*>)?\s*\(",
                                 body):
                g = self.find(m[1] if m[1] in self.bases else cls, m[2])
                if g and "address_map" not in g.params:
                    todo.append(g)
            if "configure_entr" in body or "set_base" in body:
                self._bank_body(f, cls, out)
        if live:
            self.warn(f"at start-up the driver also installs {live} item(s) "
                      "from code, such as a cartridge; those are not shown")
        return out

    def _override(self, s, cls, name):
        for m in re.finditer(r"MACHINE_START_MEMBER\s*\(\s*(\w+)\s*,\s*" +
                             re.escape(name) + r"\s*\)\s*\{", s.mask):
            if m[1] == cls or m[1] in self.lineage(cls):
                yield Func(s, m[1], name, "", [], m.end(),
                           close(s.mask, m.end() - 1))

    def _bank_body(self, f, cls, out):
        alias, env, refs = {}, dict(self.env), {}

        def value(e):
            """evaluate(), knowing the sizes of ROM regions and RAM."""
            def size(m):
                a = alias.get(m[1], m[1])
                t = self.tag(cls, a, env)
                return str(self.known.get(t, m[0]))
            return evaluate(re.sub(r'(memregion\("[^"]+"\)|\b\w+)(?:->|\.)'
                                   r"(?:size|bytes)\(\)", size, e), env)

        def where(e):
            """Resolve a pointer expression to (region, offset, kind)."""
            e = e.strip()
            while e.startswith("(") and close(e, 0) == len(e) - 1:
                e = e[1:-1].strip()
            e = re.sub(r"^\((?:[\w:]+\s*\*+)\)\s*", "", e)
            m = re.fullmatch(r"&\s*([\w>.()\"-]+)\[(.+)\]", e)
            if m:
                r, o, k = where(m[1])
                return r, o + value(m[2]), k
            parts = split_top(e, "+")
            if len(parts) > 1:
                r, o, k = where(parts[0])
                return r, o + value(" + ".join(f"({p})"
                                               for p in parts[1:])), k
            if e in alias:
                try:
                    return where(alias[e])
                except (ValueError, RecursionError):
                    if not e.startswith("m_"):
                        raise
            m = re.fullmatch(r'(?:machine\(\)\.root_device\(\)\.)?memregion'
                             r'\(\s*"([^"]+)"\s*\)->base\(\)', e)
            if m:
                return m[1], 0, "ROM"
            m = re.fullmatch(r"(\w+(?:\[[^\]]+\])?)(?:->|\.)"
                             r"(base|pointer|get|target|data)\(\)|"
                             r"(\w+(?:\[[^\]]+\])?)", e)
            if not m:
                raise ValueError(e)
            if m[1] in alias:
                try:
                    return where(f"{alias[m[1]]}->{m[2]}()")
                except (ValueError, RecursionError):
                    if not m[1].startswith("m_"):
                        raise
            t = self.tag(cls, m[1] or m[3], env)
            return t, 0, ("RAM" if "ram" in t.lower() or m[2] == "pointer"
                          else "ROM" if "rom" in t.lower() or m[2] == "base"
                          else "")

        def fixed(s):
            m = re.fullmatch(r"(membank\(\s*\"[^\"]+\"\s*\)|\w+(?:\[[^\]]+\])?)"
                             r"(?:->|\.)set_base\((.*)\)", s)
            if m:
                t = self.tag(cls, refs.get(m[1], m[1]), env)
                try:
                    out.setdefault(t, {"entries": {}, "more": None})[
                        "entries"].setdefault(-1, where(m[2]))
                except (ValueError, IndexError):
                    pass

        def run(span):
            for st in f.src.statements(*span):
                if st[0] == "stmt" and "set_base" in st[1]:
                    fixed(st[1])
                    continue
                if st[0] == "for":
                    m = re.fullmatch(r"\s*(?:const\s+)?auto\s*[&*]?\s*(\w+)"
                                     r"\s*:\s*(\w+)\s*", st[1])
                    if m:
                        for i in range(self._count(m[2])):
                            refs[m[1]] = f"{m[2]}[{i}]"
                            run(st[2])
                        continue
                    lv = loop_values(st[1], env)
                    for v in lv[1] if lv else [None]:
                        if lv:
                            env[lv[0]] = v
                        run(st[2])
                    continue
                if st[0] == "if":
                    try:
                        yes = value(st[1])
                    except ValueError:
                        yes = 1
                        if "configure_entr" in f.src.mask[slice(*st[2])]:
                            self.warn(f"{f.cls}::{f.name}: assumed 'if "
                                      f"({st[1]})' is true for its banks")
                    run(st[2] if yes else st[3] or (0, 0))
                    continue
                s = st[1]
                m = re.fullmatch(r"(\w+)()\s*=\s*([^=].*)", s)
                if m and "configure_entr" not in s:
                    alias[m[1]] = m[3]
                    env.pop(m[1], None)
                    continue
                m = re.fullmatch(r"(?:const\s+)?[\w:]+\s*(?:const\s*)?[*&]?\s*"
                                 r"(?:const\s+)?(\w+)\s*(?:=\s*(.+)|\((.+)\))",
                                 s)
                if m and "configure_entr" not in s:
                    val = m[2] or m[3]
                    try:
                        env[m[1]] = value(val)
                    except ValueError:
                        alias[m[1]] = val
                    continue
                for c in re.finditer(r"((?:membank\(\s*\"[^\"]+\"\s*\)|"
                                     r"[\w]+(?:\[[^\]]+\])?))(?:->|\.)"
                                     r"configure_entr(y|ies)\s*\(", s):
                    e = close(re.sub(r'"[^"]*"', lambda q: "_" * len(q[0]), s),
                              c.end() - 1)
                    self._bank_call(cls, c, split_top(s[c.end():e]), env,
                                    where, value, refs, out)
        run((f.start, f.end))

    def _count(self, name):
        for s in self.sources:
            m = re.search(r"_array<\s*(?:\w+\s*,\s*)?(\w+)\s*>\s+" + name +
                          r"\b|\b" + name + r"\[(\w+)\]\s*;", s.code)
            if m:
                try:
                    return evaluate(m[1] or m[2], self.env)
                except ValueError:
                    pass
        return 0

    def _bank_call(self, cls, c, args, env, where, value, refs, out):
        t = self.tag(cls, refs.get(c[1], c[1]), env)
        bank = out.setdefault(t, {"entries": {}, "more": None})
        try:
            first = value(args[0])
            region, off, kind = where(args[1] if c[2] == "y" else args[2])
            step = value(args[3]) if c[2] == "ies" else 0
        except (ValueError, IndexError):
            self.warn(f"bank '{t}': could not work out configure_entr{c[2]}"
                      f"({', '.join(args)})")
            return
        try:
            n = value(args[1]) if c[2] == "ies" else 1
        except ValueError:
            n, bank["more"] = 2, args[1]
        for i in range(min(n, 4096)):
            bank["entries"][first + i] = (region, off + i * step, kind)


# ----------------------------------------------------------- address map model

class Handler:
    """What answers a read or a write."""

    def __init__(self, kind, label, entry):
        self.kind, self.label, self.entry = kind, label, entry


class Entry:
    def __init__(self, lo, hi, mirror=0):
        self.lo, self.hi, self.mirror = lo, hi, mirror
        self.read = self.write = None       # None: leave alone, "none": empty
        self.umask = None
        self.view = None                    # view installed by this entry
        self.into = None                    # (view, variant) it belongs to
        self.comment = self.source = None


class IntervalMap:
    def __init__(self, size):
        self.cuts, self.vals = [0, size], [(None, None)]
        self.kept = []

    def _cut(self, a):
        i = bisect.bisect_left(self.cuts, a)
        if i == len(self.cuts) or self.cuts[i] != a:
            self.cuts.insert(i, a)
            self.vals.insert(i, self.vals[i - 1])
        return i

    def paint(self, lo, hi, fn):
        hi = min(hi, self.cuts[-1] - 1)
        if lo > hi:
            return
        i, j = self._cut(lo), None
        j = self._cut(hi + 1) if hi + 1 < self.cuts[-1] else len(self.vals)
        for k in range(i, j):
            self.vals[k] = fn(self.vals[k])

    def keep(self, lo, hi):
        if lo < self.cuts[-1]:
            self._cut(lo)
            self.kept.append((lo, min(hi, self.cuts[-1] - 1)))
            if hi + 1 < self.cuts[-1]:
                self._cut(hi + 1)

    def drop_rest(self):
        """Clear everything outside the ranges passed to keep()."""
        for i, a in enumerate(self.cuts[:-1]):
            if not any(lo <= a <= hi for lo, hi in self.kept):
                self.vals[i] = (None, None)

    def items(self):
        for i, v in enumerate(self.vals):
            yield self.cuts[i], self.cuts[i + 1] - 1, v


def words(name):
    name = re.sub(r"<[^>]*>", "", name)
    name = re.sub(r"^m_|_(?:device|state)$", "", name)
    name = re.sub(r"(?:_(?:r|w|rw))(?:8|16|32)?$", "", name)
    return name.replace("_", " ").strip().upper()


class MapReader:
    """Runs an address map function and records its entries in order."""

    def __init__(self, project, cls, devices, bank_tags=()):
        self.p, self.cls, self.devices = project, cls, devices
        self.bank_tags = bank_tags
        self.entries, self.views, self.mask = [], {}, None
        self.statements = self.understood = 0
        self.banked = {}                    # window entry -> bank device tag

    def run(self, cls, name, targs=(), env=None, base=0, clip=None, mirror=0,
            into=None, depth=0):
        f = self.p.find_map(cls, name)
        if not f:
            return False
        if depth > 12:
            raise ConvertError(f"{cls}::{name}: address maps call each other "
                               "in a loop")
        env = {**self.p.env, **f.src.env, **(env or {})}
        for p, v in zip(f.tparams, targs):
            try:
                env[p] = evaluate(v, env)
            except ValueError:
                pass
        param = re.search(r"&\s*(\w+)", f.params)
        param = param[1] if param else "map"
        ctx = (f, cls, env, param, base, clip, mirror, into, depth)
        self._run((f.start, f.end), ctx)
        return True

    def _run(self, span, ctx):
        f, cls, env, param = ctx[:4]
        for st in f.src.statements(*span):
            if st[0] == "for":
                lv = loop_values(st[1], env)
                if not lv:
                    self.p.warn(f"{cls}::{f.name}: loop 'for ({st[1]})' "
                                "could not be unrolled; its entries are missing")
                for v in lv[1] if lv else ():
                    env[lv[0]] = v
                    self._run(st[2], ctx)
            elif st[0] == "if":
                try:
                    yes = evaluate(st[1], env)
                except ValueError:
                    yes = 1
                    self.p.warn(f"{cls}::{f.name}: assumed 'if ({st[1]})' "
                                "is true")
                span = st[2] if yes else st[3]
                if span:
                    self._run(span, ctx)
            else:
                self.statements += 1
                if self._statement(st[1], st[2], ctx):
                    self.understood += 1
                else:
                    self.p.warn(f"{cls}::{f.name}: not understood: "
                                f"{st[1][:100]}")

    def _statement(self, s, pos, ctx):
        f, cls, env, param, base, clip, mirror, into, depth = ctx
        m = re.fullmatch(r"(?:(\w+)::)?(\w+)\s*(?:<(.*)>)?\s*\(\s*" + param +
                         r"\s*\)", s)
        if m:                                       # another_map(map);
            return self.run(m[1] or cls, m[2], split_top(m[3] or ""), env,
                            base, clip, mirror, into, depth + 1)
        m = re.fullmatch(r"(?:const\s+)?[\w:]+\s+(?:const\s+)?(\w+)\s*=\s*(.+)",
                         s)
        if m:
            try:
                env[m[1]] = evaluate(m[2], env)
                return True
            except ValueError:
                return False
        if re.match(r"(?:memory_|address_|auto\b).*=", s):
            return True                             # helper table
        c = chain(s)
        if not c:
            return False
        head, args, calls = c
        if head == f"{param}.global_mask":
            try:
                mask = evaluate(args[0], env)
            except ValueError:
                return False
            if clip is None:                # a device's own mask is not ours
                self.mask = mask
            return True
        if head.startswith(param + "."):
            return head.split(".")[1].startswith("unmap_value")
        if head != param:                           # m_view[0](...)
            m = re.fullmatch(r"(?:this->)?\(?\*?(\w+)\)?((?:\[[^\]]+\])*)"
                             r"\[([^\]]+)\]", head)
            if not m:
                return False
            view = self._view(cls, m[1] + m[2], env)
            into = (view, self._variant(m[3], env))
        if len(args) != 2:
            return False
        try:
            lo, hi = (evaluate(a, env) for a in args)
        except ValueError:
            return False
        e = Entry(lo, hi, mirror)
        e.into = into
        e.comment = f.src.comment_after(pos)
        line = f.src.mask.count("\n", 0, pos) + 1
        e.source = f"{f.src.path.name}:{line}  {s}" + (
            f"  // {e.comment}" if e.comment else "")
        sub = []
        for name, a in calls:
            try:
                known = self._call(e, name, a, cls, env, sub)
            except ValueError:
                known = False
            if not known:
                self.p.warn(f"{cls}::{f.name}: ignored .{name}() on "
                            f"{lo:04X}-{hi:04X}")
        if sub:
            return self._submap(e, sub[0], cls, env, base, clip, into, depth)
        e.lo, e.hi = e.lo + base, e.hi + base
        if clip is not None:
            if e.lo > clip:
                return True
            e.hi = min(e.hi, clip)
        self.entries.append(e)
        return True

    def _view(self, cls, name, env):
        def num(m):
            try:
                return f"[{evaluate(m[1], env)}]"
            except ValueError:
                return m[0]
        return re.sub(r"\[([^\]]+)\]", num, name)

    def _variant(self, expr, env):
        try:
            n = evaluate(expr, env)
        except ValueError:
            return expr, words(expr)
        # prefer the name of an enumeration constant to a bare number
        if re.fullmatch(r"[A-Za-z_]\w*", expr) and not (
                expr.islower() or len(expr) < 3):
            return n, words(expr)
        return n, str(n)

    def _submap(self, e, sub, cls, env, base, clip, into, depth):
        who, fcls, fname = sub
        tag = self.p.tag(cls, who, env) if who else None
        lo, hi = e.lo + base, e.hi + base
        if clip is not None:
            hi = min(hi, clip)
        dev = self.devices.get(tag, {})
        if fcls == "address_map_bank_device" or "banked" in dev.get("maps", {}):
            h = Entry(lo, hi, e.mirror)
            h.into, h.comment, h.source = into, e.comment, e.source
            h.read = h.write = Handler("window", words(tag) + " WINDOW", h)
            self.banked[id(h)] = tag
            self.entries.append(h)
            return True
        n = len(self.entries)
        if self.run(fcls, fname, (), None, lo, hi, e.mirror, into, depth + 1):
            for x in self.entries[n:]:
                x.umask = x.umask or e.umask
                for h in (x.read, x.write):
                    if isinstance(h, Handler) and tag and \
                            h.kind in ("call", "ram"):
                        t = words(tag)
                        if set(h.label.split()) <= PLAIN_WORDS:
                            h.label = t
                        elif t not in h.label:
                            h.label = f"{t} {h.label}".strip()
            return True
        h = Entry(lo, hi, e.mirror)
        h.into, h.umask, h.comment = into, e.umask, e.comment
        h.source = e.source
        h.read = h.write = Handler("call", words(tag or fcls), h)
        self.entries.append(h)
        self.p.warn(f"device map {fcls}::{fname} was not found, shown as one "
                    "block" + ("" if self.p.root else
                               " (no MAME source tree around the driver)"))
        return True

    def _call(self, e, name, a, cls, env, sub):
        def both(h):
            e.read = e.write = h
        if name in ("mirror", "select"):
            e.mirror |= evaluate(a[0], env)
        elif name == "ram":
            both(Handler("ram", "RAM", e))
        elif name == "rom":
            e.read = Handler("rom", "ROM", e)
        elif name == "readonly":
            e.read = Handler("ram", "RAM", e)
        elif name == "writeonly":
            e.write = Handler("ram", "RAM", e)
        elif name in ("unmaprw", "noprw"):
            e.read = e.write = "none"
        elif name in ("unmapr", "nopr"):
            e.read = "none"
        elif name in ("unmapw", "nopw"):
            e.write = "none"
        elif name in ("portr", "portw", "portrw"):
            h = Handler("port", words(self.p.tag(cls, a[0], env)), e)
            if name != "portw":
                e.read = h
            if name != "portr":
                e.write = h
        elif name in ("bankr", "bankw", "bankrw"):
            t = self.p.tag(cls, a[0], env)
            h = Handler("bank", words(t), e)
            h.bank = t
            if name != "bankw":
                e.read = h
            if name != "bankr":
                e.write = h
        elif name == "region":
            r = self.p.tag(cls, a[0], env)
            for h in {e.read, e.write}:
                if isinstance(h, Handler):
                    h.region = r
        elif name == "share":
            t = self.p.tag(cls, a[0], env)
            t = "" if re.search(r"[^\w: .-]", t) else words(t)
            for h in (e.read, e.write):
                if isinstance(h, Handler):
                    h.share = t
            e.share = t
        elif name in ("r", "w", "rw", "m"):
            who = None
            if not a[0].startswith("FUNC"):
                who, a = a[0], a[1:]
            funcs = []
            for x in a:
                m = re.fullmatch(r"FUNC\(\s*([\w:]+)::(\w+)\s*(<.*>)?\s*\)", x)
                if not m:
                    return False
                funcs.append((m[1].split("::")[-1], m[2], m[3] or ""))
            if name == "m":
                sub.append((who, funcs[0][0], funcs[0][1]))
                return True
            for d, fn in zip(name, funcs):
                h = Handler("call", self._name(who, fn, cls, env), e)
                t = None if who else self._through_bank(cls, fn, env)
                if t:
                    h.kind, h.bank = "bank", t
                if d == "r":
                    e.read = h
                else:
                    e.write = h
        elif re.fullmatch(r"l(r|w|rw)(8|16|32|64)[a-z]*", name):
            d = re.fullmatch(r"l(r|w|rw)(8|16|32|64)[a-z]*", name)[1]
            text = [x for x in a if "[" in x]
            for k, t in zip(d, text):
                h = Handler("call", self._lambda(t), e)
                if k == "r":
                    e.read = h
                else:
                    e.write = h
        elif name in ("umask16", "umask32", "umask64"):
            e.umask = evaluate(a[0], env)
            e.width = int(name[5:])
        elif name == "view":
            e.view = self._view(cls, a[0], env)
        elif name in ("mask", "cswidth", "flags", "before_time",
                      "before_delay", "after_delay", "setoffset"):
            pass
        else:
            return False
        return True

    def _through_bank(self, cls, fn, env):
        """The bank a handler function reads through, if it does."""
        f = self.p.find(cls, fn[1])
        if not f:
            return None
        env = dict(env)
        for p, v in zip(f.tparams, split_top(fn[2].strip("<>"))):
            try:
                env[p] = evaluate(v, env)
            except ValueError:
                pass
        t = {self.p.tag(cls, m[1], env) for m in re.finditer(
            r"\b(m_\w+(?:\[\w+\])?)->base\(\)", f.src.code[f.start:f.end])}
        t &= set(self.bank_tags)
        return t.pop() if len(t) == 1 else None

    def _name(self, who, fn, cls, env):
        fcls, func, targ = fn
        if not who:
            n = re.search(r"<\s*([^>]+?)\s*>", targ)
            if not re.search(r"_(?:r|w|rw)(?:8|16|32)?$", func):
                func = re.sub(r"^(?:read|write)_(?=\w)", "", func)
            t = words(func)
            return ("DRIVER CODE" if t in PLAIN_WORDS else t) + (
                f" {n[1].upper()}" if n else "")
        keep = words(func).split()
        while keep and keep[0] in PLAIN_WORDS:
            keep.pop(0)
        while keep and keep[-1] in PLAIN_WORDS:
            keep.pop()
        tag = words(self.p.tag(cls, who, env))
        kind = words(fcls)
        # add the part number when the tag does not already say it
        if (re.search(r"\d{3}", kind) and " " not in kind
                and re.sub(r"\D", "", kind) not in tag):
            tag = f"{tag} ({kind})"
        return " ".join([tag] + [w for w in keep if w not in tag.split()])

    @staticmethod
    def _lambda(text):
        body = text[text.find("{"):]
        m = (re.search(r"\b(m_\w+)", body)
             or re.search(r"\b([a-z]\w{3,})\s*\(", body))
        if m:
            return words(m[1])
        m = re.search(r"return\s+(0[xX][0-9a-fA-F]+|\d+)", body)
        return f"ALWAYS {m[1][2:].upper()}" if m and m[1][:2].lower() == "0x" \
            else "INLINE CODE"


# ------------------------------------------------------------------- painting

def copies(e, limit=1024):
    """(size of the solid stretch from e.lo, mirror offsets, complete?)"""
    size, rest, hi = e.hi - e.lo + 1, e.mirror, e.hi
    while rest & size and size & (size - 1) == 0 and not e.lo & size:
        hi, rest, size = hi + size, rest & ~size, size * 2
    bits = [1 << i for i in range(rest.bit_length()) if rest >> i & 1]
    if 1 << len(bits) > limit:
        return e.hi, [0], e.mirror
    offs = [0]
    for b in bits:
        offs += [o + b for o in offs]
    return hi, sorted(offs), 0


def paint(im, e, limit=1024):
    """Lay an entry over the map, exactly as MAME installs it."""
    hi, offs, missing = copies(e, limit)
    e.ignored = missing
    small = e.hi - e.lo + 1 <= 16 and hi > e.hi
    e.repeats = small

    def lay(side, h, delta):
        def fn(v):
            old = v[side] or ()
            if e.umask is not None:
                old = tuple(x for x in old
                            if x[2] is not None and not x[2] & e.umask)
            else:
                old = ()
            new = old if h == "none" else old + ((h, delta, e.umask),)
            pair = list(v)
            pair[side] = new or None
            return tuple(pair)
        return fn
    for o in offs:
        for side, h in ((0, e.read), (1, e.write)):
            if h is None:
                continue
            if small or hi == e.hi:
                im.paint(e.lo + o, hi + o, lay(side, h, o))
            else:
                im.paint(e.lo + o, e.hi + o, lay(side, h, o))
                im.paint(e.hi + 1 + o, hi + o, lay(side, h, o + 1))


class Seg:
    """A stretch of addresses with the same read and write behaviour."""

    def __init__(self, lo, hi, r, w):
        self.lo, self.hi, self.r, self.w = lo, hi, r, w
        self.notes, self.mirror_of, self.label = [], None, None
        self.dashed = False

    def handlers(self):
        return [x[0] for x in (self.r or ()) + (self.w or ())]

    @property
    def size(self):
        return self.hi - self.lo + 1


def segments(im):
    out = []
    for lo, hi, (r, w) in im.items():
        if not r and not w:
            continue
        p = out[-1] if out else None
        key = [tuple((id(x[0]), x[1] > 0, x[2]) for x in v or ())
               for v in (r, w)]
        if p and p.hi + 1 == lo and p.key == key:
            p.hi = hi
            continue
        s = Seg(lo, hi, r, w)
        s.key = key
        out.append(s)
    # gather runs of mirror images into one block each
    done = []
    for s in out:
        parts = (s.r or ()) + (s.w or ())
        if not all(x[1] > 0 for x in parts):
            done.append(s)
            continue
        ents = [x[0].entry for x in parts]
        src = (min(e.lo for e in ents), max(e.hi for e in ents))
        masks = {e.mirror for e in ents}
        low = min(e.mirror & -e.mirror for e in ents)
        p = done[-1] if done else None
        if (p and p.mirror_of and s.lo - p.hi - 1 < max(low, 1)
                and masks & p.masks):
            p.hi = s.hi
            p.mirror_of = (min(p.mirror_of[0], src[0]),
                           max(p.mirror_of[1], src[1]))
            p.masks |= masks
            continue
        s.mirror_of, s.masks = src, masks
        done.append(s)
    return done


def side_label(side):
    if not side:
        return None
    parts = []
    for h, delta, mask in side:
        t = h.label
        share = getattr(h, "share", "")
        if h.kind == "ram":
            t = "RAM" if not share else (
                f"RAM ({share})" if re.fullmatch(r"SHARE(D|DRAM)?\d*", share)
                else share if "RAM" in share else f"{share} RAM")
        elif h.kind == "rom":
            reg = words(getattr(h, "region", "") or "")
            t = "ROM" if reg in ("", "MAINCPU", "AUDIOCPU") else (
                reg if "ROM" in reg else f"{reg} ROM")
        if t not in parts:
            parts.append(t)
    return " / ".join(parts)


def labels(s):
    """(label, read, write): either one label or a pair."""
    if s.label:
        return s.label, None, None
    if s.mirror_of:
        a, b = s.mirror_of
        return ("MIRROR", a, b), None, None
    r, w = side_label(s.r), side_label(s.w)
    kinds = {h.kind for h in s.handlers()}
    if r == w or w is None and kinds == {"rom"}:
        return r, None, None
    if s.r and s.w and s.r[0][0].kind == "ram" and len(s.r) == 1:
        # RAM whose writes go through a handler (to redraw tiles, say)
        if s.w[0][0].entry is s.r[0][0].entry:
            return (r if r != "RAM" else f"{w} RAM" if "RAM" not in w
                    else w), None, None
    return None, r, w


# ------------------------------------------------------------- figure building

class Out(dict):
    """A mapping to write on one line."""


class FigureBuilder:
    def __init__(self, project, reader, bits, cpu, banks, notes, is_ports,
                 describe=False):
        self.describe = describe
        self.p, self.reader, self.bits = project, reader, bits
        self.banks, self.want_notes, self.ports = banks, notes, is_ports
        self.digits = max(1, -(-bits // 4))
        self.cpu, self.columns = cpu, []
        self.left, self.right = [], []

    def hx(self, a):
        return f"{a:0{self.digits}X}"

    def rng(self, lo, hi):
        return self.hx(lo) if lo == hi else f"{self.hx(lo)}-{self.hx(hi)}"

    def build(self):
        cols = self._build(False)
        if self.busy:                   # too many scattered mirror images
            self.left, self.right = [], []
            cols = self._build(True)
        if self.busy:
            self.left, self.right = [], []
            self.p.warn(f"{self.cpu}: mirrors overlap other entries too finely "
                        "to draw; each entry is shown at its own addresses, "
                        "without the effect of the others' mirrors")
            cols = self._build(True, False)
        return cols

    def _build(self, compact, exact=True):
        """compact: work everything out in full, then show each entry only
        at its own addresses and say which address bits it ignores."""
        limit = 1024 if not compact else (
            1 << 17 if self.bits <= 16 and exact else 1)
        size = 1 << self.bits
        base = IntervalMap(size)
        views = {}
        for e in self.reader.entries:
            if e.into:
                continue
            for v in views.values():            # laid over an earlier view
                v["hidden"].append((e.lo, e.hi))
            if e.view:
                views[e.view] = {"entry": e, "hidden": [], "variants": {}}
                continue
            paint(base, e, limit)
        for e in self.reader.entries:
            if not e.into:
                continue
            name, (num, text) = e.into
            if e.view:
                views[e.view] = {"entry": e, "hidden": [], "variants": {},
                                 "parent": f"{words(name)}_{num}"}
            if name not in views:
                self.p.warn(f"view {name} is filled but never installed")
                continue
            v = views[name]
            for w in views.values():
                if w["entry"] is not e and w["entry"].into == e.into:
                    w["hidden"].append((e.lo, e.hi))
            var = v["variants"].setdefault(num, {"name": text, "entries": []})
            var["entries"].append(e)
        for name, v in views.items():
            e = v["entry"]
            if e.into:
                continue
            tag = Handler("view", f"SWITCHED BY {words(name)}", e)

            def fill(x):
                return x if x[0] or x[1] else (((tag, 0, None),),) * 2
            base.paint(e.lo, e.hi, fill)
        if compact:
            for e in self.reader.entries:
                e.ignored, e.repeats = e.mirror, False
                base.keep(e.lo, e.hi)
            base.drop_rest()
        segs = segments(base)
        self.busy = len(segs) > 400 and exact if compact else (
            len(segs) > 64 and len(segs) > 2 * len(self.reader.entries)
            or any(getattr(e, "ignored", 0) for e in self.reader.entries))
        if self.busy:
            return None
        if not segs:
            return None
        segs = self.fold(segs)
        main = self.overview(segs)
        shapes = {}
        for name, v in views.items():
            key = self.view_shape(v), v.get("parent")
            if key in shapes:
                shapes[key][1].append((name, v["entry"]))
            else:
                shapes[key] = (name, [])
        for name, also in shapes.values():
            self.view_columns(name, views[name], main, also)
        self.bank_columns(segs, main)
        if compact:
            main["gap_label"] = "NOT USED OR MIRRORED"
        elif self.bits <= 16 and not self.ports and main["layout"] == "scale":
            main["gap_label"] = "NOT USED"
        cols = []
        for group in (reversed(self.left), [[main]], self.right):
            for stack in group:
                stack.sort(key=lambda c: -c.get("_at", 0))
                for i, c in enumerate(stack):
                    if i:
                        c["below"] = stack[i - 1]["id"]
                    cols.append(c)
        return cols

    # one-off registers laid over a big area become a note on that area
    def fold(self, segs):
        i = 0
        while i + 2 < len(segs):
            a, b, c = segs[i:i + 3]
            side = next((k for k in (0, 1)
                         if a.key[k] and a.key[k] == b.key[k] == c.key[k]
                         and a.key[1 - k] == c.key[1 - k]), None)
            if (side is None or a.hi + 1 != b.lo or b.hi + 1 != c.lo
                    or b.size * 16 > a.size + c.size or len(a.notes) >= 3
                    or a.mirror_of or b.mirror_of):
                i += 1
                continue
            other = side_label((b.r, b.w)[1 - side])
            verb = "Writes to" if side == 0 else "Reads from"
            a.notes.append(f"{verb} {self.rng(b.lo, b.hi)}: "
                           f"{(other or 'not used').lower()}")
            a.hi = c.hi
            del segs[i + 1:i + 3]
        return segs

    def block(self, s, cells):
        label, r, w = labels(s)
        b = Out(range=self.rng(s.lo, s.hi))
        if isinstance(label, tuple):
            n = label[2] - label[1]
            label = (f"MIRROR{'S' if s.size > 2 * (n + 1) else ''} OF "
                     f"{self.rng(label[1], label[2])}")
            b["label"], b["style"] = label, "hatched"
        elif label:
            b["label"] = label
        elif cells:
            b["read"], b["write"] = r, w
        elif r and w:
            b["label"] = f"READ {r}\nWRITE {w}"
        elif {h.kind for h in s.handlers()} == {"bank"}:
            b["label"] = r or w
        else:
            b["label"] = f"{r} (READ)" if r else f"{w} (WRITE)"
        if s.dashed:
            b["style"] = "dashed"
        notes = list(s.notes)
        if not s.mirror_of and not s.label:
            for e in dict.fromkeys(h.entry for h in s.handlers()):
                if getattr(e, "repeats", False):
                    notes.append(f"{self.rng(e.lo, e.hi)}, repeated")
                if getattr(e, "ignored", 0):
                    notes.append(f"Ignores address bits {e.mirror:X}")
                if self.want_notes and e.comment and len(e.comment) < 90 \
                        and e.comment not in notes:
                    notes.append(e.comment)
        if self.describe and not s.label:
            src = dict.fromkeys(e.source for e in dict.fromkeys(
                h.entry for h in s.handlers()) if e.source)
            if src:
                b["description"] = "\n".join(src)
        if notes:
            b["note"] = "\n".join(dict.fromkeys(notes))
        return b

    def column(self, ident, segs, **extra):
        cells = any(labels(s)[0] is None for s in segs)
        if extra.get("layout") == "scale":
            cells = False
        blocks = []
        for s in sorted(segs, key=lambda s: -s.lo):
            blocks.append(self.block(s, cells))
        return dict(id=ident, **extra, blocks=blocks)

    def kind_of(self, group):
        kinds = {("ram" if h.kind == "ram" else "rom" if h.kind == "rom"
                  else "bank" if h.kind in ("bank", "window", "view")
                  else "io") for s in group for h in s.handlers()
                 if h.kind != "call" or not (
                     isinstance(h.entry.read, Handler)
                     and h.entry.read.kind == "ram")}
        if kinds <= {"ram"}:
            return "RAM"
        names = [t for k, t in (("ram", "RAM"), ("rom", "ROM"),
                                ("bank", "BANKS"), ("io", "I/O"))
                 if k in kinds]
        return " AND ".join([", ".join(names[:-1]), names[-1]]
                            if len(names) > 1 else names)

    def overview(self, segs):
        size = 1 << self.bits
        head = "Z80 PORTS" if self.ports and "Z80" in self.cpu else (
            "PORTS" if self.ports else f"{self.cpu} MEMORY".strip())
        if self.ports or not segs:
            self.details = {}
            main = self.column("MAP", segs, heading=head, layout="even") \
                if segs else None
            return main
        scale = self.bits <= 16
        least = size // 36 if scale else 0x1000
        near = size // 36 if scale else 0x10000
        small = [s for s in segs if s.size < least]
        if not scale and len(segs) <= 16 or not small:
            self.details = {}
            return self.column("MAP", segs, heading=head,
                               layout="scale" if scale else "even")
        groups, cur = [], []
        for s in segs:
            if s.size >= least:
                cur = []
                groups.append(s)
            elif cur and s.lo - cur[-1].hi <= near:
                cur.append(s)
            else:
                cur = [s]
                groups.append(cur)
        shown, details = [], []
        for g in groups:
            if isinstance(g, Seg):
                shown.append(g)
            elif len(g) == 1 and not scale:
                shown.append(g[0])
            else:
                s = Seg(g[0].lo, g[-1].hi, None, None)
                s.r = tuple(x for y in g for x in y.r or ())
                s.label = self.kind_of(g)
                shown.append(s)
                details.append((s, g))
        main = self.column("MAP", shown, heading=head,
                           layout="scale" if scale else "even")
        self.details = {}
        stack = []
        for s, g in details:
            ident = f"D{s.lo:X}"
            more = {"heading": f"{s.label} DETAIL"} if len(g) > 1 else {}
            if any(x.size <= 16 for x in g):
                more["addresses"] = {"right": {"style": "range"}}
            c = self.column(ident, g, **more, zoom=f"MAP@{self.rng(s.lo, s.hi)}")
            c["_at"] = s.lo
            self.details[ident] = (s.lo, s.hi)
            stack.append(c)
        if stack:
            self.right.append(stack)
        return main

    def target(self, lo, hi):
        """The column that shows this range best, and which side it is on."""
        for ident, (a, b) in self.details.items():
            if a <= lo and hi <= b:
                return ident, "right"
        return "MAP", "left"

    def place(self, side, col):
        tiers = self.left if side == "left" else self.right
        if side == "right" and len(tiers) < 2:
            tiers.append([])
        if side == "left" and not tiers:
            tiers.append([])
        tiers[-1 if side == "right" else 0].append(col)

    @staticmethod
    def view_shape(v):
        base = v["entry"].lo
        return (v["entry"].hi - base, tuple(
            (n, x["name"], tuple((
                e.lo - base, e.hi - base, e.mirror) + tuple(
                    side_label(((h, 0, None),)) if isinstance(h, Handler)
                    else h for h in (e.read, e.write)) for e in x["entries"]))
            for n, x in v["variants"].items()))

    def view_columns(self, name, v, main, also=()):
        e = v["entry"]
        same = {words(n): self.rng(x.lo, x.hi) for n, x in also}
        also = [f"{words(n)} offers the same at {self.rng(x.lo, x.hi)}"
                for n, x in also]
        drawn = 0
        for num, var in v["variants"].items():
            im = IntervalMap(1 << self.bits)
            for x in var["entries"]:
                if x.view:
                    h = Handler("view", f"SWITCHED BY {words(x.view)}", x)
                    im.paint(x.lo, x.hi, lambda v, h=h: v if v[0] or v[1]
                             else (((h, 0, None),),) * 2)
                    continue
                paint(im, x)
            for lo, hi in v["hidden"] + [(0, e.lo - 1),
                                         (e.hi + 1, (1 << self.bits) - 1)]:
                im.paint(lo, hi, lambda _: (None, None))
            segs = self.fold(segments(im))
            if not segs:
                continue
            on, side = self.target(e.lo, e.hi)
            if "parent" in v:
                on = re.sub(r"\W+", "", v["parent"])
            ident = re.sub(r"\W+", "", f"{words(name)}_{num}")
            c = self.column(ident, segs,
                            heading=f"{words(name)} = {var['name']}",
                            option=words(name), name=var["name"],
                            zoom=f"{on}@{self.rng(e.lo, e.hi)}",
                            range=self.rng(e.lo, e.hi), layout="even")
            if segs[0].lo > e.lo or segs[-1].hi < e.hi or any(
                    a.hi + 1 < b.lo for a, b in zip(segs, segs[1:])):
                c["gap_label"] = "UNCHANGED"
            drawn += 1
            if drawn > 1:               # one set of zoom lines is enough
                c["zoom"] = {"of": c["zoom"], "connector": "none"}
            c["addresses"] = side if "parent" not in v else next(
                (n for n, tiers in (("left", self.left), ("right", self.right))
                 for t in tiers if any(x["id"] == on for x in t)), "left")
            if same:
                c["same_at"] = same
            if also:
                b = c["blocks"][0]
                b["note"] = "\n".join(filter(None, [b.get("note")] + also))
                also = []
            c["_at"] = e.lo - (num if isinstance(num, int) else 0) / 1e3
            if "parent" not in v:
                self.place(side, c)
            elif not self.attach(on, c):
                self.p.warn(f"view {name}: the view it sits in is not drawn")

    def attach(self, on, col):
        """Put a column one step further out than the column it expands."""
        for tiers in (self.left, self.right):
            for k, t in enumerate(tiers):
                if any(x["id"] == on for x in t):
                    if len(tiers) == k + 1:
                        tiers.append([])
                    tiers[k + 1].append(col)
                    return True
        return False

    def bank_columns(self, segs, main):
        wins = {}
        for e in self.reader.entries:
            for h in (e.read, e.write):
                if isinstance(h, Handler) and h.kind == "bank":
                    spans = wins.setdefault(h.bank, ([], e))[0]
                    if (e.lo, e.hi) not in spans:
                        spans.append((e.lo, e.hi))
        merged = []             # neighbouring windows with the same choices
        for t, (spans, e) in sorted(wins.items(), key=lambda w: w[1][0]):
            spans.sort()
            lo, hi = spans[0]
            table = self.banks.get(t)
            if not table or not table["entries"]:
                self.p.warn(f"bank '{t}': its entries are not set up in a way "
                            "that could be read; only the window is shown")
                continue
            p = merged[-1] if merged else None
            if (p and p["table"] == table and p["hi"] + 1 == lo
                    and not p["more"] and len(spans) == 1
                    and p["into"] == e.into):
                p["tags"].append(t)
                p["hi"] = hi
                continue
            merged.append({"tags": [t], "lo": lo, "hi": hi, "table": table,
                           "win": max(b - a + 1 for a, b in spans),
                           "into": e.into, "more": spans[1:]})
        for w in merged:
            for c in self.bank_column(w):
                if w["into"]:                   # window lives in a view
                    name, (num, _) = w["into"]
                    on = re.sub(r"\W+", "", f"{words(name)}_{num}")
                    if not self.attach(on, c):
                        self.p.warn(f"bank '{w['tags'][0]}': the view it sits "
                                    "in is not drawn")
                        continue
                else:
                    on, side = self.target(w["lo"], w["hi"])
                    if side == "left":
                        self.place("left", c)
                    else:
                        while len(self.right) < 2:
                            self.right.append([])
                        self.right[1].append(c)
                c["zoom"] = f"{on}@{self.rng(w['lo'], w['hi'])}"
                extra = [self.rng(*x) for x in w["more"]]
                if len(extra) > 1:
                    top = c["blocks"][0]
                    top["note"] = "\n".join(filter(None, [
                        top.get("note"), "Also seen at " + ", ".join(extra)]))
                elif extra:
                    c["zoom"] = [c["zoom"]] + [
                        f"{on}@{self.rng(*x)}" for x in w["more"]
                        if self.target(*x)[0] == on]
                c["_at"] = w["lo"]

    def bank_column(self, w):
        """Bank entries, shown at their offsets in the memory behind them."""
        by_region = defaultdict(lambda: defaultdict(list))
        kind = {}
        for i, (region, off, k) in sorted(w["table"]["entries"].items()):
            by_region[region][off].append(i)
            kind[region] = k
        tags = w["tags"]
        name = words(tags[0]) + (f" TO {words(tags[-1])}"
                                 if len(tags) > 1 else "")
        for n, (region, offs) in enumerate(by_region.items()):
            items = sorted(offs.items())
            win = w["win"]
            if any(b[0] - a[0] < win for a, b in zip(items, items[1:])):
                self.p.warn(f"bank '{tags[0]}': entries overlap in "
                            f"'{region}', drawn at their spacing")
                win = min(b[0] - a[0] for a, b in zip(items, items[1:]))
                lapped = True
            else:
                lapped = False
            top = items[-1][0] + win - 1
            more = w["table"]["more"]
            if more:
                top += win
            bits = max(16, -(-top.bit_length() // 4) * 4)
            d = bits // 4

            def rng(a, b):
                return f"{a:0{d}X}-{b:0{d}X}"
            blocks = []

            def text(ids):
                if ids == [-1]:
                    return "AT START"
                ids = [i for i in ids if i >= 0]
                runs = []
                for i in ids:
                    if runs and runs[-1][1] == i - 1:
                        runs[-1][1] = i
                    else:
                        runs.append([i, i])
                t = ", ".join(str(a) if a == b else f"{a}-{b}"
                              for a, b in runs)
                return ("ENTRY " if len(ids) == 1 else "ENTRIES ") + t
            for a, ids in items:
                blocks.append(Out(range=rng(a, a + win - 1), label=text(ids)))
            if lapped:
                blocks[-1]["note"] = (f"Each entry is {w['win']:X} long, so "
                                      "neighbours overlap")
            if len(blocks) > 12:
                a, b = items[3][0], items[-2][0] + win - 1
                even = all(y[0] - x[0] == win for x, y in zip(items, items[1:]))
                if even:
                    blocks[3:-1] = [Out(range=rng(a, b), label=(
                        f"ENTRIES {items[3][1][0]}-{items[-2][1][-1]}\n"
                        f"({len(items) - 4} MORE)"), style="dashed")]
            if more:
                a = items[-1][0] + win
                blocks.append(Out(range=rng(a, a + win - 1), label="AND SO ON",
                                  style="dashed", note="The number of entries "
                                  "depends on how much is fitted"))
            what = words(region)
            k = kind[region]
            if k and k not in what:
                what += f" {k}"
            yield dict(id=re.sub(r"\W+", "", f"B_{tags[0]}" +
                                 (f"_{n}" if n else "")),
                       heading=f"{name}: PART OF {what}",
                       bank=words(tags[0]) if len(tags) == 1 else name,
                       name=what, address_bits=bits,
                       layout="even", blocks=blocks[::-1])


# --------------------------------------------------------------------- output

def scalar(v):
    if v is None:
        return "null"
    if isinstance(v, dict):
        return "{" + ", ".join(
            f"{scalar(k)}: {scalar(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "[" + ", ".join(scalar(x) for x in v) + "]"
    s = str(v)
    if (re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _./()+=@-]*", s)
            and not s.endswith(" ") and s.lower() not in ("null", "none")):
        return s
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace(
        "\n", "\\n") + '"'


def dump(figures, machine, header):
    out = [f"# {h}" for h in header] + [f"machine: {scalar(machine)}", "",
                                        "figures:"]
    for f in figures:
        lead = "  - "
        for k, v in f.items():
            if k != "columns":
                out.append(f"{lead}{k}: {scalar(v)}")
                lead = "    "
        out.append("    columns:")
        for c in f["columns"]:
            lead = "      - "
            for k, v in c.items():
                if k.startswith("_"):
                    continue
                if k == "blocks":
                    out.append("        blocks:")
                    for b in v:
                        body = ", ".join(f"{x}: {scalar(y)}"
                                         for x, y in b.items())
                        out.append(f"          - {{{body}}}")
                else:
                    out.append(f"{lead}{k}: {scalar(v)}")
                    lead = "        "
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def fit_bits(top):
    return next(b for b in (16, 20, 24, 32, 64) if top < 1 << b)


def convert(project, machine, notes=False, only=None, describe=False):
    cfg = project.configure(machine)
    banks = project.banks(machine, cfg)
    figures, readers, used = [], [], set()
    jobs = [(t, d, sp, m) for t, d in cfg["devices"].items()
            for sp, m in d["maps"].items()]
    jobs.sort(key=lambda j: j[2] == "banked")
    for tag, dev, space, (cls, fn, targs, env) in jobs:
        if space == "banked" and tag not in used and not only:
            project.warn(f"{tag}: banked space left out, no map opens a "
                         "window on it")
            continue
        for _ in (0,):
            if only and only not in (tag, f"{tag}-{space}"):
                continue
            rd = MapReader(project, machine["class"]
                           if project.find(machine["class"], fn) else cls,
                           cfg["devices"], banks)
            if not rd.run(cls, fn, targs, env):
                project.warn(f"{tag}: map {cls}::{fn} was not found")
                continue
            if not rd.entries:
                project.warn(f"{tag} {space}: the map is empty")
                continue
            readers.append(rd)
            used |= set(rd.banked.values())
            top = max(e.hi for e in rd.entries)
            ports = space == "io"
            whole = max(e.hi | e.mirror for e in rd.entries)
            if rd.mask is not None:
                bits = rd.mask.bit_length()
                for e in rd.entries:
                    e.lo, e.hi = e.lo & rd.mask, (
                        e.hi & rd.mask if e.hi - e.lo <= rd.mask else rd.mask)
                    e.mirror &= rd.mask
                bits = max(bits, 4)
            elif ports:
                bits = 8 if whole < 256 else fit_bits(whole)
            elif space == "banked":
                bits = max(fit_bits(top), 16)
                for call, a in dev["options"]:
                    try:
                        w = evaluate(a[2 if call == "set_options" else 0],
                                     project.env)
                        if call != "set_stride" and top < 1 << w <= 1 << 32:
                            bits = w
                    except (ValueError, IndexError):
                        pass
            else:
                bits = ADDRESS_BITS.get(dev["type"], 16)
                if top >= 1 << bits and not SIXTEEN_BIT.match(dev["type"]):
                    bits = fit_bits(top)
                elif top >= 1 << bits:
                    project.warn(f"{tag}: the driver maps up to {top:X}, more "
                                 f"than a {dev['type']} can address; cut off")
            if whole >= 1 << bits:
                for e in rd.entries:
                    e.mirror &= (1 << bits) - 1
            cpu = dev["type"].strip("_").replace("_", " ")
            if space == "banked":
                cpu = f"{words(tag)} BANKED"
            for e in rd.entries:
                h = e.read
                if (isinstance(h, Handler) and h.kind == "call"
                        and (e.hi - e.lo + 1) * 10 >= 9 << bits):
                    project.warn(f"{tag} {space}: nearly all of it is one "
                                 "handler, so the real decoding is in driver "
                                 "code that this tool cannot follow")
            fb = FigureBuilder(project, rd, bits, cpu, banks, notes, ports,
                               describe)
            cols = fb.build()
            if not cols:
                project.warn(f"{tag} {space}: nothing is connected in this map")
                continue
            what = {"program": "Memory Map", "io": "I/O Port Map",
                    "data": "Data Map", "opcodes": "Opcode Fetch Map",
                    "banked": "Banked Space"}.get(space, f"{space} Map")
            fig = {"id": f"{tag}-{space}".replace(":", "_"),
                   "title": f"{machine['title']}: {tag} {what}"}
            if ports:
                fig["space"] = "ports"
            if bits != (8 if ports else 16):
                fig["address_bits"] = bits
            fig["columns"] = cols
            figures.append(fig)
    if not figures:
        raise ConvertError(f"{machine['name']}: no address maps found"
                           + (f" for '{only}'" if only else ""))
    # the main processor first, then in the order the driver adds them
    figures.sort(key=lambda f: not f["id"].startswith("maincpu"))
    rel = project.path
    if project.root:
        rel = project.path.relative_to(project.root)
    head = [f"{machine['title']} ({machine['maker']}, {machine['year']})",
            f"Generated by mame2memmap.py from {rel.as_posix()}, "
            f"machine '{machine['name']}'.",
            "Names come from the driver's own identifiers. Edit freely."]
    return dump(figures, machine["title"], head), figures, readers


def expand(names):
    """Expand wildcards here, because Windows shells do not."""
    out = []
    for n in names:
        out += (sorted(glob.glob(n)) or [n]) if glob.has_magic(n) \
            and not Path(n).exists() else [n]
    return out


def main():
    ap = argparse.ArgumentParser(
        description="Generate memmap.py input from a MAME driver.")
    ap.add_argument("files", nargs="+", help="MAME driver .cpp files")
    ap.add_argument("-m", "--machine", action="append",
                    help="short name of the machine (default: the first one); "
                    "may be repeated")
    ap.add_argument("--map", help="only this device or map, e.g. maincpu or "
                    "maincpu-io")
    ap.add_argument("--list", action="store_true",
                    help="list the machines in the file")
    ap.add_argument("--notes", action="store_true",
                    help="keep comments from the driver as notes")
    ap.add_argument("--describe", action="store_true",
                    help="add each block's source line as its description, "
                    "for memmap_html.py")
    ap.add_argument("-o", "--outdir", default=".", help="output folder")
    a = ap.parse_args()
    failed = False
    for name in expand(a.files):
        try:
            p = Project(name)
            ms = p.machines()
            if not ms:
                raise ConvertError("no GAME, COMP, CONS or SYST lines here; "
                                   "is this the main driver file?")
            if a.list:
                for m in ms:
                    print(f"{m['name']:<16}{m['year']}  {m['title']}")
                continue
            for want in a.machine or [ms[0]["name"]]:
                hit = [m for m in ms if m["name"] == want]
                if not hit:
                    raise ConvertError(f"there is no machine '{want}'; "
                                       "try --list")
                p.warnings = []
                text, _, readers = convert(p, hit[0], a.notes, a.map,
                                           a.describe)
                out = Path(a.outdir)
                out.mkdir(parents=True, exist_ok=True)
                path = out / f"{want}.yaml"
                path.write_text(text, encoding="utf-8")
                n = sum(r.statements for r in readers)
                ok = sum(r.understood for r in readers)
                print(f"{path}: {len(readers)} maps, {ok} of {n} map "
                      "statements understood")
                for w in p.warnings:
                    print(f"  note: {w}", file=sys.stderr)
        except (ConvertError, OSError) as e:
            print(f"{name}: error: {e}", file=sys.stderr)
            failed = True
    return failed


if __name__ == "__main__":
    sys.exit(main())
