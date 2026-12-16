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

Round 11 (R117 - R119) rebuilt the face as candidate G (tests of G's
type, colour, lamps, stamps and pages: tests/test_s5c_r11.py); the round 9
finish tests that no longer apply were retired (design.md section 21).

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
def _code_text(run):
    return "".join(A.NAMES[c] if len(A.NAMES[c]) == 1 else "{" + A.NAMES[c] + "}" for _, c in run.cells)


def _texts(fs):
    return [_code_text(r) for r in fs.runs]


# ------------------------------------------------------------------ type
def test_code_space():
    assert len(A.NAMES) <= 64


# ------------------------------------------------------------------ the flat rule (R93)
MAGENTA = 0xF0F                 # a scene colour no palette holds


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


# ------------------------------------------------------------------ banners
def test_a_new_banner_restarts_the_stamp():
    st = hud2.settle(STATION_STOP, 30)
    em = STATION_STOP.replace(banner=Banner.BN_EMERGENCY)
    st = hud2.step(st, em)
    assert st.ban == Banner.BN_EMERGENCY and st.bt == 0 and st.lt == 0
    st = hud2.step(st, PERFECT_STOP)
    assert st.ban == Banner.BN_PERFECT and st.bt == 0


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
    # it hugs the word and its line, its black edges clear of them
    b0, b1 = hud2.alarm_band()
    y = hud2.alarm_word_y()
    assert b0 + A.BAND_EDGE_H <= y and y + hud2.SUB_DY + A.VFACES["T"].cap <= b1 - A.BAND_EDGE_H
    assert A.BAND_EDGE_H == 2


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
    # EMERGENCY: the dump is SW1 down and SW0 up; the rest position releases it (R138)
    assert S[Banner.BN_EMERGENCY] == "SW1 UP, SW0 DOWN TO RELEASE"
    assert console.eb_dump(0b01) == 1 and console.eb_dump(0b10) == 0 and console.eb_dump(0b11) == 0
    # ATS: trips over the limit and releases once no longer overspeed
    assert S[Banner.BN_ATS] == "OVER THE LIMIT: RELEASES BELOW IT"
    # SHORT and OVERRUN: the tiers beyond the GREAT window on each side
    assert game.tier_of(-(C.TIER_GREAT_MM + 1)) == game.SHORT
    assert S[Banner.BN_SHORT] == "STOPPED SHORT OF THE MARKER"
    assert game.tier_of(C.TIER_LATE_MM + 1) == game.OVERRUN
    assert S[Banner.BN_OVERRUN] == "STOPPED PAST THE MARKER"
    # GREAT on both sides (R146), LATE beyond it on the over side (the err line is from view_t)
    assert game.tier_of(-(C.TIER_PERFECT_MM + 1)) == game.GREAT
    assert game.tier_of(C.TIER_PERFECT_MM + 1) == game.GREAT
    assert game.tier_of(C.TIER_GREAT_MM + 1) == game.LATE
    # the timed pass (R152): within PASS_TOL_BCD (1.0 s) of 0 for PTS_PASS
    assert S[Banner.BN_PASS_OK] == "PASSED ON 0.0: +1000" and C.PTS_PASS == 1000
    assert S[Banner.BN_PASS_MISS] == "PASS WITHIN 1 S OF 0.0" and C.PASS_TOL_BCD == 0x010
    # TIME OVER: LATE_MAX_TENTHS late
    assert C.LATE_MAX_TENTHS == 900 and S[Banner.BN_TIME_OVER] == "1:30.0 BEHIND THE TIMETABLE"
    # the prompt: a stand only counts with the brake on (game.py: stand = 0 if not brake_on)
    assert hud2.PROMPT_NOBRAKE == "APPLY THE BRAKE TO STOP"
    # STATION AHEAD: from YELLOW_AT_MM before the line, the 45 is advice until the zone (R139)
    assert S[Banner.BN_STATION_AHEAD] == "SLOW TO 45 KM/H" and C.LIMIT_YELLOW_KMH == 45
    assert set(S) == {Banner.BN_BRAKE_ZONE, Banner.BN_EMERGENCY, Banner.BN_ATS, Banner.BN_SHORT,
                      Banner.BN_OVERRUN, Banner.BN_PASS_OK, Banner.BN_PASS_MISS, Banner.BN_TIME_OVER,
                      Banner.BN_STATION_AHEAD, Banner.BN_PERFECT}
    # PERFECT: within 9 mm, the TV's 0 cm (R146)
    assert S[Banner.BN_PERFECT] == "ON THE MARK" and C.TIER_PERFECT_MM == 9


# ------------------------------------------------------------------ result, visor, doors
def test_the_visor_says_next_or_at():
    def label(v):
        fs = hud2.frame_setup(v, hud2.settle(v, 30))
        return [t for t in _texts(fs) if t in ("NEXT", "AT", "PASS")]
    assert label(CRUISING) == ["PASS"]                          # R152: 500 m, before CASTLE POINT
    assert label(CRUISING.replace(pos_mm=1_400_000)) == ["NEXT"]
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
    assert hud2.stamp_boxes(Banner.BN_CONTROLLER_READY, 0)[0][3] <= 338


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
    CALIBRATION.replace(sw=0x03FE, banner=Banner.BN_CONTROLLER_READY, frame_ctr=0x04),
)


def _settled(v):
    st = hud2.settle(v, 60)
    if v.mode == Mode.M_RESULT:
        st = st._replace(rt=255)
    return st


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
    """scanout.compose_0b still draws the Stage 0b face (the VHDL equals it); the
    new face differs from it in the HUD rows and nowhere in the view's middle."""
    buf = engine.render_view(CRUISING)[1]
    old = scanout.compose_0b(buf, CRUISING, LOOK)
    new = hud2.compose(buf, CRUISING, LOOK)
    assert int((old[:80] != new[:80]).sum()) > 1000
    mid = (slice(110, 380), slice(0, 600))
    assert int((old[mid] != new[mid]).sum()) == 0
