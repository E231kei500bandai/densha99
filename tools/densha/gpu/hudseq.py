"""The Stage 5c frame-setup sequencer as the VHDL runs it (design section
22.6): it reads only the packed tables (hudpack) and the frame's flag
vector and registers, and writes the frame's tables:

  shape table   the enabled shapes and discs, each moved by its register
  run lists     plate, under, over, z: (face, y, first cell, cells, fill,
                clip, vscale, hscale), in program order within a list
  cell RAMs     (x, code): one for the type (plate, under, over), one for
                the stamp face (z)

Pass 1 walks the text entries for their widths (and each "g" group's
total), pass 2 places them. tests/test_s5c_hw.py holds tables() turned back
into a FrameSetup equal to hudprog.frame (and so to hud2.frame_setup); the
VHDL testbench dumps its tables and compares them with tables() word for
word.

Integers only; every operation is one the VHDL has.
"""
from collections import namedtuple

from . import hudpack as K

Tables = namedtuple("Tables", "shapes runs cells zcells clocks")
SRow = namedtuple("SRow", "disc y0 y1 xl sl xr sr grad colour")
RRow = namedtuple("RRow", "face y c0 n fill clip cx0 cx1 cy0 cy1 vscale hscale")
LIST_BASE = (56, 0, 48, 60)        # run RAM index of each list's first run: plate, under, over, z
LIST_MAX = (4, 48, 8, 4)
SHAPE_MAX = 128
CELL_MAX = 512
ZCELL_MAX = 64


def terms(fv):
    """The term bits from the flag vector."""
    p = K.pack()
    off = {}
    sh = 0
    for name, w in p["flags"]:
        off[name] = (sh, w)
        sh += w
    out = [1]
    for t in p["terms"][1:]:
        s, w = off[t[0]]
        out.append(int(((fv >> s) & ((1 << w) - 1)) == t[1]))
    return out


def _ok(cond, tb):
    for i in cond:
        if not tb[i]:
            return False
    return True


def kmul(k, v):
    """A register coefficient (K_CODE) times the register: a mux."""
    if k == 0:
        return 0
    if k == 1:
        return v
    if k == 2:
        return -v
    return v << 4


def _dig(tok, bcd):
    """A digit token's code, or None when its leading-zero rule omits it."""
    _, field, nib, top = tok
    v = bcd[field]
    if top != K.TOP_NONE and nib > 0:
        zero = True
        for n in range(nib, top + 1):
            if (v >> (n << 2)) & 15:
                zero = False
        if zero:
            return None
    d = (v >> (nib << 2)) & 15
    return K.DIGITS0 + d if d < 10 else K.MINUS


def _codes(t, bcd, p):
    out = []
    for tok in p["toks"][t.tok0:t.tok0 + t.ntok]:
        if tok[0] == "lit":
            out.append(tok[1])
        else:
            c = _dig(tok, bcd)
            if c is not None:
                out.append(c)
    return out


def _width(face, codes, hscale):
    f = K.FACES[face]
    w = 0
    for c in codes:
        w += f["adv"][c]
    if codes and codes[-1] != K.SPACE:
        w -= f["gap"]
    return (w + f["slant"]) << (hscale - 1)


def tables(fv, regs, bcd):
    """The frame's tables from the flag vector, the registers (lo, hi, hh,
    w) and the BCD fields (DIG_FIELDS order)."""
    p = K.pack()
    tb = terms(fv)
    conds = p["conds"]
    rv = (0,) + tuple(regs)
    # gpu_hud_seq's cycles, state by state: 2 an entry (its row and its condition's
    # terms, then the test), 2 a token of an enabled text entry plus 2 (the walk's
    # end, the width or the run), 1 for each loop's end and the pass change
    clocks = 1 + 2 * len(p["shapes"]) + 1 + 2 * (2 * len(p["texts"]) + 1)
    shapes = []
    for s in p["shapes"]:
        if not _ok(conds[s.cond], tb):
            continue
        v = rv[s.reg]
        shapes.append(SRow(s.disc, s.y0 + kmul(s.k[0], v), s.y1 + kmul(s.k[1], v), s.xl + kmul(s.k[2], v), s.sl,
                           s.xr + kmul(s.k[3], v), s.sr, s.grad, s.colour))
    assert len(shapes) <= SHAPE_MAX
    texts = p["texts"]
    en = []
    width = []
    tot = [0] * len(texts)
    head = -1
    acc = 0
    for i, t in enumerate(texts):
        ok = _ok(conds[t.cond], tb)
        en.append(ok)
        if not ok:
            width.append(0)
            continue
        codes = _codes(t, bcd, p)
        clocks += 2 * (2 * t.ntok + 2)
        w = _width(t.face, codes, t.hscale)
        width.append(w)
        if K.ALIGNS[t.align] == "a":
            acc += t.x + w
        else:
            if head >= 0:
                tot[head] = acc
            head = i
            acc = w
    if head >= 0:
        tot[head] = acc
    runs = [[], [], [], []]
    cells, zcells = [], []
    end = 0
    for i, t in enumerate(texts):
        if not en[i]:
            continue
        w = width[i]
        al = K.ALIGNS[t.align]
        x = t.x
        if al == "c":
            x = x - (w >> 1)
        elif al == "r":
            x = x - w
        elif al == "a":
            x = end + t.x
        elif al == "g":
            x = x - (tot[i] >> 1)
        end = x + w
        ram = zcells if t.dest == 3 else cells
        c0 = len(ram)
        adv = K.FACES[t.face]["adv"]
        codes = _codes(t, bcd, p)
        for c in codes:
            ram.append((x, c))
            x += adv[c]
        v = rv[t.reg]
        runs[t.dest].append(RRow(t.face, t.y + t.ky * v, c0, len(codes), t.fill, t.clip, t.cx0, t.cx1,
                                 t.cy0 + t.kc0 * v, t.cy1 + t.kc1 * v, t.vscale, t.hscale))
    for k in range(4):
        assert len(runs[k]) <= LIST_MAX[k], (k, len(runs[k]))
    assert len(cells) <= CELL_MAX and len(zcells) <= ZCELL_MAX
    return Tables(shapes, runs, cells, zcells, clocks)


def frame_tables(view, st, sight=True):
    """tables() for a view and HUD state, with hudprog.flags as the flags
    unit (the VHDL's flags unit is held equal to it through these tables)."""
    from . import hudprog as P
    d, r = P.flags(view, st)
    if not sight:
        d["sight"] = 0
    bcd = tuple(int(d[f]) for f in K.DIG_FIELDS)
    return tables(K.flag_vector(d), (r["lo"], r["hi"], r["hh"], r["w"]), bcd), d


def to_frame(view, st, sight=True):
    """The tables as a hud2.FrameSetup (offline: for the equality test)."""
    import numpy as np
    from . import hud2
    from . import hudprog as P
    tb, d = frame_tables(view, st, sight)
    p = K.pack()
    shapes = []
    for s in tb.shapes:
        if s.grad:
            g = s.grad - 1
            fill = ("grad", p["grad_y"][g], tuple(p["grad_rom"][p["grad_base"][g]:p["grad_base"][g] + p["grad_len"][g]]))
        else:
            fill = ("solid", s.colour)
        if s.disc:
            shapes.append(hud2.Disc(s.xl, s.y0, p["disc_r"][s.y1], fill))
        else:
            shapes.append(hud2.Shape(s.y0, s.y1, s.xl, s.sl, s.xr, s.sr, fill))

    def fill(r):
        b = p["fill_base"][r.fill]
        n = K.FACES[r.face]["rows"]
        return np.asarray(p["fill_rom"][b:b + n], dtype=np.int64)

    def vrun(r, ram):
        clip = (r.cx0, r.cx1, r.cy0, r.cy1) if r.clip else None
        return hud2.VRun(K.FACE_IDS[r.face], r.y, tuple(ram[r.c0:r.c0 + r.n]), fill(r), clip, r.vscale, r.hscale)

    plates = []
    for r in tb.runs[0]:
        f = K.FACES[r.face]
        fl = fill(r)
        top = 1
        plates.append(hud2.ARun(K.FACE_IDS[r.face], r.y, tuple(tb.cells[r.c0:r.c0 + r.n]), r.vscale,
                                tuple(int(x) for x in fl[top:top + 28])))
        assert f["rows"] >= top + 28
    under = [vrun(r, tb.cells) for r in tb.runs[1]]
    over = [vrun(r, tb.cells) for r in tb.runs[2]]
    z = [vrun(r, tb.zcells) for r in tb.runs[3]]
    gauge = None if d["calib"] else P.gauge_regs(view, st, d)
    band = hud2.alarm_band() + (d["blink"] == 1,) if d["band_on"] else None
    banner = ("stamp", None, None, band) if hud2.CLASS.get(d["ban"], 0) != 0 else None
    gold = bool(d["all_ok"] and d["blink"])
    return hud2.FrameSetup(view, st, bool(d["calib"]), shapes, under, z, gauge, banner, gold, tuple(plates), over)
