#!/usr/bin/env python3
"""Emit the 3D engine's generated VHDL from the twin (Stage 1b, ruling R59).

    python3 tools/gen_vhdl_gpu.py            write the four files below
    python3 tools/gen_vhdl_gpu.py --check    exit 1 if a committed file is stale

Drafted with generative AI (Claude Opus, Stage 1b coder session); no course
starting point.

Outputs (never edit them by hand):
  src/gpu_a_const_pkg.vhd  every integer of tools/densha/gpu/consts.py as G_<NAME>,
                         the cost block as G_COST_<FIELD>, and the small tables the
                         engine reads as LUTs (model records, sections, the lineside
                         index, fog, texture geometry, the scene build's model ids)
  src/gpu_c_rom_pkg.vhd  the block-ROM contents, one word array per memory
  src/gpu_d_mems.vhd     one entity per block memory (gpu_mem_<name>), each in two
                         forms behind the generic G_FLAT: false (synthesis) writes one
                         array per block in the shape gpu/resources.py counts, so the
                         tools cannot choose another mapping; true (simulation) is one
                         array. Both forms read with latency MEM_LAT = 3: address in,
                         block register, block output register, lane-select register.
  scripts/synth_gpu_expect.tcl  the RAMB18 halves each memory must synthesise to,
                         read by scripts/synth_gpu.tcl

Integer only; no '/', '%' or float in this file (the twin's offline tables did that).
"""
import argparse
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from densha import consts as FC                       # noqa: E402
from densha.gpu import consts as G                    # noqa: E402
from densha.gpu import resources as RES               # noqa: E402
from densha.gpu import tables as T                    # noqa: E402
from densha.gpu import textures as X                  # noqa: E402
from densha.gpu import meshes as M                    # noqa: E402
from densha.gpu import route3d as R3                  # noqa: E402
from densha.gpu import hudart as A                    # noqa: E402

SRC = os.path.join(PROJECT, "src")
OUT_CONST = os.path.join(SRC, "gpu_a_const_pkg.vhd")
OUT_ROM = os.path.join(SRC, "gpu_c_rom_pkg.vhd")
OUT_MEMS = os.path.join(SRC, "gpu_d_mems.vhd")
OUT_EXPECT = os.path.join(PROJECT, "scripts", "synth_gpu_expect.tcl")
MEM_LAT = 3
INT_MIN, INT_MAX = -(1 << 31), (1 << 31) - 1


class GenError(Exception):
    pass


def ceil_log2(n):
    k = 0
    while (1 << k) < n:
        k += 1
    return k


# ------------------------------------------------------------------ block stacks
def stack(depth, width, ports):
    """The blocks of one lane: [(block depth, block width, halves)], cheapest in
    RAMB18 halves (gpu/resources.py), ties to the fewest blocks, deepest first.
    A dynamic programme over depth in 512-word units, as resources._stack."""
    shapes = RES.TDP + (RES.SDP if ports == 1 else ())
    ok = [(d, w, c) for d, w, c in shapes if w >= width]
    units = (depth + 511) >> 9
    best = [(0, 0, [])] + [None] * units
    for u in range(1, units + 1):
        for d, w, c in ok:
            du = d >> 9
            prev = best[u - du] if u >= du else best[0]
            if prev is None:
                continue
            cand = (prev[0] + c, prev[1] + 1, prev[2] + [(d, w, c)])
            if best[u] is None or cand[:2] < best[u][:2]:
                best[u] = cand
    blocks = sorted(best[units][2], key=lambda b: -b[0])
    return best[units][0], blocks


def mapping(depth, width, ports):
    """[(lane width, [(block depth, block width)])] following resources.lanes()."""
    halves, lane_widths = RES.lanes(depth, width, ports)
    out = []
    total = 0
    left = width
    for lw, c in lane_widths:
        h, blocks = stack(depth, lw, ports)
        if h != c:
            raise GenError("lane stack disagrees with resources.lanes: {} vs {}".format(h, c))
        use = min(lw, left)
        left -= use
        out.append((use, [(d, w) for d, w, _ in blocks]))
        total += h
    if left > 0 or total != halves:
        raise GenError("mapping does not cover the word")
    return out


# ------------------------------------------------------------------ ROM contents
def _tc(v, bits):
    """Two's complement of v in `bits` bits (range-checked)."""
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    if not lo <= v <= hi:
        raise GenError("{} does not fit s{}".format(v, bits))
    return v & ((1 << bits) - 1)


def _u(v, bits):
    if not 0 <= v < (1 << bits):
        raise GenError("{} does not fit u{}".format(v, bits))
    return v


def _pack(fields):
    """fields: [(value already unsigned, bits)] MSB first -> int."""
    w = 0
    for v, b in fields:
        w = (w << b) | _u(v, b)
    return w


ROM_MODELS = tuple(m for m in M.MODELS if m.name not in M.TEST_ONLY)
VIDX_BITS = max(len(m.verts) for m in ROM_MODELS).bit_length()


def texture_layout():
    """Bank layout of the texels (row parity banks, levels deduplicated as the
    twin's resources.memories does). Returns (even words, odd words,
    {(tex id, level): (base even, base odd)})."""
    even, odd = [], []
    seen = {}
    base = {}
    for ti, t in enumerate(X.TEXTURES):
        if t.name in X.TEST_ONLY:
            continue
        for li, lv in enumerate(t.levels):
            if id(lv) in seen:
                base[(ti, li)] = seen[id(lv)]
                continue
            h, w = lv.shape
            be, bo = len(even), len(odd)
            for r in range(h):
                row = [int(v) for v in lv[r]]
                if r & 1 == 0:
                    even.extend(row)
                if r & 1 == 1 or h == 1:
                    odd.extend(row)
            seen[id(lv)] = (be, bo)
            base[(ti, li)] = (be, bo)
    return even, odd, base


def model_layout():
    vbase, tbase = [], []
    nv = nt = 0
    for m in ROM_MODELS:
        vbase.append(nv)
        tbase.append(nt)
        nv += len(m.verts)
        nt += len(m.tris)
    return vbase, tbase, nv, nt


def vert_words():
    out = []
    for m in ROM_MODELS:
        for i in range(len(m.verts)):
            x, y, z = (int(c) for c in m.verts[i])
            u, v = (int(c) for c in m.uvs[i])
            out.append(_pack([(_tc(x, G.MODEL_BITS), G.MODEL_BITS), (_tc(y, G.MODEL_BITS), G.MODEL_BITS),
                              (_tc(z, G.MODEL_BITS), G.MODEL_BITS), (_u(u, G.UV_BITS), G.UV_BITS),
                              (_u(v, G.UV_BITS), G.UV_BITS), (_tc(int(m.sdx[i]), 2), 2)]))
    return out


TRI_FIELDS = (("i0", VIDX_BITS), ("i1", VIDX_BITS), ("i2", VIDX_BITS), ("tex", 6),
              ("shade0", 4), ("shade1", 4), ("flags", 4), ("patch", 3))


def tri_words():
    out = []
    for m in ROM_MODELS:
        for t in range(len(m.tris)):
            i0, i1, i2 = (int(k) for k in m.tris[t])
            out.append(_pack([(i0, VIDX_BITS), (i1, VIDX_BITS), (i2, VIDX_BITS),
                              (int(m.tex[t]), 6), (int(m.shade[t, 0]), 4), (int(m.shade[t, 1]), 4),
                              (int(m.flags[t]), 4), (int(m.patch[t]), 3)]))
    return out


def ls_words():
    return [_pack([(e.d, G.LS_D_BITS), (_tc(e.dx, G.LS_DX_BITS), G.LS_DX_BITS),
                   (_tc(e.dy, G.LS_DY_BITS), G.LS_DY_BITS), (e.model, G.MODEL_ID_BITS),
                   (e.yaw, 12), (e.mirror, 1)]) for e in R3.LINESIDE]


def cl_words():
    return [_pack([(_tc(x, G.WORLD_BITS), G.WORLD_BITS), (_tc(z, G.WORLD_BITS), G.WORLD_BITS),
                   (h, G.YAW_LOG2)]) for x, z, h in T.CENTRELINE]


def pal_words():
    out = []
    for t in X.TEXTURES:
        for r, g, b in t.palette:
            out.append(_pack([(int(r), 6), (int(g), 6), (int(b), 6)]))
    return out


def num_words():
    out = []
    for d in range(10):
        for r in range(A.NUM_H):
            out.extend(int(v) for v in A.NUMERALS[d][r])
    return out


def bfont_words():
    out = []
    for g in A.BANNER_FONT:
        for r in range(A.BF):
            out.extend(int(v) for v in g[r])
    return out


def memories():
    """(name, depth, width, ports, kind, words or None, mapping, resources row
    name). Lanes follow gpu/resources.py exactly; the frame buffers follow
    consts.BUFFER_LANES."""
    even, odd, _ = texture_layout()
    mems = [
        ("texe", even, 4, 2, "texels, even rows"),
        ("texo", odd, 4, 2, "texels, odd rows"),
        ("pal", pal_words(), 18, 2, "palettes"),
        ("mvert", vert_words(), 3 * G.MODEL_BITS + 2 * G.UV_BITS + 2, 1, "mesh vertices"),
        ("mtri", tri_words(), sum(b for _, b in TRI_FIELDS), 1, "mesh triangles"),
        ("ls", ls_words(), G.LINESIDE_BITS, 1, "lineside"),
        ("cl", cl_words(), 2 * G.WORLD_BITS + G.YAW_LOG2, 1, "centreline"),
        ("sine", list(T.SIN[:G.YAW_STEPS >> 2]), G.TRIG_BITS - 1, 2, "sine"),
        ("rec", list(T.REC_PIX), G.REC_PIX_BITS, 1, "pixel reciprocal"),
        ("hill", list(A.HILL_FAR) + list(A.HILL_NEAR), 6, 1, "sky hill profiles"),
        ("num", num_words(), 2, 2, "HUD numerals"),
        ("bfont", bfont_words(), 2, 1, "banner font"),
    ]
    out = []
    for name, words, width, ports, rname in mems:
        out.append((name, len(words), width, ports, "rom", words, mapping(len(words), width, ports),
                    rname))
    out.append(("list", G.LIST_ENTRIES, G.LIST_BITS, 1, "ram", None,
                mapping(G.LIST_ENTRIES, G.LIST_BITS, 1), "instance list (RAM)"))
    fb_map = [(w, [(min(d, 1 << ceil_log2(G.BUF_PIXELS)), w)] * ((G.BUF_PIXELS + d - 1) >> ceil_log2(d)))
              for w, d in G.BUFFER_LANES]
    out.append(("fb", G.BUF_PIXELS, G.COLOUR_BITS, 1, "ram", None, fb_map, None))
    return out


def halves(mp):
    """RAMB18 halves of a mapping (a block of 16K words of width <= 2, 32K x 1,
    4K x 9, 8K x 4, 2K x 18, 1K x 36, 512 x 72 is a RAMB36: 2)."""
    n = 0
    for _, blocks in mp:
        for d, w in blocks:
            n += 2 if d * w > 18432 else 1
    return n


# ------------------------------------------------------------------ constants
class Const(object):
    def __init__(self, name, kind, value, note=""):
        self.name, self.kind, self.value, self.note = name, kind, value, note


def _check(name, v):
    if not INT_MIN <= v <= INT_MAX:
        raise GenError("{} = {} does not fit a VHDL integer".format(name, v))


def _is_ints(t):
    return isinstance(t, tuple) and t and all(isinstance(v, int) and not isinstance(v, bool) for v in t)


def consts_entries():
    out = []
    for name in sorted(n for n in dir(G) if n.isupper() and not n.startswith("_")):
        v = getattr(G, name)
        if isinstance(v, bool):
            continue
        if isinstance(v, int):
            _check(name, v)
            out.append(Const("G_" + name, "int", v))
        elif _is_ints(v):
            for x in v:
                _check(name, x)
            out.append(Const("G_" + name, "array", list(v)))
        elif isinstance(v, tuple) and v and all(_is_ints(r) for r in v) and \
                len(set(len(r) for r in v)) == 1 and not hasattr(v, "_fields"):
            out.append(Const("G_" + name, "matrix", [list(r) for r in v]))
    for f in G.Cost._fields:
        out.append(Const("G_COST_" + f.upper(), "int", getattr(G.COST, f)))
    out.append(Const("G_MEM_LAT", "int", MEM_LAT, "read latency of every gpu_mem_* entity"))
    out.append(Const("G_VCACHE_ENTRIES", "int", RES.VCACHE_ENTRIES))
    out.append(Const("G_VCACHE_BITS", "int", RES.VCACHE_BITS))
    out.append(Const("G_VIDX_BITS", "int", VIDX_BITS, "vertex index in a triangle record"))
    return out


def table_entries():
    out = []
    vbase, tbase, _, _ = model_layout()
    ms = ROM_MODELS
    from densha.gpu import scene as S, engine as E
    out.append(Const("G_N_MODELS", "int", len(ms)))
    out.append(Const("G_MREC_VBASE", "array", vbase, "model records (LUT): first vertex"))
    out.append(Const("G_MREC_NV", "array", [len(m.verts) for m in ms]))
    out.append(Const("G_MREC_TBASE", "array", tbase))
    out.append(Const("G_MREC_NT", "array", [len(m.tris) for m in ms]))
    out.append(Const("G_MREC_RADIUS", "array", [int(m.radius) for m in ms]))
    out.append(Const("G_MREC_ZFAR", "array", [int(m.zfar) for m in ms]))
    for k, f in enumerate(("X0", "X1", "Z0", "Z1")):
        out.append(Const("G_MREC_BOX_" + f, "array", [S.BOX[i][k] for i in range(len(ms))]))
    out.append(Const("G_MREC_SAT", "array", [int(m.name.startswith(E.SATURATE)) for m in ms],
                     "camera x saturates (engine.SATURATE)"))
    out.append(Const("G_MREC_PROT", "array", [int(m.name.startswith(S.PROTECTED)) for m in ms],
                     "never dropped (scene.PROTECTED)"))
    out.append(Const("G_MREC_LINE", "array", [int(bool(m.sdx.any())) for m in ms],
                     "a line model: line offsets after projection"))
    out.append(Const("G_MREC_CHORD", "array", [int(i in R3.CHORDED) for i in range(len(ms))],
                     "lineside entry turned to its 16 m chord"))
    # textures: geometry and level bases
    _, _, base = texture_layout()
    nt = len(X.TEXTURES)
    out.append(Const("G_N_TEX", "int", nt))
    out.append(Const("G_TEX_LW", "array", [t.levels[0].shape[1].bit_length() - 1 for t in X.TEXTURES],
                     "log2 width of level 0"))
    out.append(Const("G_TEX_LH", "array", [t.levels[0].shape[0].bit_length() - 1 for t in X.TEXTURES],
                     "log2 height of level 0"))
    out.append(Const("G_TEX_NLEV", "array", [len(t.levels) for t in X.TEXTURES]))
    out.append(Const("G_TEX_CUT", "array", [int(bool(t.cut)) for t in X.TEXTURES]))
    for b, nm in ((0, "E"), (1, "O")):
        out.append(Const("G_TEX_BASE_" + nm, "matrix",
                         [[base.get((ti, li), (0, 0))[b] for li in range(8)] for ti in range(nt)],
                         "texel bank base per (texture, level); test textures 0"))
    # route tables (LUTs)
    out.append(Const("G_SECTIONS", "array", list(T.SECTIONS)))
    out.append(Const("G_CURVED", "array", list(T.CURVED)))
    out.append(Const("G_LS_INDEX", "array", list(R3.LS_INDEX)))
    out.append(Const("G_N_LINESIDE", "int", len(R3.LINESIDE)))
    out.append(Const("G_N_CENTRELINE", "int", len(T.CENTRELINE)))
    out.append(Const("G_CL_REACH", "int", T.CL_REACH))
    out.append(Const("G_POS_MAX", "int", T.POS_MAX))
    out.append(Const("G_FOG", "array", list(T.FOG)))
    out.append(Const("G_STOP_MARK_Z", "int", S.stop_mark_z(G.EYE_H_DEFAULT),
                     "the stop bar beyond the stop line at the default eye height"))
    out.append(Const("G_STOP_LINES", "array", [pf.stop_line for pf in FC.ROUTE if pf.stopping]))
    names = ("ground0f", "ground0e", "ground0ea", "ground1f", "ground1e", "ground1ea", "ground_cap",
             "stopbar", "stopmarker", "sleepers")
    for n in names:
        out.append(Const("G_MID_" + n.upper(), "int", M.MODEL_ID[n]))
    out.append(Const("G_MID_TOWER", "matrix",
                     [[M.MODEL_ID["tower_{}_{}".format(lv, st)] for st in ("p", "m")]
                      for lv in ("near", "far", "dist")], "(level, parity)"))
    out.append(Const("G_MID_WIRE", "matrix",
                     [[M.MODEL_ID["wire_{}{}{}".format(c, par, k)] for c in ("c", "m") for k in range(4)]
                      for par in (0, 1)], "(parity, c0..c3 m0..m3)"))
    # the sky and HUD face (scanline layers)
    out.append(Const("G_CLOUDS", "matrix", [list(c) for c in A.CLOUDS], "x0, y0, ax, ay"))
    out.append(Const("G_PILL_CAP", "array", list(A.PILL_CAP)))
    for n in ("PANORAMA", "HILL_STEP_LOG2", "HILL_N", "NUM_W", "NUM_H", "BF", "PILL_H"):
        out.append(Const("G_" + n, "int", getattr(A, n)))
    out += sky_entries() + face_entries() + sight_entries()
    return out


def sky_entries():
    """gpu/sky.py's constants (M5): the gradient's per-channel products are
    folded into one constant each, (bot - top) * GRAD_K."""
    from densha.gpu import sky as SK
    out = [Const("G_SKY_HORIZON_ROW", "int", SK.HORIZON_ROW),
           Const("G_SKY_GRAD_SHIFT", "int", SK.GRAD_SHIFT),
           Const("G_SKY_TOP6", "array", list(SK.TOP6)),
           Const("G_SKY_GRAD_KC", "array", [(SK.BOT6[c] - SK.TOP6[c]) * SK.GRAD_K for c in range(3)],
                 "(BOT6 - TOP6) * GRAD_K per channel"),
           Const("G_SKY_TINT", "matrix", [list(SK.cloud_tint(SK.CLOUD_MID + 4 * k)) for k in range(16)],
                 "cloud tint by k = clamp((y - CLOUD_MID) >> 2, 0, 15)"),
           Const("G_SKY_CLOUD_MID", "int", SK.CLOUD_MID),
           Const("G_SKY_RAMP_FAR", "matrix", [list(r) for r in SK.RAMP_FAR]),
           Const("G_SKY_RAMP_NEAR", "matrix", [list(r) for r in SK.RAMP_NEAR])]
    for x0, y0, ax, ay in A.CLOUDS:
        if 2 * ax < 8 or 2 * ay < 8:
            raise GenError("a cloud lobe narrower than the shift the sky unit assumes")
    out.append(Const("G_SKY_QX_SH", "array", [2 * c[2] - 8 for c in A.CLOUDS], "(dx^2 << 8) >> 2ax"))
    out.append(Const("G_SKY_QY_SH", "array", [2 * c[3] - 8 for c in A.CLOUDS], "(dy^2 << 8) >> 2ay"))
    return out


def face_entries():
    """gpu/hud.py's constants (M5): numerals, labels, banner pills."""
    from densha.gpu import hud as H
    from densha import tables as FT
    out = []
    for n in ("NUM_Y0", "NUM_PITCH", "NUM_SHADOW", "DIST_X0", "SPEED_X0", "LABEL_Y0",
              "DIST_LABEL_X0", "SPEED_LABEL_X0", "COL_OUTLINE", "COL_SHADOW", "COL_HIGHLIGHT",
              "COL_LABEL", "PILL_Y0", "PILL_X0", "PILL_PAD", "PILL_GLOSS_ROWS", "BANNER_CELL"):
        out.append(Const("G_HUD_" + n, "int", int(getattr(H, n))))
    out.append(Const("G_HUD_FACE", "array", list(H.FACE)))
    out.append(Const("G_HUD_FACE_OVER", "array", list(H.FACE_OVER)))
    cap2 = [max(A.PILL_CAP[max(r - 2, 0)], A.PILL_CAP[min(r + 2, A.PILL_H - 1)], A.PILL_CAP[r])
            for r in range(A.PILL_H)]
    out.append(Const("G_HUD_PILL_CAP2", "array", cap2, "the rim's inset per pill row"))
    # labels: the flat font's rows of the glyphs drawn ("M", "KM/H"), 5 glyphs
    lab = "M" + "KM/H"
    out.append(Const("G_HUD_LABEL_ROWS", "matrix",
                     [[int(FT.FONT[FT.CODES[ch]][r]) for r in range(8)] for ch in lab],
                     "glyph rows of M, K, M, /, H (flat font)"))
    # banners: per banner_t, (n cells, blink, fill, gloss, rim) and the codes
    nmax = max(len(b.text) for b in FC.BANNERS if b is not None)
    rows, codes = [], []
    for b in FC.BANNERS:
        if b is None:
            rows.append([0, 0, 0, 0, 0])
            codes.append([0] * nmax)
            continue
        fill, gloss, rim = H.PILL[b.attr]
        rows.append([len(b.text), int(b.blink), fill, gloss, rim])
        cs = [FT.CODES[ch] for ch in b.text]
        codes.append(cs + [0] * (nmax - len(cs)))
    out.append(Const("G_HUD_BANNER", "matrix", rows, "per banner_t: cells, blink, fill, gloss, rim"))
    out.append(Const("G_HUD_BANNER_CODES", "matrix", codes, "banner font codes per cell"))
    out.append(Const("G_HUD_BANNER_CELLS", "int", nmax))
    return out


def sight_runs(eye_h=G.EYE_H_DEFAULT):
    """gpu/scanout.sight_masks as runs: (first row, [[lo, hi, gold] ...] per row);
    every row padded to the same count with empty runs (lo = hi = 0)."""
    from densha.gpu import scanout as SO
    masks = SO.sight_masks(eye_h)
    ys = sorted(masks)
    if ys != list(range(ys[0], ys[-1] + 1)):
        raise GenError("sight rows not contiguous")
    per = []
    for y in ys:
        g, e = masks[y]
        runs = []
        for mask, gold in ((g, 1), (e, 0)):
            x = 0
            m = [bool(v) for v in mask]
            while x < len(m):
                if m[x]:
                    x1 = x
                    while x1 < len(m) and m[x1]:
                        x1 += 1
                    runs.append([x, x1, gold])
                    x = x1
                else:
                    x += 1
        per.append(runs)
    n = max(len(r) for r in per)
    return ys[0], [r + [[0, 0, 0]] * (n - len(r)) for r in per], n


def sight_entries():
    from densha.gpu import scanout as SO
    y0, per, n = sight_runs()
    return [Const("G_SIGHT_ROW0", "int", y0), Const("G_SIGHT_NROWS", "int", len(per)),
            Const("G_SIGHT_NRUNS", "int", n),
            Const("G_SIGHT_RUNS", "matrix", [sum(r, []) for r in per],
                  "per row: (lo, hi, gold) x NRUNS, columns lo .. hi - 1; eye_h default"),
            Const("G_SIGHT_GOLD", "int", SO.SIGHT_GOLD), Const("G_SIGHT_EDGE", "int", SO.SIGHT_EDGE)]


def all_consts():
    out = consts_entries() + table_entries()
    names = [e.name for e in out]
    if len(set(names)) != len(names):
        raise GenError("duplicate constant names")
    return out


# ------------------------------------------------------------------ emitters
def _ints(vals, indent, width=100):
    lines, cur = [], indent
    for i, v in enumerate(vals):
        tok = str(v) + ("," if i < len(vals) - 1 else "")
        if len(cur) + len(tok) + 1 > width and cur.strip():
            lines.append(cur.rstrip())
            cur = indent
        cur += tok + " "
    lines.append(cur.rstrip())
    return "\n".join(lines)


def _agg(vals, indent):
    if len(vals) == 1:
        return "(0 => {})".format(vals[0])
    return "(\n" + _ints(vals, indent + "  ") + ")"


HEADER = ("-- {name}: GENERATED by tools/gen_vhdl_gpu.py from the twin (tools/densha/gpu/). "
          "Do not edit.\n"
          "-- Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.\n"
          "-- inputs sha256 {h}\n")


def emit_const(entries, h):
    o = [HEADER.format(name="gpu_const_pkg", h=h)]
    o.append("package gpu_const_pkg is\n")
    o.append("  type gint_array  is array (natural range <>) of integer;")
    o.append("  type gint_matrix is array (natural range <>, natural range <>) of integer;\n")
    for e in entries:
        if e.note:
            o.append("  -- " + e.note)
        if e.kind == "int":
            o.append("  constant {} : integer := {};".format(e.name, e.value))
        elif e.kind == "array":
            for v in e.value:
                _check(e.name, v)
            o.append("  constant {} : gint_array(0 to {}) := {};".format(
                e.name, len(e.value) - 1, _agg(e.value, "   ")))
        elif e.kind == "matrix":
            n, m = len(e.value), len(e.value[0])
            rows = ["(" + ", ".join(str(x) for x in r) + ")" if m > 1 else "(0 => {})".format(r[0])
                    for r in e.value]
            body = "(0 => {})".format(rows[0]) if n == 1 else "(\n" + ",\n".join("    " + r for r in rows) + ")"
            o.append("  constant {} : gint_matrix(0 to {}, 0 to {}) := {};".format(
                e.name, n - 1, m - 1, body))
        else:
            raise GenError(e.kind)
    o.append("\nend package;")
    return "\n".join(o) + "\n"


def _hexw(v, width):
    nd = (width + 3) >> 2
    return '{}x"{:0{}X}"'.format(width, v, nd)


CHUNK = 256          # ROM contents are packed into 256-bit chunks (one literal each): a
                     # bit stream, word i at bits i*W .. i*W+W-1 (keeps nvc's analysis small)


def emit_rom(mems, h):
    o = [HEADER.format(name="gpu_rom_pkg", h=h)]
    o.append("library ieee;\nuse ieee.std_logic_1164.all;\n")
    o.append("package gpu_rom_pkg is\n")
    o.append("  -- each ROM is a stream of {}-bit chunks; word i of a W-bit ROM is stream".format(CHUNK))
    o.append("  -- bits i*W .. i*W+W-1, bit b in chunk b / {0} at position b - {0} * (b / {0})".format(CHUNK))
    o.append("  type chunk_array is array (natural range <>) of std_logic_vector({} downto 0);".format(
        CHUNK - 1))
    o.append("")
    for name, depth, width, ports, kind, words, mp, rname in mems:
        if kind != "rom":
            continue
        stream = 0
        for i, v in enumerate(words):
            stream |= v << (i * width)
        n = (depth * width + CHUNK - 1) >> 8
        o.append("  -- {}: {} x {}, {} read port(s)".format(rname, depth, width, ports))
        o.append("  constant ROM_{}_DEPTH : natural := {};".format(name.upper(), depth))
        o.append("  constant ROM_{}_WIDTH : natural := {};".format(name.upper(), width))
        rows = []
        for c in range(n):
            rows.append('    x"{:064X}"'.format((stream >> (CHUNK * c)) & ((1 << CHUNK) - 1)))
        o.append("  constant ROM_{} : chunk_array(0 to {}) := (\n{});".format(
            name.upper(), n - 1, ",\n".join(rows) if n > 1 else "0 => " + rows[0].strip()))
    o.append("\nend package;")
    return "\n".join(o) + "\n"


def emit_mems(mems, h):
    o = [HEADER.format(name="gpu_mems", h=h)]
    o.append("""-- One entity per block memory of the 3D engine (architecture §7b, ruling R59).
-- G_FLAT = false (the default, what Vivado builds): one array per block, in the
--   lane mapping of tools/densha/gpu/resources.py (frame buffers: consts.BUFFER_LANES),
--   each block a registered read plus an output register (the block's DO register),
--   then a registered lane-select mux. Nothing reads and writes one address in the
--   same cycle on purpose; a read of an address being written returns either value.
-- G_FLAT = true (simulation only): one array, the same three register stages, the
--   same ports and latency. tests/vhdl/test_vhdl_gpu_units.py holds the two equal.
-- Equals: nothing in the twin (storage); the boundary is the read data, G_MEM_LAT
--   = 3 cycles after the address.
-- Longest-path candidate (Stage 1b draft H2a): the lane-select mux after the blocks'
--   output registers. It is broken by the q register of each lane (sel_q, q).
""")
    for name, depth, width, ports, kind, words, mp, rname in mems:
        o.append(_mem_entity(name, depth, width, ports, kind, mp))
    return "\n".join(o)


def _mem_entity(name, depth, width, ports, kind, mp):
    aw = ceil_log2(depth)
    ent = "gpu_mem_" + name
    L = []
    L.append("library ieee;\nuse ieee.std_logic_1164.all;\nuse ieee.numeric_std.all;")
    if kind == "rom":
        L.append("use work.gpu_rom_pkg.all;")
    L.append("")
    L.append("-- {}: {} x {}; {}".format(ent, depth, width, "; ".join(
        "lane {} bits: {}".format(w, " + ".join("{}x{}".format(d, bw) for d, bw in blocks))
        for w, blocks in mp)))
    L.append("entity {} is".format(ent))
    L.append("  generic (G_FLAT : boolean := false);")
    L.append("  port (")
    L.append("    clk : in std_logic;")
    if kind == "ram":
        L.append("    we  : in std_logic;")
        L.append("    wa  : in unsigned({} downto 0);".format(aw - 1))
        L.append("    wd  : in std_logic_vector({} downto 0);".format(width - 1))
    nports = ports if kind == "rom" else 1
    for p in range(nports):
        L.append("    re{0} : in std_logic;".format(p))
        L.append("    ra{0} : in unsigned({1} downto 0);".format(p, aw - 1))
        L.append("    rd{0} : out std_logic_vector({1} downto 0) := (others => '0'){2}".format(
            p, width - 1, ";" if p < nports - 1 else ""))
    L.append("  );")
    L.append("end entity;\n")
    L.append("architecture rtl of {} is".format(ent))
    L.append("  subtype word_t is std_logic_vector({} downto 0);".format(width - 1))
    L.append("  type q_t is array (0 to {}) of word_t;".format(nports - 1))
    L.append("  constant ZERO : word_t := (others => '0');")
    if kind == "rom":
        L.append("  -- a word of the ROM, zero past its end")
        L.append("  function word(i : natural) return word_t is")
        L.append("    variable w : word_t := ZERO;")
        L.append("    variable b, c : natural;")
        L.append("  begin")
        L.append("    if i >= ROM_{0}_DEPTH then return ZERO; end if;".format(name.upper()))
        L.append("    for j in 0 to {} loop".format(width - 1))
        L.append("      b := i * {} + j;".format(width))
        L.append("      c := to_integer(shift_right(to_unsigned(b, 31), 8));")
        L.append("      w(j) := ROM_{}(c)(b - 256 * c);".format(name.upper()))
        L.append("    end loop;")
        L.append("    return w;")
        L.append("  end function;")
    L.append("  signal rd_q : q_t := (others => ZERO);")
    L.append("begin")
    for p in range(nports):
        L.append("  rd{0} <= rd_q({0});".format(p))
    L.append("")
    # ---- flat
    L.append("  gen_flat : if G_FLAT generate")
    L.append("    type mem_t is array (0 to {}) of word_t;".format(depth - 1))
    if kind == "rom":
        L.append("    function init return mem_t is")
        L.append("      variable m : mem_t;")
        L.append("    begin")
        L.append("      for i in m'range loop m(i) := word(i); end loop;")
        L.append("      return m;")
        L.append("    end function;")
        L.append("    constant MEM : mem_t := init;")
    else:
        L.append("    signal mem : mem_t := (others => ZERO);")
    L.append("    signal s1, s2 : q_t := (others => ZERO);")
    L.append("  begin")
    L.append("    process (clk)")
    L.append("    begin")
    L.append("      if rising_edge(clk) then")
    if kind == "ram":
        L.append("        if we = '1' and to_integer(wa) <= {} then".format(depth - 1))
        L.append("          mem(to_integer(wa)) <= wd;")
        L.append("        end if;")
    mem = "MEM" if kind == "rom" else "mem"
    for p in range(nports):
        L.append("        if re{0} = '1' then".format(p))
        L.append("          if to_integer(ra{0}) <= {1} then s1({0}) <= {2}(to_integer(ra{0}));".format(
            p, depth - 1, mem))
        L.append("          else s1({0}) <= ZERO; end if;".format(p))
        L.append("        end if;")
    L.append("        s2 <= s1;")
    L.append("        rd_q <= s2;")
    L.append("      end if;")
    L.append("    end process;")
    L.append("  end generate;\n")
    # ---- blocks
    L.append("  gen_blocks : if not G_FLAT generate")
    for p in range(nports):
        L.append("    signal ra{0}_d1, ra{0}_d2 : unsigned({1} downto 0) := (others => '0');".format(p, aw - 1))
    blk = 0
    lane_lo = 0
    lane_decl = []
    lane_body = []
    for li, (lw, blocks) in enumerate(mp):
        hi = lane_lo + lw - 1
        nb = len(blocks)
        lane_decl.append("    type l{0}_t is array (0 to {1}) of std_logic_vector({2} downto 0);".format(
            li, nb - 1, lw - 1))
        for p in range(nports):
            lane_decl.append("    signal l{0}_p{1} : l{0}_t := (others => (others => '0'));".format(li, p))
        off = 0
        for bi, (bd, bw) in enumerate(blocks):
            lb = min(ceil_log2(bd), aw)
            b = []
            b.append("    -- lane {} bits {}..{}, block {}: {} x {} at words {}..{}".format(
                li, hi, lane_lo, bi, bd, bw, off, off + bd - 1))
            b.append("    b_l{0}_{1} : block".format(li, bi))
            b.append("      type blk_t is array (0 to {}) of std_logic_vector({} downto 0);".format(bd - 1, lw - 1))
            if kind == "rom":
                b.append("      function init return blk_t is")
                b.append("        variable m : blk_t;")
                b.append("        variable w : word_t;")
                b.append("      begin")
                b.append("        for i in m'range loop w := word({} + i); m(i) := w({} downto {}); end loop;".format(
                    off, hi, lane_lo))
                b.append("        return m;")
                b.append("      end function;")
                b.append("      constant MEM : blk_t := init;")
            else:
                b.append("      signal mem : blk_t := (others => (others => '0'));")
                b.append('      attribute ram_style : string;')
                b.append('      attribute ram_style of mem : signal is "block";')
            for p in range(nports):
                b.append("      signal q1_{0} : std_logic_vector({1} downto 0) := (others => '0');".format(p, lw - 1))
            if kind == "rom":
                # UNSURE (Vivado): UG901 places rom_style on the signal the ROM drives
                b.append('      attribute rom_style : string;')
                for p in range(nports):
                    b.append('      attribute rom_style of q1_{} : signal is "block";'.format(p))
            b.append("    begin")
            b.append("      process (clk)")
            b.append("      begin")
            b.append("        if rising_edge(clk) then")
            # the blocks of a lane are one power-of-two depth (the last may be a smaller
            # one): block bi holds the words whose address bits above the first block's
            # index bits equal bi
            ls = min(ceil_log2(blocks[0][0]), aw)
            if aw > ls:
                sel = " and wa({} downto {}) = \"{:0{}b}\"".format(aw - 1, ls, bi, aw - ls)
            else:
                sel = ""
            if kind == "ram":
                b.append("          if we = '1'{} then".format(sel))
                b.append("            mem(to_integer(wa({} downto 0))) <= wd({} downto {});".format(lb - 1, hi, lane_lo))
                b.append("          end if;")
            m = "MEM" if kind == "rom" else "mem"
            for p in range(nports):
                b.append("          if re{0} = '1' then".format(p))
                b.append("            q1_{0} <= {1}(to_integer(ra{0}({2} downto 0)));".format(p, m, lb - 1))
                b.append("          end if;")
                b.append("          l{0}_p{1}({2}) <= q1_{1};".format(li, p, bi))
            b.append("        end if;")
            b.append("      end process;")
            b.append("    end block;")
            lane_body.append("\n".join(b))
            off += bd
            blk += 1
        lane_lo += lw
    L.extend(lane_decl)
    L.append("  begin")
    L.extend(lane_body)
    # select pipeline and the lane muxes
    L.append("    -- the lane-select register: block index from the address two cycles back")
    L.append("    process (clk)")
    L.append("      variable w : word_t;")
    L.append("    begin")
    L.append("      if rising_edge(clk) then")
    for p in range(nports):
        L.append("        if re{0} = '1' then ra{0}_d1 <= ra{0}; end if;".format(p))
        L.append("        ra{0}_d2 <= ra{0}_d1;".format(p))
    for p in range(nports):
        L.append("        w := ZERO;")
        lane_lo = 0
        for li, (lw, blocks) in enumerate(mp):
            hi = lane_lo + lw - 1
            bd = blocks[0][0]
            if (any(d != bd for d, _ in blocks[:-1]) or blocks[-1][0] > bd or
                    any(d & (d - 1) for d, _ in blocks)):
                raise GenError("lane {} of a memory: blocks must be one power-of-two depth".format(li))
            lb = min(ceil_log2(bd), aw)
            if aw > lb:
                # a case on the block-index bits (a mux, not a priority chain)
                L.append("        case ra{}_d2({} downto {}) is".format(p, aw - 1, lb))
                for bi in range(len(blocks)):
                    L.append("          when \"{:0{}b}\" => w({} downto {}) := l{}_p{}({});".format(
                        bi, aw - lb, hi, lane_lo, li, p, bi))
                L.append("          when others => null;")
                L.append("        end case;")
            else:
                L.append("        w({} downto {}) := l{}_p{}(0);".format(hi, lane_lo, li, p))
            lane_lo += lw
        L.append("        rd_q({0}) <= w;".format(p))
    L.append("      end if;")
    L.append("    end process;")
    L.append("  end generate;")
    L.append("end architecture;\n")
    return "\n".join(L)


# ------------------------------------------------------------------ driver
INPUTS = ("tools/gen_vhdl_gpu.py", "tools/densha/consts.py", "tools/densha/gpu/consts.py",
          "tools/densha/gpu/tables.py", "tools/densha/gpu/textures.py", "tools/densha/gpu/meshes.py",
          "tools/densha/gpu/route3d.py", "tools/densha/gpu/hudart.py", "tools/densha/gpu/resources.py",
          "tools/densha/gpu/scene.py", "tools/densha/gpu/engine.py", "tools/densha/gpu/sky.py",
          "tools/densha/gpu/hud.py", "tools/densha/gpu/scanout.py", "tools/densha/tables.py",
          "tools/gen_vhdl_hud.py", "tools/densha/gpu/hudart2.py")


# generated but no longer instantiated: the Stage 1b face's numerals and banner font
# (R136; docs/followups.md section 6), left out of the synthesis expectations
RETIRED_MEMS = ("num", "bfont")


def emit_expect(mems, h):
    o = ["# synth_gpu_expect.tcl: GENERATED by tools/gen_vhdl_gpu.py. Do not edit.",
         "# Drafted with generative AI (Claude Opus, Stage 1b coder session); starting point: none.",
         "# inputs sha256 " + h,
         "# memory entity -> RAMB18 halves it must take (a RAMB36 counts 2), from the",
         "# lane mapping of tools/densha/gpu/resources.py; fb is one 12-bit frame buffer.",
         "set GPU_MEM_EXPECT [dict create]"]
    for m in mems:
        if m[0] in RETIRED_MEMS:
            continue
        o.append("dict set GPU_MEM_EXPECT gpu_mem_{} {}".format(m[0], halves(m[6])))
    # Stage 5c's HUD memories (gen_vhdl_hud; R136), instantiated in gpu_hud
    import gen_vhdl_hud as GH
    for m in GH.memories():
        o.append("dict set GPU_MEM_EXPECT gpu_mem_{} {}".format(m[0], halves(m[6])))
    o.append("# DSP48E1 of the synthesis top gpu_video: consts.DSP_UNITS (by file,")
    o.append("# resources.DSP_BY_FILE) plus densha_render's resources.RENDER_DSP")
    o.append("set GPU_DSP_EXPECT {}".format(sum(n for _, n in G.DSP_UNITS) + RES.RENDER_DSP))
    o.append("# DSP48E1 per unit (the entity each file holds), at most")
    o.append("set GPU_DSP_UNIT [dict create]")
    for f, n in RES.DSP_BY_FILE + (("densha_render.vhd", RES.RENDER_DSP),):
        ent = "gpu_" + f[6:-4] if f.startswith("gpu_") else f[:-4]
        o.append("dict set GPU_DSP_UNIT {} {}".format(ent, n))
    o.append("# LUT-RAM primitives: the vertex cache and its flags, one RAM64M per bit per")
    o.append("# 64 entries (one write, three reads), resources.VCACHE_BITS + 2 flag bits,")
    o.append("# plus the Stage 5c HUD's line buffers, tables and stamp rings (an estimate,")
    o.append("# resources.HUD_LUTRAM)")
    o.append("set GPU_LUTRAM_EXPECT {}".format(RES.LUTRAM_PRIMS))
    return "\n".join(o) + "\n"


def inputs_hash():
    hsh = hashlib.sha256()
    for f in INPUTS:
        with open(os.path.join(PROJECT, f), "rb") as fh:
            hsh.update(fh.read())
    return hsh.hexdigest()


def generate():
    h = inputs_hash()
    mems = memories()
    return {OUT_CONST: emit_const(all_consts(), h), OUT_ROM: emit_rom(mems, h),
            OUT_MEMS: emit_mems(mems, h), OUT_EXPECT: emit_expect(mems, h)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="emit the 3D engine's generated VHDL")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    files = generate()
    stale = []
    for path, text in files.items():
        if a.check:
            cur = open(path).read() if os.path.exists(path) else None
            if cur != text:
                stale.append(path)
        else:
            with open(path, "w", newline="\n") as f:
                f.write(text)
            print(path)
    if stale:
        print("stale: " + ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
