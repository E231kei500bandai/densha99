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
    assert f.size.shadow == 1 and max(f.size.shadow_a8) <= 3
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
def test_banner_entry_and_exit_take_their_frames():
    none = STATION_STOP.replace(banner=Banner.BN_NONE)
    st = hud2.settle(none, 4)
    seen = []
    for k in range(len(A.BAND_OPEN) + 2):
        st = hud2.step(st, STATION_STOP)
        fs = hud2.frame_setup(STATION_STOP, st)
        seen.append(fs.banner[1][1] - fs.banner[1][0])
    assert seen[0] == 0 and seen[len(A.BAND_OPEN) - 1] == hud2.WARN_H
    assert seen == sorted(seen)
    hs = []
    for k in range(A.EXIT_FRAMES + 2):
        st = hud2.step(st, none)
        fs = hud2.frame_setup(none, st)
        hs.append(0 if fs.banner is None else fs.banner[1][1] - fs.banner[1][0])
    assert hs[0] < hud2.WARN_H and hs[-1] == 0 and hs == sorted(hs, reverse=True)
    assert st == hud2.State(st.m, st.nd, 0, 0, 0, 0)


def test_stripes_run_while_the_band_opens():
    """R80 item 5: the stripes move every entry frame, faster than the text."""
    st = hud2.settle(STATION_STOP.replace(banner=Banner.BN_NONE), 4)
    offs = []
    for k in range(8):
        st = hud2.step(st, STATION_STOP)
        offs.append(hud2.frame_setup(STATION_STOP, st).banner[1][5])
    assert all(b > a for a, b in zip(offs, offs[1:]))


def test_same_class_change_keeps_the_band_open():
    st = hud2.settle(STATION_STOP, 30)
    em = STATION_STOP.replace(banner=Banner.BN_EMERGENCY)
    st = hud2.step(st, em)
    assert st.ban == Banner.BN_EMERGENCY and st.lt == 0 and st.bt == hud2.SWAP_BT
    fs = hud2.frame_setup(em, st)
    assert fs.banner[1][1] - fs.banner[1][0] == hud2.WARN_H


def test_class_change_exits_then_enters():
    st = hud2.settle(STATION_STOP, 30)
    st = hud2.step(st, PERFECT_STOP)
    assert st.ban == Banner.BN_BRAKE_ZONE and st.lt == 1
    for _ in range(A.EXIT_FRAMES):
        st = hud2.step(st, PERFECT_STOP)
    assert st.ban == Banner.BN_PERFECT and st.bt == 0 and st.lt == 0


def test_the_badge_itself_grows():
    """R80 item 6: every entry frame's badge is a hexagon (its points are
    45 degrees), never a clipped rectangle; the subtitle plate is wider than
    its text."""
    st = hud2.settle(PERFECT_STOP.replace(banner=Banner.BN_NONE), 4)
    v = PERFECT_STOP.replace(banner=Banner.BN_SHORT, dock=0)
    for k in range(10):
        st = hud2.step(st, v)
        fs = hud2.frame_setup(v, st)
        for sh in fs.banner[1][0]:
            assert abs(sh.sl) == 16 and abs(sh.sr) == 16
    sub = [r for r in fs.runs if _code_text(r) == hud2.SUBTITLE[Banner.BN_SHORT]][0]
    f = A.FONTS["M"]
    x0 = sub.cells[0][0]
    x1 = sub.cells[-1][0] + f.adv[sub.cells[-1][1]]
    plate = fs.banner[1][1]
    px0 = min(s.xl for s in plate) >> 4
    px1 = max(s.xr for s in plate) >> 4
    assert px0 + 8 <= x0 and x1 + 8 <= px1, (px0, x0, x1, px1)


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
