"""render(view) -> frame: the twin's hardware path (architecture §6, §7).

Written in the three phases the VHDL will have:

  frame_setup(view)    once per frame, sequential: platform and sign lookup,
                       the bit-serial divider and the per-object multiplies.
                       Returns FrameRegs.
  line_setup(y, fr)    once per row, in horizontal blanking: everything that
                       depends on the row and not the column. Returns LineRegs.
  pixel_row(lr, fr)    every column: compares against registered values,
                       small ROM lookups, one accumulator (chevrons), a
                       priority mux. Vectorised over the 800 columns with
                       numpy; each array stands for one per-pixel wire or
                       register and is width-checked as that wire.

Integers only, every intermediate value width-checked (hw.py). Both setup
phases count the cycles the VHDL would spend, and the counts are asserted
against the budgets in consts.py.
"""
import numpy as np

from . import consts as C
from . import hw
from . import tables
from .view import Mode

BAND_VISOR = 0
BAND_SKY = 1
BAND_GROUND = 2
BAND_SHELF = 3
BAND_CALIB = 4

SHUT_OPEN = 0           # the row shows the game
SHUT_EDGE = 1           # gold leading edge
SHUT_CLOSED = 2         # shutter colour

ROW_BITS = 13           # signed screen-row values for object extents (-4096..4095)
COL_BITS = 11           # unsigned column offsets from CX (0..2047)
COL_SAT = (1 << COL_BITS) - 1
DEPTH_BITS = 25         # signed depths relative to the camera, +-16.7 km


class Regs(object):
    """A bag of registers. Attributes are set once by the phase that owns them."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __repr__(self):
        return "Regs({})".format(self.__dict__)


def _sat_col(v):
    """Column offsets past the screen saturate: the comparator only needs 'off
    screen', and a saturating register keeps the width honest."""
    return COL_SAT if v > COL_SAT else hw.u(v, COL_BITS, "col")


# ----------------------------------------------------------------- divider
def rq_of_depth(z, p):
    """r_q = 2^(log2_fh + RQ_FRAC) / z by bit-serial restoring division
    (ruling R17): one quotient bit per clock, RQ_BITS clocks.

    The numerator is a power of two: the partial remainder starts as its top
    bits, 2^(log2_fh + RQ_FRAC - RQ_BITS), which is below z because
    z >= z_min, and every numerator bit shifted in after that is 0.
    Depths outside [z_min, z_far] must be culled before this runs.
    Returns (r_q, cycles)."""
    if z < p.z_min or z > p.z_far:
        raise hw.WidthError("depth {} outside divider range {}..{}".format(z, p.z_min, p.z_far))
    hw.u(z, C.Z_BITS, "div.z")
    rem = hw.u(1 << (p.log2_fh + C.RQ_FRAC - C.RQ_BITS), C.DIV_REM_BITS, "div.rem0")
    q = 0
    for _ in range(C.RQ_BITS):
        rem = hw.u(rem << 1, C.DIV_REM_BITS, "div.rem")      # shift in a 0 numerator bit
        if rem >= z:
            rem = hw.sub(rem, z, C.DIV_REM_BITS, name="div.rem")
            q = (q << 1) | 1
        else:
            q = q << 1
        hw.u(q, C.RQ_BITS, "div.q")
    return q, C.RQ_BITS


def _obj_lateral(w, rq, p):
    """Column offset of lateral w mm at object scale r_q (one multiply)."""
    # 27 bits: on camera A (shift 15) a product that saturates the column
    # (>= 2048 << 15 = 2^26) must still fit, so saturation is reached, not a raise
    return _sat_col(hw.mul(w, rq, 27, name="obj.lat*") >> (p.log2_cam_h + C.RQ_FRAC))


def _row_at_height(h, rq, p):
    """Screen row of a point h mm above the rails at scale r_q:
    HORIZON + ((CAM_H - h) * r_q) >> (log2_cam_h + RQ_FRAC). Arithmetic shift
    (floor), as shift_right on a signed does."""
    cam_h = 1 << p.log2_cam_h
    dh = hw.s(cam_h - h, 15, "dh")
    prod = hw.mul(dh, rq, 29, signed=True, name="h*rq")
    return hw.add(C.HORIZON_Y, prod >> (p.log2_cam_h + C.RQ_FRAC), ROW_BITS,
                  signed=True, name="row")


def _post(lat, half_w, rq, p):
    """(inner, outer) column offsets of an upright post; never thinner than 1 px.
    Width is its own multiply so it never grows as the post recedes. A post whose
    outer edge saturates is off-screen: it is culled (empty interval), never
    redrawn as a sliver at the saturation column (N3)."""
    outer = _obj_lateral(lat + half_w, rq, p)
    if outer == COL_SAT:
        return COL_SAT, COL_SAT
    width = hw.mul(2 * half_w, rq, 26, name="post.w*") >> (p.log2_cam_h + C.RQ_FRAC)
    if width == 0:
        width = 1
    inner = hw.sub(outer, width, COL_BITS, name="post.inner") if outer >= width else 0
    return inner, outer


def gantry_slot(z, p):
    """Everything frame setup registers for one gantry at depth z.
    Five multiplies after the divide. foot_r (the right post's foot) is moved up
    onto the platform by frame_setup when a platform spans this depth."""
    rq, cyc = rq_of_depth(z, p)
    inner, outer = _post(C.GANTRY_LAT, C.GANTRY_HALF_W, rq, p)
    foot = hw.u(C.HORIZON_Y + (rq >> C.RQ_FRAC), 10, "g.foot")
    top = _row_at_height(C.GANTRY_H, rq, p)
    btop = _row_at_height(C.BEAM_TOP, rq, p)
    bbot = _row_at_height(C.BEAM_BOT, rq, p)
    return Regs(valid=True, z=z, rq=rq, outer=outer, inner=inner, foot=foot, foot_r=foot,
                top=top, btop=btop, bbot=bbot, behind_pf=False, cycles=cyc + 5)


def sign_slot(z, p):
    """A whistle sign at depth z: one post and one board, left side only."""
    rq, cyc = rq_of_depth(z, p)
    inner, outer = _post(C.SIGN_LAT, C.SIGN_POST_HALF_W, rq, p)
    b_in, b_out = _post(C.SIGN_LAT, C.SIGN_BOARD_HALF_W, rq, p)
    foot = hw.u(C.HORIZON_Y + (rq >> C.RQ_FRAC), 10, "s.foot")
    btop = _row_at_height(C.SIGN_BOARD_TOP, rq, p)
    bbot = _row_at_height(C.SIGN_BOARD_BOT, rq, p)
    return Regs(valid=True, z=z, rq=rq, inner=inner, outer=outer, b_in=b_in, b_out=b_out,
                foot=foot, btop=btop, bbot=bbot, cycles=cyc + 6)


_EMPTY_GANTRY = Regs(valid=False, z=0, rq=0, outer=0, inner=0, foot=0, foot_r=0, top=0,
                     btop=0, bbot=0, behind_pf=False)
_EMPTY_SIGN = Regs(valid=False, z=0, rq=0, inner=0, outer=0, b_in=0, b_out=0, foot=0,
                   btop=0, bbot=0)


def rail_span(w_in, w_out, r, shift):
    """(in, out) column offsets of a rail at ground row r; at least 1 px wide,
    and culled (empty) when its inner edge saturates (N3)."""
    rin = _sat_col(hw.mul(w_in, r, 23, name="rail.in*") >> shift)
    rout = _sat_col(hw.mul(w_out, r, 23, name="rail.out*") >> shift)
    if rin == COL_SAT:
        return COL_SAT, COL_SAT
    if rout <= rin:
        rout = hw.add(rin, 1, COL_BITS, name="rail.out")    # never thinner than 1 px
    return rin, rout


# ------------------------------------------------------------- frame setup
def _platform(pos, p):
    """The one platform drawn: the first in ROUTE whose far end is still ahead
    (a sequential walk, one compare per entry). Its depths, and the wall's two
    end columns from the divider. Returns (regs, cycles)."""
    cycles = 0
    for i, pf in enumerate(C.ROUTE):
        cycles += 1
        if pf.end > pos:
            break
    else:
        return Regs(valid=False, index=-1, stopping=0, z_a=0, z_b=0, z_s=0,
                    wall=False, xa=0, xb=0), cycles

    z_a = hw.sub(pf.start, pos, DEPTH_BITS, signed=True, name="pf.z_a")
    z_b = hw.sub(pf.end, pos, DEPTH_BITS, signed=True, name="pf.z_b")
    z_s = hw.sub(pf.stop_line, pos, DEPTH_BITS, signed=True, name="pf.z_s")
    cycles += 3

    # wall depth clip as two columns: the wall is drawn for depths in
    # [max(z_a, z_min), min(z_b, z_far)]; nearer than z_min it is off-screen
    # anyway, farther than z_far it is culled like any object.
    wall = z_a <= p.z_far and z_b >= p.z_min
    xa = xb = 0
    if wall:
        if z_a < p.z_min:
            xa = COL_SAT
        else:
            rq, c = rq_of_depth(z_a, p)
            xa = _obj_lateral(C.PLATFORM_EDGE, rq, p)
            cycles += c + 1
        rq, c = rq_of_depth(z_b if z_b <= p.z_far else p.z_far, p)
        xb = _obj_lateral(C.PLATFORM_EDGE, rq, p)
        cycles += c + 1
    return Regs(valid=True, index=i, stopping=pf.stopping, z_a=z_a, z_b=z_b, z_s=z_s,
                wall=wall, xa=xa, xb=xb), cycles


def _sign(pos, p):
    """The next whistle sign at depth >= z_min, if it is within z_far."""
    cycles = 0
    for w in C.WHISTLE:
        cycles += 1
        z = hw.sub(w, pos, DEPTH_BITS, signed=True, name="sign.z")
        if z >= p.z_min:
            if z <= p.z_far:
                s = sign_slot(z, p)
                return s, cycles + s.cycles
            break
    return _EMPTY_SIGN, cycles


def frame_setup(view, p=tables.DEFAULT):
    """Once per frame, on `setup`. Sequential; returns FrameRegs with .cycles."""
    cycles = 1                                              # latch the view
    pos = view.pos_mm

    pf, c = _platform(pos, p)
    cycles += c
    sign, c = _sign(pos, p)
    cycles += c

    # first gantry at depth >= z_min: g = (((pos + z_min - 1) >> pitch) + 1) << pitch
    sh = C.GANTRY_PITCH_LOG2
    pitch = 1 << sh
    near = hw.add(pos, p.z_min - 1, 25, name="g.near")
    g = hw.u(((near >> sh) + 1) << sh, 26, "g.first")
    z = hw.sub(g, pos, 26, name="g.z0")
    cycles += 2
    gantries = []
    for _ in range(C.GANTRY_SLOTS):
        if z <= p.z_far:
            slot = gantry_slot(z, p)
            cycles += slot.cycles
            # painter's order (R29): a gantry beyond the platform's far end is
            # drawn under the platform's wall and top
            slot.behind_pf = bool(pf.valid and z > pf.z_b)
            if pf.valid and pf.z_a <= z <= pf.z_b:
                # the right post stands on the platform top: same depth, plane
                # CAM_H >> 1 below the eye, so its foot row is r >> 1
                slot.foot_r = hw.u(C.HORIZON_Y + (slot.rq >> (C.RQ_FRAC + C.PLATFORM_PLANE_SHIFT)),
                                   10, "g.foot_r")
            cycles += 1
        else:
            slot = _EMPTY_GANTRY
            cycles += 1
        gantries.append(slot)
        z = hw.add(z, pitch, 26, name="g.z")

    dy = 0
    if view.fx_shake:
        dy = C.SHAKE_DY if view.frame_ctr & 1 else -C.SHAKE_DY
    flash = bool(view.fx_flash and (view.frame_ctr >> 2) & 1)

    # departure shutter (R18): rows lo..hi-1 show the game
    half = hw.u(view.wipe >> 1, 9, "wipe.half")
    lo = hw.sub(C.WIPE_CENTRE, half, 11, signed=True, name="wipe.lo")
    hi = hw.add(C.WIPE_CENTRE, half, 11, signed=True, name="wipe.hi")
    shutter = view.mode != Mode.M_CALIB
    cycles += 1

    # the stop sight (R25): what the driver aims at is painted STOP_SIGHT_Z beyond
    # the stop line of a stopping platform
    aim_on = pf.valid and pf.stopping == 1
    aim = hw.add(pf.z_s, C.STOP_SIGHT_Z, DEPTH_BITS, signed=True, name="aim") if aim_on else 0
    sight = view.mode in (Mode.M_APPROACH, Mode.M_SCORE)
    cycles += 1

    # text: the screen for this mode and the banner line (ROM lookups)
    screen = tables.SCREEN_CALIB if view.mode == Mode.M_CALIB else tables.SCREEN_DRIVE
    banner = hw.rom(tables.BANNER_LINES, int(view.banner), "BANNER")
    blink = (view.frame_ctr >> 2) & 1
    # posture checks for the controller check screen (R20): two compares
    thr_ok = int((view.sw >> 10) & 0x3F == 0)
    brk_ok = int(view.sw & 0x3FF == 0x3FF)
    derived = {"thr_ok": thr_ok, "brk_ok": brk_ok, "all_ok": thr_ok & brk_ok}
    cycles += 2

    return Regs(view=view, pos=pos, pf=pf, sign=sign, gantries=gantries, dy=dy, flash=flash,
                wipe_lo=lo, wipe_hi=hi, shutter=shutter, aim_on=aim_on, aim=aim, sight=sight,
                screen=screen, banner=banner, blink=blink, derived=derived, cycles=cycles)


# -------------------------------------------------------------- line setup
def _sky_colour(ys):
    col = C.SKY_BANDS[0][1]
    for start, c in C.SKY_BANDS:                            # parallel compares, one cycle
        if ys >= start:
            col = c
    return col


def _shutter_state(y, fr):
    if not fr.shutter:
        return SHUT_OPEN
    lo, hi = fr.wipe_lo, fr.wipe_hi
    if lo <= y < hi:
        return SHUT_OPEN
    lo_e = hw.sub(lo, C.WIPE_EDGE_ROWS, 11, signed=True, name="wipe.lo_edge")
    hi_e = hw.add(hi, C.WIPE_EDGE_ROWS, 11, signed=True, name="wipe.hi_edge")
    if lo_e <= y < lo or hi <= y < hi_e:
        return SHUT_EDGE
    return SHUT_CLOSED


def _val(fr, name):
    """A view field, or one of the frame-setup derived values."""
    if name in fr.derived:
        return fr.derived[name]
    return int(getattr(fr.view, name))


def _cell_code(cell, fr):
    """One line-buffer cell from its compiled item: a mux, a nibble select, a
    compare. Returns (code, attr) where attr None means the field's own."""
    kind = cell[0]
    if kind == "c":
        return cell[1], None
    if kind == "rcp":
        up = (fr.view.sw >> cell[1]) & 1
        if up == cell[2]:
            return tables.CODES["!" if up else "."], C.A_GREEN
        if not fr.blink:
            return tables.SPACE, C.A_RED                   # wrong: blinks
        return tables.CODES["!" if up else "."], C.A_RED
    val = _val(fr, cell[1])
    if kind == "sel":
        return hw.rom(cell[2], val, "sel"), None
    if kind == "dig":
        # cell[2] and cell[3] are layout constants: in VHDL a fixed slice of the field
        hw.u(val, 24, "dig.field")
        shifted = val >> (cell[2] << 2)
        nib = hw.u(shifted & 0xF, 4, "dig.nibble")
        top = cell[3]
        if top >= 0 and shifted & ((1 << ((top - cell[2] + 1) << 2)) - 1) == 0:
            return tables.SPACE, None
        return nib, None                                   # nibble = glyph code (font.py)
    if kind == "notch":
        if val > cell[2]:
            return tables.CODES["BLOCK"], None
        return tables.CODES["BOX"], C.A_DIM
    raise ValueError(kind)


def _attr(attr, fr):
    if isinstance(attr, C.AttrSel):
        return hw.rom(attr.attrs, _val(fr, attr.field), "attr")
    return attr


def _text_line(y, fr):
    """Find the text line crossing row y (all lines compared in parallel, one
    cycle) and fill the line buffer one cell per cycle. Returns (regs, cycles)."""
    cycles = 1
    lines = list(fr.screen)
    if fr.banner is not None:
        lines.append(fr.banner)
    line = None
    for ln in lines:
        if ln.y0 <= y < ln.y0 + (8 << ln.scale):
            line = ln
    if line is None:
        return dict(text_on=False), cycles
    n = line.ncells
    codes = [tables.SPACE] * n
    attrs = [0] * n
    shadow = [0] * n
    for f in line.fields:
        cycles += 1                                         # enable / blink / attr
        if f.enable is not None and (_val(fr, f.enable.field) & f.enable.mask) == 0:
            continue
        if f.blink and not fr.blink:
            continue
        a = _attr(f.attr, fr)
        for i, cell in enumerate(f.cells):
            col = hw.u(f.col + i, 6, "cell")
            code, own = _cell_code(cell, fr)
            codes[col] = hw.u(code, C.GLYPH_CODE_BITS, "code")
            attrs[col] = a if own is None else own
            shadow[col] = f.shadow
            cycles += 1
    grow = hw.u(hw.sub(y, line.y0, 10, name="text.dy") >> line.scale, 3, "text.grow")
    return dict(text_on=True, scale=line.scale, grow=grow, codes=codes, attrs=attrs,
                shadow=shadow), cycles


def line_text(y, fr):
    """The line buffer for row y decoded back to characters (tests, debugging)."""
    t, _ = _text_line(y, fr)
    if not t["text_on"]:
        return None
    return "".join(tables.NAMES[c] if len(tables.NAMES[c]) == 1 else "#" for c in t["codes"])


def line_setup(y, fr, p=tables.DEFAULT):
    """Registers for row y, computed in the blanking before it. Returns LineRegs
    with .cycles."""
    cycles = 2                                              # band decode; shutter compares
    shut = _shutter_state(y, fr)
    text, c = _text_line(y, fr)
    cycles += c
    # sight bracket (R27): rows against per-camera constants
    h = C.SIGHT_ARM_HALF_ROWS
    sight_arm = fr.sight and (p.sight_far - h <= y <= p.sight_far + h or
                              p.sight_near - h <= y <= p.sight_near + h)
    sight_vert = fr.sight and p.sight_far - h <= y <= p.sight_near + h
    cycles += 1
    common = dict(y=y, shut=shut, sight_arm=sight_arm, sight_vert=sight_vert, **text)
    if fr.view.mode == Mode.M_CALIB:
        return Regs(band=BAND_CALIB, ys=y, cycles=cycles, **common)
    if y <= C.VISOR_BOT:
        return Regs(band=BAND_VISOR, ys=y, cycles=cycles, **common)
    if y >= C.SHELF_TOP:
        return Regs(band=BAND_SHELF, ys=y, cycles=cycles, **common)

    # the scene row this screen row shows; during a shake the rows the scene moved
    # away from repeat the last scene row (C3)
    ys = hw.add(y, fr.dy, 11, signed=True, name="ys")
    if ys < C.VIEW_TOP:
        ys = C.VIEW_TOP
    if ys > C.VIEW_BOT:
        ys = C.VIEW_BOT

    # object row bands: one compare set per slot, all slots in parallel
    post_l = []
    post_r = []
    beam_on = []
    for g in fr.gantries:
        post_l.append(g.valid and g.top <= ys <= g.foot)
        post_r.append(g.valid and g.top <= ys <= g.foot_r)
        beam_on.append(g.valid and g.btop <= ys <= g.bbot)
    s = fr.sign
    sign_post = s.valid and s.bbot <= ys <= s.foot
    sign_board = s.valid and s.btop <= ys <= s.bbot
    cycles += 1
    objs = dict(post_l=post_l, post_r=post_r, beam_on=beam_on, sign_post=sign_post,
                sign_board=sign_board)

    if ys <= C.HORIZON_Y:
        hup = hw.u(C.HORIZON_Y - ys, 8, "hup")
        cycles += 1
        return Regs(band=BAND_SKY, ys=ys, hup=hup, sky=_sky_colour(ys), top_on=False,
                    wall_on=False, chev_on=False, bar_on=False, cycles=cycles, **dict(objs, **common))

    r = hw.u(ys - C.HORIZON_Y, 9, "r")
    z = hw.rom(p.zlut, r, "ZLUT")
    cycles += 1
    sh = p.log2_cam_h

    def lateral(w, shift=sh):
        return _sat_col(hw.mul(w, r, 22, name="lat*") >> shift)

    rail_in, rail_out = rail_span(C.RAIL_HALF_GAUGE - C.RAIL_HEAD_HALF,
                                  C.RAIL_HALF_GAUGE + C.RAIL_HEAD_HALF, r, sh)
    tie_off = lateral(C.TIE_HALF_LEN)
    bal_off = lateral(C.BALLAST_HALF)
    cycles += 4                                             # four multiplies

    # one 25-bit add serves ties and grass: a bit-select of it is "depth mod pitch"
    phase = hw.add(z, fr.pos, 25, name="phase")
    far_bed = r < C.R_TIE_MIN
    tie_bits = (phase >> C.TIE_LEN_LOG2) & ((1 << (C.TIE_PITCH_LOG2 - C.TIE_LEN_LOG2)) - 1)
    tie_on = (not far_bed) and tie_bits == 0
    if r < C.R_GRASS_MIN:
        grass = C.COL_EMBANKMENT_FAR
    elif (phase >> (C.GRASS_PITCH_LOG2 - 1)) & 1:
        grass = C.COL_EMBANKMENT_DARK
    else:
        grass = C.COL_EMBANKMENT
    cycles += 1

    # platform: the top is the ground seen from CAM_H >> 1, so its depth in this
    # row is ZLUT[r] >> 1 and its laterals are (w * r) >> (log2_cam_h - 1). The
    # wall in this row spans exactly the columns between the edge's ground line
    # (one shift more) and its top line, clipped by the frame's end columns.
    pf = fr.pf
    top_on = wall_on = chev_on = False
    edge_g = edge_t = yel = back = 0
    zt = dz = 0
    if pf.valid:
        zt = hw.u(z >> C.PLATFORM_PLANE_SHIFT, C.ZLUT_BITS - C.PLATFORM_PLANE_SHIFT, "zt")
        top_on = pf.z_a <= zt <= pf.z_b
        prod = hw.mul(C.PLATFORM_EDGE, r, 22, name="pf.edge*")
        edge_t = _sat_col(prod >> (sh - C.PLATFORM_PLANE_SHIFT))
        edge_g = _sat_col(prod >> sh)
        yel = lateral(C.PLATFORM_EDGE + C.PLATFORM_YELLOW, sh - C.PLATFORM_PLANE_SHIFT)
        back = lateral(C.PLATFORM_BACK, sh - C.PLATFORM_PLANE_SHIFT)
        wall_on = pf.wall and edge_t > edge_g
        if top_on and fr.aim_on:
            dz = hw.sub(zt, fr.aim, DEPTH_BITS, signed=True, name="chev.dz")
            if dz < 0:
                dz = hw.sub(0, dz, DEPTH_BITS, signed=True, name="chev.|dz|")
            chev_on = dz <= C.CHEV_HALF
        cycles += 4                                         # depth compare, 3 multiplies
        if chev_on:
            cycles += 1                                     # accumulator start value

    # the stop bar (R25): ground rows within STOP_BAR_HALF of the aim depth,
    # drawn across the ballast from edges this row already holds
    bar_on = False
    if fr.aim_on:
        d = hw.sub(z, fr.aim, DEPTH_BITS, signed=True, name="bar.d")
        bar_on = -C.STOP_BAR_HALF <= d <= C.STOP_BAR_HALF
        cycles += 1

    return Regs(band=BAND_GROUND, ys=ys, r=r, z=z, rail_in=rail_in,
                rail_out=rail_out, tie_off=tie_off, bal_off=bal_off, tie_on=tie_on,
                far_bed=far_bed, grass=grass, top_on=top_on, wall_on=wall_on, chev_on=chev_on,
                bar_on=bar_on, edge_g=edge_g, edge_t=edge_t, yel=yel, back=back, zt=zt, dz=dz,
                cycles=cycles, **dict(objs, **common))


# ------------------------------------------------------------ pixel stage
COLS = np.arange(C.H_ACTIVE, dtype=np.int64)
# |col - CX|: in VHDL a subtract and a mux on the col counter
K = hw.check_array(np.where(COLS >= C.CX, COLS - C.CX, C.CX - COLS), COL_BITS, name="k")
LEFT = COLS < C.CX
RIGHT = ~LEFT
HILL_IDX = COLS >> C.HILL_COL_SHIFT


def _scene(lr, fr, p):
    if lr.band == BAND_SKY:
        hill = np.asarray(p.hill, dtype=np.int64)[HILL_IDX]          # HILL ROM, col >> 2
        out = np.where(lr.hup < hill, C.COL_HILL, lr.sky)
        # no platform reaches above the horizon, so far gantries draw here as usual
        out = np.where(_gantry_mask(lr, fr, True), C.COL_GANTRY, out)
    else:
        out = np.full(C.H_ACTIVE, lr.grass, dtype=np.int64)
        out = np.where(K < lr.bal_off, C.COL_BALLAST, out)
        bed = K < lr.tie_off
        if lr.far_bed:
            out = np.where(bed, C.COL_TIE_FAR, out)
        elif lr.tie_on:
            out = np.where(bed, C.COL_TIE, out)
        if lr.bar_on:
            out = np.where(K < lr.rail_in, C.COL_STOP_WHITE, out)
            out = np.where((K >= lr.rail_out) & (K < lr.bal_off), C.COL_STOP_RED, out)
        out = np.where((K >= lr.rail_in) & (K < lr.rail_out), C.COL_RAIL, out)

        # gantries beyond the platform's far end go under the platform (R29)
        out = np.where(_gantry_mask(lr, fr, True), C.COL_GANTRY, out)

        pf = fr.pf
        if lr.wall_on:
            wall = RIGHT & (K >= lr.edge_g) & (K < lr.edge_t) & (K >= pf.xb) & (K <= pf.xa)
            out = np.where(wall, C.COL_WALL, out)
        if lr.top_on:
            top = RIGHT & (K >= lr.edge_t) & (K < lr.back)
            out = np.where(top, C.COL_PLATFORM, out)
            out = np.where(top & (K < lr.yel), C.COL_YELLOW, out)
            if lr.chev_on:
                # Stands for the chevron accumulator: a signed ACC_BITS register
                # loaded with (0 - CX) * z_t by line setup and incremented by z_t
                # every column (C10). acc >> log2_focal is lateral mm on the
                # platform plane; adding |z_t - aim| bends the stripes into a V.
                acc = hw.check_array((COLS - C.CX) * lr.zt, C.ACC_BITS, signed=True,
                                     name="chev.acc")
                lat = hw.check_array(acc >> (p.log2_fh - p.log2_cam_h), C.ACC_BITS, signed=True,
                                     name="chev.lat")
                stripe = hw.check_array((lat + lr.dz) >> C.CHEV_LOG2, C.ACC_BITS, signed=True,
                                        name="chev.stripe")
                chev = top & (K >= lr.yel)
                out = np.where(chev & ((stripe & 1) == 1), C.COL_CHEV_RED, out)
                out = np.where(chev & ((stripe & 1) == 0), C.COL_CHEV_WHITE, out)

    # whistle sign, left side
    s = fr.sign
    if lr.sign_board:
        out = np.where(LEFT & (K >= s.b_in) & (K < s.b_out), C.COL_SIGN_BOARD, out)
    if lr.sign_post:
        out = np.where(LEFT & (K >= s.inner) & (K < s.outer), C.COL_SIGN_POST, out)

    # gantries not behind the platform: over everything in the scene
    return np.where(_gantry_mask(lr, fr, False), C.COL_GANTRY, out)


def _gantry_mask(lr, fr, behind):
    """Columns covered by the gantries whose behind_pf flag equals `behind`."""
    gantry = np.zeros(C.H_ACTIVE, dtype=bool)
    for g, pl, pr, beam in zip(fr.gantries, lr.post_l, lr.post_r, lr.beam_on):
        if g.behind_pf != behind:
            continue
        posts = (K >= g.inner) & (K < g.outer)
        if pl:
            gantry |= LEFT & posts
        if pr:
            gantry |= RIGHT & posts
        if beam:
            gantry |= K < g.outer
    return gantry


FONT = np.asarray(tables.FONT, dtype=np.int64)
FONT_OUT = np.asarray(tables.FONT_OUT, dtype=np.int64)
PALETTE = np.asarray(C.HUD_PALETTE, dtype=np.int64)


def _text(lr, out):
    """S1: cell = col >> (3 + scale), read the line buffer. S2: glyph ROM row.
    S3: select the column bit, mux ink / shadow / underlying pixel."""
    cell = hw.check_array(COLS >> (3 + lr.scale), 6, name="text.cell")
    gcol = hw.check_array((COLS >> lr.scale) & 7, 3, name="text.gcol")
    codes = np.asarray(lr.codes, dtype=np.int64)[cell]
    attrs = np.asarray(lr.attrs, dtype=np.int64)[cell]
    shadow = np.asarray(lr.shadow, dtype=np.int64)[cell]
    bit = hw.check_array(7 - gcol, 3, name="text.bit")
    ink = (FONT[codes, lr.grow] >> bit) & 1
    shd = ((FONT_OUT[codes, lr.grow] >> bit) & 1) & shadow
    out = np.where(shd == 1, PALETTE[C.A_SHADOW], out)
    return np.where(ink == 1, PALETTE[attrs], out)


def pixel_row(lr, fr, p=tables.DEFAULT):
    """One row of 12-bit pixels from the registered line values."""
    if lr.shut == SHUT_CLOSED:
        out = np.full(C.H_ACTIVE, C.COL_SHUTTER, dtype=np.int64)
    elif lr.shut == SHUT_EDGE:
        out = np.full(C.H_ACTIVE, C.COL_GOLD, dtype=np.int64)
    elif lr.band == BAND_CALIB:
        out = np.full(C.H_ACTIVE, C.COL_TERM, dtype=np.int64)
        b = C.CALIB_BORDER
        edge = (COLS < b) | (COLS >= C.H_ACTIVE - b) | (lr.y < b) | (lr.y >= C.V_ACTIVE - b)
        gold = fr.derived["all_ok"] and fr.blink
        out = np.where(edge, C.COL_GOLD if gold else C.COL_CYAN, out)
    elif lr.band == BAND_VISOR:
        out = np.full(C.H_ACTIVE, C.COL_VISOR, dtype=np.int64)
        if lr.y > C.VISOR_BOT - C.VISOR_BORDER_ROWS:
            out[:] = C.COL_CYAN
    elif lr.band == BAND_SHELF:
        out = np.full(C.H_ACTIVE, C.COL_SHELF, dtype=np.int64)
        if lr.y < C.SHELF_TOP + C.SHELF_BORDER_ROWS:
            out[:] = C.COL_CYAN
    else:
        out = _scene(lr, fr, p)
        if lr.sight_vert:
            # fixed per camera: comparators against constants
            kv = p.sight_kv
            mark = (K > kv - C.SIGHT_STROKE_W) & (K <= kv)
            if lr.sight_arm:
                mark |= (K > kv - C.SIGHT_ARM_LEN) & (K <= kv)
            out = np.where(mark, C.COL_SIGHT, out)
    if lr.shut == SHUT_OPEN and lr.text_on:
        out = _text(lr, out)
    if fr.flash:
        out = out | C.FLASH_MASK
    return hw.check_array(out, 12, name="rgb")


# ------------------------------------------------------------------ frame
def render(view, p=tables.DEFAULT):
    """The whole 800x600 frame as a (600, 800) array of 12-bit values."""
    return render_regs(frame_setup(view, p), p)


def render_regs(fr, p=tables.DEFAULT):
    """Line setup and pixel stage for every row, from frame registers."""
    frame = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.uint16)
    for y in range(C.V_ACTIVE):
        frame[y] = pixel_row(line_setup(y, fr, p), fr, p)
    return hw.check_array(frame, 12, name="frame")


def stats(view, p=tables.DEFAULT):
    """Cycle counts for the chain-budget report."""
    fr = frame_setup(view, p)
    worst = 0
    worst_y = 0
    for y in range(C.V_ACTIVE):
        c = line_setup(y, fr, p).cycles
        if c > worst:
            worst, worst_y = c, y
    return {"frame_setup_cycles": fr.cycles, "line_setup_worst": worst,
            "line_setup_worst_row": worst_y}
