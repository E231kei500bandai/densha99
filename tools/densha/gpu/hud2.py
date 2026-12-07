"""The Stage 5c HUD face (rulings R85, R86: the restoration): the Stage 0b
HUD of docs/shots/sim3d_cruising.png, pixel for pixel, with two upgrades
and nothing added. Design: docs/s5c/design.md §14.

  1. The type. Every 8 x 8 glyph the flat text engine drew (the top band,
     the shelf's labels, values, notch bars and tags, the calibration page)
     and the two 8 x 8 unit labels the 3D face drew (M, KM/H) are set in the
     condensed italic arcade face H (hudart2.ARC_H). Each field of the old
     screens (consts.HUD_DRIVE, consts.HUD_CALIB) keeps its anchor: its old
     first cell's left edge; its characters are laid end to end from there
     at the face's own advances. The values, colours, enables and blinks
     are the old line setup's own (render._cell_code on the same compiled
     screens: read, not modified).
  2. The banner. The pill is gone; the banner's own text (consts.BANNERS)
     is a stamp in the heavy face X with a hard black outline, set where
     the pill's text was (STAMP_XY, clear of the stop marker and the
     sight). Its clock: punched in at double height (2 frames), a white
     flash frame, then held for as long as the game sets the banner (R86
     round 6: as the pill was); EMERGENCY BRAKE! and ATS BRAKE! (the blink
     flag) blink on the frame counter's phase, as the pill did.

Everything else is the old picture: the bands and rules, the 3D view, the
sight, the shutter, the big numerals (gpu/hud.py: hudart.NUMERALS, FACE,
FACE_OVER, their positions and shadow).

Composed by hud2.compose (the end of this file), beside scanout.compose,
which keeps the Stage 0b face that the VHDL still equals. Three phases, as
the VHDL will have them:

  step(state, view)           once per frame: the stamp's clock
  frame_setup(view, st, fr)   once per frame: the text runs (field anchors,
                              the cells' codes and colours, the stamp)
  overlay(y, fs, base)        per row: line setup (each cell's start: the
                              field's anchor plus the advances before it,
                              plus the row's lean) and the pixel stage

Integers only: adds, shifts, compares, ROM reads, muxes.

Drafted with generative AI (Claude Opus, Stage 5c coder session).
"""
from collections import namedtuple

import numpy as np

from .. import consts as C
from .. import hw
from .. import render
from .. import tables
from ..view import Mode
from . import hud
from . import hudart2 as A

COLS = np.arange(C.H_ACTIVE, dtype=np.int64)
SHADOW_RGB = C.HUD_PALETTE[C.A_SHADOW]          # the H face's drop shadow (the old text shadow's colour)
SHIFT = {1: 0, 2: 1}

# ================================================================ the stamp's clock
# ban: the banner on screen, bt its age in frames
State = namedtuple("State", "ban bt")
RESET = State(0, 0)
BT_MAX = 255


def step(st, view):
    """Once per frame: a new banner restarts the clock; the clock saturates."""
    want = int(view.banner)
    if want != st.ban:
        return State(want, 0)
    if want == 0:
        return st
    return State(want, st.bt + 1 if st.bt < BT_MAX else BT_MAX)


def settle(view, frames=96, st=RESET):
    for _ in range(frames):
        st = step(st, view)
    return st


def stamp_phase(st, blink=1):
    """(shown, vscale, flash) of the stamp at its clock. It stays up while
    the game sets its banner (A.STAMP_HOLD None, as the pill did; a number
    there would take it down after that many frames); a banner with the
    blink flag (consts.BANNERS) is drawn on the frame counter's blink phase,
    as the pill was."""
    if st.ban == 0:
        return False, 1, False
    if A.STAMP_HOLD is not None and st.bt >= A.STAMP_HOLD:
        return False, 1, False
    if C.BANNERS[st.ban].blink and not blink and st.bt > A.STAMP_FLASH:
        return False, 1, False
    return True, (2 if st.bt < A.STAMP_SLAM else 1), st.bt == A.STAMP_FLASH


# ================================================================ layout
# the stamp: where the pill's text began (hud.PILL_X0 + PILL_PAD, hud.PILL_Y0 + 8)
STAMP_XY = (hud.PILL_X0 + hud.PILL_PAD, hud.PILL_Y0 + 10)
# the 3D face's unit labels (hud.py): same anchors, bottom-aligned with the numerals
UNIT_LABELS = (("M", hud.DIST_LABEL_X0), ("KM/H", hud.SPEED_LABEL_X0))
LABEL_Y0 = hud.LABEL_Y0

Run = namedtuple("Run", "size y cells scale vscale fill")
# cells: ((x, code, rgb), ...) (rgb per cell: H); fill: the X face's ramp by
# cap row (None for H)


def _cells(x0, codes, f, scale):
    out = []
    x = x0
    for code, rgb in codes:
        out.append((x, code, rgb))
        x += f.adv[code] * scale
    return tuple(out)


def _grid(x0, codes, f, scale, pitch):
    """A receptor row keeps the old cell grid (each switch's place on the
    console): every glyph centred in its old cell."""
    out = []
    for i, (code, rgb) in enumerate(codes):
        ink = (f.adv[code] - f.size.gap) * scale
        out.append((x0 + i * pitch + ((pitch - ink) >> 1), code, rgb))
    return tuple(out)


def field_runs(fr, screen):
    """The old screen's fields as H runs: each at its old anchor (first
    cell's left edge), its cells' codes and colours from the old line setup."""
    f = A.ARC_H
    runs = []
    for ln in screen:
        sc = 1 << (ln.scale - 1)                        # 16 px cells: 1x; 32 px cells: 2x
        for fd in ln.fields:
            if fd.enable is not None and (render._val(fr, fd.enable.field) & fd.enable.mask) == 0:
                continue
            if fd.blink and not fr.blink:
                continue
            a = render._attr(fd.attr, fr)
            codes = []
            for cell in fd.cells:
                code, own = render._cell_code(cell, fr)
                codes.append((A.CODES[tables.NAMES[code]], C.HUD_PALETTE[a if own is None else own]))
            x0 = fd.col << (3 + ln.scale)
            if all(cell[0] == "rcp" for cell in fd.cells):
                cells = _grid(x0, codes, f, sc, 8 << ln.scale)
            else:
                cells = _cells(x0, codes, f, sc)
            runs.append(Run("H", ln.y0, cells, sc, sc, None))
    return runs


def label_runs():
    f = A.ARC_H
    out = []
    for text, x0 in UNIT_LABELS:
        codes = [(A.CODES[ch], hud.COL_LABEL) for ch in text]
        out.append(Run("H", LABEL_Y0, _cells(x0, codes, f, 1), 1, 1, None))
    return out


def stamp_runs(st, blink=1):
    b = C.BANNERS[st.ban] if st.ban else None
    shown, v, flash = stamp_phase(st, blink)
    if b is None or not shown:
        return []
    f = A.ARC_X
    x0, y0 = STAMP_XY
    y = y0 - ((f.rows * (v - 1)) >> 1)              # the punch-in grows about the line's middle
    codes = [(A.CODES[ch], 0) for ch in b.text]
    fill = A.FLASH_FILL if flash else A.STAMP_FILL[b.attr]
    return [Run("X", y, _cells(x0, codes, f, 1), 1, v, fill)]


FrameSetup = namedtuple("FrameSetup", "view st runs")


def frame_setup(view, st, fr):
    """fr: the flat renderer's registers for the 3D build
    (scanout.frame_setup3d: its screen without the numeral line). The
    calibration page has no unit labels and no stamp (the 3D face drew
    neither there)."""
    runs = field_runs(fr, fr.screen)
    if view.mode != Mode.M_CALIB:
        runs += label_runs() + stamp_runs(st, fr.blink)
    return FrameSetup(view, st, tuple(runs))


def run_box(run):
    """(x0, y0, x1, y1): every pixel the run may touch (its lean, outline and
    shadow included): from the glyphs' row extents (offline tables)."""
    f = A.ARCADE[run.size]
    s, v = run.scale, run.vscale
    lo, hi = 1 << 20, -(1 << 20)
    for x, c, _ in run.cells:
        slot = f.slots[c]
        if not c or slot < 0:
            continue
        for r, (c0, c1) in enumerate(f.ext[slot]):
            if c1 > c0:
                o = x + (0 if f.upright[c] else f.off[r] * v)
                lo = min(lo, o + c0 * s)
                hi = max(hi, o + c1 * s)
    if hi < lo:
        lo = hi = run.cells[0][0]
    return lo, run.y, hi, run.y + f.rows * v


# ================================================================ the row
AROMS = {n: np.asarray(f.rom, dtype=np.int64) for n, f in A.ARCADE.items()}


def _row_codes(f, rom, run, rr):
    """Codes (and each pixel's cell colour) along a row: each cell's window
    may overlap the next; a pixel takes the later cell's code where it is
    not 0 (two ROM reads a pixel)."""
    code = np.zeros(C.H_ACTIVE, dtype=np.int64)
    rgb = np.zeros(C.H_ACTIVE, dtype=np.int64)
    sh = SHIFT[run.scale]
    for x, c, col in run.cells:
        slot = f.slots[c]
        if slot < 0:
            continue
        o = 0 if f.upright[c] else f.off[rr] * run.vscale     # the lean: added to the cell's start
        j = (COLS - x - o) >> sh
        own = (COLS >= x + o) & (j < f.cell)
        if not own.any():
            continue
        v = np.where(own, rom[slot, rr][np.where(own, j, 0)], 0)
        code = np.where(v > 0, v, code)
        rgb = np.where(v > 0, col, rgb)
    return code, rgb


def text_row(y, runs, out):
    for run in runs:
        f = A.ARCADE[run.size]
        r = y - run.y
        if not (0 <= r < f.rows * run.vscale):
            continue
        rr = r >> SHIFT[run.vscale]
        code, rgb = _row_codes(f, AROMS[run.size], run, rr)
        if not code.any():
            continue
        if run.fill is None:
            fill = rgb
            shadow = SHADOW_RGB
        else:
            k = rr - f.top
            fill = run.fill[0 if k < 0 else (len(run.fill) - 1 if k >= len(run.fill) else k)]
            shadow = 0x000
        half = (fill >> 1) & 0x777                     # the fill at half over black
        out = np.where(code == 1, shadow, np.where(code == 2, half, np.where(code == 3, fill, out)))
    return out


def overlay(y, fs, base):
    """The face over row y: the H runs, then the stamp."""
    out = np.asarray(base, dtype=np.int64)
    out = text_row(y, [r for r in fs.runs if r.size == "H"], out)
    out = text_row(y, [r for r in fs.runs if r.size == "X"], out)
    return hw.check_array(out, 12, name="hud2")


# ================================================================ the frame
def compose(buf, view, look, p=None, hud_state=None):
    """The Stage 5c frame: scanout.compose with the flat text engine's glyphs
    and the 3D face's unit labels set in H, and the banner pill replaced by
    the stamp. hud_state defaults to the state after the view has been held
    96 frames."""
    from . import scanout
    p = tables.DEFAULT if p is None else p
    fr = scanout.frame_setup3d(view, p)
    kw = dict(fr.__dict__)
    kw["screen"] = ()                                   # no 8 x 8 text anywhere
    fr0 = render.Regs(**kw)
    st = hud_state if hud_state is not None else settle(view)
    fs = frame_setup(view, st, fr)
    rows = scanout.scene_rows(buf.colour, buf.heading, look)
    marks = scanout.sight_masks(look.eye_h) if fr.sight else {}
    cells = hud.num_cells(fr)
    frame = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.uint16)
    for y in range(C.V_ACTIVE):
        lr = render.line_setup(y, fr0, p)
        scene_band = lr.band in (render.BAND_SKY, render.BAND_GROUND)
        if y not in rows or lr.shut != render.SHUT_OPEN or not scene_band:
            out = render.pixel_row(lr, fr0, p)
        else:
            out = rows[y]
            if y in marks:
                g, e = marks[y]
                out = np.where(g, scanout.SIGHT_GOLD, np.where(e, scanout.SIGHT_EDGE, out))
        if lr.shut == render.SHUT_OPEN:
            if lr.band != render.BAND_CALIB and hud.NUM_Y0 <= y < hud.NUM_Y0 + hud.NUM_ROWS + hud.NUM_SHADOW:
                out = hud._num_layer(y, cells, out)
            out = overlay(y, fs, out)
        if fr.flash:
            out = out | C.FLASH_MASK
        frame[y] = hw.check_array(out, 12, name="rgb")
    return frame
