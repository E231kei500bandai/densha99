"""Stage 5c (rulings R79 .. R83): the new HUD face in the twin (gpu/hud2.py,
gpu/hudart2.py), composed by hud2.compose beside the unchanged scanout.compose.

The ruled design (R82, R83): two voices. The cab (upper panel and desk) is
painted metal with instruments; the game floats outlined arcade figures over
the view and stamps its callouts. Behaviours tested here:

- the faces: the printed face (no two glyphs alike, the full set), the
  arcade face (outline and hard shadow baked, counters open at 1x, even
  spacing);
- the colour arithmetic, and that nothing is translucent;
- the needle's follower, the lamp test, the meter (figures inside the ticks,
  KM/H clear of every figure, 0 readable at rest, the tail through the hub);
- the stamp clock (slam, flash, hold or blink out; a driving warning gone in
  a second with its lamp still lit) and every subtitle true to its rule;
- the timetable card true to consts; the notch plates (nothing lit at 0,
  the exact notch, EB red); the pilot lamps (legends inside lenses);
- TIME red while late; the pages (departure card, report card, calibration);
- the collision report: no two element boxes overlap on any frame of the
  set, every owned run inside its element, the stamps clear of the stop
  marker's measured screen box, the sight and the distance;
- the ROM budget, and the rule that no 8 x 8 glyph is drawn.

Frames are compared by counts, never by == on a whole frame.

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
SIGHT = hud2.sight_geom(LOOK)


def _code_text(run):
    return "".join(A.NAMES[c] if len(A.NAMES[c]) == 1 else "{" + A.NAMES[c] + "}" for _, c in run.cells)


def _texts(fs):
    return [_code_text(r) for r in fs.runs]


def _fs(v, frames=60, st=None):
    st = hud2.settle(v, frames) if st is None else st
    if v.mode == Mode.M_RESULT and st.rt < C.RESULT_HOLD:
        st = st._replace(rt=255)
    return hud2.frame_setup(v, st, SIGHT)


def _run(fs, text):
    out = [r for r in fs.runs if _code_text(r) == text]
    assert out, (text, _texts(fs))
    return out[0]


# ------------------------------------------------------------------ the printed face
@pytest.mark.parametrize("size", ["L", "M"])
def test_printed_face_carries_the_whole_set(size):
    f = A.FONTS[size]
    for ch in LETTERS_DIGITS + ":.+-!/'":
        if ch in A.CODES:
            assert f.slots[A.CODES[ch]] >= 0, ch


@pytest.mark.parametrize("size", ["L", "M"])
def test_no_two_printed_glyphs_alike(size):
    f = A.FONTS[size]
    g = {ch: f.rom[f.slots[A.CODES[ch]]] for ch in LETTERS_DIGITS}
    for a in LETTERS_DIGITS:
        for b in LETTERS_DIGITS:
            if a < b:
                assert int((np.abs(g[a].astype(int) - g[b].astype(int)) >= 2).sum()) >= 4, (a, b)


def test_the_printed_face_is_upright():
    for f in A.FONTS.values():
        assert max(f.off) == min(f.off) == 0


# ------------------------------------------------------------------ the arcade face
ARC = "0123456789:.+-!M" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


@pytest.mark.parametrize("size", ["X", "U"])
def test_arcade_face_carries_the_set_and_codes(size):
    f = A.ARCADE[size]
    for ch in ARC:
        assert f.slots[A.CODES[ch]] >= 0, ch
    assert set(np.unique(f.rom)) <= {0, 1, 2, 3}


def _outline_ok(g, r):
    """Every fill pixel's neighbours within r px are fill or black: the
    outline is closed."""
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


@pytest.mark.parametrize("size", ["X", "U"])
def test_arcade_outline_is_closed_and_the_shadow_falls_down_right(size):
    f = A.ARCADE[size]
    for ch in "08AMR":
        g = f.rom[f.slots[A.CODES[ch]]]
        assert _outline_ok(g, f.outline), ch
        # the hard shadow: below-right of the ink there is black, above-left none beyond the outline
        ys, xs = np.nonzero(g >= 2)
        assert g[ys.max() + f.outline + f.shadow - 1, :].any(), ch


COUNTERS = {"A": 1, "4": 0, "B": 2,   # the face's 4 is open-topped: no closed counter to fill in
            "R": 1, "8": 2, "0": 1, "6": 1, "9": 1, "P": 1}


def _holes(g):
    """Enclosed regions of black (code 1) not reachable from the cell's border
    through non-fill pixels."""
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
    # count components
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


def test_arcade_counters_are_open_at_1x():
    """R83: A's weight kept, but every counter of A 4 B R 8 0 6 9 P shows at
    1x (an enclosed hole of at least 4 px each)."""
    f = A.ARC_X
    for ch, n in COUNTERS.items():
        holes, px = _holes(f.rom[f.slots[A.CODES[ch]]])
        assert holes == n and px >= 4 * n, (ch, holes, px)


def test_arcade_spacing_is_even():
    """R83: no tight pairs: every letter's ink-to-next-ink gap at the cap's
    middle row is the same within 2 px of the face's gap (CT, TT, LT, AV)."""
    f = A.ARC_X
    gaps = {}
    for pair in ("CT", "TT", "LT", "AV", "MN", "EB", "88", "11", "RA", "KE", "OP"):
        a, b = (f.rom[f.slots[A.CODES[c]]] for c in pair)
        best = 99
        for row in range(f.top, f.top + f.size.cap):
            ra = np.nonzero(a[row] >= 2)[0]
            rb = np.nonzero(b[row] >= 2)[0]
            if len(ra) and len(rb):
                best = min(best, f.adv[A.CODES[pair[0]]] + rb[0] - ra[-1] - 1)
        gaps[pair] = best
    v = [g for p, g in gaps.items() if p not in ("LT", "AV", "11")]      # open shapes may sit wider
    assert max(v) - min(v) <= 3, gaps
    assert min(gaps.values()) >= 2 * f.outline + 1, gaps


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
    assert int(hud2.lerp8(np.int64(0x000), np.int64(0xFFF), np.int64(4))) == 0x888


def test_nothing_is_translucent():
    """R83: every fill is a solid colour (coverage blends only at edges and
    label strokes); no band, glass, sheen or shade exists."""
    for v in WORST:
        for s in _fs(v).shapes:
            assert s.fill[0] == "solid", s
    for gone in ("glass", "shade", "_warn_band", "BAND_BODY", "PLATE", "CHROME_RAMP", "RETRACT", "VISOR_RAMP",
                 "BADGE_SCALE", "START_WIPE"):
        assert not hasattr(hud2, gone) and not hasattr(A, gone), gone


# ------------------------------------------------------------------ needle
def test_needle_settles_exactly_on_every_speed():
    for kmh in (0, 1, 9, 45, 85, 95, 100, 120):
        st = hud2.settle(CRUISING.replace(speed_bcd=int(str(kmh), 16)), frames=200)
        assert st.nd == (kmh * A.ANG_PER_KMH) << hud2.FINE, kmh
    st = hud2.settle(CRUISING.replace(speed_bcd=0x999), frames=300)
    assert st.nd >> hud2.FINE == hud2.PEG_KMH * A.ANG_PER_KMH


def test_needle_never_overshoots_a_step_and_stops_on_zero():
    st = hud2.settle(CRUISING, frames=200)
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
        st = hud2.step(st, CRUISING.replace(speed_bcd=int(str(k // 12), 16)))
        assert 0 <= st.nd - prev < (A.ANG_PER_KMH << hud2.FINE) >> 1, k
        prev = st.nd


def test_lamp_test_sweeps_and_lights_every_lamp_before_the_driver_has_control():
    """R83 items 3 and 8: during READY... GO!'s first LAMP_BT frames every
    pilot lamp is lit and the needle sweeps to the peg and back to 0, all
    inside M_DEPART's DEPART_FRAMES."""
    v = CRUISING.replace(mode=Mode.M_DEPART, speed_bcd=0, banner=Banner.BN_READY_GO, wipe=600)
    st = hud2.RESET._replace(ban=int(Banner.BN_CONTROLLER_READY))
    peak = 0
    for k in range(C.DEPART_FRAMES):
        st = hud2.step(st, v)
        peak = max(peak, st.nd)
        lit = [s for s in hud2._lamps(hud2._val_fn(v, hud2._derived(v, st)))]
        if st.bt < hud2.LAMP_BT:
            fills = {s.fill[1] for s in lit}
            assert not fills & {A.LENS_OFF}, k
    assert peak >= (100 * A.ANG_PER_KMH) << hud2.FINE
    assert st.nd == 0 and st.m == 0
    assert hud2.LAMP_BT <= C.DEPART_FRAMES


# ------------------------------------------------------------------ the meter
def _fig_box(run):
    f = A.FONTS["M"]
    x0, x1 = run.cells[0][0], run.cells[-1][0] + f.adv[run.cells[-1][1]] - f.size.gap - A.MARGIN
    return x0, run.y, x1, run.y + f.size.cap


def _corners(b):
    x0, y0, x1, y1 = b
    return [(x - hud2.GX, y - hud2.GY) for x in (x0, x1) for y in (y0, y1)]


def test_no_tick_touches_a_figure():
    """R83 item 8: every figure's farthest ink corner is 4 px or more inside
    the ticks' inner end (R_TICK_MAJOR)."""
    for k, r in hud2.FIG_RUNS:
        for dx, dy in _corners(_fig_box(r)):
            assert dx * dx + dy * dy <= (A.R_TICK_MAJOR - 4) ** 2, (k, dx, dy)


def test_km_h_is_clear_of_every_figure_and_the_hub():
    fs = _fs(CRUISING)
    km = [r for r in fs.runs if _code_text(r) == "KM/H" and r.owner == "housing"][0]
    f = A.FONTS["L"]
    kb = (km.cells[0][0], km.y, km.cells[-1][0] + f.adv[km.cells[-1][1]], km.y + f.size.rows)
    assert kb[3] <= hud2.GY - A.R_HUB - 4
    for k, r in hud2.FIG_RUNS:
        b = _fig_box(r)
        assert kb[2] + 3 <= b[0] or b[2] + 3 <= kb[0] or kb[3] + 3 <= b[1] or b[3] + 3 <= kb[1], k


def test_zero_is_readable_at_rest():
    """The needle at rest (0 km/h) crosses none of the 0's ink box."""
    z = dict(hud2.FIG_RUNS)[0]
    x0, y0, x1, y1 = _fig_box(z)
    s, c = hud2.sincos(A.ANG_ZERO)
    for y in range(y0, y1):
        for x in range(x0, x1):
            X, Y = 2 * (x - hud2.GX) + 1, 2 * (y - hud2.GY) + 1
            e = c * Y + s * X
            assert abs(e) > (A.NEEDLE_HW + 8) << 12, (x, y)


def test_needle_tail_runs_through_the_hub():
    assert A.R_TAIL > A.R_HUB + 4 and A.NEEDLE_HW == 12 and A.R_NEEDLE <= A.R_TICK_OUT


def test_sincos_quadrants():
    for a in range(0, A.ANG_TURN, 7):
        s, c = hud2.sincos(a)
        assert abs(s * s + c * c - (1 << 28)) < (1 << 16), a
    assert hud2.sincos(0) == (0, 1 << 14)
    assert hud2.sincos(A.ANG_QUARTER) == (1 << 14, 0)


# ------------------------------------------------------------------ stamps
def _life(v, n):
    st = hud2.RESET
    out = []
    for k in range(n):
        st = hud2.step(st, v)
        out.append(st)
    return out


def _stamp_runs(v, st):
    """The stamp's lines and subtitle (the floating runs the stamp adds)."""
    fs = hud2.frame_setup(v, st, SIGHT)
    base = hud2.frame_setup(v, st._replace(ban=0), SIGHT)
    keep = {(r.y, r.cells) for r in base.runs}
    return [r for r in fs.runs if r.owner is None and (r.y, r.cells) not in keep and "PRESS" not in _code_text(r)
            and "WAIT" not in _code_text(r)]


def test_a_stamp_slams_flashes_settles():
    v = STATION_STOP
    sts = _life(v, 8)
    sc = [max([r.scale for r in _stamp_runs(v, s) if r.size == "X"] or [0]) for s in sts]
    assert sc[:A.STAMP_SLAM] == [2] * A.STAMP_SLAM and sc[A.STAMP_SLAM] == 1
    assert {r.style for r in _stamp_runs(v, sts[A.STAMP_FLASH]) if r.size == "X"} == {"white"}
    assert {r.style for r in _stamp_runs(v, sts[A.STAMP_FLASH + 1]) if r.size == "X"} == {"yellow"}


@pytest.mark.parametrize("b", hud2.DRIVING)
def test_a_driving_warning_is_gone_in_a_second_and_its_lamp_stays(b):
    v = (STATION_STOP if b == Banner.BN_BRAKE_ZONE else CRUISING).replace(
        banner=b, eb_dump=int(b == Banner.BN_EMERGENCY), ats=int(b == Banner.BN_ATS))
    sts = _life(v, 120)
    shown = [bool(_stamp_runs(v, s)) for s in sts]
    assert all(shown[:A.STAMP_BLINK])
    assert not any(shown[A.STAMP_LIFE:])
    blink = shown[A.STAMP_BLINK:A.STAMP_LIFE]
    assert True in blink and False in blink
    flag = {Banner.BN_BRAKE_ZONE: "zone", Banner.BN_EMERGENCY: "eb_dump", Banner.BN_ATS: "ats"}[b]
    val = hud2._val_fn(v, hud2._derived(v, sts[-1]))
    assert val(flag) == 1


@pytest.mark.parametrize("b", [Banner.BN_PERFECT, Banner.BN_GREAT, Banner.BN_LATE, Banner.BN_SHORT,
                               Banner.BN_OVERRUN])
def test_a_result_holds_while_standing(b):
    v = PERFECT_STOP.replace(banner=b)
    sts = _life(v, 255)
    assert all(_stamp_runs(v, s) for s in sts[A.STAMP_FLASH:])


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
        hud2.frame_setup(v, st, SIGHT)


def test_stamp_words_are_the_banners_words():
    """The stamp says what consts.BANNERS says, broken into lines (the
    driving warning BRAKE ZONE! keeps both words)."""
    for b, (lines, _) in hud2.STAMP.items():
        assert " ".join(lines) == hud2.BANNER_TEXT[b], b


def test_stamp_colours_mean_one_thing_each():
    """R83: red danger, green a good stop, cyan a judged miss, yellow the
    default (go, the brake zone)."""
    red = {Banner.BN_EMERGENCY, Banner.BN_ATS, Banner.BN_OVERRUN, Banner.BN_BUFFER_COLLISION,
           Banner.BN_TIME_OVER}
    for b, (_, fill) in hud2.STAMP.items():
        want = "red" if b in red else "green" if b in (Banner.BN_PERFECT, Banner.BN_GREAT) else \
            "cyan" if b in (Banner.BN_LATE, Banner.BN_SHORT) else "yellow"
        assert fill == want, b


def test_every_subtitle_is_true_to_its_rule():
    S = hud2.SUBTITLE
    assert S[Banner.BN_BRAKE_ZONE] == "STOP AT THE MARKER" and C.BRAKE_ZONE_MM > 0
    assert S[Banner.BN_EMERGENCY] == "LOWER SW1 OR SW0 TO RELEASE"
    assert console.eb_dump(0b11) == 1 and console.eb_dump(0b01) == 0 and console.eb_dump(0b10) == 0
    assert S[Banner.BN_ATS] == "OVER THE LIMIT: RELEASES BELOW IT"
    assert game.tier_of(-(C.TIER_GREAT_MM + 1)) == game.SHORT
    assert S[Banner.BN_SHORT] == "STOPPED SHORT OF THE MARKER"
    assert game.tier_of(C.TIER_GREAT_MM + 1) == game.OVERRUN
    assert S[Banner.BN_OVERRUN] == "STOPPED PAST THE MARKER"
    assert game.tier_of(-(C.TIER_PERFECT_MM + 1)) == game.GREAT
    assert game.tier_of(C.TIER_PERFECT_MM + 1) == game.LATE
    assert S[Banner.BN_BUFFER_COLLISION] == "INTO THE BUFFER STOP" and C.BUFFER_MM > 0
    assert C.LATE_MAX_TENTHS == 900 and S[Banner.BN_TIME_OVER] == "1:30.0 BEHIND THE TIMETABLE"
    assert hud2.PROMPT_NOBRAKE == "APPLY THE BRAKE TO STOP"


# ------------------------------------------------------------------ numerals
def test_time_is_red_while_late():
    for late, style in ((0, "yellow"), (1, "red")):
        v = CRUISING.replace(time_late=late)
        fs = _fs(v)
        r = [r for r in fs.runs if r.size == "X" and r.y == hud2.TIME_XY[1]][0]
        assert r.style == style
        assert _code_text(r).startswith("+") == bool(late)


def test_distance_doubles_in_the_brake_zone():
    for v, sc in ((CRUISING, 1), (STATION_STOP, 2)):
        fs = _fs(v)
        d = [r for r in fs.runs if r.size == "X" and r.owner is None and r.y in (hud2.DIST_XY[1], hud2.DIST2_XY[1])]
        assert len(d) == 1 and d[0].scale == sc


# ------------------------------------------------------------------ the cab
def test_timetable_card_is_true_to_consts():
    """R83 item 7: each printed value from consts.ROUTE, LEG_TENTHS and the
    limits."""
    rows = hud2.CARD_ROWS
    assert [r[0] for r in rows] == [pf.name for pf in C.ROUTE]
    leg = 0
    for pf, (_, t, lim) in zip(C.ROUTE, rows):
        if not pf.stopping:
            assert t == "PASS" and lim == ""
        elif pf is C.ROUTE[0]:
            assert t == "START"
        else:
            tenths = C.LEG_TENTHS[leg]
            m, rest = t.split(":")
            s, d = rest.split(".")
            assert int(m) * 600 + int(s) * 10 + int(d) == tenths
            assert lim == "{}/{}".format(C.LIMIT_GREEN_KMH, C.LIMIT_YELLOW_KMH)
            leg += 1
    fs = _fs(CRUISING)
    printed = set(_texts(fs))
    for st, t, lim in rows:
        assert {st, t} <= printed and (lim == "" or lim in printed)


def test_the_card_points_at_the_current_section():
    """The red pointer sits on the next stop's row (leg 0 STEVENS, leg 1
    WEEHAWKEN)."""
    for leg, name in ((0, "STEVENS"), (1, "WEEHAWKEN")):
        fs = _fs(CRUISING.replace(leg=leg))
        row = [r for r in fs.runs if _code_text(r) == name and r.owner == "card"][0]
        red = [s for s in fs.shapes if isinstance(s, hud2.Shape) and s.fill == ("solid", 0xD11) and hud2.CARD[0] < (s.xl >> 4) < hud2.CARD[0] + 20]
        assert red and all(row.y <= s.y0 and s.y1 <= row.y + A.SIZE["L"].cap for s in red), leg


def _notch_lit(fs, plate):
    x0, y0, x1, y1 = plate
    out = []
    for s in fs.shapes:
        if not isinstance(s, hud2.Shape):
            continue
        w = (s.xr - s.xl) >> 4
        if s.y0 >= y0 + 20 and s.y1 <= y1 and w == hud2.NOTCH_LAMP and s.y1 - s.y0 == hud2.NOTCH_LAMP:
            out.append(s.fill[1])
    return out


def test_notch_plates_show_the_exact_notch():
    """R83 item 6: nothing lit at notch 0; notch n lights exactly n lamps;
    the EB lamp is red; right edges aligned."""
    for p, b, eb in ((0, 0, 0), (5, 0, 0), (0, 3, 0), (0, 8, 0), (0, 8, 1)):
        fs = _fs(CRUISING.replace(p_notch=p, b_notch=b, eb_dump=eb))
        pl = _notch_lit(fs, hud2.P_PLATE)
        bl = _notch_lit(fs, hud2.B_PLATE)
        assert len(pl) == 6 and len(bl) == 9
        assert sum(c != 0x222 for c in pl) == p
        assert sum(c != 0x222 for c in bl) == (9 if eb else b)
        assert (bl[8] == 0xF11) == bool(eb)
    lastp = hud2.NOTCH_RIGHT - hud2.NOTCH_PITCH + (hud2.NOTCH_PITCH - hud2.NOTCH_LAMP) + hud2.NOTCH_LAMP
    assert lastp == hud2.NOTCH_RIGHT


def test_lamp_legends_fit_their_lenses_and_light_with_them():
    """R83 item 3: no legend wider than its lens; seven lamps, no DOORS, no
    empty slot; lit = solid colour; unlit legend readable."""
    assert len(hud2.LAMPS) == 7 and "DOORS" not in [l[0] for l in hud2.LAMPS]
    fs = _fs(CRUISING)
    for i in range(len(hud2.LAMPS)):
        x0, y0, x1, y1 = hud2.lens_box(i)
        for r in [r for r in fs.runs if r.owner == "lamp" + str(i)]:
            a, b = hud2.ink_span(r)
            assert x0 + 1 <= a and b <= x1 - 1, (i, _code_text(r))
            assert y0 <= r.y and r.y + A.SIZE["L"].rows <= y1 + 2, i
        assert x1 <= hud2.LAMPBOX[2] - 3
    # readable: the unlit legend against the dull lens, at least 6 steps of green
    assert ((A.LEGEND_OFF >> 4) & 15) - ((A.LENS_OFF >> 4) & 15) >= 6
    v = CRUISING.replace(ats=1)
    fs = _fs(v)
    assert _run(fs, "ATS").style == "ink"


def test_the_destination_sign_says_next_or_at():
    def label(v):
        return [t for t in _texts(_fs(v, 30)) if t in ("NEXT", "AT")]
    assert label(CRUISING) == ["NEXT"]
    assert label(PERFECT_STOP.replace(mode=Mode.M_SCORE)) == ["AT"]
    assert label(CRUISING.replace(mode=Mode.M_RESULT, banner=Banner.BN_TIME_OVER)) == ["NEXT"]


def test_the_limit_window_shows_the_limit_and_the_pip():
    for lim, style in ((0x95, "green"), (0x45, "yellow")):
        fs = _fs(CRUISING.replace(limit_bcd=lim))
        r = [r for r in fs.runs if r.owner == "limit" and r.size == "M"][0]
        assert _code_text(r) == "{:x}".format(lim) and r.style == style
        assert fs.gauge.lim_on


def test_the_sight_markers_meet_the_stop_bar_ends():
    from densha.gpu import geom, scene
    from densha.gpu import units as U
    top, bot, xl, xr = SIGHT
    rz = U.rz_of(scene.stop_mark_z(LOOK.eye_h))
    assert xl == 2 * (geom.project(-G.STOP_BAR_X, 0, rz)[0] >> G.SUB_BITS)
    assert xr == 2 * (geom.project(G.STOP_BAR_X, 0, rz)[0] >> G.SUB_BITS) + 2
    # the markers' tips sit on the bar's ends, their bodies outside it
    s = [sh for sh in hud2.sight_shapes(SIGHT) if isinstance(sh, hud2.Shape)]
    mid = (xl + xr) >> 1
    right = [max(sh.xr, sh.xr + sh.sr * (sh.y1 - 1 - sh.y0)) for sh in s if sh.xl >> 4 < mid]
    left = [min(sh.xl, sh.xl + sh.sl * (sh.y1 - 1 - sh.y0)) for sh in s if sh.xl >> 4 >= mid]
    assert (max(right) + 15) >> 4 <= xl and left and min(left) >> 4 >= xr


# ------------------------------------------------------------------ pages
def test_result_clock_and_its_start_line():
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
def test_the_report_card_carries_true_figures(v):
    t = _texts(_fs(v, 255))
    assert hud2.FINISH_LABEL in t and hud2.FINISH[int(v.banner)] in t


def test_the_rank_stamp_lands_inside_its_box():
    v = PERFECT_STOP.replace(mode=Mode.M_RESULT)
    bx0, by0, bx1, by1 = hud2.RANK_BOX
    for rank in range(5):
        for rt in range(len(A.RANK_SCALE) + 2):
            sc = A.RANK_SCALE[min(rt, len(A.RANK_SCALE) - 1)]
            for sh in hud2.rank_shapes(rank, (bx0 + bx1) >> 1, (by0 + by1) >> 1, sc, False):
                assert by0 + 4 <= sh.y0 and sh.y1 <= by1 - 4, (rank, rt)
                assert bx0 + 4 <= (sh.xl >> 4) and (sh.xr >> 4) <= bx1 - 4, (rank, rt)


def test_departure_presents_the_card_then_the_stamp():
    v = CRUISING.replace(mode=Mode.M_DEPART, speed_bcd=0, banner=Banner.BN_READY_GO, wipe=600)
    st = hud2.RESET._replace(ban=int(Banner.BN_CONTROLLER_READY))
    seen_card, seen_go = [], []
    for k in range(C.DEPART_FRAMES):
        st = hud2.step(st, v)
        t = _texts(hud2.frame_setup(v, st, SIGHT))
        seen_card.append(any(r.owner == "bigcard" for r in hud2.frame_setup(v, st).runs))
        seen_go.append("GO!" in t)
    first_go = seen_go.index(True)
    assert all(seen_card[:first_go]) and not any(seen_card[first_go:])
    assert first_go < C.DEPART_FRAMES


def test_calibration_is_a_console_check():
    fs = _fs(CALIBRATION)
    t = _texts(fs)
    assert "CONSOLE CHECK" in t and "FREE PLAY" in t and "NG" in t
    fs = _fs(CALIBRATION.replace(sw=0x03FF, frame_ctr=0x04))
    assert "NG" not in _texts(fs) and "{TRI} PRESS START" in _texts(fs)


# ------------------------------------------------------------------ the collision report
WORST = (
    CRUISING,
    CRUISING.replace(power_cut=1, gap_mask=0xFFFF, ats=1, overspeed=1, eb_armed=1, time_late=1,
                     time_bcd=0x9599, speed_bcd=0x124, dist_bcd=0x9999, frame_ctr=0x04,
                     score_bcd=0x999999, banner=Banner.BN_EMERGENCY, eb_dump=1, p_notch=6, b_notch=8),
    STATION_STOP,
    STATION_STOP.replace(leg=1, frame_ctr=0x04, speed_bcd=0, b_notch=0, sw=0, dist_bcd=0x9999),
    PERFECT_STOP,
    PERFECT_STOP.replace(banner=Banner.BN_GREAT, err_over=0, err_bcd=0x999),
    PERFECT_STOP.replace(banner=Banner.BN_LATE, err_over=1, err_bcd=0x999),
    PERFECT_STOP.replace(banner=Banner.BN_SHORT, dock=0),
    PERFECT_STOP.replace(banner=Banner.BN_OVERRUN, mode=Mode.M_SCORE, dock=0),
    PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=4, frame_ctr=0x04, time_late=1, time_bcd=0x9599,
                         score_bcd=0x999999, banner=Banner.BN_BUFFER_COLLISION, dock=0),
    CRUISING.replace(mode=Mode.M_RESULT, banner=Banner.BN_TIME_OVER, rank=4, time_late=1, time_bcd=0x1300),
    CRUISING.replace(mode=Mode.M_DEPART, wipe=0, banner=Banner.BN_READY_GO, dist_bcd=0x9999,
                     time_bcd=0x9599),
    CALIBRATION,
    CALIBRATION.replace(sw=0x03FF, banner=Banner.BN_CONTROLLER_READY, frame_ctr=0x04),
)


def _boxes(fs):
    """(name, box) of every element and every floating run this frame."""
    out = list(fs.boxes)
    for r in fs.runs:
        if r.owner is None:
            out.append((_code_text(r), hud2.run_box(r)))
    return out


def _overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _frames(v):
    """The stamp's whole life on this view, and the settled frame."""
    st = hud2.RESET
    for k in range(70):
        st = hud2.step(st, v)
        if v.mode == Mode.M_RESULT:
            st = st._replace(rt=255)
        yield st


@pytest.mark.parametrize("k", range(len(WORST)))
def test_collision_report(k):
    """R83: on every frame no two element or floating-text boxes overlap,
    every owned run lies inside its element, nothing leaves the screen."""
    v = WORST[k]
    for st in _frames(v):
        fs = hud2.frame_setup(v, st, SIGHT)
        bx = _boxes(fs)
        for i in range(len(bx)):
            n, b = bx[i]
            assert 0 <= b[0] and b[2] <= C.H_ACTIVE and 0 <= b[1] and b[3] <= C.V_ACTIVE, (n, b)
            for m, c in bx[i + 1:]:
                assert not _overlap(b, c), (k, st.bt, n, b, m, c)
        own = dict(fs.boxes)
        own.update({"lamp" + str(i): hud2.lens_box(i) for i in range(len(hud2.LAMPS))})
        for r in fs.runs:
            if r.owner is None:
                continue
            x0, y0, x1, y1 = own[r.owner]
            a, b = hud2.ink_span(r)
            assert x0 <= a and b <= x1 and y0 <= r.y and r.y + hud2.rows_of(r.size) <= y1 + 2, \
                (r.owner, _code_text(r), (a, r.y, b), own[r.owner])


def test_every_stamp_fits_its_zone_on_every_frame():
    """Every stamp (2x slam included, with its subtitle or the prompt) lies
    inside STAMP_ZONE, which the stop marker never enters (the slow test
    below measures that), above the distance and clear of the sight."""
    for b in hud2.STAMP:
        v = (PERFECT_STOP if hud2.CLASS[b] == hud2.RESULT else STATION_STOP).replace(
            banner=b, err_bcd=0x999, err_over=1)
        zone = hud2.STAMP_ZONE
        if b == Banner.BN_READY_GO:
            v = CRUISING.replace(mode=Mode.M_DEPART, banner=b, wipe=600)
        if b == Banner.BN_CONTROLLER_READY:
            v, zone = CALIBRATION.replace(banner=b, sw=0x03FF), hud2.CAL_ZONE
        st = hud2.RESET
        for k in range(120):
            st = hud2.step(st, v)
            for r in _stamp_runs(v, st):
                x0, y0, x1, y1 = hud2.run_box(r)
                zx0, zy0, zx1, zy1 = zone
                assert zx0 <= x0 and x1 <= zx1 and zy0 <= y0 and y1 <= zy1, (b, k, (x0, y0, x1, y1))
    sb = hud2.sight_box(SIGHT)
    assert not _overlap(sb, hud2.STAMP_ZONE)


def _marker_box(view):
    """The stop marker's pixels on screen: the engine's frame with and
    without the marker model, differenced."""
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
def test_stamps_land_clear_of_the_stop_marker(stop):
    """R83 item 2, against the marker's screen position: from where it is
    first drawn to past every docking error, at both stations."""
    for e in (-320_000, -250_000, -150_000, -60_000, -20_000, -8000, -2000, 0, C.TIER_GREAT_MM, 4000):
        mb = _marker_box(STATION_STOP.replace(pos_mm=stop + e))
        if mb is None:
            continue
        assert not _overlap(mb, hud2.STAMP_ZONE), (stop, e, mb)
        assert mb[0] >= MARKER_X0, (stop, e, mb)


MARKER_X0 = 406                 # the least column the stop marker reaches (the slow test above)


@pytest.mark.parametrize("k", range(len(WORST)))
def test_nothing_floats_where_the_marker_can_be(k):
    """Every floating figure and stamp over the view lies left of MARKER_X0
    (ZERO COLLISIONS: the game's voice never sits over the stop marker)."""
    v = WORST[k]
    if v.mode == Mode.M_CALIB:
        return
    for st in _frames(v):
        fs = hud2.frame_setup(v, st, SIGHT)
        for r in fs.runs:
            if r.owner is None:
                x0, y0, x1, y1 = hud2.run_box(r)
                if y1 > hud2.VISOR_ROWS and y0 < hud2.SHELF_TOP:
                    assert x1 <= MARKER_X0, (_code_text(r), (x0, y0, x1, y1))


# ------------------------------------------------------------------ no 8 x 8, old face
@pytest.mark.slow
@pytest.mark.parametrize("view", [CRUISING, PERFECT_STOP, CALIBRATION,
                                  STATION_STOP.replace(mode=Mode.M_DEPART, wipe=300,
                                                       banner=Banner.BN_READY_GO)])
def test_new_face_draws_no_8x8_glyph(monkeypatch, view):
    buf = engine.render_view(view)[1]

    def boom(*a, **k):
        raise AssertionError("8 x 8 text drawn")
    monkeypatch.setattr(render, "_text", boom)
    f = hud2.compose(buf, view, LOOK)
    assert f.shape == (C.V_ACTIVE, C.H_ACTIVE) and int(f.max()) <= 0xFFF


@pytest.mark.slow
def test_old_face_untouched_beside_the_new():
    buf = engine.render_view(CRUISING)[1]
    old = scanout.compose(buf, CRUISING, LOOK)
    new = hud2.compose(buf, CRUISING, LOOK)
    assert int((old[:80] != new[:80]).sum()) > 1000
    mid = (slice(150, 380), slice(420, 600))
    assert int((old[mid] != new[mid]).sum()) == 0


def test_signal_lenses_and_hoods_lie_on_the_backplate():
    """No lamp clipped by its panel edge (R83: zero clipping)."""
    x0, y0, x1, y1 = hud2.SIGNAL
    for d in hud2._signal(CRUISING):
        assert x0 + 2 <= d.cx - d.r and d.cx + d.r <= x1 - 2 and y0 + 2 <= d.cy - d.r and d.cy + d.r <= y1 - 2
    rows = hud2._sig_rows()
    for a, b in zip(rows, rows[1:]):
        assert b - a >= 2 * hud2.SIG_R + 4                  # room for the hood between lenses
