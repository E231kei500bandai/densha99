"""Stage 5c round 11 (rulings R117 - R119): candidate G built in the twin.

Behaviours: G's type as ROM art (sizes as G's, coverage depth a per-face
constant, the budget, at most two cells under a pixel, confusion pairs held
apart at 1:1), the stamp's 1-bit ink and its derived outline (no lone pixel,
no hole), and the frame (written as the milestones land).

Drafted with generative AI (Claude Opus, Stage 5c coder session)."""
import numpy as np
import pytest

from densha.gpu import hud2, hudart2 as A, resources

LOOK_SPECS = {      # tools/s5c_r10.py at 63945229 (candidate G): cap stem bar sx slant outline shadow gap
    "H": (54, 10.5, 8.5, 5.2, 0.26, 2, 3, 2.8), "W": (28, 5.6, 4.7, 2.8, 0.26, 2, 2, 2.4),
    "T": (15, 3.4, 3.0, 2.1, 0.22, 2, 2, 2.5), "Z": (42, 8.6, 7.0, 4.4, 0.26, 3, 3, 3.5),
    "Q": (13, 3.0, 2.6, 1.9, 0.0, 2, 0, 2.0), "P": (12, 2.0, 1.8, 1.6, 0.0, 0, 0, 2.0),
}


def test_faces_are_gs_sizes():
    assert {n: tuple(s) for n, s in A.VFACES.items()} == LOOK_SPECS


def test_depth_is_one_constant_per_face():
    """R118 / R119: 2 bits for the numbers and labels, 1 bit for the stamp's
    ink and the lamp face; every texel fits its face's depth."""
    assert A.VDEPTH == {"H": 2, "W": 2, "T": 2, "Z": 1, "Q": 2, "P": 1}
    assert A.VDERIVED == ("Z",)
    for n, f in A.VF.items():
        assert f.depth == A.VDEPTH[n] and int(f.rom.max()) < (1 << f.depth) and int(f.rom.min()) >= 0
        if f.depth == 2:
            assert A.VEDGE[n] in ("ink", "outer")


def test_rom_budget():
    """126 RAMB36 with no headroom: the face's Block RAM (LUT-sized tables
    excluded) at most 15 halves against round 9's freed 3; fonts 12."""
    halves = {n: resources.lanes(d, w, p)[0] for n, d, w, p, _ in A.roms() if not resources.in_luts(d, w)}
    old = 3            # the Stage 1b numerals and banner font, out of the table from R136
    assert sum(halves.values()) - old <= 12, halves
    # the resources table carries the same HUD memories from the switch-over
    table = sum(r[4] for r in resources.table()[0] if r[0].startswith("HUD "))
    assert table == sum(halves.values()), (table, halves)
    fonts = sum(v for n, v in halves.items() if n.startswith("HUD face"))
    assert fonts == 12, halves


@pytest.mark.parametrize("name", sorted(A.VFACES))
def test_at_most_two_cells_under_a_pixel(name):
    """Two ROM reads a pixel: no glyph's ink, outline or shadow reaches past
    the cell after next, whatever follows it."""
    f = A.VF[name]
    adv_min = min(f.adv[A.CODES[c]] for c in A.VCHARS[name])
    for c in A.VCHARS[name]:
        slot = f.slots[A.CODES[c]]
        right = max(e[1] for e in f.ext[slot])
        assert right <= f.adv[A.CODES[c]] + adv_min, (c, right)


PAIRS = (("B", "8"), ("0", "O"), ("0", "D"), ("O", "D"), ("5", "S"), ("1", "I"), ("G", "6"))
MIN_DIFF = {"W": 150, "T": 50, "Z": 150, "P": 10}       # texels; measured 202, 69, 227, 12


@pytest.mark.parametrize("name", sorted(MIN_DIFF))
def test_confusion_pairs_differ_at_1_to_1(name):
    f = A.VF[name]
    n = 0
    for a, b in PAIRS:
        sa, sb = f.slots[A.CODES[a]], f.slots[A.CODES[b]]
        if sa < 0 or sb < 0:
            continue
        n += 1
        assert int((f.rom[sa] != f.rom[sb]).sum()) >= MIN_DIFF[name], (a, b)
    assert n >= 1


def _stamp(text, bg=0x000):
    it = hud2.item("Z", 40, 30, text, style=A.Z_FILL["gold"])
    run = hud2.vlay_out([it], lambda n: 0, 1)[0]
    img = np.full((110, 800), bg, dtype=np.int64)
    for y in range(110):
        img[y] = hud2.stamp_row(y, run, img[y])
    return img


@pytest.mark.parametrize("text", sorted(set(hud2.BANNER_TEXT.values()) - {""}))
def test_stamp_ink_and_derived_outline_have_no_lone_pixels_or_holes(text):
    """R118 condition 2: the 1-bit edge drawn as well as 1 bit allows: no
    ink or outline pixel alone (none of its four neighbours in the same
    class), no clear pixel walled in on four sides."""
    img = _stamp(text, bg=0x6AE)
    ink = (img != 0x6AE) & (img != 0x000)
    blk = img == 0x000
    for m in (ink, blk):
        p = np.pad(m, 1)
        n = p[:-2, 1:-1].astype(int) + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]
        assert not (m & (n == 0)).any(), text
    clear = ~(ink | blk)
    p = np.pad(~clear, 1)
    n = p[:-2, 1:-1].astype(int) + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]
    assert not (clear & (n == 4)).any(), text
    for m in (blk,):
        assert m.any()


def test_the_derived_outline_is_the_stated_dilation():
    """outline = OR of the ink under the radius-3 element; shadow = the
    outline swept 1 .. 3 px down and right: every ink pixel's element is
    filled, and so is the element moved (3, 3)."""
    assert hud2.Z_ELEMENT == ((-3, 1), (-2, 2), (-1, 3), (0, 3), (1, 3), (2, 2), (3, 1))
    img = _stamp("BRAKE ZONE!", bg=0x6AE)
    ink = (img != 0x6AE) & (img != 0x000)
    ys, xs = np.nonzero(ink)
    for y, x in zip(ys[::37], xs[::37]):
        for dy, dx in hud2.Z_ELEMENT:
            assert (img[y + dy, x - dx:x + dx + 1] != 0x6AE).all()
            assert (img[y + dy + 3, x - dx + 3:x + dx + 4] != 0x6AE).all()


# ------------------------------------------------------------------ the frame (G)
from densha import consts as C                                         # noqa: E402
from densha.fixtures import CALIBRATION, CRUISING, PERFECT_STOP, STATION_STOP   # noqa: E402
from densha.gpu import consts as G                                     # noqa: E402
from densha.gpu import engine, sky                                     # noqa: E402
from densha.view import Aspect, Banner, Mode                           # noqa: E402

MAGENTA = 0xF0F
ALL_LIT = CRUISING.replace(power_cut=1, gap_mask=0xFFFF, ats=1, overspeed=1, eb_armed=1, eb_dump=1,
                           frame_ctr=0x04)


def _settled(v, n=60):
    st = hud2.settle(v, n)
    return st._replace(rt=255) if v.mode == Mode.M_RESULT else st


def _face(v, st=None, base=None):
    """The face over a scene of one colour (MAGENTA), or over its own
    background (the sky strip, the black shelf) where base is None."""
    st = _settled(v) if st is None else st
    fs = hud2.frame_setup(v, st)
    out = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.int64)
    for y in range(C.V_ACTIVE):
        if base is None:
            hud_row = fs.calib or y < hud2.VISOR_ROWS or y >= hud2.SHELF_TOP
            b = hud2.background(y, fs) if hud_row else np.full(C.H_ACTIVE, MAGENTA, dtype=np.int64)
        else:
            b = hud2.background(y, fs) if fs.calib else np.full(C.H_ACTIVE, base, dtype=np.int64)
        out[y] = hud2.overlay(y, fs, b)
    return out, fs


def _text(run):
    return "".join(A.NAMES[c] for _, c in run.cells)


VIEWS = (
    CRUISING, STATION_STOP, PERFECT_STOP, ALL_LIT.replace(banner=Banner.BN_EMERGENCY),
    PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=1, frame_ctr=0x04),
    CRUISING.replace(mode=Mode.M_DEPART, wipe=200, banner=Banner.BN_READY_GO),
    CALIBRATION,
)


def declared():
    """Round 11's declared colours: round 9's palette, the slight ramps'
    rows, and the stated blends: half() of each (a 2-bit texel's one blend
    level), the dial's glass, the alarm bar's glass."""
    P = set(A.PALETTE) | set(A.PALETTE11)
    return P | {int(hud2.half(c)) for c in P}


@pytest.mark.parametrize("k", range(len(VIEWS)))
def test_every_hud_pixel_is_declared_or_a_stated_blend(k):
    """Over one flat scene colour every pixel off the dial is the scene, a
    declared colour, or half() of one; the alarm bar's glass is
    band_glass(scene)."""
    v = VIEWS[k]
    img, fs = _face(v, base=MAGENTA)
    P = declared() | {MAGENTA, int(hud2.band_glass(MAGENTA)), int(hud2.half(MAGENTA))}
    Y, X = np.mgrid[0:C.V_ACTIVE, 0:C.H_ACTIVE]
    dial = (2 * (X - A.GAUGE_CX) + 1) ** 2 + (2 * (Y - A.GAUGE_CY) + 1) ** 2 <= 4 * (A.R_BEZEL + 3) ** 2
    bad = set(int(c) for c in np.unique(img[~dial])) - P
    assert not bad, [hex(c) for c in sorted(bad)][:10]


def test_the_shelf_is_black_with_no_cards_or_keylines():
    """G: shelf rows are #000 wherever no instrument is drawn; no shape on
    the shelf holds a label (no card, no box round POWER, BRAKE, EMERGENCY);
    every shelf shape is a bar, a lamp, the EB plate or the dial."""
    v = CRUISING.replace(frame_ctr=0x04)
    fs = hud2.frame_setup(v, _settled(v))
    for y in range(hud2.SHELF_TOP, C.V_ACTIVE):
        assert not hud2.background(y, fs).any()
    labels = [hud2.vrun_box(r) for r in fs.runs if _text(r) in ("POWER", "BRAKE", "EMERGENCY")]
    assert len(labels) == 3
    for s in fs.shapes:
        if isinstance(s, hud2.Disc) or s.y1 <= hud2.SHELF_TOP:
            continue
        xl, xr = min(s.xl, s.xl + s.sl * (s.y1 - s.y0)) >> 4, (max(s.xr, s.xr + s.sr * (s.y1 - s.y0)) + 15) >> 4
        for b in labels:
            assert not (xl <= b[0] and b[2] <= xr and s.y0 <= b[1] and b[3] <= s.y1), (s, b)
        assert s.y0 >= 500 and (s.y1 <= hud2.METER_BOT + 2 or s.y0 >= hud2.LAMP_Y0), s
    img, _ = _face(v)
    shelf = img[hud2.SHELF_TOP:]
    # the empty shelf between the groups and under the type is black
    assert not shelf[:, 204:212].any() and not shelf[96:, :600].any()


def test_the_strip_is_the_sky_continued():
    """Rows 0 .. 79 outside HUD items are the sky layer's own formula run
    above VIEW_TOP (gradient clamped, clouds, dither), and nothing of the 3D
    frame is read there."""
    orig = sky.gradient

    def grad(y):
        t = y - G.VIEW_TOP
        return tuple(min(63, max(0, sky.TOP6[c] + (((sky.BOT6[c] - sky.TOP6[c]) * t * sky.GRAD_K) >> sky.GRAD_SHIFT)))
                     for c in range(3))
    for heading in (0, 37, 300):
        sky.gradient = grad
        try:
            want = [sky.row(y, heading) for y in range(hud2.VISOR_ROWS)]
        finally:
            sky.gradient = orig
        for y in range(hud2.VISOR_ROWS):
            assert np.array_equal(hud2.sky_strip_row(y, heading), want[y]), (heading, y)
    v = CRUISING
    fs = hud2.frame_setup(v, _settled(v))
    for y in range(0, hud2.VISOR_ROWS, 7):
        bg = hud2.background(y, fs, 0)
        out = hud2.overlay(y, fs, bg)
        bare = hud2.overlay(y, fs, np.full(C.H_ACTIVE, MAGENTA, dtype=np.int64)) == MAGENTA
        assert np.array_equal(out[bare], bg[bare]) and bare.sum() > 200


@pytest.mark.slow
def test_the_strip_reads_nothing_of_the_3d_frame():
    buf = engine.render_view(CRUISING)[1]
    a = hud2.compose(buf, CRUISING, G.LOOK_DEFAULT)
    rng = np.random.RandomState(3)
    buf.colour[:] = rng.randint(0, 4096, np.asarray(buf.colour).shape)
    b = hud2.compose(buf, CRUISING, G.LOOK_DEFAULT)
    assert np.array_equal(a[:hud2.VISOR_ROWS], b[:hud2.VISOR_ROWS])


def _rel_lum(c):
    lin = []
    for sh in (8, 4, 0):
        v = ((c >> sh) & 15) / 15.0
        lin.append(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


UNLIT_LEGEND_MAX = 0.11         # relative luminance of an unlit legend (0x750 is 0.104, 0x900 0.068)
LIT_JUMP_MIN = 4.0              # lit glass against unlit glass, contrast ratio (red 4.7, amber 9.0)


def test_each_lamp_reads_off_unlit_and_jumps_when_lit():
    """R115: same box lit and unlit; unlit: dead glass in a 2 px frame of
    the dim colour, the legend that dim colour (below UNLIT_LEGEND_MAX, well
    under the labels' 0x9BD); lit: solid bright glass, a 4 px top band, a
    black legend, LIT_JUMP_MIN or more over the dead glass."""
    off, _ = _face(CRUISING.replace(frame_ctr=0x04))
    on, _ = _face(ALL_LIT)
    y0, y1 = hud2.LAMP_Y0, hud2.LAMP_Y1
    assert len(hud2.LAMP_BOXES) == 6
    for label, flag, lit, bl, x0, x1 in hud2.LAMP_BOXES:
        a, b = off[y0:y1, x0:x1], on[y0:y1, x0:x1]
        assert set(int(c) for c in np.unique(a)) == {lit[4], lit[5]}, label
        assert (a[0] == lit[5]).all() and (a[:, 1] == lit[5]).all() and (a[2, 2:-2] == lit[4]).any()
        assert set(int(c) for c in np.unique(b)) == {lit[0], lit[1], 0x000}, label
        assert (b[:4] != lit[0]).all() and (b[4:, 0] == lit[0]).all()
        for img in (off, on):                                        # nothing outside the box
            assert not img[y0 - 1, x0:x1].any() and not img[y1, x0:x1].any()
        assert _rel_lum(lit[5]) <= UNLIT_LEGEND_MAX < _rel_lum(hud2.C_LABEL) / 4
        assert (_rel_lum(lit[0]) + 0.05) / (_rel_lum(lit[4]) + 0.05) >= LIT_JUMP_MIN
    assert (A.LAMP_AMBER[4], A.LAMP_AMBER[5], A.LAMP_RED[4], A.LAMP_RED[5]) == (0x320, 0x750, 0x300, 0x900)
    assert (A.LAMP_AMBER[0], A.LAMP_RED[0]) == (0xFB0, 0xF11)


def test_the_eb_plate_reads_off_unlit():
    """R115: unlit, dead red glass in a 2 px dim red frame with a dim red
    legend, inside the black edge; lit, the bright plate and a white legend."""
    x0, x1, y0 = hud2.EB_PLATE
    off, _ = _face(CRUISING.replace(frame_ctr=0x04))
    on, _ = _face(ALL_LIT)
    a = off[y0 + 4:hud2.METER_BOT - 4, x0 + 14:x1 - 4]
    assert set(int(c) for c in np.unique(a)) <= {A.LAMP_RED[4], A.LAMP_RED[5], 0x000}
    assert int((a == A.LAMP_RED[4]).sum()) > int((a == A.LAMP_RED[5]).sum())
    b = on[y0 + 4:hud2.METER_BOT - 4, x0 + 14:x1 - 4]
    assert {0xFFF, A.LAMP_RED[0]} <= set(int(c) for c in np.unique(b))
    for s in hud2.eb_plate(False) + hud2.eb_plate(True):
        assert s.sl == s.sr == -hud2.EB_LEAN


# ---- the strip and the shelf at their widest values
def _widest_items():
    """The drive items with the widest values: LIMIT 120 (the value field
    is two BCD digits; 120 is laid out as text to hold a margin), WEEHAWKEN,
    a 4-digit distance, +9:59.9, 999999, a 3-digit speed."""
    out = []
    for it in hud2.DRIVE_ITEMS:
        if any(isinstance(t, hud2.Dig) and t.field == "limit_bcd" for t in it.toks):
            it = it._replace(toks=(hud2.Txt("120"),))
        out.append(it)
    return out


# pos_mm past both pass points (R152), so the line reads NEXT / AT; the PASS caption is
# held by test_the_pass_caption_meets_nothing in the built mode
WIDE = CRUISING.replace(pos_mm=3_800_000, aspect=Aspect(1), leg=1, dist_bcd=0x9999, time_late=1, time_bcd=0x9599, score_bcd=0x999999,
                        speed_bcd=0x124, p_notch=6, b_notch=8, overspeed=1)


@pytest.fixture(params=[0, 1, 2, 3])
def next_mode(request, monkeypatch):
    """Each NEXT_MODE placement (R125) in turn; 0 is the built default."""
    monkeypatch.setattr(hud2, "NEXT_MODE", request.param)
    monkeypatch.setattr(hud2, "DRIVE_ITEMS", hud2._drive_items())
    return request.param


def test_widest_values_never_meet_or_leave_the_screen(next_mode):
    """No two items' boxes (outline and shadow included) overlap or touch;
    every strip item within rows 0 .. 79,
    every shelf item on the shelf; all on screen."""
    v = WIDE
    st = _settled(v)
    fs = hud2.frame_setup(v, st)
    d = hud2._derived(v, st)
    d.update(fig120=1, b_hot=1, lamp0=0, lamp1=1, lamp2=0)

    class _V(object):
        pass
    fr = _V()
    fr.view, fr.derived = v, d
    val = hud2._val_fn(fr, d)
    runs = hud2.vlay_out(_widest_items(), val, 1)
    texts = [_text(r) for r in runs]
    assert "120" in texts and "WEEHAWKEN" in texts and "9999" in texts and "+9:59.9" in texts and "999999" in texts
    assert "124" in texts
    boxes = [(_text(r), hud2.vrun_box(r)) for r in runs if r.y < hud2.VISOR_ROWS or r.y >= hud2.SHELF_TOP - 20]
    for i, (ta, a) in enumerate(boxes):
        assert a[0] >= 0 and a[2] <= C.H_ACTIVE and a[1] >= 0 and a[3] <= C.V_ACTIVE, (ta, a)
        assert a[3] <= hud2.VISOR_ROWS + hud2.NEXT_SPILL[next_mode] or a[1] >= hud2.SHELF_TOP - 20, (ta, a)
        for tb, b in boxes[i + 1:]:
            assert not (a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]), (ta, a, tb, b)


@pytest.mark.parametrize("k", range(len(VIEWS)))
def test_text_stays_on_screen_and_two_cells_at_most_under_a_pixel(k):
    v = VIEWS[k]
    fs = hud2.frame_setup(v, _settled(v))
    for run in fs.runs + fs.zruns:
        b = hud2.vrun_box(run)
        if run.clip is not None:
            continue
        assert 0 <= b[0] and b[2] <= C.H_ACTIVE and 0 <= b[1] and b[3] <= C.V_ACTIVE, (_text(run), b)
        f = A.VF[run.face]
        for r in range(f.rows):
            cover = np.zeros(C.H_ACTIVE + 64, dtype=np.int64)
            for x, c in run.cells:
                s = f.slots[c]
                if s < 0:
                    continue
                c0, c1 = f.ext[s][r]
                if c1 > c0:
                    cover[x + f.off[r] + c0:x + f.off[r] + c1] += 1
            assert cover.max() <= 2, (_text(run), r)


# ---- the dial
def test_the_dial_type():
    """The speed in white (round 9's red ramp over the limit), KM/H inside
    the rim, 0 and 120 just outside it in face Q (120 in the late red past
    the limit), the inner figures in face P (round 9's red past the limit);
    the needle (and its shadow) never reaches an inner figure."""
    def runs(v):
        fs = hud2.frame_setup(v, _settled(v))
        return fs, {(_text(r), r.face, r.y): r for r in fs.runs + fs.over}
    fs, rs = runs(CRUISING.replace(limit_bcd=0x95))
    speed = [r for (t, f, y), r in rs.items() if f == "H" and y > hud2.GY]
    assert len(speed) == 1 and set(int(c) for c in speed[0].fill) == {hud2.C_WHITE}
    fo, ro = runs(CRUISING.replace(overspeed=1, speed_bcd=0x105))
    sp = [r for (t, f, y), r in ro.items() if f == "H" and y > hud2.GY][0]
    assert set(int(c) for c in sp.fill) == set(int(c) for c in hud2.fill_table("H", "g_hot"))
    q = {t: r for (t, f, y), r in rs.items() if f == "Q"}
    assert set(q) == {"0", "120"}
    assert set(int(c) for c in q["120"].fill) == {hud2.C_LATE} and set(int(c) for c in q["0"].fill) == {hud2.C_WHITE}
    for t, r in q.items():
        b = hud2.vrun_box(r)
        cx, cy = (b[0] + b[2]) >> 1, (b[1] + b[3]) >> 1
        assert (cx - hud2.GX) ** 2 + (cy - hud2.GY) ** 2 > A.R_BEZEL ** 2, t
    # R148: the needle reaches the minor ticks, across the figures (was inside them, R80)
    assert A.R_NEEDLE == A.R_TICK_MINOR
    inner = [r for r in fs.runs if r.face == "P" and r.y > hud2.GY - 80 and r.y < hud2.GY + 40]
    assert sorted(_text(r) for r in inner) == ["100", "20", "40", "60", "80"]
    f = A.VF["P"]
    for r in inner:
        assert set(int(c) for c in r.fill) <= {hud2.C_WHITE, hud2.C_FIG_HOT}
        for x, c in r.cells:
            g = f.rom[f.slots[c]]
            for dy, dx in zip(*np.nonzero(g)):
                X = 2 * (x + f.off[dy] + dx - hud2.GX) + 1
                Y = 2 * (r.y - f.top + dy - hud2.GY) + 1
                assert X * X + Y * Y >= 4 * (A.R_FIG_IN - 2) ** 2, (_text(r), dx, dy)
    # the readout at GY + 12 is drawn over the needle (R120,
    # test_the_readout_is_drawn_over_the_needle); KM/H at GY - 30 is printing
    # on the face, and the needle passes over it
    assert [_text(r) for r in fs.over] == [_text(speed[0])]
    hot = [r for r in hud2.frame_setup(CRUISING.replace(limit_bcd=0x45), _settled(CRUISING)).runs
           if r.face == "P" and _text(r) == "100"]
    assert set(int(c) for c in hot[0].fill) == {hud2.C_FIG_HOT}


# ---- stamps
def _word(fs):
    return fs.banner[1] if fs.banner else None


def test_the_stamp_punches_in_flashes_and_holds():
    """R126: double height on the same centre for STAMP_SLAM frames (not the
    alarms), white on STAMP_FLASH, then held at its own height while the
    game sets the banner."""
    assert A.STAMP_SLAM == 2
    v = PERFECT_STOP.replace(banner=Banner.BN_GREAT)
    st = hud2.settle(v.replace(banner=Banner.BN_NONE), 4)
    seen = []
    for k in range(200):
        st = hud2.step(st, v)
        w = _word(hud2.frame_setup(v, st))
        assert w is not None and _text(w) == "GREAT STOP!" and w.face == "Z", k
        seen.append((w.vscale, set(int(c) for c in w.fill) == {0xFFF}))
        cap2 = 2 * w.y + A.VFACES["Z"].cap * w.vscale - 1
        assert abs(cap2 - 2 * hud2.STAMP_CY) <= 2, (k, w.y, w.vscale)
    assert seen[:3] == [(2, False), (2, False), (1, True)]
    assert set(seen[3:]) == {(1, False)}
    st = hud2.step(st, v.replace(banner=Banner.BN_NONE))
    assert hud2.frame_setup(v, st).banner is None
    a = ALL_LIT.replace(banner=Banner.BN_EMERGENCY)
    st = hud2.settle(a.replace(banner=Banner.BN_NONE), 4)
    for k in range(4):
        st = hud2.step(st, a)
        assert _word(hud2.frame_setup(a, st)).vscale == 1


def test_the_faces_carry_every_stamp_and_line():
    for b in Banner:
        if b != Banner.BN_NONE:
            assert all(A.VF["Z"].slots[A.CODES[c]] >= 0 for c in hud2.BANNER_TEXT[b] if c != " "), b
    lines = list(hud2.SUBTITLE.values()) + [hud2.PROMPT_NOBRAKE, "0123456789 CM SHORT OVER"]
    for t in lines:
        assert all(A.VF["T"].slots[A.CODES[c]] >= 0 for c in t if c != " "), t


def test_every_stamp_is_centred_with_clear_picture_above():
    """R124, R127: every stamp and its line centred on x 400 (no sideways
    shift); the word's cap centre on STAMP_CY (the result page between the
    strip and the panel, READY... GO! and CONTROLLER READY on their pages'
    place); while drawn, STRIP_CLEAR px or more below the strip's lowest
    item (NEXT_MODE 1's spill included; the punch-in too), the block ending
    above row 217, inside the 3D view."""
    for b in Banner:
        if b == Banner.BN_NONE:
            continue
        for v in (CRUISING.replace(banner=b, frame_ctr=0x04, dist_bcd=0x0150),
                  PERFECT_STOP.replace(banner=b, frame_ctr=0x04, dock=1, err_bcd=0x999),
                  PERFECT_STOP.replace(banner=b, mode=Mode.M_RESULT, frame_ctr=0x04)):
            st0 = hud2.settle(v.replace(banner=Banner.BN_NONE), 2)
            st = st0
            for k in range(6):
                st = hud2.step(st, v)
                fs = hud2.frame_setup(v, st)
                if fs.banner is None or fs.banner[1] is None:
                    continue
                strip = max(hud2.vrun_box(r)[3] for r in fs.runs if hud2.vrun_box(r)[1] < hud2.VISOR_ROWS)
                for r in [fs.banner[1]] + list(fs.banner[2]):
                    bx = hud2.vrun_box(r)
                    assert abs(((bx[0] + bx[2]) >> 1) - 400) <= 12, (b.name, _text(r), bx)   # lean, shadow
                    assert bx[3] <= hud2.SHELF_TOP and bx[0] >= 0 and bx[2] <= C.H_ACTIVE, (b.name, bx)
                    if b in hud2.ALARMS:
                        continue
                    if hud2.CLASS[b] != hud2.START:
                        assert bx[1] - strip >= STRIP_CLEAR, (b.name, k, bx, strip)
                        assert v.mode == Mode.M_RESULT or bx[3] <= 217, (b.name, k, bx)
                    if v.mode == Mode.M_RESULT and hud2.CLASS[b] == hud2.RESULT:
                        assert bx[3] < hud2.PANEL[2], (b.name, bx)
                w = fs.banner[1]
                if b not in hud2.ALARMS and hud2.CLASS[b] == hud2.WARN or (
                        hud2.CLASS[b] == hud2.RESULT and v.mode != Mode.M_RESULT):
                    assert abs(2 * w.y + A.VFACES["Z"].cap * w.vscale - 1 - 2 * hud2.STAMP_CY) <= 2


STRIP_CLEAR = 30                # measured: 52 px held (37 at punch-in height) under mode 1's caption and number


def test_the_stamp_and_its_line_and_the_result_line():
    v = CRUISING.replace(banner=Banner.BN_EMERGENCY, frame_ctr=0x04)
    fs = hud2.frame_setup(v, hud2.settle(v, 30))
    w, lines = fs.banner[1], fs.banner[2]
    assert w.face == "Z" and [r.face for r in lines] == ["T"] and lines[0].y == w.y + hud2.SUB_DY
    assert _text(lines[0]) == hud2.SUBTITLE[Banner.BN_EMERGENCY]
    off = v.replace(frame_ctr=0x00)
    fo = hud2.frame_setup(off, hud2.settle(off, 30))
    assert fo.banner[1] is not None and fo.banner[3][2] is False and fs.banner[3][2] is True
    g = PERFECT_STOP.replace(banner=Banner.BN_GREAT, err_bcd=0x072, err_over=0)
    fg = hud2.frame_setup(g, hud2.settle(g, 30))
    assert [_text(fg.banner[1])] + [_text(r) for r in fg.banner[2]] == ["GREAT STOP!", "72 CM SHORT"]
    assert hud2.STAMP_CY == 161 and hud2.SUB_DY == 52


def test_brake_zone_pops_up_and_is_gone():
    """R126 (1): BRAKE ZONE! and its line are drawn while bt < POP_FRAMES and
    dist_bcd >= 0x60 (60 m), and nothing of them otherwise (the bar-less
    warning has no band)."""
    assert hud2.POP_FRAMES == 120 and hud2.POP_MIN_BCD == 0x60
    for d in (0x0150, 0x0100, 0x0061, 0x0060, 0x0059, 0x0020, 0x0000):
        v = STATION_STOP.replace(banner=Banner.BN_BRAKE_ZONE, dist_bcd=d, frame_ctr=0x04)
        st = hud2.settle(v.replace(banner=Banner.BN_NONE), 2)
        for k in range(260):
            st = hud2.step(st, v)
            for blink in (0, 1):
                fs = hud2.frame_setup(v.replace(frame_ctr=0x04 if blink else 0), st)
                drawn = fs.banner is not None and (fs.banner[1] is not None or bool(fs.banner[2]))
                assert drawn == (st.bt < 120 and d >= 0x60), (hex(d), k, blink)
                if drawn:
                    assert fs.banner[1] is not None


def _near_views():
    """Every banner that can be up while the train is under 60 m from the
    stop (BANNER_RANGE), on both blink phases, every bt of its first frames
    and held."""
    for b in Banner:
        r = hud2.BANNER_RANGE.get(b)
        if b == Banner.BN_NONE or r is None or r[1] < -60000:
            continue
        # dist_bcd truncates (game.py: floor of mm / 1000), so 0x60 is 60.000 ..
        # 60.999 m out: the last reading at which BRAKE ZONE! still pops
        for d in (0x0059, 0x0030, 0x0010, 0x0000):
            v = STATION_STOP.replace(banner=b, dist_bcd=d)
            st = hud2.settle(v.replace(banner=Banner.BN_NONE), 2)
            for k in range(130):
                st = hud2.step(st, v)
                if k in (0, 1, 2, 3, 60, 119, 120, 129):
                    for blink in (0, 1):
                        yield b, d, k, hud2.frame_setup(v.replace(frame_ctr=0x04 if blink else 0), st)


# the stamps that may sit over the marker (R126): the train has stopped (the
# results), the game is over (TIME OVER), or an alarm holds (its bar ends
# above row 217, but the board rises above that inside about 30 m: reported)
FREE_NEAR = (Banner.BN_PERFECT, Banner.BN_GREAT, Banner.BN_LATE, Banner.BN_SHORT, Banner.BN_OVERRUN,
             Banner.BN_TIME_OVER, Banner.BN_EMERGENCY, Banner.BN_ATS)


def test_from_60_m_in_the_marker_and_the_sight_are_untouched():
    """R126 (2): at every place the marker can be from 60 m to the stop line,
    and on the stop sight, no stamp but the free ones (FREE_NEAR) draws."""
    sight = hud2.sight_box()
    for b, d, k, fs in _near_views():
        r = hud2.BANNER_RANGE[b]
        hulls = [h for (e0, e1), h in hud2.marker_hulls() if e0 >= max(-60000, r[0]) and e1 <= max(0, r[1])]
        if fs.banner is None:
            continue
        for r in ([fs.banner[1]] if fs.banner[1] else []) + list(fs.banner[2]):
            box = hud2.vrun_box(r)
            assert not hud2._overlap(box, sight), (b.name, k, box)
            if b in FREE_NEAR:
                continue
            for h in hulls:
                assert not hud2._overlap(box, h), (b.name, hex(d), k, box, h)


APPROACH_MM = (-150000, -100000, -60000, -20000, -5000, -500)


def test_brake_zone_never_touches_the_marker_or_the_sight_while_drawn():
    """R127: while BRAKE ZONE! is drawn (the pop, 150 m to 60 m out) its
    block, at punch-in and held height, every line it can carry, meets no
    place the marker can be in that range and not the stop sight."""
    b = Banner.BN_BRAKE_ZONE
    hulls = [h for (e0, e1), h in hud2.marker_hulls() if e1 >= -C.BRAKE_ZONE_MM and e0 <= -60000]
    sight = hud2.sight_box()
    for box in hud2.stamp_boxes(b):
        assert box[3] <= 217
        assert not hud2._overlap(box, sight)
        for h in hulls:
            assert not hud2._overlap(box, h), (box, h)


@pytest.mark.slow
@pytest.mark.parametrize("e", [-150000, -120000, -100000, -80000, -61000])
def test_the_marker_board_is_clear_of_brake_zone_while_it_pops(e):
    from test_s5c_hud import _marker_box
    stop = [pf.stop_line for pf in C.ROUTE if pf.stopping and pf.stop_line > 0][0]
    mb = _marker_box(STATION_STOP.replace(pos_mm=stop + e))
    if mb is None:
        return
    for box in hud2.stamp_boxes(Banner.BN_BRAKE_ZONE):
        assert not hud2._overlap(box, mb), (e, box, mb)


@pytest.mark.slow
@pytest.mark.parametrize("e", [-60000, -50000, -40000, -30000, -20000, -10000, -5000, -2000, 0])
def test_the_marker_board_is_clear_of_brake_zone_from_60_m(e):
    """The marker's own pixels from the 3D engine against every block that
    can draw there (BRAKE ZONE! cannot: its pop ends at 60 m)."""
    from test_s5c_hud import _marker_box
    stop = [pf.stop_line for pf in C.ROUTE if pf.stopping and pf.stop_line > 0][0]
    mb = _marker_box(STATION_STOP.replace(pos_mm=stop + e))
    if mb is None:
        return
    for b in Banner:
        if b == Banner.BN_NONE or b in FREE_NEAR or hud2.BANNER_RANGE.get(b) is None:
            continue
        if b == Banner.BN_BRAKE_ZONE and -e // 1000 < 60:
            continue
        r = hud2.BANNER_RANGE[b]
        if not (r[0] <= e <= r[1]):
            continue
        for box in hud2.stamp_boxes(b):
            assert not hud2._overlap(box, mb), (e, b.name, box, mb)


def test_the_alarm_bar_sits_below_the_strip_and_above_row_217():
    """R126, R127: the bar is full width round the word on the stamps' place,
    ends above row 217 and starts 40 px or more below the strip's lowest
    item."""
    v = ALL_LIT.replace(banner=Banner.BN_EMERGENCY)
    fs = hud2.frame_setup(v, hud2.settle(v, 30))
    strip = max(hud2.vrun_box(r)[3] for r in fs.runs if hud2.vrun_box(r)[1] < hud2.VISOR_ROWS)
    b0, b1 = fs.banner[3][:2]
    assert b1 <= 217 and b0 - strip >= 40, (b0, b1, strip)
    assert hud2.alarm_word_y() == hud2.stamp_y(Banner.BN_BRAKE_ZONE, Mode.M_RUN)


def _alarm_rows(blink):
    v = CRUISING.replace(banner=Banner.BN_EMERGENCY, frame_ctr=0x04 if blink else 0x00)
    fs = hud2.frame_setup(v, hud2.settle(v, 30))
    rng = np.random.RandomState(8)
    b0, b1 = hud2.alarm_band()
    base = rng.randint(0, 4096, (b1 - b0, C.H_ACTIVE)).astype(np.int64)
    out = np.stack([hud2.overlay(y, fs, base[y - b0]) for y in range(b0, b1)])
    free = np.ones(out.shape, dtype=bool)
    for r in [fs.banner[1]] + list(fs.banner[2]):
        bx = hud2.vrun_box(r)
        free[max(bx[1] - b0, 0):bx[3] - b0, bx[0]:bx[2]] = False
    return fs, out, base, free


def test_the_alarm_bar_flashes_between_two_hard_states_and_has_no_pattern():
    """R104 as G has it: 2 px black edges; the body solid red on the blink
    phase, band_glass(scene) off it; the word and its line hold in both."""
    h = A.BAND_EDGE_H
    assert hud2.alarm_band() == (131, 216)
    for blink, body in ((1, "red"), (0, "glass")):
        fs, out, base, free = _alarm_rows(blink)
        assert fs.banner[3][2] == bool(blink)
        for e in list(range(h)) + list(range(out.shape[0] - h, out.shape[0])):
            row = out[e][free[e]]
            assert set(int(c) for c in np.unique(row)) == {A.BAND_EDGE}, (blink, e)
        inner = free.copy()
        inner[:h] = inner[-h:] = False
        if body == "red":
            assert set(int(c) for c in np.unique(out[inner])) == {A.BAND_RED}
        else:
            assert np.array_equal(out[inner], hud2.band_glass(base[inner]))
        assert fs.banner[1] is not None and len(fs.banner[2]) == 1


# ---- the pages
def test_result_clock_and_its_start_line():
    """rt counts frames in M_RESULT; PRESS START appears only once BTNC is
    accepted (RESULT_HOLD frames, game.py), PLEASE WAIT until then."""
    v = PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=0, frame_ctr=0x04)
    st = hud2.settle(PERFECT_STOP, 10)
    seen = []
    for k in range(C.RESULT_HOLD + 2):
        st = hud2.step(st, v)
        t = [_text(r) for r in hud2.frame_setup(v, st).runs]
        seen.append(("PRESS START" in t, "PLEASE WAIT" in t))
    assert not any(s[0] for s in seen[:C.RESULT_HOLD - 1]) and seen[C.RESULT_HOLD - 1] == (True, False)
    assert any(s[1] for s in seen[:C.RESULT_HOLD - 1])


def test_the_pages_are_black_with_no_cards():
    """G's finish on the calibration, departure and result pages: black
    field (the calibration border excepted), no panel fill, the lamp
    language for the switches and the start lamp."""
    for v, ok in ((CALIBRATION, False), (CALIBRATION.replace(sw=0x03FE, frame_ctr=0x04), True)):
        img, fs = _face(v)
        b = C.CALIB_BORDER
        assert set(int(c) for c in np.unique(img[234:256, b:C.H_ACTIVE - b])) == {0x000}
        assert A.PANEL_FILL not in set(int(c) for c in np.unique(img))
        plate = set(int(c) for c in np.unique(img[534:576, 152:648]))
        want = {A.LAMP_AMBER[0], A.LAMP_AMBER[1], 0x000} if ok else {A.LAMP_AMBER[4], A.LAMP_AMBER[5]}
        assert plate == want, (ok, [hex(c) for c in plate])
        assert ("PRESS START TO PLAY" in [_text(r) for r in fs.runs]) == ok
    img, fs = _face(PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=1, frame_ctr=0x04))
    x0, x1, y0, y1 = hud2.PANEL
    assert set(int(c) for c in np.unique(img[y0 + 4:y1 - 4, x0 + 4:x0 + 9])) == {0x000}
    assert hud2.DOOR_BG == 0x000


# ---- the twin against the look render of G
VS_MEAN_MAX = 0.6               # mean |difference|, 4-bit levels, worst channel (measured 0.21 .. 0.46)
VS_FAR_MAX = 0.05               # share of pixels more than 3 levels apart (measured 2.0 .. 3.9 %)


@pytest.mark.slow
# "accelerating" left out from Stage 5d: it is a frame of the pilot's game, which now runs
# on P6 (R140), so its scene is no longer the one in the look render; "perfect_stop" from
# R151: the chevron board now stands at the stop line, beside the cab, not 9.2 m ahead
@pytest.mark.parametrize("name", ["cruising", "brake_zone", "emergency", "ats"])
def test_the_twin_draws_g(name):
    """The twin's frame against docs/s5c/look_r10G_<view>.png (the accepted
    look render, R117) within the stated tolerance. What differs and why:
    glyphs advance by whole px (the look by fractions), the 2-bit and 1-bit
    edges against full anti-aliasing; round 11c (R122) moved the strip's
    signal word, LIMIT, NEXT / station and distance and took the line-name
    plate off, so the strip's rows 0 .. 99 are left out of the comparison."""
    import os
    import sys
    from PIL import Image
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, os.path.join(here, "..", "tools"))
    import s5c_look as L
    views, sts = L.game()
    got = None
    for n, cap, v, st in L.moments(views, sts):
        if n == name:
            got = L.rgb8(L.frame(v, st)).astype(np.int64) // 17
    want = np.asarray(Image.open(os.path.join(here, "..", "docs", "s5c", "look_r10G_{}.png".format(name)))
                      .convert("RGB")).astype(np.int64) // 17
    # round 11d (R124 - R127) moved every stamp and the alarm bar from under
    # the strip to the view's upper middle: in views with a banner, rows up to
    # 230 (both places) are left out as well
    top = 230 if name in ("brake_zone", "emergency", "ats", "perfect_stop") else 100
    d = np.abs(got - want).max(-1)[top:]
    assert d.mean() <= VS_MEAN_MAX and (d > 3).mean() <= VS_FAR_MAX, (d.mean(), (d > 3).mean())


# ---- round 11b (R120): the pages' columns, the rank letter, the readout, no collisions
def _box(run):
    """A run's box, cut to its clip window; None when nothing of it shows."""
    b = hud2.vrun_box(run)
    if run.clip is not None:
        x0, x1, y0, y1 = run.clip
        b = (max(b[0], x0), max(b[1], y0), min(b[2], x1), min(b[3], y1))
        if b[0] >= b[2] or b[1] >= b[3]:
            return None
    return b


def _touch(a, b, gap=0):
    """True where the boxes overlap, touch, or come within gap px."""
    return a[0] <= b[2] + gap and b[0] <= a[2] + gap and a[1] <= b[3] + gap and b[1] <= a[3] + gap


def _no_collisions(fs, what):
    boxes = [(_text(r), _box(r)) for r in fs.runs + fs.over + fs.zruns]
    boxes = [(t, b) for t, b in boxes if b is not None]
    for i, (ta, a) in enumerate(boxes):
        for tb, b in boxes[i + 1:]:
            assert not _touch(a, b), (what, ta, a, tb, b)


RESULT_WIDE = PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=0, score_bcd=0x999999, time_late=1,
                                   time_bcd=0x9599, err_bcd=0x999, err_over=0, dock=1)


def _result(v, rt, blink):
    st = hud2.settle(PERFECT_STOP, 10)._replace(rt=rt)
    return hud2.frame_setup(v.replace(frame_ctr=0x04 if blink else 0x00), st)


def test_result_rows_are_a_label_column_and_a_value_column():
    """SCORE, TIME and STOP left-aligned in one column, their values
    right-aligned in another, each value on its label's row and at least
    RESULT_GAP px clear of it at the widest values (999999, +9:59.9,
    999 CM SHORT)."""
    fs = _result(RESULT_WIDE, 255, 1)
    x0, x1, y0, y1 = hud2.PANEL
    rs = {_text(r): r for r in fs.runs if hud2.vrun_box(r)[1] >= y0}
    rows = (("SCORE", "999999"), ("TIME", "+9:59.9"), ("STOP", "999 CM SHORT"))
    lefts, rights = set(), set()
    for lab, val in rows:
        a, b = hud2.vrun_box(rs[lab]), hud2.vrun_box(rs[val])
        assert a[2] + hud2.RESULT_GAP <= b[0], (lab, a, val, b)
        assert a[1] < b[3] and b[1] < a[3], (lab, a, val, b)               # the same row
        lefts.add(rs[lab].cells[0][0])
        rights.add(rs[val].cells[-1][0] + A.VF[rs[val].face].adv[rs[val].cells[-1][1]])
    assert len(lefts) == 1 and max(rights) - min(rights) <= A.VF["W"].gap + 2
    for r in fs.runs + fs.zruns:
        b = hud2.vrun_box(r)
        if b[3] <= y0 or b[1] >= hud2.SHELF_TOP or (b[0] >= hud2.GX - 110 and b[1] >= hud2.GY - 110):
            continue
        assert x0 <= b[0] and b[2] <= x1 and y0 <= b[1] and b[3] <= y1, (_text(r), b)


def test_the_rank_letter_is_the_stamp_face():
    """The rank letter is face Z's own glyph (A B C D E for ranks 0 .. 4) at
    2x, outline and shadow derived as the stamp's; white on the frame it
    lands; inside the panel and clear of every other text."""
    for rank in range(5):
        v = RESULT_WIDE.replace(rank=rank)
        seen = []
        for rt in range(len(A.RANK_SCALE) + 3):
            fs = _result(v, rt, 1)
            z = [r for r in fs.zruns if _text(r) in "ABCDE" and r.vscale == 2]
            seen.append(bool(z))
            if not z:
                continue
            r = z[0]
            assert _text(r) == "ABCDE"[rank] and r.face == "Z"
            white = set(int(c) for c in r.fill) == {0xFFF}
            assert white == (rt == A.RANK_FLASH), (rank, rt)
            _no_collisions(fs, ("rank", rank, rt))
        assert seen[-1] and not seen[0]


def test_the_rank_letter_is_drawn_at_2x():
    v = RESULT_WIDE.replace(rank=1)
    fs = _result(v, 255, 1)
    r = [r for r in fs.zruns if r.vscale == 2][0]
    b = hud2.vrun_box(r)
    f = A.VF["Z"]
    assert b[3] - b[1] >= 2 * f.spec.cap and b[2] - b[0] >= 2 * (A.v_width("Z", "B") - f.slant_px)
    img, _ = _face(v.replace(frame_ctr=0x04), st=hud2.settle(PERFECT_STOP, 10)._replace(rt=255))
    ink = img[b[1]:b[3], b[0]:b[2]]
    fills = set(int(c) for c in r.fill)
    assert (np.isin(ink, list(fills))).sum() > 1500 and (ink == 0).sum() > 300


CAL_GAP = 12


def test_the_calibration_rows_clear_their_lamps():
    """Each bank's row (label and switch text) ends CAL_GAP px or more
    before its OK / NG lamp, in both states."""
    for v in (CALIBRATION, CALIBRATION.replace(sw=0x03FE, frame_ctr=0x04)):
        fs = hud2.frame_setup(v, _settled(v))
        lamps = [s for s in fs.shapes if not isinstance(s, hud2.Disc) and s.y0 in (150, 198)]
        lx = min(s.xl >> 4 for s in lamps)
        for r in fs.runs:
            b = hud2.vrun_box(r)
            if b[1] < 236 and b[3] > 146:
                if _text(r) in ("OK", "NG"):
                    continue
                assert b[2] + CAL_GAP <= lx, (_text(r), b, lx)


def _page_views():
    out = []
    for dock in (0, 1):
        for rt in (A.RANK_FLASH, C.RESULT_HOLD - 2, 255):
            for blink in (0, 1):
                out.append(("result", dock, rt, blink, _result(RESULT_WIDE.replace(dock=dock), rt, blink)))
    for v in (CALIBRATION, CALIBRATION.replace(sw=0x03FE), CALIBRATION.replace(sw=0x0155)):
        for blink in (0, 1):
            w = v.replace(frame_ctr=0x04 if blink else 0x00)
            out.append(("calibration", v.sw, blink, w, hud2.frame_setup(w, _settled(w))))
    for wipe in (0, 40, 120, 200, 300, 2 * C.WIPE_CENTRE - 2):
        v = WIDE.replace(mode=Mode.M_DEPART, wipe=wipe, banner=Banner.BN_READY_GO, leg=1)
        out.append(("departure", wipe, v, hud2.frame_setup(v, _settled(v))))
    for b in Banner:
        # mode 3 (one baseline, not built) has no room for PASS CASTLE POINT (R152): its
        # cruising view is taken past the pass
        cr = CRUISING if hud2.NEXT_MODE != 3 else CRUISING.replace(pos_mm=1_400_000)
        for base in (cr, WIDE, PERFECT_STOP.replace(err_bcd=0x999, err_over=1)):
            for blink in (0, 1):
                v = base.replace(banner=b, frame_ctr=0x04 if blink else 0x00)
                out.append(("banner", b.name, blink, v, hud2.frame_setup(v, hud2.settle(v, 30))))
    return out


def test_no_two_text_items_meet_on_any_page_or_banner_view(next_mode):
    """Every page (result, calibration, departure at each stage of the
    doors) and every banner over the drive screen, at the widest values:
    no two text items' boxes (outline and shadow included, cut to their
    clip) overlap or touch."""
    for k in _page_views():
        _no_collisions(k[-1], k[:-1])


@pytest.mark.parametrize("leg", [0, 1])
def test_the_pass_caption_meets_nothing(leg):
    """R152: PASS CASTLE POINT / PASS ELYSIAN, at the widest values, in the built
    NEXT_MODE, under every drive-screen banner: no two text items touch."""
    base = WIDE.replace(leg=leg, pos_mm=500_000 if leg == 0 else 2_500_000)
    for b in Banner:
        if b in (Banner.BN_CONTROLLER_READY,):
            continue
        v = base.replace(banner=b, frame_ctr=0x04)
        fs = hud2.frame_setup(v, hud2.settle(v, 30))
        texts = [_text(r) for r in fs.runs + fs.over + fs.zruns]
        assert "PASS" in texts and hud2.PASSING[leg] in texts
        _no_collisions(fs, ("pass", leg, b.name))


def test_the_readout_is_drawn_over_the_needle(monkeypatch):
    """At every speed 0 .. 120 km/h the dial readout's pixels are the same
    with and without the needle: the figure stays whole."""
    for kmh in range(0, 121):
        bcd = int(str(kmh), 16)
        v = CRUISING.replace(speed_bcd=bcd, limit_bcd=0x99, frame_ctr=0x04)
        fs = hud2.frame_setup(v, hud2.settle(v, 200))
        ro = [r for r in fs.over if r.face == "H"]
        assert len(ro) == 1 and _text(ro[0]) == str(kmh)
        b = hud2.vrun_box(ro[0])
        f = A.VF["H"]
        for y in range(b[1], b[3]):
            k = y - (ro[0].y - f.top)
            code = hud2._vcells_row(f, hud2.VROMS["H"], ro[0].cells, k)
            base = hud2.background(y, fs)
            got = hud2.overlay(y, fs, base)
            with monkeypatch.context() as m:
                m.setattr(hud2, "needle_row", lambda y, g, out: out)
                want = hud2.overlay(y, fs, base)
            mine = code != 0
            assert np.array_equal(got[mine], want[mine]), (kmh, y)


# ---- round 11c (R122): the strip's signal block and the NEXT / distance pair
LENS_D = 18                     # the signal lens across its black ring (radius 9)


def _strip(v):
    fs = hud2.frame_setup(v, _settled(v))
    return fs, [r for r in fs.runs if hud2.vrun_box(r)[1] < hud2.VISOR_ROWS]


def _cap_mid2(run):
    """Twice the vertical centre of a run's cap (rows run.y .. run.y + cap - 1)."""
    return 2 * run.y + A.VFACES[run.face].cap - 1


WORDS = ("CLEAR", "SLOW TO 45", "STOP", "CURVE 95")     # R139, R140


@pytest.mark.parametrize("aspect", [0, 1, 2, 3])
def test_the_signal_and_its_word_are_one_instrument(aspect):
    """The aspect word right of the head on the head's centre line (within
    2 px), cap about the lens, gap at most one lens, in the aspect's colour;
    nothing else on that line before the NEXT / distance pair; LIMIT and its
    value on the line below, left-aligned with the head."""
    v = CRUISING.replace(aspect=Aspect(aspect), frame_ctr=0x04)
    fs, runs = _strip(v)
    word = [r for r in runs if _text(r) in WORDS]
    assert len(word) == 1 and _text(word[0]) == WORDS[aspect]
    w = word[0]
    x0, y0, x1, y1 = hud2.SIGNAL
    assert abs(_cap_mid2(w) - (y0 + y1)) <= 4
    assert abs(A.VFACES[w.face].cap - LENS_D) <= 4
    wb = hud2.vrun_box(w)
    assert x1 <= wb[0] <= x1 + LENS_D
    assert set(int(c) for c in w.fill) == {hud2.C_ASPECT[aspect]}
    lim = [r for r in runs if _text(r) == "LIMIT"][0]
    assert abs(hud2.vrun_box(lim)[0] - x0) <= 3 and lim.y > w.y + A.VFACES[w.face].cap
    pair_left = min(hud2.vrun_box(r)[0] for r in runs if _text(r) in ("NEXT", "AT", "PASS") + hud2.STATIONS + hud2.PASSING)
    for r in runs:
        if r is w:
            continue
        b = hud2.vrun_box(r)
        assert not (b[1] < wb[3] and wb[1] < b[3] and b[2] > x0 and b[0] < pair_left), (_text(r), b)


def test_the_line_plate_is_gone_from_the_strip():
    """R122: no line-name plate in any running view (the departure page
    still announces the line)."""
    for v in (CRUISING, STATION_STOP, PERFECT_STOP, WIDE):
        fs, runs = _strip(v)
        assert hud2.TRAIN not in [_text(r) for r in runs]
        for s in fs.shapes:
            if not isinstance(s, hud2.Disc) and s.y1 <= hud2.VISOR_ROWS:
                assert s.fill != ("solid", 0x0DF), s
    v = CRUISING.replace(mode=Mode.M_DEPART, wipe=200, banner=Banner.BN_READY_GO)
    assert hud2.TRAIN in [_text(r) for r in hud2.frame_setup(v, _settled(v)).runs]


PAIR_GAP = (12, 16)


def test_next_and_the_distance_read_as_a_pair(monkeypatch):
    """Mode 0 (11c), kept behind NEXT_MODE; mode 1 is the default (R127)."""
    assert hud2.NEXT_MODE == 1
    monkeypatch.setattr(hud2, "NEXT_MODE", 0)
    monkeypatch.setattr(hud2, "DRIVE_ITEMS", hud2._drive_items())
    """NEXT / AT and the station right-aligned on one column; the distance
    right-aligned on a fixed column (its digits never move as it counts
    down); 12 .. 16 px between the station block and the distance at the
    widest (WEEHAWKEN, 9999); the pair centred between the signal block and
    TIME / SCORE."""
    rights, dist_r = set(), set()
    for leg in (0, 1):
        for arrived in (0, 1):
            for d in (0x9999, 0x0120, 0x0005):
                v = WIDE.replace(leg=leg, dist_bcd=d)
                if arrived:
                    v = v.replace(mode=Mode.M_SCORE, speed_bcd=0)
                fs, runs = _strip(v)
                t = {_text(r): r for r in runs}
                st = t[("STEVENS", "WEEHAWKEN")[leg]]
                lab = [r for r in runs if _text(r) in ("NEXT", "AT")][0]
                end = lambda r: r.cells[-1][0] + A.VF[r.face].adv[r.cells[-1][1]]
                assert end(st) == end(lab)
                rights.add(end(st))
                dist = [r for r in runs if r.face == "H"][0]
                dist_r.add(end(dist))
                if leg == 1 and d == 0x9999:
                    gap = hud2.vrun_box(dist)[0] - max(hud2.vrun_box(st)[2], hud2.vrun_box(lab)[2])
                    assert PAIR_GAP[0] <= gap <= PAIR_GAP[1], gap
                    left = max(hud2.vrun_box(r)[2] for r in runs if _text(r) in ("CAUTION", "KM/H"))
                    right = min(hud2.vrun_box(r)[0] for r in runs if _text(r) in ("TIME", "SCORE"))
                    p0 = hud2.vrun_box(st)[0]
                    p1 = hud2.vrun_box(t["M"])[2]
                    assert abs((p0 - left) - (right - p1)) <= 8, (left, p0, p1, right)
    assert len(rights) == 1 and len(dist_r) == 1


def test_no_two_strip_items_meet_in_any_running_view(next_mode):
    for k in _page_views():
        if k[0] == "banner":
            fs = k[-1]
            boxes = [(_text(r), hud2.vrun_box(r)) for r in fs.runs if hud2.vrun_box(r)[1] < hud2.VISOR_ROWS]
            for i, (ta, a) in enumerate(boxes):
                assert a[3] <= hud2.VISOR_ROWS + hud2.NEXT_SPILL[next_mode], (ta, a)
                assert a[0] >= 0 and a[2] <= C.H_ACTIVE, (ta, a)


def test_the_next_modes_place_as_stated(next_mode):
    """R125: 1 and 2 one caption line (NEXT or AT, a space, the name; label
    colour then white, one baseline) centred over the distance's fixed field,
    above or below it; 3 one sentence on the distance's baseline, centred on
    400; the distance's right edge fixed in modes 0 .. 2."""
    ends = set()
    for leg in (0, 1):
        for d in (0x9999, 0x1900, 0x0008):
            for arrived in (0, 1):
                v = WIDE.replace(leg=leg, dist_bcd=d)
                v = v.replace(mode=Mode.M_SCORE, speed_bcd=0) if arrived else v
                fs, runs = _strip(v)
                lab = [r for r in runs if _text(r) in ("NEXT", "AT")][0]
                nm = [r for r in runs if _text(r) in hud2.STATIONS][0]
                dist = [r for r in runs if r.face == "H"][0]
                m = [r for r in runs if _text(r) == "M"][0]
                assert set(int(c) for c in lab.fill) == {hud2.C_LABEL}
                assert set(int(c) for c in nm.fill) == {hud2.C_WHITE}
                end = dist.cells[-1][0] + A.VF["H"].adv[dist.cells[-1][1]]
                ends.add(end)
                lb, nb, db, mb = (hud2.vrun_box(r) for r in (lab, nm, dist, m))
                if next_mode in (1, 2):
                    assert lab.y == nm.y
                    mid = (lb[0] + nb[2]) >> 1
                    assert abs(mid - hud2.NEXT_D_C) <= 2
                    assert (nb[3] <= db[1]) if next_mode == 1 else (db[3] <= nb[1])
                if next_mode == 3:
                    cap_bot = dist.y + A.VFACES["H"].cap
                    for r in (lab, nm, m):
                        assert r.y + A.VFACES["T"].cap == cap_bot
                    if d == 0x9999 and leg == 1:
                        assert abs(((lb[0] + mb[2]) >> 1) - 400) <= 4
    if next_mode != 3:
        assert len(ends) == 1


def test_the_no_brake_prompt_is_a_state_on_its_own_row():
    """R132: standing in the zone with the brake off, APPLY THE BRAKE TO STOP
    blinks on its own row under the stop sight at every distance and banner
    age, in and out of the pop, and never touches the sight or the shelf;
    moving, or braking, it is not drawn."""
    assert hud2.PROMPT_NOBRAKE_Y == 472
    sight = hud2.sight_box()
    for d in (0x0150, 0x0060, 0x0059, 0x0008, 0x0000):
        for kmh, notch in ((0x000, 0), (0x000, 3), (0x012, 0)):
            v = STATION_STOP.replace(banner=Banner.BN_BRAKE_ZONE, dist_bcd=d,
                                     speed_bcd=kmh, b_notch=notch)
            st = hud2.settle(v.replace(banner=Banner.BN_NONE), 2)
            for k in range(200):
                st = hud2.step(st, v)
                if k not in (0, 5, 60, 119, 120, 199):
                    continue
                for blink in (0, 1):
                    fs = hud2.frame_setup(v.replace(frame_ctr=0x04 if blink else 0), st)
                    lines = [r for r in (fs.banner[2] if fs.banner else [])
                             if _text(r) == hud2.PROMPT_NOBRAKE]
                    want = kmh == 0 and notch == 0 and blink == 1
                    assert bool(lines) == want, (hex(d), kmh, notch, k, blink)
                    for r in lines:
                        box = hud2.vrun_box(r)
                        assert not hud2._overlap(box, sight)
                        assert sight[3] < box[1] and box[3] <= hud2.GY
