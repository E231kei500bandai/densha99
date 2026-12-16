"""Stage 0 M4: the text engine (font, fields, line buffer), the driving HUD,
banners, shelf tags (C8), the stop sight (R25) and platform colours (R26)."""
import numpy as np
import pytest

from densha import consts as C
from densha import render, tables
from densha.fixtures import CRUISING, STATION_STOP, PERFECT_STOP
from densha.view import Banner, Mode

T = tables
SCREENS = [("drive", T.SCREEN_DRIVE)]
STOP1 = C.ROUTE[2]


@pytest.fixture(scope="module", params=sorted(tables.CAMERAS))
def p(request):
    return tables.CAMERAS[request.param]


def text_at(v, y):
    """The decoded line buffer for screen row y, or None if no text line crosses it."""
    return render.line_text(y, render.frame_setup(v))


# ------------------------------------------------------------------- font
def test_hex_digits_are_their_own_codes():
    for n, ch in enumerate("0123456789ABCDEF"):
        assert T.CODES[ch] == n


def test_glyphs_leave_row_7_and_column_7_blank():
    for rows in T.FONT:
        assert rows[7] == 0
        assert all(r & 1 == 0 for r in rows)


def test_shadow_covers_ink_and_stays_in_cell():
    for ink, out in zip(T.FONT, T.FONT_OUT):
        for a, b in zip(ink, out):
            assert a & ~b == 0 and 0 <= b <= 0xFF


def test_font_fits_the_code_width():
    assert len(T.FONT) <= 1 << C.GLYPH_CODE_BITS


# ----------------------------------------------------------------- layout
def _all_lines():
    lines = list(T.SCREEN_DRIVE)
    return lines + [b for b in T.BANNER_LINES if b is not None]


def test_one_text_line_per_row():
    for screen in (T.SCREEN_DRIVE,):
        lines = list(screen) + [T.BANNER_LINES[1]]
        spans = sorted((l.y0, l.y0 + (8 << l.scale)) for l in lines)
        for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
            assert a1 <= b0


def test_drive_lines_stay_in_their_bands():
    for l in T.SCREEN_DRIVE:
        y1 = l.y0 + (8 << l.scale) - 1
        in_visor = l.y0 >= 0 and y1 <= C.VISOR_BOT - C.VISOR_BORDER_ROWS
        in_shelf = l.y0 >= C.SHELF_TOP + C.SHELF_BORDER_ROWS and y1 <= C.SHELF_BOT
        assert in_visor or in_shelf, l.y0
    for b in T.BANNER_LINES[1:]:
        assert C.VIEW_TOP <= b.y0 and b.y0 + (8 << b.scale) - 1 < C.HORIZON_Y


def test_fields_fit_and_never_overlap():
    for l in _all_lines():
        used = set()
        for f in l.fields:
            cells = set(range(f.col, f.col + len(f.cells)))
            assert max(cells) < l.ncells <= C.LINEBUF_CELLS
            assert not (cells & used)
            used |= cells


def test_banner_strings_fit_and_centre():
    for b, line in zip(C.BANNERS[1:], T.BANNER_LINES[1:]):
        assert len(b.text) <= line.ncells
        f = line.fields[0]
        left = f.col
        right = line.ncells - (f.col + len(f.cells))
        assert abs(left - right) <= 1


# ---------------------------------------------------------------- the HUD
def test_visor_and_shelf_read_correctly():
    v = CRUISING
    assert text_at(v, 14).startswith(" ") and "CURVE" in text_at(v, 14)     # on curve 0 (R140)
    assert "STEVENS EXPRESS" in text_at(v, 14)
    assert " 1:32.4" in text_at(v, 14)
    l2 = text_at(v, 42)
    assert "NEXT STEVENS" in l2 and "001250" in l2
    s1 = text_at(v, 506)
    assert "P5" in s1 and "B0" in s1 and "LIMIT  95" in s1        # three digits (R140)
    s2 = text_at(v, 524)
    assert "1900M" in s2 and " 85 KM/H" in s2


def test_bcd_digit_above_9_shows_its_hex_glyph():
    assert "A5F KM/H" in text_at(CRUISING.replace(speed_bcd=0xA5F), 524)


def test_leading_zeros_blank_and_the_units_digit_never_does():
    assert "  5 KM/H" in text_at(CRUISING.replace(speed_bcd=0x005), 524)
    assert "  0 KM/H" in text_at(CRUISING.replace(speed_bcd=0x000), 524)
    assert "   8M" in text_at(CRUISING.replace(dist_bcd=0x0008), 524)


def test_late_clock_shows_plus():
    assert "+1:32.4" in text_at(CRUISING.replace(time_late=1), 14)


def _notch_codes(v, col, n):
    lr = render.line_setup(506, render.frame_setup(v))
    return lr.codes[col:col + n]


@pytest.mark.parametrize("pn,lit", [(0, 0), (5, 5), (6, 6), (7, 6)])
def test_power_notch_cells(pn, lit):
    codes = _notch_codes(CRUISING.replace(p_notch=pn), 7, 6)
    assert codes.count(T.CODES["BLOCK"]) == lit
    assert codes.count(T.CODES["BOX"]) == 6 - lit


@pytest.mark.parametrize("bn,lit", [(0, 0), (3, 3), (8, 8), (15, 8)])
def test_brake_notch_cells(bn, lit):
    codes = _notch_codes(CRUISING.replace(b_notch=bn), 25, 8)
    assert codes.count(T.CODES["BLOCK"]) == lit


@pytest.mark.parametrize("field,value,row,text", [
    ("power_cut", 1, 580, "POWER CUT!"),
    ("ats", 1, 580, "ATS"),
    ("overspeed", 1, 580, "OVERSPEED!"),
    ("eb_armed", 1, 562, "EMG ARMED [ ! ]"),
])
def test_shelf_tags_follow_their_flags(field, value, row, text):
    on = CRUISING.replace(frame_ctr=0b100, **{field: value})
    assert text in text_at(on, row)
    assert text not in (text_at(CRUISING.replace(frame_ctr=0b100), row) or "")


def test_gap_tags_sit_next_to_their_bank():
    thr = CRUISING.replace(frame_ctr=0b100, gap_mask=1 << 12)
    brk = CRUISING.replace(frame_ctr=0b100, gap_mask=1 << 5)
    t = text_at(thr, 562)
    b = text_at(brk, 562)
    assert t[1:16] == "NOTCH GAP [ ! ]" and "NOTCH GAP" not in t[16:]
    assert b[18:33] == "NOTCH GAP [ ! ]" and "NOTCH GAP" not in b[:18]
    # blink: dark on the other phase
    assert "NOTCH GAP" not in text_at(thr.replace(frame_ctr=0), 562)


def test_eb_lights_on_dump():
    assert "EB" in text_at(CRUISING.replace(eb_dump=1, frame_ctr=0b100), 506)[38:40]
    assert text_at(CRUISING.replace(frame_ctr=0b100), 506)[38:40] == "  "


# ---------------------------------------------------------------- banners
BANNER_ROWS = slice(C.BANNER_Y0, C.BANNER_Y0 + (8 << C.BANNER_SCALE))


def _stamp(text, colour, base):
    """Independent reference: draw `text` centred at 4x from the font tables."""
    out = base.copy()
    ncells = C.H_ACTIVE >> (3 + C.BANNER_SCALE)
    col0 = (ncells - len(text)) // 2
    s = 1 << C.BANNER_SCALE
    for i, ch in enumerate(text):
        code = T.CODES[ch]
        for gy in range(8):
            for gx in range(8):
                bit = 1 << (7 - gx)
                x0 = (col0 + i) * 8 * s + gx * s
                y0 = C.BANNER_Y0 + gy * s
                if T.FONT[code][gy] & bit:
                    out[y0:y0 + s, x0:x0 + s] = colour
                elif T.FONT_OUT[code][gy] & bit:
                    out[y0:y0 + s, x0:x0 + s] = C.HUD_PALETTE[C.A_SHADOW]
    return out


def test_banner_none_draws_nothing():
    a = render.render(CRUISING)
    b = render.render(CRUISING.replace(banner=Banner.BN_NONE))
    assert (a == b).all()


@pytest.mark.parametrize("bn", list(Banner)[1:])
def test_each_banner_matches_its_stamp(bn):
    v = CRUISING.replace(banner=bn, frame_ctr=0b100)
    base = render.render(v.replace(banner=Banner.BN_NONE))
    spec = C.BANNERS[int(bn)]
    want = _stamp(spec.text, C.HUD_PALETTE[spec.attr], base)
    got = render.render(v)
    assert (got == want).all()


def test_banners_all_differ():
    bands = [render.render(CRUISING.replace(banner=b, frame_ctr=0b100))[BANNER_ROWS].tobytes()
             for b in Banner]
    assert len(set(bands)) == len(bands)


def test_blinking_banner_dark_on_off_phase():
    off = CRUISING.replace(banner=Banner.BN_EMERGENCY, frame_ctr=0)
    assert (render.render(off) == render.render(CRUISING.replace(frame_ctr=0))).all()


# ------------------------------------------------------ stop sight (R25)
def _bar_rows(z_s, p):
    """Rows the stop bar occupies for stop-line depth z_s on a stopping platform."""
    v = STATION_STOP.replace(pos_mm=STOP1.stop_line - z_s) if z_s >= 0 else \
        STATION_STOP.replace(pos_mm=STOP1.stop_line + (-z_s))
    fr = render.frame_setup(v, p)
    return [y for y in range(C.HORIZON_Y + 1, C.VIEW_BOT + 1)
            if render.line_setup(y, fr, p).bar_on]


def test_bar_centred_between_the_sight_rows_at_zero_error(p):
    rows = _bar_rows(0, p)
    assert rows
    above = rows[0] - p.sight_far
    below = p.sight_near - rows[-1]
    assert above >= 0 and below >= 0 and abs(above - below) <= 1


def test_bar_inside_the_sight_for_every_error_within_tolerance(p):
    for err in range(-C.SIGHT_TOL, C.SIGHT_TOL + 1, 10):
        rows = _bar_rows(err, p)
        assert rows and all(p.sight_far <= y <= p.sight_near for y in rows), err


def test_bar_leaves_the_sight_beyond_tolerance(p):
    # one row's depth at the sight's far edge, rounded up
    r = p.sight_far - C.HORIZON_Y
    row_depth = p.zlut[r] - p.zlut[r + 1] + 1
    for err in (C.SIGHT_TOL + row_depth, -(C.SIGHT_TOL + row_depth)):
        rows = _bar_rows(err, p)
        assert any(y < p.sight_far or y > p.sight_near for y in rows), err


def test_bar_spans_the_ballast_white_between_rails_red_outside(p):
    # M_RUN: no sight bracket over the bar (the bracket is drawn above it, R27)
    v = STATION_STOP.replace(pos_mm=STOP1.stop_line, mode=Mode.M_RUN)
    f = render.render(v, p)
    fr = render.frame_setup(v, p)
    for y in range(C.HORIZON_Y + 1, C.VIEW_BOT + 1):
        lr = render.line_setup(y, fr, p)
        if not lr.bar_on:
            continue
        row = f[y]
        k = np.abs(np.arange(800) - 400)
        assert (row[(k < lr.rail_in)] == C.COL_STOP_WHITE).all()
        assert (row[(k >= lr.rail_in) & (k < lr.rail_out)] == C.COL_RAIL).all()
        outside = (k >= lr.rail_out) & (k < lr.bal_off) & (np.arange(800) < 400)
        assert (row[outside] == C.COL_STOP_RED).all()


def test_station_bar_sits_above_the_sight_while_approaching():
    rows = _bar_rows(8_000, tables.DEFAULT)
    assert rows and rows[-1] < tables.DEFAULT.sight_far


def test_no_bar_or_chevron_at_a_passed_platform(p):
    loc = C.ROUTE[1]
    for pos in (loc.start + 10_000, loc.end - 7_000):
        v = STATION_STOP.replace(pos_mm=pos)
        fr = render.frame_setup(v, p)
        assert not any(render.line_setup(y, fr, p).bar_on for y in range(241, 500))
        f = render.render(v, p)
        assert not (set(np.unique(f).tolist()) & {C.COL_CHEV_RED, C.COL_CHEV_WHITE,
                                                  C.COL_STOP_RED, C.COL_STOP_WHITE})


@pytest.mark.parametrize("mode", [Mode.M_RUN, Mode.M_CALIB, Mode.M_DEPART])
def test_sight_absent_outside_approach_and_score(mode, p):
    f = render.render(STATION_STOP.replace(mode=mode), p)
    assert C.COL_SIGHT not in f


def _bracket(f, p):
    """Sight pixels, as (row, k, side) triples."""
    ys, xs = np.nonzero(f == C.COL_SIGHT)
    return list(zip(ys.tolist(), np.abs(xs - C.CX).tolist(), (xs < C.CX).tolist()))


@pytest.mark.parametrize("mode", [Mode.M_APPROACH, Mode.M_SCORE])
def test_sight_is_a_bracket_each_side(mode, p):
    """R27: '[' left and ']' right: arms at the two sight rows (3 rows, 24 px,
    pointing inward) joined by a 3 px vertical stroke at the outer column."""
    f = render.render(STATION_STOP.replace(mode=mode), p)
    kv = p.sight_kv
    h = C.SIGHT_ARM_HALF_ROWS
    expect = set()
    for y in range(p.sight_far - h, p.sight_near + h + 1):
        arm = abs(y - p.sight_far) <= h or abs(y - p.sight_near) <= h
        width = C.SIGHT_ARM_LEN if arm else C.SIGHT_STROKE_W
        for k in range(kv - width + 1, kv + 1):
            expect |= {(y, k, True), (y, k, False)}
    assert set(_bracket(f, p)) == expect


UNDER_SIGHT = {C.COL_BALLAST, C.COL_TIE, C.COL_TIE_FAR, C.COL_STOP_RED, C.COL_STOP_WHITE}


@pytest.mark.parametrize("v", [STATION_STOP, PERFECT_STOP], ids=["station", "perfect"])
def test_every_bracket_pixel_stands_on_ballast(v, p):
    """B1: render with the sight and again in M_RUN (no sight); every pixel the
    sight changes covers ballast, a tie, or the stop bar - never the platform
    wall, its top, or grass."""
    with_sight = render.render(v, p)
    without = render.render(v.replace(mode=Mode.M_RUN), p)
    diff = with_sight != without
    assert diff.any()
    assert (with_sight[diff] == C.COL_SIGHT).all()
    under = set(np.unique(without[diff]).tolist())
    assert under <= UNDER_SIGHT, sorted(hex(c) for c in under - UNDER_SIGHT)


def test_sight_pixels_on_wall_count_is_zero():
    for name, p in sorted(tables.CAMERAS.items()):
        for v in (STATION_STOP, PERFECT_STOP):
            with_sight = render.render(v, p)
            without = render.render(v.replace(mode=Mode.M_RUN), p)
            assert ((with_sight != without) & (without == C.COL_WALL)).sum() == 0, name


def test_overrun_past_the_sight_renders_without_bar(p):
    for over in (6_000 - p.z_min + 1, 7_000, 20_000):
        v = STATION_STOP.replace(pos_mm=STOP1.stop_line + over, err_over=1)
        fr = render.frame_setup(v, p)
        assert not any(render.line_setup(y, fr, p).bar_on for y in range(241, 500))
        f = render.render(v, p)
        assert not (set(np.unique(f).tolist()) & {C.COL_STOP_RED, C.COL_STOP_WHITE})


def test_perfect_stop_bar_inside_the_sight():
    rows = _bar_rows(40, tables.DEFAULT)
    p = tables.DEFAULT
    assert rows and all(p.sight_far <= y <= p.sight_near for y in rows)
    f = render.render(PERFECT_STOP)
    assert C.COL_SIGHT in f and C.COL_STOP_RED in f


def test_chevrons_follow_the_sight(p):
    v = PERFECT_STOP
    fr = render.frame_setup(v, p)
    for y in range(241, 500):
        lr = render.line_setup(y, fr, p)
        if lr.chev_on:
            assert abs(lr.zt - (fr.pf.z_s + C.STOP_SIGHT_Z)) <= C.CHEV_HALF


# ----------------------------------------------------- R26 platform colours
def test_hud_palette_never_equals_a_scene_colour():
    scene = {v for k, v in vars(C).items() if k.startswith("COL_") and isinstance(v, int)}
    scene |= {c for _, c in C.SKY_BANDS}
    hud = set(C.HUD_PALETTE[:10]) - {C.COL_GOLD, C.COL_CYAN, C.COL_VISOR}
    assert not (hud & scene)


def test_platform_colours_read_as_three_surfaces():
    cols = {C.COL_WALL, C.COL_PLATFORM, C.COL_BALLAST}
    assert len(cols) == 3

    def ch(c):
        return ((c >> 8) & 15, (c >> 4) & 15, c & 15)
    assert max(abs(a - b) for a, b in zip(ch(C.COL_WALL), ch(C.COL_BALLAST))) >= 3


# ----------------------------------------------------------------- budget
@pytest.mark.parametrize("v", [CRUISING, STATION_STOP, PERFECT_STOP,
                               CRUISING.replace(banner=Banner.BN_BUFFER_COLLISION, power_cut=1,
                                                ats=1, overspeed=1, eb_armed=1,
                                                gap_mask=0xFFFC, frame_ctr=4)])
def test_line_setup_budget_with_text(v):
    assert render.stats(v)["line_setup_worst"] <= C.LINE_SETUP_BUDGET
