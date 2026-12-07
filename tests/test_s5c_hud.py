"""Stage 5c (rulings R79, R80): the new HUD face in the twin (gpu/hud2.py,
gpu/hudart2.py), composed by hud2.compose beside the unchanged scanout.compose.

Behaviours: the typeface (a pixel belongs to one cell, no two glyphs of a
size alike, the full set in every size, a smooth lean), the colour
arithmetic (exact ends, no carries), the needle's follower (settles exactly,
never overshoots a step, the start sweep over before the driver has
control, the needle clear of the figures), the banner clock (entry, exit,
same-class swap), every subtitle true to its game rule, the result clock and
its start line, the terminus label, the departure card on the doors, the
calibration page, the layout (no two cells of a size overlap on any row), the
ROM budget, and the rule that no 8 x 8 glyph is drawn. Frames are compared by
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
# the least number of pixels (coverage codes differing by 2 or more, glyphs
# aligned at their cells) in which any two letters or digits of a size differ:
# at least one whole bar of the size (E against F); measured on the round-3
# face and held (R80 item 1, R81 item 6)
MIN_DIFF = {"L": 4, "M": 14, "D": 33}
# the pairs the round-2 critique still found weak (R81 item 6), held apart by more
NAMED = ("8B", "80", "0O", "OQ", "D0")
NAMED_DIFF = {"L": 7, "M": 24, "D": 48}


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
    f = A.FONTS[size]
    assert f.rom.min() >= 0 and f.rom.max() <= 3
    h = f.rom[f.slots[A.CODES["H"]]]
    rows = np.nonzero(h.any(axis=1))[0]
    assert rows[0] == 0 and rows[-1] == f.size.cap - 1, (size, rows[0], rows[-1])
    # stems are on the pixel grid: the H's stems are whole pixels (code 3 or 0)
    assert set(np.unique(h[2:f.size.cap - 2])) <= {0, 3}
    # the shear: an integer offset falling by at most one a row, a phase in eighths
    d = np.diff(np.asarray(f.off))
    assert ((d == 0) | (d == -1)).all()
    assert all(0 <= p <= 7 for p in f.ph)
    assert set(np.unique(f.rom)) == {0, 1, 2, 3}


@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_no_two_letters_or_digits_alike(size):
    """R80 item 1: every pair of letters and digits differs in at least
    MIN_DIFF pixels; the pairs the round-1 critique named are among them."""
    f = A.FONTS[size]
    worst = None
    for i, a in enumerate(LETTERS_DIGITS):
        for b in LETTERS_DIGITS[i + 1:]:
            d = np.abs(f.rom[f.slots[A.CODES[a]]] - f.rom[f.slots[A.CODES[b]]])
            n = int((d >= 2).sum())
            if worst is None or n < worst[0]:
                worst = (n, a + b)
    assert worst[0] >= MIN_DIFF[size], worst


@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_the_weak_pairs_are_apart(size):
    f = A.FONTS[size]
    for a, b in NAMED:
        d = np.abs(f.rom[f.slots[A.CODES[a]]] - f.rom[f.slots[A.CODES[b]]])
        assert int((d >= 2).sum()) >= NAMED_DIFF[size], (size, a, b)


@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_the_face_is_condensed(size):
    """R81 item 7: a letter's ink is about 0.55 of the cap height (0.50 ..
    0.62 on average over the ordinary-width letters), and letter spacing is
    cut by about a third from round 2's 4, 5 and 6 px."""
    f = A.FONTS[size]
    ws = []
    for ch in "ABCDEFGHJKLNPRSTUVXYZ":
        cols = np.nonzero(f.rom[f.slots[A.CODES[ch]]].any(axis=0))[0]
        ws.append(cols[-1] - cols[0] + 1)
    ratio = float(np.mean(ws)) / f.size.cap
    assert 0.50 <= ratio <= 0.62, (size, ratio)
    spacing = A.MARGIN + f.size.gap
    assert spacing <= {"L": 3, "M": 3, "D": 4}[size]


def test_digits_are_tabular_and_zero_is_narrower_than_o():
    for size in ("L", "M", "D"):
        f = A.FONTS[size]
        assert len({f.adv[A.CODES[d]] for d in "0123456789"}) == 1
        ink = [int(np.nonzero(f.rom[f.slots[A.CODES[c]]].any(axis=0))[0][-1]) for c in "0O"]
        assert ink[0] < ink[1], (size, ink)


def _stem_centres(size):
    """Alpha-weighted centre of an I's stem on each row, rendered by text_row."""
    it = hud2.item(size, 100, 10, "I")
    runs = hud2.lay_out([it], lambda _: 0, 1)
    f = A.FONTS[size]
    out = []
    for r in range(2, f.size.cap - 2):
        row = hud2.text_row(10 + r, runs, size, np.zeros(C.H_ACTIVE, dtype=np.int64))
        a = (row >> 8) & 15
        w = a[90:140].astype(float)
        out.append(float((w * np.arange(90, 140)).sum() / w.sum()))
    return out


@pytest.mark.parametrize("size", ["M", "D"])
def test_the_lean_is_smooth(size):
    """R80 item 3: a stem leans by 1/8 px a row, never a 1 px stair: the
    centre moves between 1/16 and 3/16 px from row to row."""
    c = _stem_centres(size)
    d = np.diff(np.asarray(c))
    assert int(((-d < 0.0625) | (-d > 0.1875)).sum()) == 0, np.round(d, 3)


def test_the_small_shadow_is_light_and_down_right():
    f = A.FONTS["L"]
    # 1-px strokes from round 3: a half-strength shadow one px off cannot fill a counter
    assert f.size.shadow == 1 and max(f.size.shadow_a8) <= 4 and f.size.stem == 1
    for n in ("M", "D"):
        assert A.FONTS[n].size.shadow == 2 and max(A.FONTS[n].size.shadow_a8) >= 5


def test_small_and_white_faces_are_flat():
    """R80 item 3: no visible ramp steps where the ramp has no room."""
    for name in A.STYLE_NAMES:
        for size in ("L", "M"):
            cap = A.FONTS[size].size.cap
            assert len(set(A.STYLES[name][size][:cap])) == 1, (name, size)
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


# ------------------------------------------------------------------ colour
def test_lerp_ends_are_exact():
    v = np.arange(4096, dtype=np.int64)
    assert np.array_equal(hud2.lerp8(v, 0x5A3, 0), v)
    assert int((hud2.lerp8(v, 0x5A3, 8) != 0x5A3).sum()) == 0
    m = hud2.lerp8(np.int64(0x000), np.int64(0xFFF), np.int64(4))
    assert int(m) == 0x888


@pytest.mark.parametrize("level,tint", [(1, 0x013), (2, 0x001), (2, 0x012), (2, 0x013), (3, 0x013),
                                        (3, 0x012), (3, 0x400), (3, 0x800), (3, 0x101)])
def test_glass_never_carries(level, tint):
    v = np.arange(4096, dtype=np.int64)
    g = hud2.glass(v, level, tint)
    for sh in (8, 4, 0):
        keep = (v >> sh) & 15
        got = (g >> sh) & 15
        assert int((got > keep + ((tint >> sh) & 15)).sum()) == 0
    assert int(g.max()) <= 0xFFF


def test_warning_body_never_carries():
    """The band body: scene / 8 plus the class's ramp plus the pulse."""
    v = np.arange(4096, dtype=np.int64)
    for ramp in A.BAND_BODY.values():
        for t in ramp:
            for pulse in (0, 0x200):
                g = ((v >> 3) & 0x111) + t + pulse
                for sh in (8, 4, 0):
                    assert int((((g >> sh) & 15) < ((t + pulse) >> sh & 15)).sum()) == 0
                assert int(g.max()) <= 0xFFF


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


def test_the_needle_reaches_the_tick_ring_with_a_counterweight():
    """R81 item 1: a long tapered needle whose tip reaches into the tick
    ring, and a tail behind the hub."""
    assert A.R_TICK_MAJOR - 2 <= A.R_NEEDLE <= A.R_TICK_OUT
    assert A.R_TAIL >= 12 and A.TAIL_HW > 0


def _ink(run):
    """Screen pixels of a run's glyph ink (code 2 or 3), with the lean."""
    f = A.FONTS[run.size]
    out = []
    for x, code in run.cells:
        g = f.rom[f.slots[code]]
        for dy in range(f.size.cap):
            for dx in range(min(f.adv[code], f.size.cell)):
                if g[dy, dx] >= 2:
                    out.append((x + dx + f.off[dy], run.y + dy))
    return out


def test_the_needle_at_rest_leaves_the_zero_readable():
    """R81 item 1: at 0 km/h neither the needle nor its shadow touches the
    0 figure's ink."""
    fs = hud2.frame_setup(CRUISING.replace(speed_bcd=0), hud2.RESET)
    zero = [r for k, r in hud2.FIG_RUNS if k == 0][0]
    rows = {}
    for x, y in _ink(zero):
        if y not in rows:
            rows[y] = hud2.needle_row(y, fs.gauge, np.full(C.H_ACTIVE, 0x777, dtype=np.int64))
        assert int(rows[y][x]) == 0x777, (x, y)


def test_the_dial_face_is_opaque():
    """R81 item 2: nothing of the picture shows inside the bezel."""
    g = hud2.frame_setup(CRUISING, hud2.settle(CRUISING, 10)).gauge
    lim = 4 * (A.R_FACE - 1) ** 2
    for y in range(hud2.GY - A.R_FACE, hud2.GY + A.R_FACE):
        a = hud2.gauge_row(y, g, np.zeros(C.H_ACTIVE, dtype=np.int64))
        b = hud2.gauge_row(y, g, np.full(C.H_ACTIVE, 0xFFF, dtype=np.int64))
        Y = 2 * (y - hud2.GY) + 1
        X = 2 * (hud2.COLS - hud2.GX) + 1
        inside = X * X + Y * Y < lim
        assert int((a[inside] != b[inside]).sum()) == 0, y


def _zone_px(ovr, lim=0x45):
    v = CRUISING.replace(limit_bcd=lim, overspeed=ovr)
    g = hud2.frame_setup(v, hud2.settle(v, 10)).gauge
    s, c = hud2.sincos(A.ANG_ZERO - 100 * A.ANG_PER_KMH + A.ANG_TURN)
    r = (A.R_ZONE_IN + A.R_ZONE_OUT) / 2.0
    x = int(round(hud2.GX + c * r / (1 << 14) - 0.5))
    y = int(round(hud2.GY - s * r / (1 << 14) - 0.5))
    return int(hud2.gauge_row(y, g, np.zeros(C.H_ACTIVE, dtype=np.int64))[x])


def test_figures_are_white_and_the_zone_is_bright_only_when_overspeed():
    """R81 item 4: figures always white, ticks one colour, the zone a thin
    dark arc that is bright only while overspeed."""
    v = CRUISING.replace(limit_bcd=0x45)
    fs = hud2.frame_setup(v, hud2.settle(v, 10))
    figs = {_code_text(r) for k, r in hud2.FIG_RUNS}
    assert all(r.style == "white" for r in fs.runs if _code_text(r) in figs and r.size == "L")
    dark, hot = _zone_px(0), _zone_px(1)
    assert (dark >> 8) <= 10 and (dark >> 8) > ((dark >> 4) & 15), hex(dark)
    assert (hot >> 8) >= 13 and (hot >> 8) > ((hot >> 4) & 15) + 4, hex(hot)
    assert A.R_ZONE_OUT - A.R_ZONE_IN <= 4
    # a tick looks the same with and without a limit
    x, y = A.GAUGE_CX + 53, A.GAUGE_CY + 53
    rows = []
    for lim in (0x45, 0x000):
        vv = CRUISING.replace(limit_bcd=lim)
        g = hud2.frame_setup(vv, hud2.settle(vv, 10)).gauge
        rows.append(hud2.gauge_row(y, g, np.zeros(C.H_ACTIVE, dtype=np.int64))[x - 2:x + 2])
    assert int((rows[0] != rows[1]).sum()) == 0


def test_the_start_sweep_is_a_lamp_test():
    """R81 item 5: while the needle sweeps, the readout shows dashes and
    every annunciator tile is lit; all settle before the driver has control."""
    v = CRUISING.replace(mode=Mode.M_DEPART, speed_bcd=0, banner=Banner.BN_READY_GO, wipe=600,
                         power_cut=0, ats=0, overspeed=0, eb_armed=0, gap_mask=0)
    st = hud2.RESET._replace(ban=int(Banner.BN_CONTROLLER_READY))
    labels = {t[3] for t in hud2.TILES}
    for k in range(C.DEPART_FRAMES):
        st = hud2.step(st, v.replace(frame_ctr=k & 0xFF))
        fs = hud2.frame_setup(v.replace(frame_ctr=k & 0xFF), st)
        lit = {_code_text(r) for r in fs.runs if r.style == "ink"} & labels
        if 2 <= k < 30:
            assert "---" in _texts(fs) and lit == labels, k
    assert st.bt >= hud2.LAMP_BT
    assert "---" not in _texts(fs) and not lit and "0" in _texts(fs)


def test_readout_and_unit_sit_where_the_needle_never_passes():
    """Every corner of the digital speed and KM/H lies in the dial's bottom
    gap (below both end rays, which the needle never enters) or beyond the
    needle's reach."""
    fs = hud2.frame_setup(CRUISING.replace(speed_bcd=0x120), hud2.settle(CRUISING, 10))
    for r in fs.runs:
        t = _code_text(r)
        if (t, r.size) not in (("120", "D"), ("KM/H", "L")) or r.y < hud2.GY:
            continue
        f = A.FONTS[r.size]
        x0 = r.cells[0][0] + min(f.off)
        x1 = r.cells[-1][0] + f.adv[r.cells[-1][1]] + max(f.off)
        tail = A.R_TAIL + max(A.NEEDLE_SHADOW) + 2
        for X in (x0 - hud2.GX, x1 - hud2.GX):
            for Y in (r.y - hud2.GY, r.y + f.size.cap - hud2.GY):
                assert abs(X) < Y and X * X + Y * Y > tail * tail, (t, X, Y)


def test_the_readout_has_clear_air_from_0_and_120():
    """R81 item 3: three digits of the readout keep 4 px or more from the
    0 and 120 figures, and the 0 figure is wholly above the readout's top."""
    fs = hud2.frame_setup(CRUISING.replace(speed_bcd=0x101), hud2.settle(CRUISING, 10))
    ro = [r for r in fs.runs if _code_text(r) == "101" and r.size == "D"][0]
    f = A.FONTS["D"]
    rx0 = ro.cells[0][0] + min(f.off)
    rx1 = ro.cells[-1][0] + f.adv[ro.cells[-1][1]] + max(f.off)
    for k, run in hud2.FIG_RUNS:
        if k not in (0, 120):
            continue
        for x, y in _ink(run):
            assert x < rx0 - 4 or x > rx1 + 4 or y < ro.y - 2, (k, x, y)


# ------------------------------------------------------------------ banners
def test_class_change_exits_then_enters():
    st = hud2.settle(STATION_STOP, 30)
    st = hud2.step(st, PERFECT_STOP)
    assert st.ban == Banner.BN_BRAKE_ZONE and st.lt == 1
    for _ in range(A.EXIT_FRAMES):
        st = hud2.step(st, PERFECT_STOP)
    assert st.ban == Banner.BN_PERFECT and st.bt == 0 and st.lt == 0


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


def test_press_start_shows_the_whole_time_start_is_accepted():
    """R81 item 16: never blinked off while BTNC is accepted."""
    v = PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=0)
    st = hud2.settle(PERFECT_STOP, 10)
    for k in range(C.RESULT_HOLD + 40):
        st = hud2.step(st, v.replace(frame_ctr=k & 0xFF))
        if st.rt >= C.RESULT_HOLD:
            assert "{TRI} PRESS START" in _texts(hud2.frame_setup(v.replace(frame_ctr=k & 0xFF), st)), k


@pytest.mark.parametrize("v", [
    PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=0, dock=0, err_bcd=0),
    CRUISING.replace(mode=Mode.M_RESULT, banner=Banner.BN_TIME_OVER, rank=4, dock=0, err_bcd=0),
    PERFECT_STOP.replace(mode=Mode.M_RESULT, banner=Banner.BN_BUFFER_COLLISION, rank=4, dock=0)])
def test_every_result_row_carries_a_true_figure(v):
    """R81 item 16: the third row is the way the run ended, from view.banner
    (in M_RESULT the stop error is not judged: game.py sets dock 0)."""
    fs = hud2.frame_setup(v, hud2.settle(v, 255)._replace(rt=255))
    t = _texts(fs)
    assert hud2.FINISH_LABEL in t
    assert hud2.FINISH[int(v.banner)] in t


def test_the_rank_face_is_a_smooth_ramp():
    """R81 item 16: no hard switch down the letter (adjacent rows differ by
    at most one step a channel)."""
    for face in A.RANK_FACE.values():
        for a, b in zip(face, face[1:]):
            for sh in (8, 4, 0):
                assert abs(((a >> sh) & 15) - ((b >> sh) & 15)) <= 1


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


def _span(run):
    f = A.FONTS[run.size]
    return run.cells[0][0], run.cells[-1][0] + f.adv[run.cells[-1][1]] - f.size.gap - A.MARGIN


def test_notch_zero_is_dim_and_armed_is_lit_whenever_armed():
    """R81 item 13: P0 and B0 are dim; ARMED is lit at every blink phase
    while view.eb_armed (SW1 xor SW0)."""
    def style(fs, t):
        return [r.style for r in fs.runs if _code_text(r) == t][0]
    v = CRUISING.replace(p_notch=0, b_notch=0)
    fs = hud2.frame_setup(v, hud2.settle(v, 10))
    assert style(fs, "P0") == "dim" and style(fs, "B0") == "dim"
    v = CRUISING.replace(p_notch=3, b_notch=2)
    fs = hud2.frame_setup(v, hud2.settle(v, 10))
    assert style(fs, "P3") == "green" and style(fs, "B2") == "amber"
    for fc in range(16):
        v = CRUISING.replace(eb_armed=1, frame_ctr=fc)
        assert style(hud2.frame_setup(v, hud2.settle(v, 10)), "ARMED") == "ink", fc
    assert console.eb_dump(0b11) == 1


def test_the_sight_brackets_meet_the_stop_bar_ends():
    """R81 item 14: the brackets' inner columns are the bar's end columns
    at its stop depth (the bar reads as the reticle's crossbar)."""
    from densha.gpu import geom, scene
    from densha.gpu import units as U
    top, bot, xl, xr = hud2.sight_geom(LOOK)
    rz = U.rz_of(scene.stop_mark_z(LOOK.eye_h))
    assert xl == 2 * (geom.project(-G.STOP_BAR_X, 0, rz)[0] >> G.SUB_BITS)
    assert xr == 2 * (geom.project(G.STOP_BAR_X, 0, rz)[0] >> G.SUB_BITS) + 2
    far, near, _, _ = scene.sight(LOOK.eye_h)
    assert (top, bot) == (G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1)


def test_departure_card_carries_only_true_values_on_whole_lines():
    """R81 item 15: the clock still loading and the distance the visor
    shows are not on the card; a card line is drawn whole or not at all."""
    for wipe in range(0, 600, 20):
        v = CRUISING.replace(mode=Mode.M_DEPART, wipe=wipe, banner=Banner.BN_READY_GO)
        fs = hud2.frame_setup(v, hud2.settle(v, 3))
        card = [r for r in fs.runs if r.clip is not None and r.clip[2] > 0]
        texts = {_code_text(r) for r in card}
        assert not texts & {"TIME ALLOWED", "DISTANCE"}
        for r in card:
            f = A.FONTS[r.size]
            assert r.clip[2] <= r.y and r.y + f.size.rows + f.size.shadow <= r.clip[3], (wipe, r)


def test_departure_card_rides_on_the_doors():
    """R80 item 9: the card's runs are clipped to the doors, never to the
    opening; nothing of it remains once the doors are open."""
    for wipe in (0, 60, 200, 400):
        v = CRUISING.replace(mode=Mode.M_DEPART, wipe=wipe, banner=Banner.BN_READY_GO)
        fs = hud2.frame_setup(v, hud2.settle(v, 3))
        lo, hi = hud2.doors(v)
        card = [r for r in fs.runs if r.clip is not None and r.clip[2] > 0]
        if wipe == 0:
            assert {"NEXT STOP", "STEVENS"} <= {_code_text(r) for r in card}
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
    # and the start band (CONTROLLER READY) clears the receptor panel
    assert hud2.START_YC + (hud2.START_H >> 1) <= 336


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
    for size in ("L", "M", "D"):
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
