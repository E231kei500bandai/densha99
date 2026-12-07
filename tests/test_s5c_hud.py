"""Stage 5c (rulings R85, R86: the restoration): the Stage 0b HUD of
docs/shots/sim3d_cruising.png kept pixel for pixel, with two upgrades: every
8 x 8 glyph set in the condensed italic arcade face H, and the banner pill
replaced by a stamp in the heavy outlined face X (gpu/hud2.py,
gpu/hudart2.py; composed by hud2.compose beside the unchanged
scanout.compose). Behaviours tested here:

- the faces: H carries every character and pictogram of the old screens, X
  every letter of the banners; G is not 6, B not 8, 0 not O or D, M and W
  not N (a minimum distance); X's outline is closed and its counters open;
- nothing of the overruled cab remains (dial, lamps, plates, card, slip,
  blind);
- every old field at its old anchor, in its old band, ending before its old
  span ends; no more HUD items than the old screen had;
- the stamp: the banner's own words and colour, its clock (punch-in, flash,
  hold; a driving warning gone in a second; a result held while standing),
  clear of every place the stop marker can be and of the sight;
- the before/after rule: against scanout.compose, pixels differ only where
  text glyphs and the banner are; no 8 x 8 glyph is drawn;
- the ROM budget.

Drafted with generative AI (Claude Opus, Stage 5c coder session)."""
import itertools

import numpy as np
import pytest

from densha import consts as C
from densha import render, tables
from densha.fixtures import CALIBRATION, CRUISING, PERFECT_STOP, STATION_STOP
from densha.gpu import consts as G
from densha.gpu import engine, hud, hud2, hudart2 as A, resources, scanout
from densha.view import Banner, Mode

LOOK = G.LOOK_DEFAULT


def _fr(v):
    return scanout.frame_setup3d(v)


def _fs(v, st=None):
    return hud2.frame_setup(v, hud2.settle(v, 10) if st is None else st, _fr(v))


def _glyph(size, ch):
    f = A.ARCADE[size]
    return f.rom[f.slots[A.CODES[ch]]]


def _text(run):
    return "".join(A.NAMES[c] if len(A.NAMES[c]) == 1 else "#" for _, c, _ in run.cells)


# ------------------------------------------------------------------ the faces
def test_h_carries_every_character_of_the_old_screens():
    f = A.ARC_H
    for name in tables.CODES:
        assert name == " " or f.slots[A.CODES[name]] >= 0, name
    assert set(np.unique(f.rom)) <= {0, 1, 3}                # no outline: fill and its drop shadow


def test_x_carries_every_letter_of_the_banners():
    f = A.ARC_X
    for b in C.BANNERS[1:]:
        for ch in b.text.replace(" ", ""):
            assert f.slots[A.CODES[ch]] >= 0, (b.text, ch)
    assert set(np.unique(f.rom)) <= {0, 1, 2, 3}


def _holes(g):
    """Enclosed regions of non-fill not reachable from the cell's border."""
    h, w = g.shape
    open_ = g < 2
    seen = np.zeros_like(open_)
    stack = [(y, x) for y in range(h) for x in (0, w - 1)] + [(y, x) for x in range(w) for y in (0, h - 1)]
    while stack:
        y, x = stack.pop()
        if not (0 <= y < h and 0 <= x < w) or seen[y, x] or not open_[y, x]:
            continue
        seen[y, x] = True
        stack += [(y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)]
    inner = open_ & ~seen
    n = 0
    lab = np.zeros_like(inner)
    for y in range(h):
        for x in range(w):
            if inner[y, x] and not lab[y, x]:
                n += 1
                st = [(y, x)]
                while st:
                    a, b = st.pop()
                    if not (0 <= a < h and 0 <= b < w) or lab[a, b] or not inner[a, b]:
                        continue
                    lab[a, b] = True
                    st += [(a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)]
    return n, int(inner.sum())


@pytest.mark.parametrize("size", ["H", "X"])
def test_g_is_open_at_every_size(size):
    """G has no closed counter (open top right, a short spur): never a 6."""
    assert _holes(_glyph(size, "G"))[0] == 0
    if size == "H":
        assert _holes(_glyph("H", "6"))[0] == 1


def test_q_has_one_counter():
    assert _holes(_glyph("H", "Q"))[0] == 1 == _holes(_glyph("H", "O"))[0]


CONFUSABLE = {"G6": 20, "B8": 20, "O0": 20, "D0": 10, "S5": 10, "Z2": 20, "I1": 20, "MN": 30, "WN": 30,
              "VU": 30, "OQ": 6, "CG": 10}


@pytest.mark.parametrize("pair", sorted(CONFUSABLE))
def test_confusable_letters_stay_apart_in_h(pair):
    """The legibility rulings (R83 .. R85) at the HUD's size: fill pixels
    that differ between the pair, at least the stated count."""
    a, b = (_glyph("H", c) >= 2 for c in pair)
    assert int((a != b).sum()) >= CONFUSABLE[pair], (pair, int((a != b).sum()))


def test_every_pair_of_letters_and_digits_differs():
    a = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    worst = min((int(((_glyph("H", x) >= 2) != (_glyph("H", y) >= 2)).sum()), x + y)
                for x, y in itertools.combinations(a, 2))
    assert worst[0] >= 6, worst


def _strokes(row):
    return int(row[0]) + int((row[1:] & ~row[:-1]).sum())


def test_m_and_w_show_their_v_and_peak():
    """M's V comes down clear of its stems, W's peak rises clear of its
    stems: each has rows crossing three strokes; N never has three."""
    for ch in "MW":
        g = _glyph("H", ch) >= 2
        assert max(_strokes(r) for r in g) >= 3, ch
    assert max(_strokes(r) for r in _glyph("H", "N") >= 2) == 2


def _outline_ok(g, r):
    fill = g >= 2
    ys, xs = np.nonzero(fill)
    for y, x in zip(ys, xs):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx * dx + dy * dy > r * r:
                    continue
                yy, xx = y + dy, x + dx
                if not (0 <= yy < g.shape[0] and 0 <= xx < g.shape[1]) or g[yy, xx] == 0:
                    return False
    return True


def test_the_stamp_face_has_a_hard_black_outline_and_open_counters():
    f = A.ARC_X
    for ch in "ABEGKMRSZ!":
        assert _outline_ok(_glyph("X", ch), f.outline), ch
    for ch, n in {"A": 1, "B": 2, "R": 1, "O": 1, "P": 1, "D": 1}.items():
        holes, px = _holes(_glyph("X", ch))
        assert holes == n and px >= 4 * n, (ch, holes, px)


def test_the_pictograms_are_solid_and_upright():
    """The notch bars sit on the shelf as solid squares (no outline, R85);
    the lean is not applied to them."""
    for name in ("BLOCK", "BOX"):
        g = _glyph("H", name) >= 2
        ys, xs = np.nonzero(g)
        assert g[ys.min():ys.max() + 1, xs.min():xs.max() + 1].all(), name
        assert A.ARC_H.upright[A.CODES[name]] == 1
    assert A.ARC_H.upright[A.CODES["A"]] == 0


def _old_cap():
    """The old 8 x 8 face's cap height on screen (rows of ink in H, drawn 2x)."""
    rows = tables.FONT[tables.CODES["H"]]
    return 2 * sum(1 for r in rows if r)


def test_h_is_bold_at_the_old_cap_height():
    """R86 round 6: the cap height equals the old text's; stems (verticals
    and diagonals) at least 3 px across, bars 2 px; the saving is in width
    only (advance under the old 16 px cell)."""
    f = A.ARC_H
    assert f.size.cap == _old_cap() == 14
    h = _glyph("H", "H") >= 2
    rows = [r for r in range(h.shape[0]) if h[r].any()]
    assert len(rows) == _old_cap()
    left = h[rows[2]]
    run = 0
    for x in range(len(left)):
        if left[x]:
            run += 1
        elif run:
            break
    assert run >= 3, run
    for ch in "VW":
        g = _glyph("H", ch) >= 2
        r = g[f.size.cap >> 2]
        starts = np.nonzero(r & ~np.concatenate(([False], r[:-1])))[0]
        ends = np.nonzero(r & ~np.concatenate((r[1:], [False])))[0]
        assert min(e - s0 + 1 for s0, e in zip(starts, ends)) >= 3, ch
    assert all(f.adv[A.CODES[c]] < 16 for c in "ABCDEFGHIJKLNOPQRSTUVXYZ0123456789")


def test_digits_are_tabular():
    """The clock does not jitter: every digit advances the same."""
    for size in ("H",):
        f = A.ARCADE[size]
        assert len({f.adv[A.CODES[d]] for d in "0123456789"}) == 1


def test_b_and_8_are_apart_at_1x():
    """On the shelf B0 .. B8 must never read 80 .. 88: B square with a flat
    left stem, 8 round; at 1x at least 20 pixels differ, and B's top-left
    corner pixel is ink where 8's is not."""
    b, e = _glyph("H", "B") >= 2, _glyph("H", "8") >= 2
    assert int((b != e).sum()) >= 20
    rb = [r for r in range(b.shape[0]) if b[r].any()]
    x0 = np.nonzero(b[rb[0]])[0][0]
    assert b[rb[0], x0] and np.nonzero(b[rb[3]])[0][0] == x0          # the stem is flat from the top
    assert np.nonzero(e[rb[0]])[0][0] > np.nonzero(e[rb[6]])[0][0]    # 8's top is round (set in)


def _left_profiles(text, rgb):
    """Render text at 1x in rgb on the shelf colour (hud2.text_row, as on
    screen) and return each non-space glyph's left ink edge by row, with the
    row's lean taken out: (char, [left column - lean, ...] over its ink rows)."""
    f = A.ARC_H
    codes = [(A.CODES[c], rgb) for c in text]
    run = hud2.Run("H", 0, hud2._cells(8, codes, f, 1), 1, 1, None)
    img = np.stack([hud2.text_row(y, [run], np.full(C.H_ACTIVE, C.COL_SHELF, dtype=np.int64))
                    for y in range(f.rows)])
    out = []
    for (x, c, _), ch in zip(run.cells, text):
        if ch == " ":
            continue
        prof = []
        for r in range(f.size.cap):
            o = x + f.off[r]
            seg = img[r, o:o + f.adv[c]] == rgb
            if seg.any():
                prof.append(int(np.nonzero(seg)[0][0]))
        out.append((ch, prof))
    return out


@pytest.mark.parametrize("rgb", [C.HUD_PALETTE[C.A_RED], C.HUD_PALETTE[C.A_GREEN]])
def test_b_has_a_spine_and_8_has_none_at_1x(rgb):
    """R86 round 6b, as the eye reads the shelf: in "B4 84 B0 80 B8" each B's
    left edge is one straight run the cap's height; each 8's is set in at
    both ends and at the waist (round loops, pinched)."""
    seen = set()
    for ch, prof in _left_profiles("B4 84 B0 80 B8", rgb):
        if ch == "B":
            assert len(prof) == A.ARC_H.size.cap and len(set(prof)) == 1, prof
        elif ch == "8":
            edge = min(prof)
            mid = len(prof) >> 1
            assert prof[0] > edge and prof[-1] > edge, prof
            assert max(prof[mid - 2:mid + 2]) > edge, prof
        seen.add(ch)
    assert {"B", "8"} <= seen


B8_MASS_MARGIN = 16             # px of ink: B's 4 px spine against the 8's cut corners and waist


def test_b_is_heavier_on_the_left_than_8():
    """R86 round 6c: a difference of mass. The ink in the left 4 columns of
    B's ink (the spine) exceeds the 8's by B8_MASS_MARGIN px."""
    def left4(ch):
        g = _glyph("H", ch) >= 2
        x0 = min(int(np.nonzero(r)[0][0]) for r in g if r.any())
        return int(g[:, x0:x0 + 4].sum())
    assert left4("B") - left4("8") >= B8_MASS_MARGIN, (left4("B"), left4("8"))


def test_8_is_a_snowman():
    """The 8's upper loop is 2 px narrower than the lower and centred; the
    waist is in by 2 px on both sides for 2 rows."""
    g = _glyph("H", "8") >= 2
    rows = [(int(np.nonzero(r)[0][0]), int(np.nonzero(r)[0][-1])) for r in g if r.any()]
    lo = min(a for a, _ in rows[7:]), max(b for _, b in rows[7:])
    up = min(a for a, _ in rows[:5]), max(b for _, b in rows[:5])
    assert up[0] - lo[0] == 1 and lo[1] - up[1] == 1
    waist = [r for r in rows[4:9] if r[0] >= lo[0] + 2 and r[1] <= lo[1] - 2]
    assert len(waist) >= 2, rows


def test_b_steps_out_two_px_below_its_waist():
    """B's upper bowl is at least 2 px narrower than its lower one."""
    g = _glyph("H", "B") >= 2
    rows = [r for r in range(g.shape[0]) if g[r].any()]
    right = [int(np.nonzero(g[r])[0].max()) for r in rows]
    assert min(right[-4:]) - max(right[1:4]) >= 2, right


def test_rom_budget():
    """The old banner font (2 RAMB18) goes; the HUD numerals stay; the two
    faces are added. The design stays well under 126 RAMB36."""
    new = sum(resources.lanes(d, w, p)[0] for _, d, w, p, _ in A.roms())
    old = sum(r[4] for r in resources.table()[0] if r[0] == "banner font")
    assert old == 2
    assert new - old <= 4, (new, old)            # 120 + 2 = 122 RAMB36


def test_nothing_of_the_overruled_cab_remains():
    for name in ("gauge_row", "needle_row", "LAMPS", "P_PLATE", "B_PLATE", "CARD", "HOUSING", "SLIP",
                 "blind_row", "sight_shapes", "_calib", "_result", "SPEED_WIN", "notch_win", "lerp8",
                 "Shape", "Disc", "rank_shapes", "_tally"):
        assert not hasattr(hud2, name), name
    for name in ("SINE", "TICK_ROM", "CARD_ROWS", "RANK_POLYS", "FONTS", "SEAFOAM", "PAPER", "LAMP_RGB"):
        assert not hasattr(A, name), name


# ------------------------------------------------------------------ the old layout
VIEWS = (
    CRUISING,
    STATION_STOP.replace(gap_mask=0xFFFF, eb_armed=1, power_cut=1, ats=1, overspeed=1,
                         banner=Banner.BN_EMERGENCY, eb_dump=1, frame_ctr=0x04, time_late=1, time_bcd=0x9599,
                         score_bcd=0x999999, b_notch=8, p_notch=6),
    STATION_STOP,
    PERFECT_STOP,
    PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=4, banner=Banner.BN_BUFFER_COLLISION, dock=0),
    CRUISING.replace(mode=Mode.M_DEPART, wipe=560, banner=Banner.BN_READY_GO),
    CALIBRATION,
    CALIBRATION.replace(sw=0x03FF, frame_ctr=0x04),
)


def _fields(v):
    """The old screen's enabled fields: (line, field) in draw order."""
    fr = _fr(v)
    out = []
    for ln in fr.screen:
        for fd in ln.fields:
            if fd.enable is not None and (render._val(fr, fd.enable.field) & fd.enable.mask) == 0:
                continue
            if fd.blink and not fr.blink:
                continue
            out.append((ln, fd))
    return out


@pytest.mark.parametrize("k", range(len(VIEWS)))
def test_every_old_field_is_at_its_anchor_in_its_band(k):
    """Each field of the old screen is one H run starting at its old first
    cell, on its old line; it ends before its old span ends (nothing floats
    into the next field); visor runs stay above the visor's rule, shelf
    runs below the shelf's."""
    v = VIEWS[k]
    fs = _fs(v)
    runs = [r for r in fs.runs if r.size == "H"]
    fields = _fields(v)
    assert len(runs) >= len(fields)
    for (ln, fd), r in zip(fields, runs):
        cw = 8 << ln.scale
        assert r.y == ln.y0, (k, fd.col)
        x0, y0, x1, y1 = hud2.run_box(r)
        assert x0 >= fd.col * cw - 1 and x1 <= (fd.col + len(fd.cells)) * cw + 4, (k, _text(r), (x0, x1))
        if v.mode != Mode.M_CALIB:
            assert y1 <= C.VISOR_BOT + 1 - C.VISOR_BORDER_ROWS or y0 >= C.SHELF_TOP + C.SHELF_BORDER_ROWS, \
                (k, _text(r), (y0, y1))
        if all(c[0] != "rcp" for c in fd.cells):
            assert r.cells[0][0] == fd.col * cw


@pytest.mark.parametrize("k", range(len(VIEWS)))
def test_no_more_items_than_the_old_hud(k):
    """The drive screen carries the old fields, the two unit labels and at
    most the banner: nothing added."""
    v = VIEWS[k]
    fs = _fs(v)
    extra = 0 if v.mode == Mode.M_CALIB else 2 + 1
    assert len(fs.runs) <= len(_fields(v)) + extra


def test_the_values_are_the_old_line_setups():
    """The old line buffer decoded and the new runs' text agree, field by
    field (blank digits as spaces)."""
    v = VIEWS[1]
    fs = _fs(v)
    fr = _fr(v)
    for (ln, fd), r in zip(_fields(v), fs.runs):
        want = "".join(tables.NAMES[render._cell_code(c, fr)[0]] if len(tables.NAMES[render._cell_code(c, fr)[0]]) == 1
                       else "#" for c in fd.cells)
        assert _text(r) == want


# ------------------------------------------------------------------ the stamp
def _life(v, n):
    st = hud2.RESET
    out = []
    for _ in range(n):
        st = hud2.step(st, v)
        out.append(st)
    return out


def _stamp(v, st):
    return [r for r in hud2.frame_setup(v, st, _fr(v)).runs if r.size == "X"]


def test_the_stamp_says_the_banners_own_words_in_its_colour():
    for b in range(1, len(C.BANNERS)):
        st = hud2.State(b, 10)
        r = hud2.stamp_runs(st)
        assert len(r) == 1 and _text(r[0]) == C.BANNERS[b].text
        assert r[0].fill == A.STAMP_FILL[C.BANNERS[b].attr]


def test_a_stamp_punches_in_flashes_and_holds():
    v = PERFECT_STOP
    sts = _life(v, 200)
    vs = [_stamp(v, s)[0].vscale for s in sts]
    assert vs[:A.STAMP_SLAM] == [2] * A.STAMP_SLAM and set(vs[A.STAMP_SLAM:]) == {1}
    assert _stamp(v, sts[A.STAMP_FLASH])[0].fill == A.FLASH_FILL
    assert all(_stamp(v, s)[0].fill == A.STAMP_FILL[C.BANNERS[Banner.BN_PERFECT].attr] for s in sts[3:])


@pytest.mark.parametrize("b", range(1, len(C.BANNERS)))
def test_a_stamp_stays_up_while_its_banner_is_set(b):
    """R86 round 6: as the pill did. A banner with the blink flag is drawn on
    the frame counter's blink phase (after its punch-in and flash), the
    others on every frame, for as long as the banner is set."""
    assert A.STAMP_HOLD is None
    for blink in (0, 1):
        for bt in list(range(0, 10)) + [60, 120, 254, 255]:
            shown = bool(hud2.stamp_runs(hud2.State(b, bt), blink))
            want = blink == 1 or not C.BANNERS[b].blink or bt <= A.STAMP_FLASH
            assert shown == want, (b, blink, bt)
    v = (STATION_STOP if b == Banner.BN_BRAKE_ZONE else PERFECT_STOP).replace(banner=Banner(b), frame_ctr=0x04)
    assert all(_stamp(v, s) for s in _life(v, 300))


def test_a_new_banner_restarts_the_clock():
    st = hud2.settle(STATION_STOP, 30)
    st = hud2.step(st, PERFECT_STOP)
    assert st == hud2.State(int(Banner.BN_PERFECT), 0)
    assert hud2.step(hud2.State(3, 5), CRUISING.replace(banner=Banner.BN_NONE)) == hud2.RESET


def test_calibration_has_no_stamp_and_no_unit_labels():
    """The old 3D face drew neither on the calibration page."""
    v = CALIBRATION.replace(sw=0x03FF, banner=Banner.BN_CONTROLLER_READY)
    fs = _fs(v)
    assert not [r for r in fs.runs if r.size == "X"]
    assert len(fs.runs) == len(_fields(v))


MARKER_BOXES = (
    (-320000, (406, 236, 408, 238)), (-300000, (406, 236, 408, 238)), (-280000, (406, 236, 410, 238)),
    (-260000, (406, 236, 410, 238)), (-240000, (408, 234, 410, 244)), (-220000, (408, 234, 412, 238)),
    (-200000, (408, 234, 412, 238)), (-180000, (410, 232, 414, 238)), (-160000, (410, 232, 416, 244)),
    (-140000, (412, 232, 418, 246)), (-120000, (414, 230, 420, 246)), (-100000, (416, 228, 424, 236)),
    (-80000, (420, 226, 430, 250)), (-60000, (426, 220, 438, 252)), (-55000, (428, 220, 442, 252)),
    (-50000, (432, 218, 444, 232)), (-45000, (434, 216, 450, 256)), (-40000, (438, 212, 454, 256)),
    (-35000, (442, 210, 460, 258)), (-30000, (446, 206, 468, 260)), (-25000, (454, 202, 478, 264)),
    (-20000, (464, 194, 492, 268)), (-15000, (476, 184, 510, 274)), (-10000, (496, 170, 538, 282)),
    (-9500, (498, 168, 542, 284)), (-9000, (502, 166, 546, 286)), (-8500, (504, 164, 550, 286)),
    (-8000, (508, 162, 554, 288)), (-7500, (510, 160, 560, 290)), (-7000, (514, 158, 564, 290)),
    (-6500, (518, 156, 570, 292)), (-6000, (522, 152, 576, 294)), (-5500, (526, 150, 582, 296)),
    (-5000, (530, 146, 588, 298)), (-4500, (534, 142, 594, 300)), (-4000, (540, 138, 602, 302)),
    (-3500, (546, 134, 610, 304)), (-3000, (552, 130, 618, 308)), (-2500, (558, 126, 628, 310)),
    (-2000, (564, 120, 638, 314)), (-1500, (572, 116, 650, 316)), (-1000, (582, 110, 662, 320)),
    (-500, (590, 102, 676, 324)), (0, (600, 94, 690, 330)), (500, (612, 86, 708, 334)),
    (1000, (626, 80, 726, 340)), (1500, (640, 80, 748, 346)), (2000, (658, 80, 772, 354)),
    (2500, (676, 80, 800, 362)), (3000, (698, 80, 800, 372)), (3500, (726, 80, 800, 384)),
    (4000, (756, 80, 800, 140)), (4500, (794, 80, 800, 130)),
)   # the stop marker's screen box (x0, y0, x1, y1) by train position past the stop line (mm),
#     the union of both stations: measured by _marker_box, re-checked by the slow test below


def _overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _hulls():
    """Every place the marker can be: the hull of each pair of neighbouring
    measured boxes (it moves continuously between them)."""
    out = []
    for (e0, a), (e1, b) in zip(MARKER_BOXES, MARKER_BOXES[1:]):
        out.append(((e0, e1), (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))))
    return out


@pytest.mark.parametrize("b", range(1, len(C.BANNERS)))
def test_every_stamp_frame_clears_the_marker_and_the_sight_and_stays_in_the_view(b):
    """Every frame of each banner's stamp (the punch-in included) against
    every place the stop marker can be (wherever the train stands), the
    sight's brackets and the top band's rule."""
    far, near, xl, xr = scene_sight()
    sight = (2 * xl - scanout.SIGHT_STROKE - 1, G.VIEW_TOP + 2 * far - 1, 2 * xr + 2 + scanout.SIGHT_STROKE + 1,
             G.VIEW_TOP + 2 * near + 2)
    for bt in range(0, 70):
        for r in hud2.stamp_runs(hud2.State(b, bt)):
            box = hud2.run_box(r)
            assert box[1] >= G.VIEW_TOP and box[3] <= C.SHELF_TOP, (b, bt, box)
            assert not _overlap(box, sight), (b, bt, box, sight)
            for e, mb in _hulls():
                assert not _overlap(box, mb), (C.BANNERS[b].text, bt, box, e, mb)


def scene_sight():
    from densha.gpu import scene
    return scene.sight(LOOK.eye_h)


def _marker_box(view):
    from densha.gpu import scene
    orig = scene.build
    mid = scene.MODEL_ID["stopmarker"]

    def nomark(*a, **k):
        cam, out = orig(*a, **k)
        return cam, [e for e in out if e[0].model != mid]
    a = engine.render_view(view)[1].colour
    scene.build = nomark
    try:
        b = engine.render_view(view)[1].colour
    finally:
        scene.build = orig
    d = np.argwhere(np.asarray(a) != np.asarray(b))
    if not len(d):
        return None
    (y0, x0), (y1, x1) = d.min(0), d.max(0)
    return (2 * int(x0), G.VIEW_TOP + 2 * int(y0), 2 * int(x1) + 2, G.VIEW_TOP + 2 * int(y1) + 2)


@pytest.mark.slow
@pytest.mark.parametrize("stop", [pf.stop_line for pf in C.ROUTE if pf.stopping and pf.stop_line > 0])
def test_the_stored_marker_boxes_are_the_engines(stop):
    table = dict(MARKER_BOXES)
    for e in (-340_000, -320_000, -160_000, -60_000, -20_000, -8000, -2000, 0, 1000, 3000, 4500, 5000):
        mb = _marker_box(STATION_STOP.replace(pos_mm=stop + e))
        if e not in table:
            assert mb is None, (stop, e, mb)
            continue
        t = table[e]
        assert mb is not None and t[0] <= mb[0] and t[1] <= mb[1] and mb[2] <= t[2] and mb[3] <= t[3], \
            (stop, e, mb, t)


# ------------------------------------------------------------------ before / after
def _allowed(v, st):
    """Where the new frame may differ from the old: every old text line's
    enabled field spans (with the old shadow's pixel), every new run's box,
    the old pill and the old unit labels."""
    m = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=bool)
    fr = _fr(v)
    for ln, fd in _fields(v):
        cw = 8 << ln.scale
        m[ln.y0:ln.y0 + cw + 2, fd.col * cw:(fd.col + len(fd.cells)) * cw + 2] = True
    for r in hud2.frame_setup(v, st, fr).runs:
        x0, y0, x1, y1 = hud2.run_box(r)
        m[max(y0, 0):y1, max(x0, 0):x1] = True
    if v.mode != Mode.M_CALIB:
        b = C.BANNERS[int(v.banner)]
        if b is not None:
            x1 = hud.PILL_X0 + len(b.text) * hud.BANNER_CELL + 2 * hud.PILL_PAD
            m[hud.PILL_Y0:hud.PILL_Y0 + 48, hud.PILL_X0:x1] = True
        for text, x0 in (("M", hud.DIST_LABEL_X0), ("KM/H", hud.SPEED_LABEL_X0)):
            m[hud.LABEL_Y0:hud.LABEL_Y0 + 16, x0:x0 + 16 * len(text)] = True
    return m


@pytest.mark.slow
@pytest.mark.parametrize("k", range(len(VIEWS)))
def test_only_text_and_the_banner_change(k):
    """R86: against the old face (scanout.compose) of the same view, pixels
    differ only where text glyphs and the banner are: the bands, rules,
    view, sight, shutter and the big numerals are the old ones."""
    v = VIEWS[k]
    buf = engine.render_view(v)[1]
    st = hud2.settle(v, 10)
    old = scanout.compose(buf, v, LOOK)
    new = hud2.compose(buf, v, LOOK, hud_state=st)
    d = old != new
    out = d & ~_allowed(v, st)
    assert int(out.sum()) == 0, (k, np.argwhere(out)[:5].tolist())
    assert int(d.sum()) > 0


@pytest.mark.slow
@pytest.mark.parametrize("view", [CRUISING, PERFECT_STOP, CALIBRATION,
                                  STATION_STOP.replace(mode=Mode.M_DEPART, wipe=300,
                                                       banner=Banner.BN_READY_GO)])
def test_new_face_draws_no_8x8_glyph(monkeypatch, view):
    buf = engine.render_view(view)[1]

    def boom(*a, **k):
        raise AssertionError("8 x 8 text drawn")
    monkeypatch.setattr(render, "_text", boom)
    monkeypatch.setattr(hud, "_label", boom)
    monkeypatch.setattr(hud, "_pill", boom)
    f = hud2.compose(buf, view, LOOK)
    assert f.shape == (C.V_ACTIVE, C.H_ACTIVE) and int(f.max()) <= 0xFFF
