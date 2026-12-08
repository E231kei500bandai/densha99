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
strip edge, rectangular lamps. Round 8 (R101): unlit lamps in their own
family's dead glass, one 2 px bezel weight, chamfers up to 6 px, the slanted
EB plate, the moulded dial rim, and the full-width see-through band of the
red alarms (its stripes may cross the marker; the word and line may not). Frames are compared by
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
    assert len(P) == A.PALETTE_N == 97 and MAGENTA not in P and A.MAX_STEPS == 3
    ramps = [A.STYLES[n][s] for n in A.STYLE_NAMES for s in ("L", "M", "D", "K")]
    ramps += list(A.RANK_FACE.values()) + list(A.STAMP_FILL.values()) + [A.FLASH_FILL, A.ALARM_FILL]
    ramps += [A.bar_rows(t, 34) for t in (A.BAR_P, A.BAR_OFF) + A.BAR_B]
    ramps += [t for t in A.SIG_LENS]
    tables = ramps + [A.VISOR_TRIM, A.SHELF_TRIM, A.BAR_RIM, A.LAMP_AMBER, A.LAMP_RED, A.LAMP_GREEN, A.SIG_OFF, A.SIG_OFF_HI,
                      tuple(c for h in A.SIG_HALO for c in h),
                      (A.BAND_RED, A.BAND_EDGE)]
    # round 9 (R103): the dial is exempt (round 2's soft glass); 96 without it
    singles = (A.VISOR_TONE, A.PANEL_FILL, A.PANEL_EDGE, A.CALIB_BG, A.SHADOW_RGB, hud2.SIGHT_RGB, hud2.SIGHT_KEY,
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
    """No blend anywhere but the dial (round 9, R103: round 2's soft dial is
    exempt): over a magenta scene every other pixel is the scene or a
    PALETTE colour (no edge feathering, no glow), also on the stamp's
    punch-in and flash frames."""
    v = FLAT_VIEWS[k]
    P = set(A.PALETTE) | {MAGENTA}
    P |= {int(hud2.tint(c)) for c in P} | {int(hud2.band_glass(c)) for c in P}  # the glass: tested below
    sts = [None]
    if v.banner:
        st = hud2.settle(v.replace(banner=Banner.BN_NONE), 4)
        for _ in range(A.STAMP_FLASH + 1):
            st = hud2.step(st, v)
            sts.append(st)
    Y, X = np.mgrid[0:C.V_ACTIVE, 0:C.H_ACTIVE]
    dial = (2 * (X - A.GAUGE_CX) + 1) ** 2 + (2 * (Y - A.GAUGE_CY) + 1) ** 2 <= 4 * (A.R_BEZEL + 3) ** 2      # (and its limit pip)
    for st in sts:
        img = _face(v, st)
        bad = set(int(c) for c in np.unique(img[~dial])) - P
        assert not bad, [hex(c) for c in sorted(bad)][:10]


def test_the_tint_never_carries():
    """The face keeps 1/4 of each channel plus DIAL_TINT: no channel overflows
    into the next, so the ratio is the same for every colour behind."""
    v = np.arange(4096, dtype=np.int64)
    t = hud2.tint(v)
    for sh in (8, 4, 0):
        assert np.array_equal((t >> sh) & 15, ((v >> sh) & 15 >> 0) // 4 + ((A.DIAL_TINT >> sh) & 15))


def test_the_band_glass_never_carries():
    """The alarm band keeps 3/8 of each channel (1/4 + 1/8) plus BAND_TINT,
    no channel overflowing; it reads red over the sky and a cloud."""
    v = np.arange(4096, dtype=np.int64)
    t = hud2.band_glass(v)
    for sh in (8, 4, 0):
        assert np.array_equal((t >> sh) & 15, ((v >> sh) & 15) // 4 + ((v >> sh) & 15) // 8
                              + ((A.BAND_TINT >> sh) & 15))
    assert int(hud2.band_glass(0x15C)) == 0x714 and int(hud2.band_glass(0xFFF)) == 0xB44


def test_the_dial_face_is_see_through():
    """R95, round 9: round 2's glass. Away from the sheen, the ticks, the
    figures and the needle, a face pixel is tint() of the pixel behind it
    (the scene, or the shelf below the shelf line): most of the face is, and
    both the view and the shelf show through."""
    v = CRUISING
    st = _settled(v)
    fs = hud2.frame_setup(v, st)
    img = _face(v, st)
    base = np.stack([hud2.background(y, fs) if (y < hud2.VISOR_ROWS or y >= hud2.SHELF_TOP)
                     else np.full(C.H_ACTIVE, MAGENTA, dtype=np.int64) for y in range(C.V_ACTIVE)])
    Y, X = np.mgrid[0:C.V_ACTIVE, 0:C.H_ACTIVE]
    r2 = (2 * (X - A.GAUGE_CX) + 1) ** 2 + (2 * (Y - A.GAUGE_CY) + 1) ** 2
    inside = r2 <= 4 * A.R_TICK_MAJOR * A.R_TICK_MAJOR
    tinted = img == hud2.tint(base)
    assert int((tinted & inside).sum()) * 2 > int(inside.sum())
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


def test_the_ticks_sit_on_their_rays_and_read_bold():
    """Round 9: the bold ticks of round 7b, anti-aliased (round 2's three
    coverage steps): each major tick (every 20 km/h) holds a 3 x 3 square of
    full coverage at 74 px on its ray, and the ROM uses all three codes."""
    g = hud2.Gauge(1 << 14, 0, 0, 0, False, False)
    img, y0 = _gauge_only(g)
    Y, X = np.mgrid[0:img.shape[0], 0:img.shape[1]]
    face = (2 * (X - A.GAUGE_CX) + 1) ** 2 + (2 * (Y + y0 - A.GAUGE_CY) + 1) ** 2 <= 4 * A.R_TICK_OUT ** 2
    m = (img == A.TICK_RGB) & face
    for k in range(0, A.FULL_KMH + 1, 20):
        th = A.ANG_ZERO - k * A.ANG_PER_KMH
        s, c = hud2.sincos(th if th >= 0 else th + A.ANG_TURN)
        cx = A.GAUGE_CX + ((c * 74) >> A.TRIG_BITS)
        cy = A.GAUGE_CY - ((s * 74) >> A.TRIG_BITS) - y0
        win = m[cy - 7:cy + 8, cx - 7:cx + 8]
        assert _opened(win, 3).any(), k
    assert set(int(c) for c in np.unique(A.TICK_ROM)) == {0, 1, 2, 3}
    assert A.DIAL_ALPHA8 == (0, 3, 5, 8)


def _lum(c):
    return (c >> 8) + ((c >> 4) & 15) + (c & 15)


def test_the_rim_is_round_2s_chrome():
    """Round 9 (R103): no hard black rings; the bezel is chrome graded by
    X + Y (bright upper left, dark lower right) with a soft outer edge."""
    g = hud2.Gauge(1 << 14, 0, 0, 0, False, False)
    img, y0 = _gauge_only(g)
    k = 62                                              # 87.7 px out on the 135 and 315 degree rays
    ul = int(img[A.GAUGE_CY - k - y0, A.GAUGE_CX - k])
    lr = int(img[A.GAUGE_CY + k - 1 - y0, A.GAUGE_CX + k - 1])
    assert _lum(ul) > _lum(lr) + 12, (hex(ul), hex(lr))
    row = img[A.GAUGE_CY - y0, A.GAUGE_CX - A.R_BEZEL - 1:A.GAUGE_CX - A.R_FACE]
    assert 0x000 not in set(int(c) for c in row)
    diag = [int(img[A.GAUGE_CY - y0 - k, A.GAUGE_CX - k]) for k in range(60, 70)]
    soft = [c for c in diag if c != MAGENTA and c not in A.CHROME]       # the outer edge: a blend
    assert soft, [hex(c) for c in diag]


def test_the_needle_tapers_and_reads():
    """Round 9: round 2's needle, tapering from the hub to the tip in two
    warm tones over a soft shadow; at 60 km/h each row of the shaft holds at
    least 2 px of near-opaque needle, never wider towards the tip."""
    th = A.ANG_ZERO - 60 * A.ANG_PER_KMH              # 60 km/h: straight up
    s, c = hud2.sincos(th)
    g = hud2.Gauge(c, s, 0, 0, False, False)
    widths = []
    for y in range(A.GAUGE_CY - A.R_NEEDLE + 6, A.GAUGE_CY - A.R_HUB - 1):
        row = hud2.needle_row(y, g, np.full(C.H_ACTIVE, 0x000, dtype=np.int64))
        widths.append(int((((row >> 8) & 15) >= 11).sum()))
    assert min(widths) >= 2 and all(a <= b for a, b in zip(widths, widths[1:])), widths


def test_the_hub_is_quiet():
    """Round 9: round 2's small graded hub and its dark cap; no orange ring
    (R103)."""
    s, c = hud2.sincos(A.ANG_ZERO - 60 * A.ANG_PER_KMH)
    g = hud2.Gauge(c, s, 0, 0, False, False)
    row = hud2.needle_row(A.GAUGE_CY, g, np.full(C.H_ACTIVE, 0x000, dtype=np.int64))
    assert int(row[A.GAUGE_CX]) == A.CAP_RGB
    seg = row[A.GAUGE_CX - A.R_HUB - 3:A.GAUGE_CX]
    assert not any(((int(x) >> 8) & 15) >= 12 and ((int(x) >> 4) & 15) <= 6 for x in seg), [hex(x) for x in seg]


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


ALL_LIT = CRUISING.replace(power_cut=1, gap_mask=0xFFFF, ats=1, overspeed=1, eb_armed=1, eb_dump=1,
                           frame_ctr=0x04)


def test_every_lamp_is_a_rectangle_and_a_lit_lamp_looks_lit():
    """A lamp is rectangles only (no slope, no chamfer). Lit (R98, backlit):
    inside its 2 px bezel its lens is its body, a 1 px highlight, a brighter
    core band and the black legend, nothing else, and a 1 px glow rings it."""
    for x0, x1, label, flag, lit, bl in hud2.LAMPS:
        for on in (False, True):
            for s in hud2.lamp(x0, hud2.LAMP_Y0, x1, hud2.LAMP_Y1, on, lit):
                assert s.sl == 0 and s.sr == 0
    img = _face(ALL_LIT)
    for x0, x1, label, flag, lit, bl in hud2.LAMPS:
        lens = img[hud2.LAMP_Y0 + 2:hud2.LAMP_Y1 - 2, x0 + 2:x1 - 2]
        cols = set(int(c) for c in np.unique(lens))
        assert cols == {lit[0], lit[1], lit[2], 0x000}, (label, [hex(c) for c in cols])
        assert int((img[hud2.LAMP_Y0 - 1, x0:x1] == lit[3]).sum()) == x1 - x0, label


def _family(c):
    """The channel a colour leans to (0 R, 1 G, 2 B) and its chroma."""
    ch = ((c >> 8) & 15, (c >> 4) & 15, c & 15)
    return ch.index(max(ch)), max(ch) - min(ch)


def test_unlit_lamps_are_their_own_dead_glass_not_grey():
    """Round 8: an unlit lamp's lens and legend lean to the lit lamp's own
    channel (amber and red to red, green to green) with chroma, the legend
    brighter than the lens, the lit lens far brighter still; on screen every
    unlit lamp is that glass, its legend and black, and nothing slate blue."""
    for lit in (A.LAMP_AMBER, A.LAMP_RED, A.LAMP_GREEN):
        fam = _family(lit[0])[0]
        for c in lit[4:6]:
            f, chroma = _family(c)
            assert f == fam and chroma >= 2, hex(c)
        assert sum(_family(lit[5])) > sum(_family(lit[4]))
        assert A.STYLE_FLAT[A.OFF_STYLE[lit]] == lit[5]
    assert A.LAMP_AMBER[4:] != A.LAMP_RED[4:]
    assert ((A.LAMP_AMBER[5] >> 4) & 15) > (A.LAMP_RED[5] >> 4) & 15      # amber keeps its green
    img = _face(CRUISING.replace(frame_ctr=0x04))
    for x0, x1, label, flag, lit, bl in hud2.LAMPS:
        lens = img[hud2.LAMP_Y0 + 2:hud2.LAMP_Y1 - 2, x0 + 2:x1 - 2]
        cols = set(int(c) for c in np.unique(lens))
        assert {lit[4], lit[5]} <= cols <= {lit[4], lit[5], 0x000}, (label, [hex(c) for c in cols])
    x0, x1, y0 = hud2.EB_PLATE
    eb = img[y0 + 3:hud2.METER_BOT - 2, x0 + 10:x1 - 2]
    assert set(int(c) for c in np.unique(eb)) == {A.LAMP_RED[4], A.LAMP_RED[5], 0x000}     # (the outline)


def _black_run(line):
    """The run of black from the first black pixel of a scan line."""
    i = int(np.argmax(line == 0x000))
    n = 0
    while i + n < len(line) and line[i + n] == 0x000:
        n += 1
    return n


def test_every_hardware_part_has_a_2_px_bezel():
    """Round 8, one outline weight: scanning in from outside on a middle row
    (and a middle column where the part is upright), the lamps, the meter
    wells, the EB plate, the signal housing, the line-name plate, the result
    panel and its plaque each meet exactly 2 px of black first."""
    cases = []
    for v in (CRUISING.replace(frame_ctr=0x04), ALL_LIT):
        img = _face(v)
        ym = (hud2.LAMP_Y0 + hud2.LAMP_Y1) >> 1
        for x0, x1, label, *_ in hud2.LAMPS:
            xm = (x0 + x1) >> 1
            cases += [(label, img[ym, x0 - 2:xm]), (label, img[ym, xm:x1 + 2][::-1]),
                      (label, img[hud2.LAMP_Y0 - 2:ym, x0 + 3]), (label, img[ym:hud2.LAMP_Y1 + 2, x0 + 3][::-1])]
        for x0, x1 in hud2.WELLS:
            ym = (hud2.WELL_Y[0] + hud2.WELL_Y[1]) >> 1
            cases += [("well", img[ym, x0 - 6:x0 + 2]), ("well", img[ym, x1 - 2:x1 + 6][::-1]),
                      ("well", img[hud2.WELL_Y[0] - 4:hud2.WELL_Y[0] + 2, x0 + 40])]
        yp = hud2.METER_BOT - 30
        cases += [("EB", img[yp, hud2.EB_PLATE[0] - 4:hud2.EB_PLATE[0] + 12]),
                  ("EB", img[yp, hud2.EB_PLATE[1] - 4:hud2.EB_PLATE[1] + 12][::-1])]
        sx0, sy0, sx1, sy1 = hud2.SIGNAL
        cases += [("signal", img[(sy0 + sy1) >> 1, sx0 - 6:sx0 + 2]), ("signal", img[sy0 - 6:sy0 + 2, 49])]
        cases += [("plate", img[(hud2.PLATE_Y[0] + hud2.PLATE_Y[1]) >> 1, 250:400])]
    img = _face(PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=1, frame_ctr=0x04))
    x0, x1, y0, y1 = hud2.PANEL
    px0, px1, py0, py1 = hud2.PLAQUE
    cases += [("panel", img[(y0 + y1) >> 1, x0 - 6:x0 + 2]), ("panel", img[y0 - 6:y0 + 2, 400]),
              ("plaque", img[(py0 + py1) >> 1, px0 - 6:px0 + 2])]
    for name, line in cases:
        assert _black_run(np.asarray(line)) == 2, (name, [hex(c) for c in line])


def test_the_eb_plate_is_a_slanted_lamp_with_an_outlined_legend():
    """Round 8: round 2's slanted plate as a hard parallelogram (the bars'
    lean); lit, bright red with a lighter top band and white letters in a
    1 px black outline (every pixel beside, above or below a white one is
    white or black)."""
    x0, x1, y0 = hud2.EB_PLATE
    for on in (False, True):
        for s in hud2.eb_plate(on):
            assert s.sl == s.sr == -hud2.METER_LEAN
    img = _face(ALL_LIT)
    top = np.nonzero(img[y0, 480:600] == 0x000)[0][0]
    foot = np.nonzero(img[hud2.METER_BOT - 1, 480:600] == 0x000)[0][0]
    assert top - foot >= 6
    inner = img[y0 + 2:hud2.METER_BOT - 2, x0 + 2:x1 + 6]
    assert set(int(c) for c in np.unique(inner)) <= {A.LAMP_RED[0], A.LAMP_RED[1], A.LAMP_RED[2], 0xFFF,
                                                     0x000, A.LAMP_RED[3], A.PANEL_FILL}
    assert (img[y0 + 5, x0 + 12:x0 + 20] == A.LAMP_RED[2]).all()          # the lighter top band
    w = img == 0xFFF
    ring = np.zeros_like(w)
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        ring |= np.roll(np.roll(w, dy, 0), dx, 1)
    ring &= ~w
    box = (slice(y0, hud2.METER_BOT), slice(x0, x1 + 10))
    assert int(w[box].sum()) > 200
    assert set(int(c) for c in np.unique(img[box][ring[box]])) == {0x000}
    f = A.ARC_E                                         # two glyphs, 2-bit codes: in LUTs, no block RAM
    assert f.rom.shape[0] == 2 and resources.in_luts(f.rom.shape[0] * f.rows, 2 * f.cell)
    run = hud2.eb_legend(True)
    bx = hud2.arun_box(run)
    mid = (bx[0] + bx[2]) / 2.0
    plate_mid = (x0 + x1) / 2.0 + hud2.METER_LEAN * (hud2.METER_BOT - (bx[1] + bx[3]) / 2.0) / 16.0
    assert abs(mid - plate_mid) <= 3, (mid, plate_mid)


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


def test_no_corner_is_rounded_and_no_chamfer_is_over_6_px():
    """box() refuses a cut over MAX_CUT (6 px: round 8's hard 45 degree
    chamfers on the wells and the signal housing) except in a letter's own
    form; every view's shapes set up under that rule; the only discs are the
    signal head's lenses."""
    assert hud2.MAX_CUT == 6 and hud2.WELL_CUT <= hud2.MAX_CUT
    with pytest.raises(AssertionError):
        hud2.box(0, 0, 40, 40, 7, ("solid", 0))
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
    label face; round 9b (R104): an alarm (EMERGENCY, ATS) holds its word on
    the off phase, where its bar turns to glass instead."""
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
    fo = hud2.frame_setup(off, hud2.settle(off, 30))
    assert len(fo.banner[1]) == 2 and fo.banner[3][2] is False and fs.banner[3][2] is True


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
            # R101 amended, R104: the WORD and the line (above) stay clear of
            # the board and the sight; the alarm bar MAY cross the board (in an
            # alarm the driver is not placing the train); it flashes to glass
            band = fs.banner[3]
            assert (band is not None) == (b in hud2.ALARMS)
            if band is not None:
                assert band[0] >= hud2.VISOR_ROWS and band[1] <= hud2.SHELF_TOP


def test_the_brake_zone_block_starts_under_the_strip():
    v = STATION_STOP
    fs = hud2.frame_setup(v, hud2.settle(v, 30))
    x, line = (hud2.arun_box(r) for r in fs.banner[1])
    assert 88 <= x[1] <= 92 and line[1] <= x[3]


def test_only_the_red_alarms_carry_the_band():
    """Round 8: the band is behind the red banners game.py raises while the
    train runs (ATS, the emergency brake); the red results (OVERRUN, BUFFER
    COLLISION, TIME OVER) and the yellow family are stamps alone."""
    assert set(hud2.ALARMS) == {Banner.BN_EMERGENCY, Banner.BN_ATS}
    for b in hud2.ALARMS:
        assert C.BANNERS[b].attr == C.A_RED
    for b in Banner:
        v = CRUISING.replace(banner=b, frame_ctr=0x04)
        fs = hud2.frame_setup(v, hud2.settle(v, 20))
        band = fs.banner[3] if fs.banner else None
        assert (band is not None) == (b in hud2.ALARMS), b.name
    # it hugs the word and its line under the strip, its black edges clear of them
    b0, b1 = hud2.ALARM_BAND
    assert b0 == hud2.VISOR_ROWS and b0 + A.BAND_EDGE_H <= hud2.STAMP_Y[hud2.WARN]
    assert hud2.STAMP_Y[hud2.WARN] + hud2.SUB_DY + A.ARC_S.rows <= b1 - A.BAND_EDGE_H
    assert A.BAND_EDGE_H == 2


def _alarm_rows(blink):
    """The EMERGENCY frame's bar rows over a noisy scene, and the scene."""
    v = CRUISING.replace(banner=Banner.BN_EMERGENCY, frame_ctr=0x04 if blink else 0x00)
    fs = hud2.frame_setup(v, hud2.settle(v, 30))
    rng = np.random.RandomState(8)
    b0, b1 = hud2.ALARM_BAND
    base = rng.randint(0, 4096, (b1 - b0, C.H_ACTIVE)).astype(np.int64)
    out = np.stack([hud2.overlay(y, fs, base[y - b0]) for y in range(b0, b1)])
    free = np.ones(out.shape, dtype=bool)
    for r in fs.banner[1]:
        bx = hud2.arun_box(r)
        free[bx[1] - b0:bx[3] - b0, bx[0]:bx[2]] = False
    return fs, out, base, free


def test_the_alarm_bar_flashes_between_two_hard_states_and_has_no_pattern():
    """Round 9b (R104): no stripes: each of the bar's edge rows is one
    colour, black, 2 px deep top and foot; the body is solid fire-engine red
    on the blink phase (state A) and the glass, band_glass(scene) at 3/8
    scene plus BAND_TINT, off it (state B): exactly two states, each one
    colour or one blend ratio, hard cut. The word holds in both."""
    h = A.BAND_EDGE_H
    for blink, body in ((1, "red"), (0, "glass")):
        fs, out, base, free = _alarm_rows(blink)
        assert fs.banner[3][2] == bool(blink)
        for e in list(range(h)) + list(range(out.shape[0] - h, out.shape[0])):
            assert set(int(c) for c in np.unique(out[e])) == {A.BAND_EDGE}, (blink, e)
        inner = free.copy()
        inner[:h] = inner[-h:] = False
        if body == "red":
            assert set(int(c) for c in np.unique(out[inner])) == {A.BAND_RED}
        else:
            assert np.array_equal(out[inner], hud2.band_glass(base[inner]))
        assert len(fs.banner[1]) == 2                        # the word and its line in both states


def _rel_lum(c):
    lin = []
    for sh in (8, 4, 0):
        v = ((c >> sh) & 15) / 15.0
        lin.append(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a, b):
    la, lb = sorted((_rel_lum(a), _rel_lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


ALARM_CONTRAST = 3.0            # the least contrast ratio of the word's and the line's fills on the bar


def test_the_alarm_word_reads_on_both_states():
    """Round 9b: the word (white top band, 0xFD0 below) and the white line
    keep at least ALARM_CONTRAST (WCAG ratio, 3:1, the large-text floor)
    against the solid red (state A) and against the glass over the brightest
    scene pixel (state B over 0xFFF), before their black outlines."""
    fills = set(A.ALARM_FILL) | {0xFFF}
    assert set(A.ALARM_FILL) == {0xFFF, 0xFD0}
    for bg in (A.BAND_RED, int(hud2.band_glass(0xFFF))):
        for f in fills:
            assert _contrast(f, bg) >= ALARM_CONTRAST, (hex(f), hex(bg), _contrast(f, bg))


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


def test_the_calibration_page_speaks_the_lamp_language():
    """Round 8: a flat navy field (no grid) inside the border; every switch
    is lamp glass in a black bezel (green or red, never grey); the START
    plate is an amber lamp, dead while it waits, lit once both banks are set."""
    for v, ok in ((CALIBRATION, False), (CALIBRATION.replace(sw=0x03FF, frame_ctr=0x04), True)):
        st = hud2.settle(v, 10)
        fs = hud2.frame_setup(v, st)
        img = _face(v, st)
        b = C.CALIB_BORDER
        assert set(int(c) for c in np.unique(img[300:330, b:C.H_ACTIVE - b])) == {A.CALIB_BG}
        y = hud2.CAL_SW[4]
        glass = set()
        for k in range(16):
            x = hud2._cal_switch_x(k)
            glass |= set(int(c) for c in np.unique(img[y:y + hud2.CAL_SW[3], x:x + hud2.CAL_SW[2]]))
        lamps = set(A.LAMP_GREEN[:5]) | set(A.LAMP_RED[:5]) | {0x000}
        assert glass <= lamps, [hex(c) for c in glass - lamps]
        plate = set(int(c) for c in np.unique(img[534:576, 152:648]))
        want = set(A.LAMP_AMBER[:3]) | {0x000} if ok else {A.LAMP_AMBER[4], A.LAMP_AMBER[5]}
        assert want <= plate | {0x000} and plate <= want | {0x000}, (ok, [hex(c) for c in plate])
        assert ("{TRI} PRESS START TO PLAY" in _texts(fs)) == ok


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
