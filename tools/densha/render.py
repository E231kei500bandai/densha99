"""render(view) -> frame: the twin's hardware path (architecture §6, §7).

Written in the three phases the VHDL will have:

  frame_setup(view)    once per frame, sequential: the divider and the
                       per-object multiplies. Returns FrameRegs.
  line_setup(y, fr)    once per row, in horizontal blanking: everything that
                       depends on the row and not the column. Returns LineRegs.
  pixel_row(lr, fr)    every column: compares against registered values,
                       small ROM lookups, a priority mux. Vectorised over the
                       800 columns with numpy; each array stands for one
                       per-pixel wire and is width-checked as that wire.

Integers only, every intermediate value width-checked (hw.py). Both phases
count the cycles the VHDL would spend, and the counts are asserted against
the budgets in consts.py.
"""
import numpy as np

from . import consts as C
from . import hw
from . import tables

BAND_VISOR = 0
BAND_SKY = 1
BAND_GROUND = 2
BAND_SHELF = 3

ROW_BITS = 13           # signed screen-row values for object extents (-4096..4095)
COL_BITS = 11           # unsigned column offsets from CX (0..2047)
RQ_SHIFT_BASE = C.RQ_FRAC


class Regs(object):
    """A bag of registers. Attributes are set once by the phase that owns them."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def __repr__(self):
        return "Regs({})".format(self.__dict__)


# ----------------------------------------------------------------- divider
def rq_of_depth(z, p):
    """r_q = 2^(log2_fh + RQ_FRAC) / z by bit-serial restoring division
    (ruling R17): one quotient bit per clock, RQ_BITS clocks.

    The numerator is a power of two: the partial remainder starts as its top
    bits, 2^(log2_fh + RQ_FRAC - RQ_BITS), which is below z because
    z >= z_min, and every numerator bit shifted in after that is 0. Depths outside [z_min, z_far] must be culled before this runs.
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


def _row_at_height(h, rq, p):
    """Screen row of a point h mm above the rails at scale r_q:
    HORIZON + ((CAM_H - h) * r_q) >> (log2_cam_h + RQ_FRAC). Arithmetic shift
    (floor), as shift_right on a signed does."""
    cam_h = 1 << p.log2_cam_h
    dh = hw.s(cam_h - h, 15, "dh")
    prod = hw.mul(dh, rq, 29, signed=True, name="h*rq")
    return hw.add(C.HORIZON_Y, prod >> (p.log2_cam_h + RQ_SHIFT_BASE), ROW_BITS,
                  signed=True, name="row")


def gantry_slot(z, p):
    """Everything frame setup registers for one gantry at depth z.
    Five multiplies after the divide."""
    rq, cyc = rq_of_depth(z, p)
    sh = p.log2_cam_h + RQ_SHIFT_BASE
    outer = hw.mul(C.GANTRY_LAT + C.GANTRY_HALF_W, rq, 26, name="g.outer*") >> sh
    width = hw.mul(2 * C.GANTRY_HALF_W, rq, 26, name="g.width*") >> sh
    if width == 0:
        width = 1                                   # a post is never thinner than 1 px
    outer = hw.u(outer, COL_BITS, "g.outer")
    inner = hw.u(outer - width if outer >= width else 0, COL_BITS, "g.inner")
    foot = hw.u(C.HORIZON_Y + (rq >> C.RQ_FRAC), 10, "g.foot")
    top = _row_at_height(C.GANTRY_H, rq, p)
    btop = _row_at_height(C.BEAM_TOP, rq, p)
    bbot = _row_at_height(C.BEAM_BOT, rq, p)
    return Regs(valid=True, z=z, rq=rq, outer=outer, inner=inner, foot=foot, top=top,
                btop=btop, bbot=bbot, cycles=cyc + 5)


_EMPTY_SLOT = Regs(valid=False, z=0, rq=0, outer=0, inner=0, foot=0, top=0, btop=0, bbot=0)


# ------------------------------------------------------------- frame setup
def frame_setup(view, p=tables.DEFAULT):
    """Once per frame, on `setup`. Sequential; returns FrameRegs with .cycles."""
    cycles = 1                                              # latch the view
    pos = view.pos_mm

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
        else:
            slot = _EMPTY_SLOT
            cycles += 1
        gantries.append(slot)
        z = hw.add(z, pitch, 26, name="g.z")

    dy = 0
    if view.fx_shake:
        dy = C.SHAKE_DY if view.frame_ctr & 1 else -C.SHAKE_DY
    cycles += 1

    return Regs(view=view, pos=pos, gantries=gantries, dy=dy, cycles=cycles)


# -------------------------------------------------------------- line setup
def _sky_colour(ys):
    col = C.SKY_BANDS[0][1]
    for start, c in C.SKY_BANDS:                            # parallel compares, one cycle
        if ys >= start:
            col = c
    return col


def line_setup(y, fr, p=tables.DEFAULT):
    """Registers for row y, computed in the blanking before it. Returns LineRegs
    with .cycles."""
    cycles = 1                                              # band decode, shake clamp
    if y <= C.VISOR_BOT:
        return Regs(band=BAND_VISOR, y=y, ys=y, cycles=cycles)
    if y >= C.SHELF_TOP:
        return Regs(band=BAND_SHELF, y=y, ys=y, cycles=cycles)

    # the scene row this screen row shows; during a shake the rows the scene moved
    # away from repeat the last scene row (C3)
    ys = hw.add(y, fr.dy, 11, signed=True, name="ys")
    if ys < C.VIEW_TOP:
        ys = C.VIEW_TOP
    if ys > C.VIEW_BOT:
        ys = C.VIEW_BOT

    # gantry row bands: one compare pair per slot, all slots in parallel
    post_on = []
    beam_on = []
    for g in fr.gantries:
        post_on.append(g.valid and g.top <= ys <= g.foot)
        beam_on.append(g.valid and g.btop <= ys <= g.bbot)
    cycles += 1

    if ys <= C.HORIZON_Y:
        hup = hw.u(C.HORIZON_Y - ys, 8, "hup")
        cycles += 1
        return Regs(band=BAND_SKY, y=y, ys=ys, hup=hup, sky=_sky_colour(ys),
                    post_on=post_on, beam_on=beam_on, cycles=cycles)

    r = hw.u(ys - C.HORIZON_Y, 9, "r")
    z = hw.rom(p.zlut, r, "ZLUT")
    cycles += 1
    sh = p.log2_cam_h

    def lateral(w):
        return hw.u(hw.mul(w, r, 21, name="lat*") >> sh, COL_BITS, "lat")

    rail_in = lateral(C.RAIL_HALF_GAUGE - C.RAIL_HEAD_HALF)
    rail_out = lateral(C.RAIL_HALF_GAUGE + C.RAIL_HEAD_HALF)
    if rail_out <= rail_in:
        rail_out = rail_in + 1                              # a rail is never thinner than 1 px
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

    return Regs(band=BAND_GROUND, y=y, ys=ys, r=r, z=z, rail_in=rail_in, rail_out=rail_out,
                tie_off=tie_off, bal_off=bal_off, tie_on=tie_on, far_bed=far_bed, grass=grass,
                post_on=post_on, beam_on=beam_on, cycles=cycles)


# ------------------------------------------------------------ pixel stage
COLS = np.arange(C.H_ACTIVE, dtype=np.int32)
# |col - CX|: in VHDL a subtract and a mux on the col counter
K = hw.check_array(np.where(COLS >= C.CX, COLS - C.CX, C.CX - COLS), COL_BITS, name="k")
HILL_IDX = COLS >> C.HILL_COL_SHIFT


def pixel_row(lr, fr, p=tables.DEFAULT):
    """One row of 12-bit pixels from the registered line values."""
    if lr.band == BAND_VISOR:
        out = np.full(C.H_ACTIVE, C.COL_VISOR, dtype=np.int32)
        if lr.y > C.VISOR_BOT - C.VISOR_BORDER_ROWS:
            out[:] = C.COL_CYAN
        return out
    if lr.band == BAND_SHELF:
        out = np.full(C.H_ACTIVE, C.COL_SHELF, dtype=np.int32)
        if lr.y < C.SHELF_TOP + C.SHELF_BORDER_ROWS:
            out[:] = C.COL_CYAN
        return out

    if lr.band == BAND_SKY:
        hill = np.asarray(p.hill, dtype=np.int32)[HILL_IDX]          # HILL ROM, col >> 2
        out = np.where(lr.hup < hill, C.COL_HILL, lr.sky)
    else:
        out = np.full(C.H_ACTIVE, lr.grass, dtype=np.int32)
        out = np.where(K < lr.bal_off, C.COL_BALLAST, out)
        bed = K < lr.tie_off
        if lr.far_bed:
            out = np.where(bed, C.COL_TIE_FAR, out)
        elif lr.tie_on:
            out = np.where(bed, C.COL_TIE, out)
        out = np.where((K >= lr.rail_in) & (K < lr.rail_out), C.COL_RAIL, out)

    # gantries over everything in the scene
    gantry = np.zeros(C.H_ACTIVE, dtype=bool)
    for g, post, beam in zip(fr.gantries, lr.post_on, lr.beam_on):
        if post:
            gantry |= (K >= g.inner) & (K < g.outer)
        if beam:
            gantry |= K < g.outer
    out = np.where(gantry, C.COL_GANTRY, out)
    return hw.check_array(out, 12, name="rgb")


# ------------------------------------------------------------------ frame
def render(view, p=tables.DEFAULT):
    """The whole 800x600 frame as a (600, 800) array of 12-bit values."""
    fr = frame_setup(view, p)
    frame = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.uint16)
    for y in range(C.V_ACTIVE):
        frame[y] = pixel_row(line_setup(y, fr, p), fr, p)
    return frame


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
