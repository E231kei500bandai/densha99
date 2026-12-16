"""Stage 0 M5: the controller check screen (direction §4, ruling R20)."""
import numpy as np
import pytest

from densha import consts as C
from densha import render, tables
from densha.fixtures import CALIBRATION
from densha.view import Banner

T = tables
PARK = 0x03FE                     # R138: throttle all down, brakes and SW1 up, SW0 down


def text_at(v, y):
    return render.line_text(y, render.frame_setup(v))


def calib(sw, ctr=0b100):
    return CALIBRATION.replace(sw=sw, frame_ctr=ctr)


def _receptor_cells(v):
    """(code, attr) of the 16 receptors, SW15 first."""
    lr = render.line_setup(C.CALIB_RECEPTOR_Y0, render.frame_setup(v))
    cols = list(range(2, 8)) + list(range(9, 17)) + list(range(18, 20))
    return [(lr.codes[c], lr.attrs[c]) for c in cols]


def test_calibration_fixture_is_throttle_ok_one_brake_down_eb_at_rest():
    sw = CALIBRATION.sw
    assert sw >> 10 == 0
    assert bin(sw & 0x3FF).count("1") == 8 and sw & 0x3 == 0x2      # R138: SW0 rests down


def test_bank_status_follows_posture():
    t = text_at(CALIBRATION, C.CALIB_THROTTLE_Y0)
    b = text_at(CALIBRATION, C.CALIB_BRAKE_Y0)
    assert "[ OK ]" in t and "[ NG ]" in b
    assert "[ OK ]" in text_at(calib(PARK), C.CALIB_BRAKE_Y0)
    assert "[ NG ]" in text_at(calib(PARK | 1 << 15), C.CALIB_THROTTLE_Y0)


def test_sixteen_receptors_show_switch_positions():
    for sw in (0, PARK, 0xFFFF, 0xA5A5):
        cells = _receptor_cells(calib(sw))
        assert len(cells) == 16
        for i, (code, _) in enumerate(cells):
            bit = 15 - i
            up = (sw >> bit) & 1
            assert code == T.CODES["!" if up else "."]


def test_wrong_receptor_red_and_blinking_right_one_green():
    """R20: throttle wrong when up, brake and EB wrong when down; gap_mask is
    not consulted."""
    for sw in (CALIBRATION.sw, 0xFFFF, 0x0000, 0x8001):
        on = _receptor_cells(calib(sw, 0b100))
        off = _receptor_cells(calib(sw, 0b000))
        for i in range(16):
            bit = 15 - i
            up = (sw >> bit) & 1
            wrong = up if (bit >= 10 or bit == 0) else not up     # R138: SW0 rests down
            if wrong:
                assert on[i][1] == C.A_RED and off[i][0] == T.SPACE
            else:
                assert on[i][1] == C.A_GREEN and off[i] == on[i]


def test_gap_mask_does_not_change_the_check():
    a = render.render(CALIBRATION)
    b = render.render(CALIBRATION.replace(gap_mask=0xFFFC))
    assert (a == b).all()


def test_ready_message_only_in_posture():
    assert "PRESS [START]" not in (text_at(CALIBRATION, C.CALIB_START_Y0) or "")
    assert "PRESS [START]" in text_at(calib(PARK), C.CALIB_START_Y0)
    assert "VERIFIED" in text_at(calib(PARK), C.CALIB_STATUS_Y0)
    assert "SHOWN IN RED" in text_at(CALIBRATION, C.CALIB_STATUS_Y0)


def test_border_gold_when_ready_on_blink():
    ready = render.render(calib(PARK, 0b100))
    not_ready = render.render(CALIBRATION)
    assert ready[0, 0] == C.COL_GOLD and ready[599, 799] == C.COL_GOLD
    assert not_ready[0, 0] == C.COL_CYAN
    assert render.render(calib(PARK, 0))[0, 0] == C.COL_CYAN


def test_calib_screen_holds_no_scene():
    f = render.render(CALIBRATION)
    scene = {C.COL_RAIL, C.COL_BALLAST, C.COL_EMBANKMENT, C.COL_HILL} | {c for _, c in C.SKY_BANDS}
    assert not (set(np.unique(f).tolist()) & scene)


def test_controller_ready_banner_fits_between_calib_lines():
    v = calib(PARK).replace(banner=Banner.BN_CONTROLLER_READY)
    f = render.render(v)
    assert C.HUD_PALETTE[C.A_GOLD] in f[C.BANNER_Y0:C.BANNER_Y0 + 32]
    lines = list(T.SCREEN_CALIB) + [T.BANNER_LINES[1]]
    spans = sorted((l.y0, l.y0 + (8 << l.scale)) for l in lines)
    for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
        assert a1 <= b0


def test_calib_lines_fit():
    for l in T.SCREEN_CALIB:
        assert 4 <= l.y0 and l.y0 + (8 << l.scale) <= C.V_ACTIVE - 4
        used = set()
        for f in l.fields:
            cells = set(range(f.col, f.col + len(f.cells)))
            assert max(cells) < l.ncells and not (cells & used)
            used |= cells


def test_calib_budget():
    for sw in (CALIBRATION.sw, PARK):
        assert render.stats(calib(sw))["line_setup_worst"] <= C.LINE_SETUP_BUDGET
