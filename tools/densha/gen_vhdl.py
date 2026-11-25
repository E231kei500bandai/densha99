#!/usr/bin/env python3
"""Emit src/densha_const_pkg.vhd from consts.py and tables.py (architecture §9,
ruling R30). The VHDL never types a shared number itself; this file writes them.

    python3 tools/densha/gen_vhdl.py [--camera C] [-o PATH]

Drafted with generative AI (Claude Opus, Stage 1 coder session); no course
starting point.

What is emitted:
  * every public value in consts.py, by shape: int -> integer; str -> string;
    tuple of ints -> int_array; tuple of equal-length int tuples -> int_matrix;
    a tuple of namedtuples (ROUTE) -> one int_array per numeric field.
    The HUD layout specs (HUD_*, BANNERS) are emitted compiled, below; CAMERAS
    is emitted as the one selected camera. Any other shape is an error, so a new
    kind of constant cannot be silently dropped.
  * a consts name that collides with an identifier of src/densha_pkg.vhd (the
    HUD attribute A_GREEN against aspect_t's A_GREEN) gets the prefix C_.
  * ROW_BITS, COL_BITS, DEPTH_BITS from consts.py, or from render.py until the
    Stage 0b move lands (R34).
  * the selected camera's tables.Params: integers as CAM_<FIELD>, tables as
    <FIELD> (ZLUT, HILL, ...).
  * the glyph ROMs FONT and FONT_OUT, padded with blank glyphs to
    2^GLYPH_CODE_BITS codes so every code is defined; GLYPH_<NAME> codes.
  * the compiled text screens as a text program (see TEXT PROGRAM below).
  * FLD_<NAME>: view_t field numbers in record order (densha_pkg.view_field),
    then the frame-setup derived values.
The text-program encoding follows the Stage 0 HUD and will be revised with the
Stage 0b look; nothing else here depends on the look.
"""
import argparse
import hashlib
import os
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "densha"

from . import consts as C          # noqa: E402
from . import tables as T          # noqa: E402
from . import view as V            # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(os.path.dirname(HERE))
PKG_PATH = os.path.join(PROJECT, "src", "densha_const_pkg.vhd")
TYPES_PKG = os.path.join(PROJECT, "src", "densha_pkg.vhd")

INT_MIN, INT_MAX = -(1 << 31), (1 << 31) - 1
LAYOUT_SPECS = ("HUD_DRIVE", "HUD_CALIB", "BANNERS", "CAMERAS")
WIDTH_NAMES = ("ROW_BITS", "COL_BITS", "DEPTH_BITS")

# Lateral dimensions (mm off the centreline) and the sums the renderer forms
# from them; each must fit LATERAL_BITS (carry-in item 5). Missing names are
# skipped so the look rework can drop one without breaking the generator.
LATERAL_TERMS = (
    ("RAIL_HALF_GAUGE", "RAIL_HEAD_HALF"), ("TIE_HALF_LEN",), ("BALLAST_HALF",),
    ("GANTRY_LAT", "GANTRY_HALF_W"), ("GANTRY_HALF_W",), ("PLATFORM_EDGE", "PLATFORM_YELLOW"),
    ("PLATFORM_BACK",), ("SIGN_LAT", "SIGN_BOARD_HALF_W"), ("SIGN_POST_HALF_W",),
)
# Known R34 fault: PLATFORM_BACK = 7600 needs 13 bits; LATERAL_BITS becomes 13 in
# Stage 0b. Tolerated (and reported in the header) only while LATERAL_BITS is 12.
PENDING_LATERAL = {12: ("PLATFORM_BACK",)}

VHDL_RESERVED = set("""abs access after alias all and architecture array assert attribute begin
block body buffer bus case component configuration constant disconnect downto else elsif end
entity exit file for function generate generic group guarded if impure in inertial inout is
label library linkage literal loop map mod nand new next nor not null of on open or others out
package port postponed procedure process pure range record register reject rem report return
rol ror select severity signal shared sla sll sra srl subtype then to transport type unaffected
units until use variable wait when while with xnor xor context force parameter release
protected sequence property assume cover fairness restrict vmode vprop vunit default""".split())

# text program kinds
TK_FIELD, TK_CODE, TK_SEL, TK_DIG, TK_NOTCH, TK_RCP = range(6)
# FIELD entry packing: F = enable mask | blink << TXT_BLINK_BIT | shadow << TXT_SHADOW_BIT,
# D = up to TXT_SEL_MAX attributes of TXT_ATTR_BITS each
TXT_MASK_BITS = 16
TXT_BLINK_BIT = TXT_MASK_BITS
TXT_SHADOW_BIT = TXT_MASK_BITS + 1
TXT_ATTR_BITS = 4
TXT_SEL_MAX = 4
DERIVED = ("thr_ok", "brk_ok", "all_ok")


class GenError(Exception):
    pass


# ------------------------------------------------------------------ model
class Const(object):
    """One emitted constant: kind is int | str | array | matrix."""

    def __init__(self, name, kind, value, note=""):
        self.name, self.kind, self.value, self.note = name, kind, value, note


def _is_int(v):
    return isinstance(v, int)          # bool is an int: emitted as 0 / 1


def _check_int(name, v):
    v = int(v)
    if not INT_MIN <= v <= INT_MAX:
        raise GenError("{} = {} does not fit a VHDL integer".format(name, v))
    return v


def _type_identifiers():
    with open(TYPES_PKG) as f:
        text = f.read()
    names = set()
    for m in re.finditer(r"type\s+\w+\s+is\s*\(([^)]*)\)", text, re.I):
        names.update(w.strip().upper() for w in m.group(1).split(","))
    for m in re.finditer(r"\b(?:constant|type|subtype|function)\s+(\w+)", text, re.I):
        names.add(m.group(1).upper())
    return names


def camera_by_name(name):
    if name not in T.CAMERAS:
        raise GenError("unknown camera {!r}; have {}".format(name, sorted(T.CAMERAS)))
    return T.CAMERAS[name]


def default_camera():
    for name, f, h in C.CAMERAS:
        if (f, h) == (C.LOG2_FOCAL, C.LOG2_CAM_H):
            return name
    raise GenError("consts LOG2_FOCAL/LOG2_CAM_H match no entry of CAMERAS")


def lateral_report():
    """(violations, pending): lateral terms that do not fit LATERAL_BITS."""
    lim = 1 << C.LATERAL_BITS
    bad = []
    for terms in LATERAL_TERMS:
        if not all(hasattr(C, t) for t in terms):
            continue
        v = sum(getattr(C, t) for t in terms)
        if not 0 <= v < lim:
            bad.append(("+".join(terms), v))
    allowed = PENDING_LATERAL.get(C.LATERAL_BITS, ())
    pending = [b for b in bad if b[0] in allowed]
    return [b for b in bad if b[0] not in allowed], pending


def _consts_entries(rename):
    out = []
    for name, v in vars(C).items():
        if name.startswith("_") or not name[0].isupper():
            continue
        if isinstance(v, type) or callable(v):
            continue                                     # namedtuple classes
        if name in LAYOUT_SPECS:
            continue
        vname = rename.get(name, name)
        if isinstance(v, str):
            out.append(Const(vname, "str", v))
        elif _is_int(v):
            out.append(Const(vname, "int", _check_int(name, v)))
        elif isinstance(v, tuple) and all(_is_int(x) for x in v):
            out.append(Const(vname, "array", [_check_int(name, x) for x in v]))
        elif (isinstance(v, tuple) and v and all(hasattr(x, "_fields") for x in v)):
            for fld in v[0]._fields:
                vals = [getattr(x, fld) for x in v]
                if all(_is_int(x) for x in vals):
                    out.append(Const("{}_{}".format(vname, fld.upper()), "array",
                                     [_check_int(name, x) for x in vals]))
                elif not all(isinstance(x, str) for x in vals):
                    raise GenError("{}.{}: mixed field".format(name, fld))
                # string fields (station names) are not used by the hardware
        elif (isinstance(v, tuple) and v and all(isinstance(x, tuple) for x in v)
              and all(_is_int(y) for x in v for y in x) and len(set(map(len, v))) == 1):
            out.append(Const(vname, "matrix", [[_check_int(name, y) for y in x] for x in v]))
        else:
            raise GenError("consts.{}: no VHDL shape for {!r}".format(name, type(v)))
    return out


def _width_entries(have):
    out = []
    from . import render as R
    for w in WIDTH_NAMES:
        if w in have:
            continue
        if not hasattr(R, w):
            raise GenError("{} is in neither consts.py nor render.py".format(w))
        out.append(Const(w, "int", getattr(R, w), "from render.py until the R34 move"))
    return out


def _camera_entries(cam, p):
    out = [Const("CAMERA_NAME", "str", cam)]
    for fld in p._fields:
        v = getattr(p, fld)
        if _is_int(v):
            out.append(Const("CAM_" + fld.upper(), "int", _check_int(fld, v)))
        elif isinstance(v, tuple) and all(_is_int(x) for x in v):
            out.append(Const(fld.upper(), "array", [_check_int(fld, x) for x in v]))
        else:
            raise GenError("Params.{}: no VHDL shape".format(fld))
    return out


GLYPH_NAMES = {" ": "SPACE", ".": "DOT", ":": "COLON", "!": "BANG", "-": "MINUS", "+": "PLUS",
               "[": "LBRACKET", "]": "RBRACKET", "(": "LPAREN", ")": "RPAREN", "/": "SLASH",
               ">": "GT", "<": "LT", "?": "QUESTION", ",": "COMMA", "=": "EQUALS"}


def glyph_ident(name):
    if name in GLYPH_NAMES:
        return "GLYPH_" + GLYPH_NAMES[name]
    if re.match(r"^[A-Z0-9]+$", name):
        return "GLYPH_" + name
    raise GenError("glyph {!r} has no VHDL name".format(name))


def _font_entries():
    n = 1 << C.GLYPH_CODE_BITS
    if len(T.FONT) > n:
        raise GenError("font has more glyphs than GLYPH_CODE_BITS allows")
    blank = [0] * 8
    font = [list(g) for g in T.FONT] + [blank] * (n - len(T.FONT))
    out_ = [list(g) for g in T.FONT_OUT] + [blank] * (n - len(T.FONT_OUT))
    out = [Const("FONT", "matrix", font, "8x8 glyph rows, bit 7 = leftmost; LUT ROM"),
           Const("FONT_OUT", "matrix", out_, "shadow mask; LUT ROM"),
           Const("GLYPH_COUNT", "int", len(T.FONT))]
    for name, code in sorted(T.CODES.items(), key=lambda kv: kv[1]):
        out.append(Const(glyph_ident(name), "int", code))
    return out


# ------------------------------------------------------------ text program
def field_ids():
    ids = dict((name, i) for i, (name, _) in enumerate(V.FIELDS))
    for j, d in enumerate(DERIVED):
        ids[d] = len(V.FIELDS) + j
    return ids


def _pack(vals, bits):
    acc = 0
    for i, v in enumerate(vals):
        if not 0 <= v < (1 << bits):
            raise GenError("packed value {} wider than {} bits".format(v, bits))
        acc |= v << (bits * i)
    return acc


def encode_line(line, fid):
    """Entries for one compiled TextLine: a FIELD header then one entry per cell.
    Each entry is (kind, a, b, c, d, e, f)."""
    ops = []
    for fl in line.fields:
        if isinstance(fl.attr, C.AttrSel):
            if len(fl.attr.attrs) > TXT_SEL_MAX:
                raise GenError("AttrSel with more than {} attrs".format(TXT_SEL_MAX))
            attr, asel, apack = -1, fid[fl.attr.field], _pack(fl.attr.attrs, TXT_ATTR_BITS)
        else:
            attr, asel, apack = fl.attr, -1, 0
        if fl.enable is None:
            en, mask = -1, 0
        else:
            en, mask = fid[fl.enable.field], fl.enable.mask
        if not 0 <= mask < (1 << TXT_MASK_BITS):
            raise GenError("enable mask wider than {} bits".format(TXT_MASK_BITS))
        flags = mask | (int(bool(fl.blink)) << TXT_BLINK_BIT) | (int(bool(fl.shadow)) << TXT_SHADOW_BIT)
        ops.append((TK_FIELD, fl.col, attr, asel, apack, en, flags))
        for cell in fl.cells:
            k = cell[0]
            if k == "c":
                ops.append((TK_CODE, cell[1], 0, 0, 0, 0, 0))
            elif k == "sel":
                if len(cell[2]) > TXT_SEL_MAX:
                    raise GenError("Sel with more than {} texts".format(TXT_SEL_MAX))
                ops.append((TK_SEL, fid[cell[1]], _pack(cell[2], C.GLYPH_CODE_BITS), 0, 0, 0, 0))
            elif k == "dig":
                ops.append((TK_DIG, fid[cell[1]], cell[2], cell[3], 0, 0, 0))
            elif k == "notch":
                ops.append((TK_NOTCH, fid[cell[1]], cell[2], 0, 0, 0, 0))
            elif k == "rcp":
                ops.append((TK_RCP, cell[1], cell[2], 0, 0, 0, 0))
            else:
                raise GenError("unknown cell kind {!r}".format(k))
    return ops


def text_program():
    """(ops, lines, screens, banner_line) for the generated tables."""
    fid = field_ids()
    ops, lines, screens = [], [], {}
    for sname, screen in (("DRIVE", T.SCREEN_DRIVE), ("CALIB", T.SCREEN_CALIB)):
        screens[sname] = (len(lines), len(screen))
        for ln in screen:
            enc = encode_line(ln, fid)
            lines.append((ln.y0, ln.scale, len(ops), len(enc), ln.ncells))
            ops.extend(enc)
    banner_line = []
    for b in T.BANNER_LINES:
        if b is None:
            banner_line.append(-1)
            continue
        enc = encode_line(b, fid)
        banner_line.append(len(lines))
        lines.append((b.y0, b.scale, len(ops), len(enc), b.ncells))
        ops.extend(enc)
    return ops, lines, screens, banner_line


def _text_entries():
    ops, lines, screens, banner_line = text_program()
    out = [Const("TK_" + n, "int", i) for i, n in
           enumerate(("FIELD", "CODE", "SEL", "DIG", "NOTCH", "RCP"))]
    for n in ("TXT_MASK_BITS", "TXT_BLINK_BIT", "TXT_SHADOW_BIT", "TXT_ATTR_BITS", "TXT_SEL_MAX"):
        out.append(Const(n, "int", globals()[n]))
    for i, col in enumerate("KIND A B C D E F".split()):
        out.append(Const("TXT_" + col, "array", [op[i] for op in ops],
                         "text program column; LUT ROM" if i == 0 else ""))
    for i, col in enumerate(("Y0", "SCALE", "START", "LEN", "NCELLS")):
        out.append(Const("TLINE_" + col, "array", [ln[i] for ln in lines]))
    for sname, (first, count) in screens.items():
        out.append(Const("SCREEN_{}_FIRST".format(sname), "int", first))
        out.append(Const("SCREEN_{}_COUNT".format(sname), "int", count))
    out.append(Const("BANNER_LINE", "array", banner_line, "per banner_t; -1 = none"))
    return out


def _field_entries():
    fid = field_ids()
    out = [Const("FLD_" + n.upper(), "int", i) for n, i in sorted(fid.items(), key=lambda kv: kv[1])]
    out.append(Const("FIELD_COUNT", "int", len(V.FIELDS)))
    return out


def build(camera=None):
    """The list of Const entries, in emission order, and the header notes."""
    cam = camera or default_camera()
    p = camera_by_name(cam)
    bad, pending = lateral_report()
    if bad:
        raise GenError("lateral constants do not fit LATERAL_BITS={}: {}".format(
            C.LATERAL_BITS, bad))
    types = _type_identifiers()
    rename = dict((n, "C_" + n) for n in vars(C) if n.upper() in types)
    entries = _consts_entries(rename)
    have = set(e.name for e in entries)
    entries += _width_entries(have)
    entries += _camera_entries(cam, p)
    entries += _font_entries()
    entries += _text_entries()
    entries += _field_entries()
    names = [e.name.upper() for e in entries]
    dup = sorted(set(n for n in names if names.count(n) > 1))
    if dup:
        raise GenError("duplicate VHDL names: {}".format(dup))
    clash = sorted(set(names) & (VHDL_RESERVED | {t.upper() for t in types}))
    if clash:
        raise GenError("names clash with VHDL or densha_pkg: {}".format(clash))
    notes = ["camera {}".format(cam)]
    if rename:
        notes.append("renamed (collide with densha_pkg): " + ", ".join(
            "{} -> {}".format(k, v) for k, v in sorted(rename.items())))
    for name, v in pending:
        notes.append("PENDING R34: {} = {} does not fit LATERAL_BITS = {}".format(
            name, v, C.LATERAL_BITS))
    return entries, notes


# ------------------------------------------------------------------- emit
def _ints(vals, indent, width=96):
    lines, cur = [], indent
    for i, v in enumerate(vals):
        tok = str(v) + ("," if i < len(vals) - 1 else "")
        if len(cur) + len(tok) + 1 > width and cur.strip():
            lines.append(cur.rstrip())
            cur = indent
        cur += tok + " "
    lines.append(cur.rstrip())
    return "\n".join(lines)


def _aggregate(vals, indent):
    if len(vals) == 1:
        return "(0 => {})".format(vals[0])
    return "(\n" + _ints(vals, indent + "  ") + ")"


def emit(entries, notes, inputs_hash):
    o = []
    o.append("-- densha_const_pkg: GENERATED by tools/densha/gen_vhdl.py. Do not edit.")
    o.append("-- Source of truth: tools/densha/consts.py and tools/densha/tables.py.")
    for n in notes:
        o.append("-- " + n)
    o.append("-- inputs sha256 " + inputs_hash)
    o.append("--")
    o.append("-- Arrays are ROMs: read them through a register (architecture §7a). Small ones")
    o.append("-- become LUTs; which one infers what is stated where the renderer reads it.")
    o.append("")
    o.append("package densha_const_pkg is")
    o.append("")
    o.append("  type int_array  is array (natural range <>) of integer;")
    o.append("  type int_matrix is array (natural range <>, natural range <>) of integer;")
    o.append("")
    for e in entries:
        if e.note:
            o.append("  -- " + e.note)
        if e.kind == "int":
            o.append("  constant {} : integer := {};".format(e.name, e.value))
        elif e.kind == "str":
            if '"' in e.value:
                raise GenError("string with a quote: " + e.name)
            o.append('  constant {} : string := "{}";'.format(e.name, e.value))
        elif e.kind == "array":
            n = len(e.value)
            if n == 0:
                o.append("  constant {} : int_array(0 to -1) := (others => 0);".format(e.name))
            else:
                o.append("  constant {} : int_array(0 to {}) := {};".format(
                    e.name, n - 1, _aggregate(e.value, "   ")))
        elif e.kind == "matrix":
            n, m = len(e.value), len(e.value[0])
            rows = [_aggregate(r, "     ").replace("\n", " ") if m == 1 else
                    "(" + ", ".join(str(x) for x in r) + ")" for r in e.value]
            if n == 1:
                body = "(0 => {})".format(rows[0])
            else:
                body = "(\n" + ",\n".join("    " + r for r in rows) + ")"
            o.append("  constant {} : int_matrix(0 to {}, 0 to {}) := {};".format(
                e.name, n - 1, m - 1, body))
        else:
            raise GenError(e.kind)
    o.append("")
    o.append("end package;")
    return "\n".join(o) + "\n"


def inputs_hash():
    h = hashlib.sha256()
    for f in ("consts.py", "tables.py", "font.py", "view.py", "gen_vhdl.py"):
        with open(os.path.join(HERE, f), "rb") as fh:
            h.update(fh.read())
    with open(TYPES_PKG, "rb") as fh:
        h.update(fh.read())
    return h.hexdigest()


def generate(camera=None):
    entries, notes = build(camera)
    return emit(entries, notes, inputs_hash())


def main(argv=None):
    ap = argparse.ArgumentParser(description="emit densha_const_pkg.vhd")
    ap.add_argument("--camera", default=None, help="camera name (default: the one in consts.py)")
    ap.add_argument("-o", "--output", default=PKG_PATH)
    a = ap.parse_args(argv)
    text = generate(a.camera)
    with open(a.output, "w", newline="\n") as f:
        f.write(text)
    print(a.output)


if __name__ == "__main__":
    main()
