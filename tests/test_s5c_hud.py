"""Stage 5c (rulings R79, R80; round 7: R92, R93): the new HUD face in the twin (gpu/hud2.py,
gpu/hudart2.py), composed by hud2.compose beside the unchanged scanout.compose.

Behaviours: the typeface (a pixel belongs to one cell, no two glyphs of a
size alike, the full set in every size, a smooth lean), the colour
arithmetic (exact ends, no carries), the needle's follower (settles exactly,
never overshoots a step, the start sweep over before the driver has
control, the needle clear of the figures), the banner clock (entry, exit,
same-class swap), every subtitle true to its game rule, the result clock and
its start line, the terminus label, the departure card on the doors, the
calibration page, the layout (no two cells of a size overlap on any row), the
ROM budget, and the rule that no 8 x 8 glyph is drawn. Round 7 adds the
flat rule (R93): one declared palette, a one-colour dial face, a straight
strip edge, rectangular lamps, no corner over 2 px. Frames are compared by
counts, never by == on a whole frame.

Drafted with generative AI (Claude Opus, Stage 5c coder session)."""
import numpy as np
import pytest

from densha import console, game
from densha import consts as C
from densha import render
from densha.fixtures import CALIBRATION, CRUISING, PERFECT_STOP, STATION_STOP
from densha.gpu import consts as G
from densha.gpu import engine, hud2, hudart2 as A, resources, scanout
from densha.view import Banner, Mode

LOOK = G.LOOK_DEFAULT
LETTERS_DIGITS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
# the least number of pixels (round 7: 1-bit glyphs, pixels differing, glyphs
# aligned at their cells) in which any two letters or digits of a size differ:
# measured on the round-2 face and held (R80 item 1)
MIN_DIFF = {"L": 8, "M": 24, "D": 48}


def _code_text(run):
    return "".join(A.NAMES[c] if len(A.NAMES[c]) == 1 else "{" + A.NAMES[c] + "}" for _, c in run.cells)


def _texts(fs):
    return [_code_text(r) for r in fs.runs]


# ------------------------------------------------------------------ type
@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_glyph_ink_and_its_lean_lie_inside_its_advance(size):
    """A pixel belongs to exactly one cell: the upright glyph leaves its
    advance's last column empty, which the lean's phase may spill into."""
    f = A.FONTS[size]
    for code in range(len(A.NAMES)):
        slot = f.slots[code]
        if slot < 0:
            continue
        g = f.rom[slot]
        a = f.adv[code]
        assert a > 0, A.NAMES[code]
        if a - 1 < f.size.cell:
            assert int(np.count_nonzero(g[:, a - 1:])) == 0, (size, A.NAMES[code])


@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_every_size_carries_the_whole_set(size):
    f = A.FONTS[size]
    for name in A.NAMES[1:]:
        assert f.slots[A.CODES[name]] >= 0, (size, name)


@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_glyph_rows_codes_and_shear(size):
    """Round 7: a glyph pixel is ink or not (1 bit); the italic is a whole-px
    offset a row (no phase filter: no feathered edge)."""
    f = A.FONTS[size]
    assert set(np.unique(f.rom)) == {0, 1}
    h = f.rom[f.slots[A.CODES["H"]]]
    rows = np.nonzero(h.any(axis=1))[0]
    assert rows[0] == 0 and rows[-1] == f.size.cap - 1, (size, rows[0], rows[-1])
    d = np.diff(np.asarray(f.off))
    assert ((d == 0) | (d == -1)).all()
    assert set(f.ph) == {0}


@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_no_two_letters_or_digits_alike(size):
    """R80 item 1: every pair of letters and digits differs in at least
    MIN_DIFF pixels; the pairs the round-1 critique named are among them."""
    f = A.FONTS[size]
    worst = None
    for i, a in enumerate(LETTERS_DIGITS):
        for b in LETTERS_DIGITS[i + 1:]:
            n = int((f.rom[f.slots[A.CODES[a]]] != f.rom[f.slots[A.CODES[b]]]).sum())
            if worst is None or n < worst[0]:
                worst = (n, a + b)
    assert worst[0] >= MIN_DIFF[size], worst


@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_b_and_8_differ_by_mass(size):
    """Round 6's lesson: B against 8 by mass, not corner pixels. B's spine
    (its first stem-width of columns) is solid the cap's height; the 8's
    same columns hold at most 3/4 of that ink."""
    f = A.FONTS[size]

    def spine(c):
        g = f.rom[f.slots[A.CODES[c]]] > 0
        x0 = min(int(np.nonzero(r)[0][0]) for r in g if r.any())
        return int(g[:f.size.cap, x0:x0 + f.size.stem].sum())
    full = f.size.cap * f.size.stem
    assert spine("B") == full
    assert spine("8") * 4 <= full * 3, (size, spine("8"), full)


def test_digits_are_tabular_and_zero_is_narrower_than_o():
    for size in ("L", "M", "D"):
        f = A.FONTS[size]
        assert len({f.adv[A.CODES[d]] for d in "0123456789"}) == 1
        ink = [int(np.nonzero(f.rom[f.slots[A.CODES[c]]].any(axis=0))[0][-1]) for c in "0O"]
        assert ink[0] < ink[1], (size, ink)


def test_shadows_are_hard_and_down_right():
    """Round 7: every text shadow is solid black, offset down and right."""
    assert A.SHADOW_RGB == 0x000
    for n in ("L", "M", "D"):
        assert A.FONTS[n].size.shadow >= 1 and A.FONTS[n].size.shadow_a8 == (0, 8)


def test_small_and_white_faces_are_flat():
    """L and M are one colour; D at most three hard bands (round 7)."""
    for name in A.STYLE_NAMES:
        for size in ("L", "M"):
            cap = A.FONTS[size].size.cap
            assert len(set(A.STYLES[name][size][:cap])) == 1, (name, size)
        d = A.STYLES[name]["D"]
        assert len(set(d)) <= 3 and sum(1 for a, b in zip(d, d[1:]) if a != b) <= 2, name
    assert len(set(A.STYLES["white"]["D"])) == 1


def test_code_space():
    assert len(A.NAMES) <= 64


def test_rom_budget():
    """At most 6 RAMB36 (12 halves) added to the 120 in use, counted like
    gpu/resources.py (by block shape); the old face's two ROMs go."""
    new = sum(resources.lanes(d, w, p)[0] for _, d, w, p, _ in A.roms())
    old = sum(r[4] for r in resources.table()[0] if r[0] in ("HUD numerals", "banner font"))
    assert old == 3
    assert new - old <= 12, (new, old)


# ------------------------------------------------------------------ the flat rule (R93)
MAGENTA = 0xF0F                 # a scene colour no palette holds


def test_one_declared_palette():
    """Every colour table of the face is drawn from PALETTE (PALETTE_N
    colours, declared), and every ramp is at most MAX_STEPS (3) hard bands:
    round 2's tones come back stepped (R98), never as a smooth ramp."""
    P = set(A.PALETTE)
    assert len(P) == A.PALETTE_N == 91 and MAGENTA not in P and A.MAX_STEPS == 3
    ramps = [A.STYLES[n][s] for n in A.STYLE_NAMES for s in ("L", "M", "D", "K")]
    ramps += list(A.RANK_FACE.values()) + list(A.STAMP_FILL.values()) + [A.FLASH_FILL]
    ramps += [A.bar_rows(t, 34) for t in (A.BAR_P, A.BAR_OFF) + A.BAR_B]
    ramps += [t for t in A.SIG_LENS]
    tables = ramps + [A.VISOR_TRIM, A.SHELF_TRIM, A.BAR_RIM, A.LAMP_AMBER, A.LAMP_RED, A.LAMP_GREEN, A.SIG_OFF, A.SIG_OFF_HI,
                      tuple(c for h in A.SIG_HALO for c in h),
                      tuple(x for _, c in A.DIAL_RIM for x in (c if isinstance(c, tuple) else (c,)))]
    singles = (A.VISOR_TONE, A.PANEL_FILL, A.PANEL_EDGE, A.TICK_RGB, A.TICK_HOT, A.ZONE_RGB,
               A.MARK_RGB, A.NEEDLE_RGB, A.NEEDLE_EDGE, A.HUB_RGB, A.HUB_DOT,
               A.LAMP_OFF, A.CALIB_BG, A.CALIB_GRID, A.SHADOW_RGB, hud2.SIGHT_RGB, hud2.SIGHT_KEY,
               hud2.DOOR_BG, hud2.PLAQUE_FILL)
    for t in tables:
        assert set(t) <= P, [hex(c) for c in t if c not in P]
    for c in singles:
        assert c in P, hex(c)
    for t in ramps:
        assert len(set(t)) <= A.MAX_STEPS and sum(1 for a, b in zip(t, t[1:]) if a != b) <= A.MAX_STEPS - 1


def _face(v, st=None):
    """The face over a magenta scene: rows as compose builds them."""
    st = _settled(v) if st is None else st
    fs = hud2.frame_setup(v, st)
    out = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.int64)
    for y in range(C.V_ACTIVE):
        hud_row = fs.calib or y < hud2.VISOR_ROWS or y >= hud2.SHELF_TOP
        base = hud2.background(y, fs) if hud_row else np.full(C.H_ACTIVE, MAGENTA, dtype=np.int64)
        out[y] = hud2.overlay(y, fs, base)
    return out


FLAT_VIEWS = (
    CRUISING, STATION_STOP, PERFECT_STOP,
    CRUISING.replace(power_cut=1, gap_mask=0xFFFF, ats=1, overspeed=1, eb_armed=1, eb_dump=1,
                     banner=Banner.BN_EMERGENCY, frame_ctr=0x04),
    PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=1, frame_ctr=0x04),
    CRUISING.replace(mode=Mode.M_DEPART, wipe=200, banner=Banner.BN_READY_GO),
    CALIBRATION,
)


@pytest.mark.parametrize("k", range(len(FLAT_VIEWS)))
def test_every_pixel_of_the_face_is_a_palette_colour(k):
    """No blend anywhere: over a magenta scene every pixel is the scene or a
    PALETTE colour (no edge feathering, no glass, no glow), also on the
    stamp's punch-in and flash frames."""
    v = FLAT_VIEWS[k]
    P = set(A.PALETTE) | {MAGENTA}
    P |= {int(hud2.tint(c)) for c in P}             # the dial's see-through face (R95): tested below
    sts = [None]
    if v.banner:
        st = hud2.settle(v.replace(banner=Banner.BN_NONE), 4)
        for _ in range(A.STAMP_FLASH + 1):
            st = hud2.step(st, v)
            sts.append(st)
    for st in sts:
        img = _face(v, st)
        bad = set(int(c) for c in np.unique(img)) - P
        assert not bad, [hex(c) for c in sorted(bad)][:10]


def test_the_tint_never_carries():
    """The face keeps 1/4 of each channel plus DIAL_TINT: no channel overflows
    into the next, so the ratio is the same for every colour behind."""
    v = np.arange(4096, dtype=np.int64)
    t = hud2.tint(v)
    for sh in (8, 4, 0):
        assert np.array_equal((t >> sh) & 15, ((v >> sh) & 15 >> 0) // 4 + ((A.DIAL_TINT >> sh) & 15))


def test_the_dial_face_is_one_blend_ratio():
    """R95: inside the tick ring every face pixel is tint() of the pixel
    behind it (the scene, or the shelf below the shelf line) and nothing
    else; every other colour there is a mark, a figure, the needle or the
    readout. One uniform ratio, a hard edge: no sheen, no gradient."""
    v = CRUISING
    st = _settled(v)
    fs = hud2.frame_setup(v, st)
    img = _face(v, st)
    base = np.stack([hud2.background(y, fs) if (y < hud2.VISOR_ROWS or y >= hud2.SHELF_TOP)
                     else np.full(C.H_ACTIVE, MAGENTA, dtype=np.int64) for y in range(C.V_ACTIVE)])
    Y, X = np.mgrid[0:C.V_ACTIVE, 0:C.H_ACTIVE]
    r2 = (2 * (X - A.GAUGE_CX) + 1) ** 2 + (2 * (Y - A.GAUGE_CY) + 1) ** 2
    inside = r2 <= 4 * A.R_TICK_MAJOR * A.R_TICK_MAJOR
    marks = {A.TICK_RGB, A.TICK_HOT, A.NEEDLE_RGB, A.NEEDLE_EDGE, A.HUB_RGB, A.HUB_DOT, A.SHADOW_RGB,
             A.STYLES["white"]["D"][0], A.STYLES["red"]["L"][0], A.STYLES["grey"]["L"][0]}
    tinted = img == hud2.tint(base)
    other = ~tinted & inside
    assert set(int(c) for c in np.unique(img[other])) <= marks
    assert int((tinted & inside).sum()) * 2 > int(inside.sum())
    # both the view and the shelf show through (the round 2 horizon)
    assert (tinted & inside & (Y < hud2.SHELF_TOP)).any() and (tinted & inside & (Y >= hud2.SHELF_TOP + 4)).any()


@pytest.mark.parametrize("v", [CRUISING, STATION_STOP, PERFECT_STOP.replace(mode=Mode.M_RESULT)])
def test_the_strip_ends_on_one_straight_row(v):
    """The top strip's lower edge is row VISOR_ROWS - 1 in every column (no
    tab, no cut-out): rows 76, 77 the cyan rule across the screen, then black,
    and nothing of the strip below it."""
    img = _face(v.replace(banner=Banner.BN_NONE))      # the stamp may sit just under the strip (7d)
    assert set(int(c) for c in np.unique(img[76:78])) == {0x0DF}
    assert set(int(c) for c in np.unique(img[78:80])) == {0x000}
    assert int((img[80:120] != MAGENTA).sum()) == 0


def _gauge_only(g):
    """The dial alone (gauge_row) over a magenta scene, rows of its box."""
    y0, y1 = A.GAUGE_CY - A.R_BEZEL - 1, A.GAUGE_CY + A.R_BEZEL + 1
    return np.stack([hud2.gauge_row(y, g, np.full(C.H_ACTIVE, MAGENTA, dtype=np.int64))
                     for y in range(y0, y1)]), y0


def _opened(m, k):
    """Pixels of mask m that lie in some k x k square wholly inside m."""
    h, w = m.shape
    sq = np.ones((h - k + 1, w - k + 1), dtype=bool)
    for dy in range(k):
        for dx in range(k):
            sq &= m[dy:h - k + 1 + dy, dx:w - k + 1 + dx]
    out = np.zeros_like(m)
    for dy in range(k):
        for dx in range(k):
            out[dy:h - k + 1 + dy, dx:w - k + 1 + dx] |= sq
    return out


def test_no_tick_on_the_dial_is_1_px_wide():
    """Round 7b: every tick pixel lies in a 2 x 2 square of tick; each
    major tick (every 20 km/h) holds a 3 x 3 square and runs about 10 px."""
    g = hud2.Gauge(1 << 14, 0, 0, 0, False, False)
    img, y0 = _gauge_only(g)
    m = img == A.TICK_RGB
    assert int((m & ~_opened(m, 2)).sum()) == 0
    for k in range(0, A.FULL_KMH + 1, 20):
        th = A.ANG_ZERO - k * A.ANG_PER_KMH
        s, c = hud2.sincos(th if th >= 0 else th + A.ANG_TURN)
        cx = A.GAUGE_CX + ((c * 74) >> A.TRIG_BITS)
        cy = A.GAUGE_CY - ((s * 74) >> A.TRIG_BITS) - y0
        win = m[cy - 7:cy + 8, cx - 7:cx + 8]
        assert _opened(win, 3).any(), k
        assert int(win.sum()) >= 30, (k, int(win.sum()))


def test_the_rim_is_bold():
    """Along the rays: 2 px black outside, a 4 px ring (white upper left,
    blue-grey lower right), 1 px black inside, then the face."""
    g = hud2.Gauge(1 << 14, 0, 0, 0, False, False)
    img, y0 = _gauge_only(g)
    left = list(img[A.GAUGE_CY - y0, A.GAUGE_CX - A.R_BEZEL:A.GAUGE_CX - A.R_FACE])
    assert left == [0x000] * 2 + [0xFFF] * 4 + [0x000], [hex(c) for c in left]
    right = list(img[A.GAUGE_CY - y0, A.GAUGE_CX + A.R_FACE:A.GAUGE_CX + A.R_BEZEL][::-1])
    assert right == [0x000] * 2 + [0x9BD] * 4 + [0x000], [hex(c) for c in right]


def test_the_needle_is_bold_and_even():
    """Round 7b: 4 px of needle colour across its shaft all along, in a 1 px
    black edge; never more than that anywhere (no taper to a hairline)."""
    th = A.ANG_ZERO - 60 * A.ANG_PER_KMH              # 60 km/h: straight up
    s, c = hud2.sincos(th)
    g = hud2.Gauge(c, s, 0, 0, False, False)
    for y in range(A.GAUGE_CY - A.R_NEEDLE + A.NEEDLE_TIP + 1, A.GAUGE_CY - A.R_HUB - 1):
        row = hud2.needle_row(y, g, np.full(C.H_ACTIVE, MAGENTA, dtype=np.int64))
        n = np.nonzero(row == A.NEEDLE_RGB)[0]
        assert len(n) == 2 * A.NEEDLE_HALF and n[-1] - n[0] == len(n) - 1, (y, n)
        assert row[n[0] - 1] == 0x000 and row[n[-1] + 1] == 0x000, y


def test_lamp_legends_are_upright_and_g_is_not_6():
    """Round 7b: the lamps' face K is upright; its G has a flat top and an
    open right side above the spur (a 6 has neither), and differs from the 6
    in at least 20 pixels; its O has square sides (a rounded rectangle)."""
    f = A.FONTS["K"]
    assert set(f.off) == {0}
    g = f.rom[f.slots[A.CODES["G"]]]
    six = f.rom[f.slots[A.CODES["6"]]]
    assert int((g != six).sum()) >= 20
    ink = np.nonzero(g.any(axis=0))[0]
    right = ink[-1]
    assert g[0, right] and not g[2:4, right].any()
    o = f.rom[f.slots[A.CODES["O"]]]
    lo, hi = np.nonzero(o.any(axis=0))[0][[0, -1]]
    assert o[2:8, lo].all() and o[2:8, hi].all()
    for lab in ("P-CUT", "GAP", "ATS", "OVERSPEED", "ARMED"):
        assert A.text_width("K", lab) <= 100, lab
    assert resources.in_luts(f.rom.size, 1)          # the K face costs no block RAM


def test_every_lamp_is_a_rectangle_and_a_lit_lamp_looks_lit():
    """A lamp is rectangles only (no slope, no chamfer). Lit (R98, backlit):
    its lens is its body, a 1 px highlight, a brighter core band and the
    black legend, nothing else, and a 1 px glow rings its frame."""
    for x0, x1, label, flag, lit, bl in hud2.LAMPS + ((hud2.EB_BOX[0], hud2.EB_BOX[1], "EB", None,
                                                       A.LAMP_RED, 0),):
        for on in (False, True):
            for s in hud2.lamp(x0, hud2.LAMP_Y0, x1, hud2.LAMP_Y1, on, lit):
                assert s.sl == 0 and s.sr == 0
    v = CRUISING.replace(power_cut=1, gap_mask=0xFFFF, ats=1, overspeed=1, eb_armed=1, eb_dump=1,
                         frame_ctr=0x04)
    img = _face(v)
    for x0, x1, label, flag, lit, bl in hud2.LAMPS:
        lens = img[hud2.LAMP_Y0 + 1:hud2.LAMP_Y1 - 1, x0 + 1:x1 - 1]
        cols = set(int(c) for c in np.unique(lens))
        assert cols == {lit[0], lit[1], lit[2], 0x000}, (label, [hex(c) for c in cols])
        assert int((img[hud2.LAMP_Y0 - 1, x0:x1] == lit[3]).sum()) == x1 - x0, label
    eb = img[hud2.METER_BOT - 39:hud2.METER_BOT - 1, hud2.EB_BOX[0] + 1:hud2.EB_BOX[1] - 1]
    assert set(int(c) for c in np.unique(eb)) == {A.LAMP_RED[0], A.LAMP_RED[1], A.LAMP_RED[2], 0x000}


@pytest.mark.parametrize("aspect", [0, 1, 2])
def test_the_lit_signal_lens_glows(aspect):
    """R98: the lit lens differs from the same lens unlit beyond its core
    disc: a halo of two flat rings (no blur), in the head's housing."""
    from densha.view import Aspect
    other = (aspect + 1) % 3
    on = _face(CRUISING.replace(aspect=Aspect(aspect)))
    off = _face(CRUISING.replace(aspect=Aspect(other)))
    cx, cy = hud2.SIG_LAMPS[aspect], (hud2.SIGNAL[1] + hud2.SIGNAL[3]) >> 1
    Y, X = np.mgrid[0:C.V_ACTIVE, 0:C.H_ACTIVE]
    r2 = (2 * (X - cx) + 1) ** 2 + (2 * (Y - cy) + 1) ** 2
    ring = (r2 > 4 * 9 * 9) & (r2 <= 4 * 13 * 13)
    diff = (on != off) & ring
    assert int(diff.sum()) > 0
    assert set(int(c) for c in np.unique(on[diff])) <= set(A.SIG_HALO[aspect])


def test_no_corner_is_cut_or_rounded_over_2_px():
    """box() refuses a cut over MAX_CUT (2 px) except in a letter's own form;
    every view's shapes set up under that rule; the only discs are the
    signal head's lenses."""
    assert hud2.MAX_CUT == 2
    with pytest.raises(AssertionError):
        hud2.box(0, 0, 40, 40, 3, ("solid", 0))
    for v in FLAT_VIEWS + WORST:
        fs = hud2.frame_setup(v, _settled(v))
        for s in fs.shapes:
            if isinstance(s, hud2.Disc):
                assert s.cx in hud2.SIG_LAMPS or s.cx + 3 in hud2.SIG_LAMPS, s
                assert s.r <= 13, s


# ------------------------------------------------------------------ needle
def test_needle_settles_exactly_on_every_speed():
    for kmh in (0, 1, 9, 45, 85, 95, 100, 120):
        bcd = int(str(kmh), 16)
        st = hud2.settle(CRUISING.replace(speed_bcd=bcd), frames=200)
        assert st.nd == (kmh * A.ANG_PER_KMH) << hud2.FINE, kmh
    st = hud2.settle(CRUISING.replace(speed_bcd=0x999), frames=300)
    assert st.nd >> hud2.FINE == hud2.PEG_KMH * A.ANG_PER_KMH


def test_needle_never_overshoots_a_step_and_stops_on_zero():
    st = hud2.settle(CRUISING, frames=200)                   # 85 km/h
    v0 = CRUISING.replace(speed_bcd=0)
    prev = st.nd
    for k in range(120):
        st = hud2.step(st, v0)
        assert 0 <= st.nd <= prev
        prev = st.nd
    assert st.nd == 0 and st.m == 0


def test_needle_moves_smoothly_on_a_ramp():
    st = hud2.RESET
    prev = 0
    for k in range(12 * 40):
        kmh = k // 12
        st = hud2.step(st, CRUISING.replace(speed_bcd=int(str(kmh), 16)))
        step = st.nd - prev
        assert 0 <= step < (A.ANG_PER_KMH << hud2.FINE) >> 1, (k, step)
        prev = st.nd


def test_start_sweep_is_over_before_the_driver_has_control():
    """R80 answer 1: READY... GO! enters by a same-class swap from CONTROLLER
    READY on M_DEPART's first frame; the needle reaches the top of the dial
    and is back on exactly 0 before M_DEPART's DEPART_FRAMES end."""
    v = CRUISING.replace(mode=Mode.M_DEPART, speed_bcd=0, banner=Banner.BN_READY_GO, wipe=600)
    st = hud2.RESET._replace(ban=int(Banner.BN_CONTROLLER_READY))
    peak = 0
    for k in range(C.DEPART_FRAMES):
        st = hud2.step(st, v)
        peak = max(peak, st.nd)
    assert peak >= (100 * A.ANG_PER_KMH) << hud2.FINE
    assert st.nd == 0 and st.m == 0


def test_the_needle_never_reaches_a_figure():
    """R80 item 11: the needle (and its shadow) ends inside the ring where
    every figure's nearest pixel lies."""
    reach = A.R_NEEDLE + max(A.NEEDLE_SHADOW) + 1
    assert reach < A.R_FIG_IN
    f = A.FONTS["L"]
    for k, run in hud2.FIG_RUNS:
        for x, code in run.cells:
            for dx in range(f.adv[code] - A.FIG_TRACK):
                for dy in range(f.size.cap):
                    ok = f.rom[f.slots[code]][dy, dx] if dx < f.size.cell else 0
                    if not ok:
                        continue
                    X = 2 * (x + dx + f.off[dy] - hud2.GX) + 1
                    Y = 2 * (run.y + dy - hud2.GY) + 1
                    assert X * X + Y * Y >= 4 * (A.R_FIG_IN - 2) ** 2, (k, dx, dy)


def test_readout_and_unit_sit_where_the_needle_never_passes():
    """Every corner of the digital speed and KM/H lies in the dial's bottom
    gap (below both end rays, which the needle never enters) or beyond the
    needle's reach."""
    fs = hud2.frame_setup(CRUISING.replace(speed_bcd=0x120), hud2.settle(CRUISING, 10))
    for r in fs.runs:
        t = _code_text(r)
        if t not in ("120", "KM/H") or r.y < hud2.GY:
            continue
        f = A.FONTS[r.size]
        x0 = r.cells[0][0] + min(f.off)
        x1 = r.cells[-1][0] + f.adv[r.cells[-1][1]] + max(f.off)
        reach = A.R_NEEDLE + max(A.NEEDLE_SHADOW) + 1
        for X in (x0 - hud2.GX, x1 - hud2.GX):
            for Y in (r.y - hud2.GY, r.y + f.size.cap - hud2.GY):
                assert abs(X) < Y or X * X + Y * Y > reach * reach, (t, X, Y)


# ------------------------------------------------------------------ banners
def _stamp(fs):
    return [r for r in (fs.banner[1] if fs.banner else ()) if r.size == "X"]


def _stamp_text(r):
    return "".join(A.NAMES[c] for _, c in r.cells)


def test_the_stamp_punches_in_flashes_and_holds():
    """R92: double height for STAMP_SLAM frames, white on STAMP_FLASH, then
    held at its own height while the game sets the banner."""
    st = hud2.settle(STATION_STOP.replace(banner=Banner.BN_NONE), 4)
    seen = []
    for k in range(300):
        st = hud2.step(st, STATION_STOP)
        r = _stamp(hud2.frame_setup(STATION_STOP, st))
        assert len(r) == 1 and _stamp_text(r[0]) == "BRAKE ZONE!", k
        seen.append((r[0].vscale, r[0].fill == A.FLASH_FILL))
    assert seen[:A.STAMP_SLAM] == [(2, False)] * A.STAMP_SLAM
    assert seen[A.STAMP_FLASH] == (1, True)
    assert set(seen[A.STAMP_FLASH + 1:]) == {(1, False)}
    st = hud2.step(st, STATION_STOP.replace(banner=Banner.BN_NONE))
    assert hud2.frame_setup(STATION_STOP, st).banner is None and st.ban == 0 and st.bt == 0


def test_a_new_banner_restarts_the_stamp():
    st = hud2.settle(STATION_STOP, 30)
    em = STATION_STOP.replace(banner=Banner.BN_EMERGENCY)
    st = hud2.step(st, em)
    assert st.ban == Banner.BN_EMERGENCY and st.bt == 0 and st.lt == 0
    st = hud2.step(st, PERFECT_STOP)
    assert st.ban == Banner.BN_PERFECT and st.bt == 0


def test_the_stamp_and_its_line_sit_where_the_band_was():
    """Centred on x 400 less its STAMP_DX; the instruction under the word, in the outlined
    label face; a blinking banner (EMERGENCY, ATS) is off on the off phase."""
    v = CRUISING.replace(banner=Banner.BN_EMERGENCY, frame_ctr=0x04)
    fs = hud2.frame_setup(v, hud2.settle(v, 30))
    x, s = fs.banner[1]
    assert x.size == "X" and s.size == "S" and s.y > x.y
    assert "".join(A.NAMES[c] for _, c in s.cells) == hud2.SUBTITLE[Banner.BN_EMERGENCY]
    for r in (x, s):
        f = A.ARCADE[r.size]
        w = sum(f.adv[c] for _, c in r.cells)
        assert abs(r.cells[0][0] + (w >> 1) - (400 - hud2.STAMP_DX[Banner.BN_EMERGENCY])) <= 1
    off = v.replace(frame_ctr=0x00)
    assert hud2.frame_setup(off, hud2.settle(off, 30)).banner[1] == ()


def test_the_faces_carry_every_stamp_and_line():
    """The X face spells every banner, the S face every instruction line."""
    for b in Banner:
        if b != Banner.BN_NONE:
            assert all(A.ARC_X.slots[A.CODES[c]] >= 0 for c in hud2.BANNER_TEXT[b] if c != " "), b
    lines = list(hud2.SUBTITLE.values()) + [hud2.PROMPT_NOBRAKE, "0123456789 CM SHORT OVER"]
    for t in lines:
        assert all(A.ARC_S.slots[A.CODES[c]] >= 0 for c in t if c != " "), t


def _sight_box():
    from densha.gpu import scene
    far, near, xl, xr = scene.sight(LOOK.eye_h)
    geom = (G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1, 2 * xl, 2 * xr + 2)
    sh = hud2.sight_shapes(geom)
    return (min(q.xl for q in sh) >> 4, min(q.y0 for q in sh), (max(q.xr for q in sh) + 15) >> 4,
            max(q.y1 for q in sh))


@pytest.mark.parametrize("b", [b for b in Banner if b != Banner.BN_NONE])
def test_the_stamp_block_never_hides_the_marker_or_the_sight(b):
    """Round 7d: every frame of each banner's block (the punch-in, the flash,
    held; every line it can carry) against every place the stop marker can
    be while that banner is up (hud2.BANNER_RANGE over the measured
    MARKER_BOXES) and the stop sight; on screen, in the view, below the strip."""
    sight = _sight_box()
    hulls = hud2.banner_hulls(b)
    views = [CRUISING.replace(banner=b, frame_ctr=f) for f in (0x00, 0x04)]
    views += [STATION_STOP.replace(banner=b, speed_bcd=0, b_notch=0, sw=0, frame_ctr=0x04)]
    if hud2.CLASS[b] == hud2.RESULT:
        views += [PERFECT_STOP.replace(banner=b, err_bcd=0x999, err_over=o, dock=d) for o in (0, 1)
                  for d in (0, 1)]
    for v in views:
        st = hud2.settle(v.replace(banner=Banner.BN_NONE), 2)
        for bt in range(12):
            st = hud2.step(st, v)
            fs = hud2.frame_setup(v, st)
            for r in fs.banner[1]:
                box = hud2.arun_box(r)
                assert box[0] >= 0 and box[2] <= C.H_ACTIVE, (b, bt, box)
                assert box[1] >= hud2.VISOR_ROWS and box[3] <= hud2.SHELF_TOP, (b, bt, box)
                if b != Banner.BN_CONTROLLER_READY:
                    assert not hud2._overlap(box, sight), (b, bt, box, sight)
                for h in hulls:
                    assert not hud2._overlap(box, h), (b.name, bt, box, h)


def test_the_brake_zone_block_starts_under_the_strip():
    v = STATION_STOP
    fs = hud2.frame_setup(v, hud2.settle(v, 30))
    x, line = (hud2.arun_box(r) for r in fs.banner[1])
    assert 88 <= x[1] <= 92 and line[1] <= x[3]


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
    table = dict(hud2.MARKER_BOXES)
    for e in (-340_000, -320_000, -160_000, -60_000, -20_000, -8000, -2000, 0, 1000, 3000, 4500, 5000):
        mb = _marker_box(STATION_STOP.replace(pos_mm=stop + e))
        if e not in table:
            assert mb is None, (stop, e, mb)
            continue
        t = table[e]
        assert mb is not None and t[0] <= mb[0] and t[1] <= mb[1] and mb[2] <= t[2] and mb[3] <= t[3], \
            (stop, e, mb, t)


def test_a_result_stamp_states_the_stop():
    v = PERFECT_STOP.replace(banner=Banner.BN_GREAT, err_bcd=0x072, err_over=0)
    fs = hud2.frame_setup(v, hud2.settle(v, 30))
    assert ["".join(A.NAMES[c] for _, c in r.cells) for r in fs.banner[1]] == ["GREAT STOP!", "72 CM SHORT"]


@pytest.mark.parametrize("b", list(Banner))
def test_every_banner_sets_up(b):
    v = CRUISING.replace(banner=b)
    st = hud2.RESET
    for _ in range(40):
        st = hud2.step(st, v)
        hud2.frame_setup(v, st)


def test_every_subtitle_is_true_to_its_rule():
    """R80 answer 2: each line against the rule in game.py / console.py that
    shows its banner."""
    S = hud2.SUBTITLE
    # BRAKE ZONE: M_APPROACH, within BRAKE_ZONE_MM of the stop marker
    assert S[Banner.BN_BRAKE_ZONE] == "STOP AT THE MARKER" and C.BRAKE_ZONE_MM > 0
    # EMERGENCY: the dump is SW1 and SW0 both up; either one down releases it
    assert S[Banner.BN_EMERGENCY] == "LOWER SW1 OR SW0 TO RELEASE"
    assert console.eb_dump(0b11) == 1 and console.eb_dump(0b01) == 0 and console.eb_dump(0b10) == 0
    # ATS: trips over the limit and releases once no longer overspeed
    assert S[Banner.BN_ATS] == "OVER THE LIMIT: RELEASES BELOW IT"
    # SHORT and OVERRUN: the tiers beyond the GREAT window on each side
    assert game.tier_of(-(C.TIER_GREAT_MM + 1)) == game.SHORT
    assert S[Banner.BN_SHORT] == "STOPPED SHORT OF THE MARKER"
    assert game.tier_of(C.TIER_GREAT_MM + 1) == game.OVERRUN
    assert S[Banner.BN_OVERRUN] == "STOPPED PAST THE MARKER"
    # GREAT is the short side, LATE the over side (the err line is from view_t)
    assert game.tier_of(-(C.TIER_PERFECT_MM + 1)) == game.GREAT
    assert game.tier_of(C.TIER_PERFECT_MM + 1) == game.LATE
    # BUFFER COLLISION: past BUFFER_MM on the last leg
    assert S[Banner.BN_BUFFER_COLLISION] == "INTO THE BUFFER STOP" and C.BUFFER_MM > 0
    # TIME OVER: LATE_MAX_TENTHS late
    assert C.LATE_MAX_TENTHS == 900 and S[Banner.BN_TIME_OVER] == "1:30.0 BEHIND THE TIMETABLE"
    # the prompt: a stand only counts with the brake on (game.py: stand = 0 if not brake_on)
    assert hud2.PROMPT_NOBRAKE == "APPLY THE BRAKE TO STOP"
    assert set(S) == {Banner.BN_BRAKE_ZONE, Banner.BN_EMERGENCY, Banner.BN_ATS, Banner.BN_SHORT,
                      Banner.BN_OVERRUN, Banner.BN_BUFFER_COLLISION, Banner.BN_TIME_OVER}


# ------------------------------------------------------------------ result, visor, doors
def test_result_clock_and_its_start_line():
    """rt counts frames in M_RESULT and is 0 elsewhere; PRESS START appears
    only once BTNC is accepted (RESULT_HOLD frames, game.py)."""
    v = PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=0, frame_ctr=0x04)
    st = hud2.settle(PERFECT_STOP, 10)
    assert st.rt == 0
    seen = []
    for k in range(C.RESULT_HOLD + 2):
        st = hud2.step(st, v)
        assert st.rt == k + 1
        seen.append("{TRI} PRESS START" in _texts(hud2.frame_setup(v, st)))
    assert not any(seen[:C.RESULT_HOLD - 1]) and seen[C.RESULT_HOLD - 1]
    st = hud2.step(st, PERFECT_STOP)
    assert st.rt == 0


def test_rank_letter_lands_inside_its_plaque():
    v = PERFECT_STOP.replace(mode=Mode.M_RESULT)
    for rank in range(5):
        st = hud2.RESET
        for k in range(len(A.RANK_SCALE) + 2):
            st = hud2.step(st, v.replace(rank=rank))
            sc = hud2._at(A.RANK_SCALE, st.rt)
            px0, px1, py0, py1 = hud2.PLAQUE
            for sh in hud2.rank_shapes(rank, (px0 + px1) >> 1, (py0 + py1) >> 1, sc, False):
                assert py0 - 2 <= sh.y0 and sh.y1 <= py1 + 10, (rank, st.rt, sh)


def test_the_visor_says_next_or_at():
    def label(v):
        fs = hud2.frame_setup(v, hud2.settle(v, 30))
        return [t for t in _texts(fs) if t in ("NEXT", "AT")]
    assert label(CRUISING) == ["NEXT"]
    assert label(PERFECT_STOP.replace(mode=Mode.M_SCORE)) == ["AT"]
    assert label(PERFECT_STOP.replace(mode=Mode.M_RESULT, leg=1)) == ["AT"]
    assert label(CRUISING.replace(mode=Mode.M_RESULT, banner=Banner.BN_TIME_OVER)) == ["NEXT"]


def test_departure_card_rides_on_the_doors():
    """R80 item 9: the card's runs are clipped to the doors, never to the
    opening; nothing of it remains once the doors are open."""
    for wipe in (0, 60, 200, 400):
        v = CRUISING.replace(mode=Mode.M_DEPART, wipe=wipe, banner=Banner.BN_READY_GO)
        fs = hud2.frame_setup(v, hud2.settle(v, 3))
        lo, hi = hud2.doors(v)
        card = [r for r in fs.runs if r.clip is not None and r.clip[2] > 0]
        if wipe == 0:
            assert {"NEXT STOP", "DISTANCE", "TIME ALLOWED"} <= {_code_text(r) for r in card}
        for r in card:
            x0, x1, y0, y1 = r.clip
            assert y1 <= lo - 4 or y0 >= hi + 4, (wipe, r.clip)
    v = CRUISING.replace(mode=Mode.M_DEPART, wipe=600, banner=Banner.BN_READY_GO)
    fs = hud2.frame_setup(v, hud2.settle(v, 3))
    assert "NEXT STOP" not in _texts(fs)


def test_calibration_shows_switches_once_and_fills_the_page():
    fs = hud2.frame_setup(CALIBRATION, hud2.settle(CALIBRATION, 10))
    for r in fs.runs:
        assert A.CODES["SWUP"] not in [c for _, c in r.cells]
        assert A.CODES["SWDN"] not in [c for _, c in r.cells]
    assert max(s.y1 for s in fs.shapes if isinstance(s, hud2.Shape)) >= 570
    # and the start stamp (CONTROLLER READY) clears the receptor panel
    assert hud2.STAMP_Y[hud2.START] + A.ARC_X.rows <= 336


# ------------------------------------------------------------------ layout
WORST = (
    CRUISING.replace(power_cut=1, gap_mask=0xFFFF, ats=1, overspeed=1, eb_armed=1, time_late=1,
                     time_bcd=0x9599, speed_bcd=0x124, dist_bcd=0x9999, frame_ctr=0x04,
                     score_bcd=0x999999, banner=Banner.BN_EMERGENCY, eb_dump=1),
    STATION_STOP.replace(leg=1, frame_ctr=0x04, speed_bcd=0, b_notch=0, sw=0),
    PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=4, err_bcd=0x999, err_over=1, frame_ctr=0x04,
                         time_late=1, time_bcd=0x9599, score_bcd=0x999999),
    PERFECT_STOP.replace(banner=Banner.BN_GREAT, err_over=0, err_bcd=0x100),
    PERFECT_STOP.replace(banner=Banner.BN_SHORT, dock=0),
    CRUISING.replace(mode=Mode.M_DEPART, wipe=0, banner=Banner.BN_READY_GO, dist_bcd=0x9999,
                     time_bcd=0x9599),
    CALIBRATION,
    CALIBRATION.replace(sw=0x03FF, banner=Banner.BN_CONTROLLER_READY, frame_ctr=0x04),
)


def _settled(v):
    st = hud2.settle(v, 60)
    if v.mode == Mode.M_RESULT:
        st = st._replace(rt=255)
    return st


@pytest.mark.parametrize("k", range(len(WORST)))
def test_no_two_cells_of_a_size_overlap_on_a_row(k):
    v = WORST[k]
    fs = hud2.frame_setup(v, _settled(v))
    for size in ("L", "M", "D", "K"):
        f = A.FONTS[size]
        span = f.size.rows + f.size.shadow
        for y in range(C.V_ACTIVE):
            iv = []
            for run in fs.runs:
                r = y - run.y
                if run.size != size or not (0 <= r < span):
                    continue
                if run.clip is not None and not (run.clip[2] <= y < run.clip[3]):
                    continue
                for n, (x, code) in enumerate(run.cells):
                    end = x + f.adv[code]
                    if n + 1 < len(run.cells):
                        end = min(end, run.cells[n + 1][0])
                    if code:
                        iv.append((x, end, run.y))
            iv.sort()
            for a, b in zip(iv, iv[1:]):
                assert a[1] <= b[0], (size, y, a, b)


def test_text_stays_on_screen():
    for v in WORST:
        fs = hud2.frame_setup(v, _settled(v))
        for run in fs.runs:
            f = A.FONTS[run.size]
            for x, code in run.cells:
                assert 0 <= x + min(f.off) and x + f.adv[code] + max(f.off) <= C.H_ACTIVE, run
            assert 0 <= run.y and run.y + f.size.rows + f.size.shadow <= C.V_ACTIVE, run


# ------------------------------------------------------------------ gauge
def test_sincos_quadrants():
    for a in range(0, A.ANG_TURN, 7):
        s, c = hud2.sincos(a)
        r2 = s * s + c * c
        assert abs(r2 - (1 << 28)) < (1 << 16), a
    assert hud2.sincos(0) == (0, 1 << 14)
    assert hud2.sincos(A.ANG_QUARTER) == (1 << 14, 0)


def test_the_120_tick_is_red_inside_the_zone():
    """R80 item 11: with a limit, every tick from the limit to 120 is red."""
    g = hud2.Gauge(1 << 14, 0, *hud2.sincos(A.ANG_ZERO - 45 * A.ANG_PER_KMH)[::-1], True, False)
    # the 120 tick's middle: along the -45 degree ray at r 75
    x = A.GAUGE_CX + 53
    y = A.GAUGE_CY + 53
    row = hud2.gauge_row(y, g, np.zeros(C.H_ACTIVE, dtype=np.int64))
    px = int(row[x - 2:x + 2].max())
    assert (px >> 8) > ((px >> 4) & 15) + 4, hex(px)


# ------------------------------------------------------------------ no 8 x 8
@pytest.mark.slow
@pytest.mark.parametrize("view", [CRUISING, PERFECT_STOP, CALIBRATION,
                                  STATION_STOP.replace(mode=Mode.M_DEPART, wipe=300,
                                                       banner=Banner.BN_READY_GO)])
def test_new_face_draws_no_8x8_glyph(monkeypatch, view):
    """With the new face the flat renderer's text engine is never reached."""
    buf = engine.render_view(view)[1]

    def boom(*a, **k):
        raise AssertionError("8 x 8 text drawn")
    monkeypatch.setattr(render, "_text", boom)
    f = hud2.compose(buf, view, LOOK)
    assert f.shape == (C.V_ACTIVE, C.H_ACTIVE) and int(f.max()) <= 0xFFF


@pytest.mark.slow
def test_old_face_untouched_beside_the_new():
    """scanout.compose still draws the Stage 0b face (the VHDL equals it); the
    new face differs from it in the HUD rows and nowhere in the view's middle."""
    buf = engine.render_view(CRUISING)[1]
    old = scanout.compose(buf, CRUISING, LOOK)
    new = hud2.compose(buf, CRUISING, LOOK)
    assert int((old[:80] != new[:80]).sum()) > 1000
    mid = (slice(110, 380), slice(0, 600))
    assert int((old[mid] != new[mid]).sum()) == 0
