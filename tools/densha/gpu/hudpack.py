"""The Stage 5c screen program packed into the integer tables the VHDL's
ROMs hold (design section 22.6): built once from hudprog.program(), read by
the sequencer model (hudseq.py) and written out by tools/gen_vhdl_hud.py.

An offline file: it calls hud2's builders through hudprog. Everything the
hardware reads is a plain integer in a table here.

  FLAGS       the frame's flag fields (name, width), packed LSB first into
              one vector: the VHDL flags unit drives exactly these
  TERMS       (field, value) pairs; term 0 is "always"
  CONDS       each a tuple of COND_TERMS term indices (0 pads)
  SHAPES      shape and disc entries (ShapeW)
  TEXTS       text entries (TextW), in program order
  TOKS        token words (TOK_*), shared between entries with equal tokens
  FILLS       per-ROM-row fill tables of the text runs (FILL_BASE, FILL_ROM)
  GRADS       the shapes' graded fills (GRAD_Y, GRAD_LEN, GRAD_BASE, GRAD_ROM)
  DISC_H      a disc's half width by radius and row (hudhw.disc_span's table)
  FACES       per face: advance, gap, slant, rows, cell, offsets, slots
"""
from collections import namedtuple

from .. import consts as C
from ..view import Banner
from . import hud2
from . import hudart2 as A
from . import hudhw
from . import hudprog as P

FACE_IDS = ("H", "W", "T", "Q", "P", "Z", "E")
FACE_OF = {n: i for i, n in enumerate(FACE_IDS)}
ALIGNS = ("l", "c", "r", "a", "g")
REGS = (None, "lo", "hi", "hh", "w")
DEST_IDS = {"plate": 0, "under": 1, "over": 2, "z": 3}
DIG_FIELDS = ("time_bcd", "score_bcd", "dist_bcd", "speed_bcd", "err_bcd", "b_notch", "limit_bcd", "p_notch")
COND_TERMS = 6
K_CODE = {0: 0, 1: 1, -1: 2, 16: 3}       # a register coefficient: 0, +v, -v, +16 v
TOP_NONE = 7                               # a digit with no leading-zero rule
DIGITS0 = A.CODES["0"]
MINUS = A.CODES["-"]
SPACE = A.CODES[" "]

ShapeW = namedtuple("ShapeW", "cond disc y0 y1 xl sl xr sr grad colour reg k")
# disc: 1 for a disc (then xl = cx, y0 = cy, y1 = r's index in DISC_R); grad: 0 a solid
# colour, else 1 + the GRADS index; k: four K_CODE values (y0, y1, xl, xr)
TextW = namedtuple("TextW", "cond face x y align tok0 ntok reg ky clip cx0 cx1 cy0 cy1 kc0 kc1 dest fill "
                            "vscale hscale")


def _flag_fields(conds):
    """Every field a condition reads, with the width of its largest value
    (at least 1)."""
    width = {}
    for cond in conds:
        for f, v in cond:
            width[f] = max(width.get(f, 1), int(v).bit_length())
    width["ban"] = 4
    width["aspect"] = 2
    width["rank_n"] = 3
    return tuple(sorted(width.items()))


def _codes(text):
    return [A.CODES[c] for c in hud2._split(text)]


def _tokens(it):
    """An item's token words: ("lit", code) or ("dig", field, nibble, top)."""
    out = []
    for t in it.toks:
        if isinstance(t, hud2.Txt):
            out += [("lit", c) for c in _codes(t.text)]
        elif isinstance(t, hud2.Dig):
            out.append(("dig", DIG_FIELDS.index(t.field), t.nibble, TOP_NONE if t.top < 0 else t.top))
        else:
            raise AssertionError(("a Sel left in a program entry", it))
    return tuple(out)


def _plate_fill(run_fill):
    """Face E's fill indexed by its ROM row (hudhw._plate's clamp on k =
    rr - top, done here)."""
    f = A.ARCADE["E"]
    out = []
    for rr in range(f.rows):
        k = rr - f.top
        k = 0 if k < 0 else (len(run_fill) - 1 if k >= len(run_fill) else k)
        out.append(int(run_fill[k]))
    return tuple(out)


def build():
    shapes_p, texts_p = P.program()
    conds = [()]
    cond_of = {(): 0}
    for e in list(shapes_p) + list(texts_p):
        if e.cond not in cond_of:
            cond_of[e.cond] = len(conds)
            conds.append(e.cond)
    flags = _flag_fields(conds)
    terms = [None]
    term_of = {}
    for cond in conds:
        assert len(cond) <= COND_TERMS, cond
        for t in cond:
            if t not in term_of:
                term_of[t] = len(terms)
                terms.append(t)
    cond_rows = [tuple(term_of[t] for t in c) + (0,) * (COND_TERMS - len(c)) for c in conds]

    disc_r = sorted(set(e.disc.r for e in shapes_p if isinstance(e, P.DiscE)))
    grads = []
    grad_of = {}

    def fill_of(fill):
        if fill[0] == "solid":
            return 0, int(fill[1])
        key = (fill[1], tuple(int(x) for x in fill[2]))
        if key not in grad_of:
            grad_of[key] = len(grads)
            grads.append(key)
        return 1 + grad_of[key], 0

    shapes = []
    for e in shapes_p:
        c = cond_of[e.cond]
        if isinstance(e, P.DiscE):
            d = e.disc
            g, col = fill_of(d.fill)
            shapes.append(ShapeW(c, 1, d.cy, disc_r.index(d.r), d.cx, 0, 0, 0, g, col, 0, (0, 0, 0, 0)))
            continue
        s = e.shape
        g, col = fill_of(s.fill)
        k = tuple(K_CODE[x] for x in e.k)
        shapes.append(ShapeW(c, 0, s.y0, s.y1, s.xl, s.sl, s.xr, s.sr, g, col, REGS.index(e.reg), k))

    toks = []
    tok_of = {}
    fills = []
    fill_of_t = {}
    texts = []
    for e in texts_p:
        it = e.item
        tk = _tokens(it)
        if tk not in tok_of:
            tok_of[tk] = len(toks)
            toks += list(tk)
        if e.dest == "plate":
            fl = _plate_fill(e.fill)
        elif e.fill is not None:
            fl = tuple(int(x) for x in e.fill)
        else:
            fl = tuple(int(x) for x in hud2.fill_table(it.size, it.style))
        if fl not in fill_of_t:
            fill_of_t[fl] = len(fills)
            fills.append(fl)
        clip = it.clip if it.clip is not None else (0, 0, 0, 0)
        texts.append(TextW(cond_of[e.cond], FACE_OF[it.size], it.x, it.y, ALIGNS.index(it.align), tok_of[tk], len(tk),
                           REGS.index(e.reg), e.ky, int(it.clip is not None), clip[0], clip[1], clip[2], clip[3],
                           e.kclip[0], e.kclip[1], DEST_IDS[e.dest], fill_of_t[fl], e.vscale, e.hscale))
    fill_base, fill_rom = [], []
    for fl in fills:
        fill_base.append(len(fill_rom))
        fill_rom += list(fl)
    grad_y, grad_len, grad_base, grad_rom = [], [], [], []
    for y, t in grads:
        grad_y.append(y)
        grad_len.append(len(t))
        grad_base.append(len(grad_rom))
        grad_rom += list(t)
    disc_h = []
    for r in disc_r:
        row = []
        for j in range(r + 1):
            xa, xb = hudhw.disc_span(j, hud2.Disc(0, 0, r, None))
            row.append(-xa)
            assert xb == -xa, (r, j, xa, xb)
        disc_h.append(tuple(row))
    return dict(flags=flags, terms=tuple(terms), conds=tuple(cond_rows), shapes=tuple(shapes), texts=tuple(texts),
                toks=tuple(toks), fill_base=tuple(fill_base), fill_rom=tuple(fill_rom), grad_y=tuple(grad_y),
                grad_len=tuple(grad_len), grad_base=tuple(grad_base), grad_rom=tuple(grad_rom),
                disc_r=tuple(disc_r), disc_h=tuple(disc_h))


def faces():
    """Per face (FACE_IDS order): adv by code, gap, slant, rows, cell, the
    row offset per ROM row, slot by code, depth, the rank kind (0 ink, 1
    outer, 2 later cell wins: face E), and TOP: the first screen row of a
    run at y is y - TOP."""
    out = []
    for n in FACE_IDS:
        if n == "E":
            f = A.ARCADE[n]
            out.append(dict(adv=tuple(f.adv), gap=0, slant=0, rows=f.rows, cell=f.cell, off=tuple(f.off),
                            slots=tuple(f.slots), depth=2, rank=2, top=0, nslot=f.rom.shape[0]))
            continue
        f = A.VF[n]
        out.append(dict(adv=tuple(f.adv), gap=f.gap, slant=f.slant_px, rows=f.rows, cell=f.cell, off=tuple(f.off),
                        slots=tuple(f.slots), depth=f.depth, rank=0 if f.depth == 1 or f.edge == "ink" else 1,
                        top=f.top, nslot=f.rom.shape[0]))
    return tuple(out)


PACK = None
FACES = None


def pack():
    global PACK, FACES
    if PACK is None:
        PACK = build()
        FACES = faces()
    return PACK


def flag_vector(d):
    """The packed flag vector of hudprog.flags' dict (LSB first in FLAGS
    order)."""
    v = 0
    sh = 0
    for name, w in pack()["flags"]:
        x = int(d[name])
        assert 0 <= x < (1 << w), (name, x, w)
        v |= x << sh
        sh += w
    return v


def _check():
    """Facts the VHDL leans on (asserted when packed)."""
    p = pack()
    assert len(A.NAMES) <= 64
    assert len(p["terms"]) <= 256 and len(p["conds"]) <= 256
    for s in p["shapes"]:
        assert -2048 <= s.y0 < 2048 and -2048 <= s.y1 < 2048
        assert -32768 <= s.xl < 32768 and -32768 <= s.xr < 32768
        assert -32 <= s.sl < 32 and -32 <= s.sr < 32
    for t in p["texts"]:
        assert -1024 <= t.x < 1024 and -2048 <= t.y < 2048 and t.ky in (-1, 0, 1)
        assert t.kc0 in (-1, 0, 1) and t.kc1 in (-1, 0, 1) and t.ntok < 64
        assert t.vscale in (1, 2) and t.hscale in (1, 2)
        assert t.hscale == 1 or t.ntok == 1, "hscale 2: one cell (the rank letter)"
    assert Banner.BN_TIME_OVER < 16 and C.H_ACTIVE == 800
