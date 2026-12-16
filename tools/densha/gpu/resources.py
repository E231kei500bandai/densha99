"""Block RAM accounting for the 3D engine's ROMs and tables (§7b, ruling R54):
every memory counted by its depth-by-width configuration, never by total bits.

An offline accounting file (no hardware path): it reads the generated ROMs'
sizes and maps each memory onto Artix-7 block RAM shapes.

Shapes (depth x width, cost in RAMB18 halves; a RAMB36 is two halves):
  true dual port, both ports readable:
    RAMB36  32K x 1, 16K x 2, 8K x 4, 4K x 9, 2K x 18, 1K x 36      (2)
    RAMB18  16K x 1,  8K x 2, 4K x 4, 2K x 9, 1K x 18               (1)
  simple dual port (one write, one read port), for memories read once a
  cycle:
    RAMB36  512 x 72                                                (2)
    RAMB18  512 x 36                                                (1)
A memory wider than a shape is built of lanes side by side, each lane one
shape's width (a lane may waste bits); a lane deeper than a shape is a
stack of blocks, possibly of different shapes of that width or wider. The
count is the cheapest such mapping (lanes() returns it), the mapping Stage
1b writes the VHDL to infer and checks in the synthesis report. Two RAMB18
halves of different memories share one RAMB36 site, so the total in RAMB36
is the halves summed and halved, rounded up.

Memories small enough for LUTs (distributed ROM, at most 2,048 bits or 256
entries) take no block: the fog table, the model records, the lineside
index and the section ROM.

The vertex cache (Stage 1b, ruling R59) is distributed RAM by decision, not
by size: the transformed vertices of the current instance, one write and
three reads a cycle (a triangle's three vertices), so RAM64M quad-port LUTs:
4 LUTs per 64 x 1, about VCACHE_LUTS LUTs. In block RAM it would take three
more RAMB36 than the limit allows.
"""
from . import consts as G

TDP = ((32768, 1, 2), (16384, 2, 2), (8192, 4, 2), (4096, 9, 2), (2048, 18, 2), (1024, 36, 2),
       (16384, 1, 1), (8192, 2, 1), (4096, 4, 1), (2048, 9, 1), (1024, 18, 1))
SDP = ((512, 72, 2), (512, 36, 1))
LUT_BITS = 2048
LUT_ENTRIES = 256

# the vertex cache (R59): entries >= the largest model's vertices (272), a multiple of 64;
# per vertex sx, sy s21, rz u20, camera x s18, y s16, z s20, u, v 12.4, ok, front
VCACHE_ENTRIES = 320
VCACHE_BITS = 2 * G.SCREEN_BITS + G.RZ_BITS + G.CAM_X_BITS + G.CAM_Y_BITS + G.CAM_Z_BITS + \
    2 * G.UV_BITS + 2
VCACHE_LUTS = 4 * VCACHE_BITS * (VCACHE_ENTRIES >> 6)
# LUT-RAM primitives synthesis should report (scripts/synth_gpu.tcl): a RAM64M (4 LUTs)
# per bit per 64 entries of the cache and its 2 flag bits; the fetch queue (8 x 43) may
# add a few RAM32M or stay in registers
ENGINE_LUTRAM_PRIMS = (VCACHE_BITS + 2) * (VCACHE_ENTRIES >> 6)
# Stage 5c's HUD (src/gpu_k_hud_*.vhd; R136), its LUT-RAM as (what, depth, width, copies),
# counted as 64 x 1 primitives a bit (an estimate: Vivado may pack them as RAM64M or
# RAM128X1S; not yet synthesised)
HUD_LUTRAM = (
    ("shape line buffers", 100, 13, 16),       # gpu_k_hud_g_shape: 2 banks x 8 lanes
    ("text line buffers", 400, 8, 4),          # gpu_k_hud_h_text: 2 banks x 2 halves
    ("shape table", 128, 1 + 12 + 12 + 16 + 16 + 6 + 6 + 6 + 12, 1),
    ("run table", 64, 3 + 12 + 9 + 6 + 6 + 1 + 10 + 10 + 12 + 12 + 1 + 1, 1),
    ("cell table", 512, 17, 1),
    ("z cell table", 64, 17, 1),
    ("sequencer widths and totals", 256, 12, 2),
    ("stamp ink rings", 100, 1, 2 * 8 * 8),   # gpu_k_hud_k_stamp: 2 windows x 8 rows x 8 lanes
    ("stamp outline rings", 100, 1, 2 * 4 * 8),
)
HUD_LUTRAM_PRIMS = sum(((d + 63) >> 6) * w * n for _, d, w, n in HUD_LUTRAM)
LUTRAM_PRIMS = ENGINE_LUTRAM_PRIMS + HUD_LUTRAM_PRIMS
# Master's board build of 2026-12-15 with the memory patch (R137): Vivado reported
# 1,837 LUTs as memory, against the estimate above; the build checks against what was measured
LUTRAM_MEASURED = 1_837
DISTRIBUTED = ("vertex cache (RAM)",)


# DSP48E1 by VHDL file (Stage 1b, ruling R68 condition a): what each file instantiates
# (gpu_mul instances, by product width), summing to consts.DSP_UNITS; checked against
# src/gpu_*.vhd by tests/test_gpu1b_gen.py. densha_render's two (frame setup and line
# setup) are counted apart: RENDER_DSP.
DSP_BY_FILE = (
    ("gpu_g_scene.vhd", 4),
    ("gpu_f_vertex.vhd", 6),                # yaw 4, projection 2
    ("gpu_f_clip.vhd", 2),
    ("gpu_f_setup.vhd", 14),                # M1..M3 2 each, G1, G2 4 each
    ("gpu_f_pixel.vhd", 4),
    ("gpu_k_sky.vhd", 1),
)
RENDER_DSP = 2
# Every other product in src/gpu_*.vhd is a LUT multiply, marked use_dsp "no" (R71):
# gpu_pixel's texel and fog lerps and shade (6 x 4, 6 x 5 bits), gpu_sky's tint
# (8 x 5) and hill lerp (8 x 2).


def dsp_of(aw, bw):
    """DSP48E1 a signed aw x bw product takes, the better orientation: on a port of
    p bits (25 or 18) an operand of w bits is one slice if w <= p, else a signed
    top slice and unsigned 17-bit low slices joined by the 17-bit cascade shift,
    1 + ceil((w - p) / 17) slices (R71: 35 bits fit two on the 18-bit port, 36 do
    not). The product's slices are the two operands' counts multiplied."""
    def k(w, p):
        return 1 if w <= p else 1 + -(-(w - p) // 17)

    def n(a, b):
        return k(a, 25) * k(b, 18)
    return min(n(aw, bw), n(bw, aw))


def _stack(depth, width, shapes):
    """Cheapest stack (halves) of shapes at least `width` wide covering
    `depth` words: an unbounded knapsack over depth in 512-word steps."""
    units = -((-depth) >> 9)
    ok = [(d >> 9, c) for d, w, c in shapes if w >= width]
    best = [0] + [None] * units
    for u in range(1, units + 1):
        for du, c in ok:
            prev = best[u - du] if u >= du else 0
            if prev is not None and (best[u] is None or prev + c < best[u]):
                best[u] = prev + c
    return best[units]


def lanes(depth, width, ports=1):
    """(halves, [(lane width, halves), ...]): the cheapest lane mapping of a
    depth x width memory. ports: read ports needed per cycle (2 rules out
    the simple dual-port shapes)."""
    shapes = TDP + (SDP if ports == 1 else ())
    widths = sorted(set(w for _, w, _ in shapes))
    memo = {0: (0, [])}

    def f(wleft):
        if wleft in memo:
            return memo[wleft]
        best = None
        for w in widths:
            c = _stack(depth, w, shapes)
            if c is None:
                continue
            rest = f(max(wleft - w, 0))
            if best is None or c + rest[0] < best[0]:
                best = (c + rest[0], [(w, c)] + rest[1])
        memo[wleft] = best
        return best

    return f(width)


def in_luts(depth, width):
    return depth * width <= LUT_BITS or depth <= LUT_ENTRIES


def memories():
    """Every ROM and table of the engine and its scanline layers, and the
    scene build's instance list RAM: (name, depth, width, ports, note)."""
    from . import hudart, meshes, route3d, tables, textures
    even = odd = 0
    seen = set()
    npal = 0
    for t in textures.TEXTURES:
        if t.name in textures.TEST_ONLY:
            continue
        npal += 1
        for lv in t.levels:
            if id(lv) in seen:
                continue
            seen.add(id(lv))
            h, w = lv.shape
            even += ((h + 1) >> 1) * w
            odd += ((h >> 1) if h > 1 else 1) * w       # a one-row level is in both banks
    ms = [m for m in meshes.MODELS if m.name not in meshes.TEST_ONLY]
    nv = sum(len(m.verts) for m in ms)
    nt = sum(len(m.tris) for m in ms)
    vidx = max(len(m.verts) for m in ms).bit_length()
    ls_idx_bits = max(len(route3d.LINESIDE), 1).bit_length()
    hill = hudart.rom_bits()[0]
    return _engine_rows(even, odd, npal, nv, nt, vidx, ms, ls_idx_bits, hill) + hud_rows() + _ram_rows()


def hud_rows():
    """Stage 5c's HUD (R136: from the switch-over, in place of the Stage 1b face's
    numerals and banner font): the five faces, the dial's tick octant, its sine."""
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
    import gen_vhdl_hud as GH
    return [("HUD " + m[7][4:] if m[7].startswith("HUD ") else m[7], m[1], m[2], m[3], m[7])
            for m in GH.memories()]


def _engine_rows(even, odd, npal, nv, nt, vidx, ms, ls_idx_bits, hill):
    from . import route3d, tables
    return [
        ("texels, even rows", even, 4, 2,
         "bilinear: rows v and v + 1 are in different banks; ports A, B read u and u + 1"),
        ("texels, odd rows", odd, 4, 2, "the other bank (a one-row level is stored in both)"),
        ("palettes", npal * 16, 3 * G.C6, 2,
         "16 x RGB666 per texture, latched into registers at setup (8 cycles, both ports)"),
        ("mesh vertices", nv, 3 * G.MODEL_BITS + 2 * G.UV_BITS + 2, 1,
         "x, y, z s18; u, v 12.4; sdx 2"),
        ("mesh triangles", nt, 3 * vidx + 6 + 8 + 4 + 3, 1,
         "3 indices of {} bits, texture 6, shades 2 x 4, flags 4, patch 3".format(vidx)),
        ("model records", len(ms), 11 + 10 + 9 + 8 + 18 + 16 + 4 * G.MODEL_BITS, 1,
         "vertex base, triangle base, counts, radius, far depth, box"),
        ("lineside", len(route3d.LINESIDE), G.LINESIDE_BITS, 1,
         "d 23, dx s17, dy s13, model 6, yaw 12, mirror 1"),
        ("lineside index", len(route3d.LS_INDEX), ls_idx_bits, 1, "first entry per 64 m"),
        ("sections", len(route3d.SECTIONS), 3, 1, "kind 2, curve 1"),
        ("centreline", len(tables.CENTRELINE), 2 * G.WORLD_BITS + G.YAW_LOG2, 1,
         "x, z s25, heading 12; to POS_MAX + SCENE_REACH"),
        ("sine", G.YAW_STEPS >> 2, G.TRIG_BITS - 1, 2,
         "quarter wave 0 .. 1,023; ports A, B read sin and cos; the quarter turn (1.0) "
         "is a compare and a constant, not an entry"),
        ("pixel reciprocal", G.REC_PIX_ENTRIES, G.REC_PIX_BITS, 1, "one read a pixel"),
        ("fog", len(tables.FOG), G.FOG_BITS, 1, "per depth code >> 5"),
        ("sky hill profiles", hill // 6, 6, 1, "two layers x 1,024; one new read per 4 columns"),
    ]


def _ram_rows():
    return [
        ("instance list (RAM)", G.LIST_ENTRIES, G.LIST_BITS, 1,
         "scene build writes, the drop rule and the engine read"),
        ("vertex cache (RAM)", VCACHE_ENTRIES, VCACHE_BITS, 3,
         "distributed RAM (R59): one write, three reads a cycle; ~{} LUTs".format(VCACHE_LUTS)),
    ]


def table():
    """[(name, depth, width, ports, halves, lanes, note)] and the total in
    RAMB36."""
    rows = []
    halves = 0
    for name, depth, width, ports, note in memories():
        if in_luts(depth, width) or name in DISTRIBUTED:
            rows.append((name, depth, width, ports, 0, "LUT", note))
            continue
        c, ln = lanes(depth, width, ports)
        halves += c
        rows.append((name, depth, width, ports, c, ln, note))
    return rows, (halves + 1) >> 1
