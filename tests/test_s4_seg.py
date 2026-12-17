"""Stage 4 twin: the seven-segment VMU (tools/densha/sevenseg.py), architecture §6
seven_seg_mux and ruling R57.

Drafted with generative AI (Claude Opus, Stage 4 coder session).

Digit codes are checked against the course leddec16 file (an independent source);
letters against segment lists written out here by hand. Display strings are AN7..AN0.
"""
import os
import re

import pytest

from densha import sevenseg as S
from densha.view import View, Mode, Banner

LEDDEC16 = "materials/Lab-4_leddec16.vhd"   # the course Lab 4 file, not shipped here

# segments lit, by hand (a top, b upper right, c lower right, d bottom, e lower
# left, f upper left, g middle)
LETTERS = {"A": "abcefg", "b": "cdefg", "C": "adef", "d": "bcdeg", "E": "adefg",
           "P": "abefg", "r": "eg", "S": "acdfg", "y": "bcdfg", "o": "cdeg", "-": "g",
           " ": ""}


def code_of(segs):
    """active-low seg(6..0) = a..g"""
    v = 0
    for i, ch in enumerate("abcdefg"):
        if ch not in segs:
            v |= 1 << (6 - i)
    return v


def show(v):
    g, _ = S.format_view(v)
    return "".join(S.CHAR[g[d]] for d in range(7, -1, -1))


def dots(v):
    _, dp = S.format_view(v)
    return dp


RUN = View(mode=Mode.M_RUN, speed_bcd=0x065, dist_bcd=0x0050)


@pytest.mark.skipif(not os.path.exists(LEDDEC16), reason="course file not present")
def test_digits_match_course_leddec16():
    with open(LEDDEC16) as f:
        src = f.read()
    pairs = re.findall(r'"([01]{7})" WHEN data4 = "([01]{4})"', src)
    assert len(pairs) == 16
    for code, nib in pairs[:10]:
        n = int(nib, 2)
        assert S.decode(n) == int(code, 2), "digit %d" % n


def test_letters_by_hand():
    for ch, segs in LETTERS.items():
        g = S.CHAR.index(ch) if ch != "-" else S.G_DASH
        assert S.decode(g) == code_of(segs), ch


def test_bad_nibbles_and_spare_codes():
    for n in range(10, 16):
        assert S.decode(n) == code_of("g")
    for g in range(S.G_O + 1, 32):
        assert S.decode(g) == 0x7F


def test_calibration_posture_and_notches():
    ready = View(mode=Mode.M_CALIB, banner=Banner.BN_CONTROLLER_READY, sw=0x03FE,
                 b_notch=8)
    assert show(ready) == "rEdyPASS"
    assert dots(ready) == 0                    # no dots on rEdy PASS (R62)
    v = View(mode=Mode.M_CALIB, p_notch=3, b_notch=5, sw=0x0002)
    assert show(v) == "P  3b  5"
    assert dots(v) == 0b10
    assert dots(v.replace(sw=0x0001)) == 0b01
    assert show(v.replace(b_notch=12)) == "P  3b  -"


def test_drive_speed_and_distance():
    assert show(RUN) == "  650050"
    assert show(RUN.replace(speed_bcd=0)) == "   00050"
    assert show(RUN.replace(speed_bcd=0x100)) == " 1000050"
    assert show(RUN.replace(speed_bcd=0x007, dist_bcd=0x1500)) == "   71500"
    assert show(RUN.replace(mode=Mode.M_DEPART, speed_bcd=0)) == "   00050"
    assert dots(RUN) == 0


def test_overspeed_flash_uses_frame_ctr_bit3():
    v = RUN.replace(overspeed=1, speed_bcd=0x099)
    assert show(v.replace(frame_ctr=0x07)) == "  990050"
    assert show(v.replace(frame_ctr=0x08)) == "    0050"
    assert show(v.replace(frame_ctr=0xF7)) == "  990050"
    assert show(RUN.replace(frame_ctr=0x08)) == "  650050"


def test_docking_window():
    a = RUN.replace(mode=Mode.M_APPROACH, dock=1)
    assert show(a.replace(err_bcd=0x015)) == "  65- 15"
    assert show(a.replace(err_bcd=0x008, err_over=1)) == "  65o 08"
    assert show(a.replace(err_bcd=0x000)) == "  650000"
    assert show(a.replace(err_bcd=0x200)) == "  65-200"
    assert show(a.replace(mode=Mode.M_SCORE, speed_bcd=0, err_bcd=0x123, err_over=1)) \
        == "   0o123"


def test_outside_the_window():
    a = RUN.replace(mode=Mode.M_SCORE, speed_bcd=0, err_bcd=0x999, err_over=1,
                    dist_bcd=0)
    assert show(a) == "   0o---"
    assert show(a.replace(err_over=0, dist_bcd=0x0003)) == "   00003"


def test_result_rank_and_score():
    r = View(mode=Mode.M_RESULT, rank=2, score_bcd=0x030200)
    assert show(r) == "C  30200"
    assert show(r.replace(rank=0, score_bcd=0)) == "A      0"
    assert show(r.replace(rank=4, score_bcd=0x999999)) == "E 999999"
    assert show(r.replace(rank=5)) == "-  30200"
    assert show(r.replace(rank=1, score_bcd=0x000005)) == "b      5"


def test_maxima_and_bad_nibbles():
    assert show(RUN.replace(speed_bcd=0x999, dist_bcd=0x9999)) == " 9999999"
    a = RUN.replace(mode=Mode.M_APPROACH, dock=1, err_bcd=0x999, err_over=1)
    assert show(a) == "  65o999"
    # a bad nibble counts as non-zero for leading-zero suppression
    assert show(RUN.replace(speed_bcd=0x0A5)) == "  -50050"
    assert show(RUN.replace(speed_bcd=0xF00)) == " -000050"
    assert show(View(mode=Mode.M_RESULT, score_bcd=0x0B0000)) == "A  -0000"


def _scan(stim, n, slot=S.SLOT_CYCLES, blank=S.BLANK_CYCLES, resets=()):
    return S.scan(stim, n, slot, blank, resets)


def _replay(changes, n):
    """Per-cycle (an, seg, dp) from a change list (value after edge t)."""
    state = S.DARK
    out = []
    j = 0
    for t in range(n):
        while j < len(changes) and changes[j][0] == t:
            state = changes[j][1:]
            j += 1
        out.append(state)
    return out


def test_scan_timing_real_rate():
    n = 3 * 8 * S.SLOT_CYCLES
    ch = _scan([(0, RUN)], n)
    falls = dict((d, []) for d in range(8))
    rises = dict((d, []) for d in range(8))
    prev = S.DARK[0]
    for t, an, seg, dp in ch:
        for d in range(8):
            if (prev >> d) & 1 and not (an >> d) & 1:
                falls[d].append(t)
            if not (prev >> d) & 1 and (an >> d) & 1:
                rises[d].append(t)
        prev = an
    for d in range(8):
        f, r = falls[d], rises[d]
        assert len(f) == 3 and len(r) == 3
        assert f[1] - f[0] == 8 * S.SLOT_CYCLES and f[2] - f[1] == 8 * S.SLOT_CYCLES
        assert all(r[i] - f[i] == S.SLOT_CYCLES - S.BLANK_CYCLES for i in range(3))
    assert falls[1][0] - falls[0][0] == S.SLOT_CYCLES     # 1.000 kHz per slot


def test_scan_one_digit_and_no_ghosting():
    n = 2 * 8 * 50
    ch = _scan([(0, RUN), (333, RUN.replace(speed_bcd=0x012))], n, 50, 5)
    cyc = _replay(ch, n)
    bad1 = bad2 = 0
    prev = S.DARK
    for st in cyc:
        an = st[0]
        if bin(an ^ 0xFF).count("1") > 1:
            bad1 += 1
        if (st[1], st[2]) != (prev[1], prev[2]) and not (an == 0xFF and prev[0] == 0xFF):
            bad2 += 1
        prev = st
    assert bad1 == 0 and bad2 == 0, (bad1, bad2)


def test_mid_scan_change_waits_for_the_next_refresh():
    slot, blank = 50, 5
    n = 3 * 8 * slot
    new = RUN.replace(speed_bcd=0x012, dist_bcd=0x0777)
    ch = _scan([(0, RUN), (8 * slot + 3 * slot + 7, new)], n, slot, blank)
    cyc = _replay(ch, n)
    seen = []
    for r in range(3):
        digits = []
        for d in range(8):
            st = cyc[r * 8 * slot + d * slot + blank]
            assert st[0] == 0xFF ^ (1 << d)
            digits.append(st[1])
        seen.append(digits)
    g_old, _ = S.format_view(RUN)
    g_new, _ = S.format_view(new)
    assert seen[0] == [S.decode(g) for g in g_old]
    assert seen[1] == [S.decode(g) for g in g_old]     # changed mid-refresh: old view
    assert seen[2] == [S.decode(g) for g in g_new]


def test_reset_mid_scan_darkens_and_restarts():
    slot, blank = 50, 5
    n = 2 * 8 * slot
    ch = _scan([(0, RUN)], n, slot, blank, resets=(123,))
    cyc = _replay(ch, n)
    assert cyc[123] == S.DARK
    # the restart: local cycle 0 is global 124, digit 0 lights after blank - 1
    assert cyc[124 + blank - 1][0] == 0xFE
    assert cyc[124 + blank - 2][0] == 0xFF


def _ghost_margins(cyc):
    """(fewest dark cycles before, fewest dark cycles from) any segment change."""
    before, after = [], []
    dark = 0
    pending = None
    prev = S.DARK
    for t, st in enumerate(cyc):
        if (st[1], st[2]) != (prev[1], prev[2]):
            before.append(dark)
            pending = t
        if st[0] == 0xFF:
            dark += 1
        else:
            if pending is not None:
                after.append(t - pending)
                pending = None
            dark = 0
        prev = st
    return min(before), min(after)


@pytest.mark.parametrize("blank", [5, 8, 2000])
def test_segments_change_in_the_middle_of_the_dark_gap(blank):
    slot = 50 if blank < 50 else S.SLOT_CYCLES
    n = 2 * 8 * slot
    stim = [(0, RUN), (slot * 3 + 1, RUN.replace(speed_bcd=0x012, dist_bcd=0x8888))]
    ch = _scan(stim, n, slot, blank)
    half = blank >> 1
    # every segment change happens at local count BLANK/2 of its slot
    segs = [t for t, an, seg, dp in ch if t % slot != slot - 1 and t % slot != blank - 1]
    assert segs and all(t % slot == half for t in segs)
    b, a = _ghost_margins(_replay(ch, n))
    assert b >= half - 1 and a >= half - 1, (b, a)


def test_generic_checks():
    with pytest.raises(ValueError):
        S.scan([(0, RUN)], 10, 50, 2)
    with pytest.raises(ValueError):
        S.scan([(0, RUN)], 10, 6, 5)
