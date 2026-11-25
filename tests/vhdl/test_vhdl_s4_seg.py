"""Stage 4: src/seven_seg_mux.vhd against the twin (tools/densha/sevenseg.py), change
list for change list, and the scan rate measured at the real 40,000-cycle slot.

Drafted with generative AI (Claude Opus, Stage 4 coder session).
"""
import os

import pytest

import nvc_util
from test_vhdl_s2_harness import write_rows, first_difference

from densha import sevenseg as S
from densha.view import View, Mode, Banner

PKG = os.path.join(nvc_util.SRC, "densha_pkg.vhd")
DUT = os.path.join(nvc_util.SRC, "seven_seg_mux.vhd")
TB = os.path.join(nvc_util.HERE, "tb_s4_seg.vhd")


def row(t, v):
    return ("V", t, int(v.mode), int(v.banner), v.speed_bcd, v.dist_bcd, v.err_bcd,
            v.err_over, v.dock, v.overspeed, v.frame_ctr, v.p_notch, v.b_notch, v.sw,
            v.score_bcd, v.rank)


def run(stim, n, name, slot, blank, resets=()):
    d = nvc_util.build_dir(name)
    rows = [row(t, v) for t, v in stim] + [("R", t) for t in resets]
    rows.sort(key=lambda r: r[1])
    path = os.path.join(d, "stim.txt")
    with open(path, "w") as f:
        for r in rows:
            f.write(" ".join(str(int(x)) if not isinstance(x, str) else x for x in r) + "\n")
    outf = os.path.join(d, "out.txt")
    if os.path.exists(outf):
        os.remove(outf)
    _, secs, _ = nvc_util.simulate([PKG, DUT, TB], "tb_s4_seg", name,
                                   dict(STIM=path, OUTF=outf, N=n, SLOT=slot, BLANK=blank))
    with open(outf) as f:
        lines = f.read().splitlines()
    assert lines and lines[-1] == "TB_S4_SEG PASS cycles=%d" % n, lines[-1:]
    got = [tuple(int(x) for x in l.split()[1:]) for l in lines[:-1]]
    return got, secs


RUN = View(mode=Mode.M_RUN, speed_bcd=0x065, dist_bcd=0x0050)


def views():
    """Every display group, the maxima, bad nibbles, letters, and the calibration dots."""
    a = RUN.replace(mode=Mode.M_APPROACH, dock=1)
    out = [
        View(mode=Mode.M_CALIB, banner=Banner.BN_CONTROLLER_READY, sw=0x03FF, b_notch=8),
        View(mode=Mode.M_CALIB, p_notch=3, b_notch=5, sw=0x0002),
        View(mode=Mode.M_CALIB, p_notch=7, b_notch=15, sw=0x0001),
        RUN, RUN.replace(speed_bcd=0), RUN.replace(speed_bcd=0x100, dist_bcd=0x1500),
        RUN.replace(speed_bcd=0x999, dist_bcd=0x9999),
        RUN.replace(overspeed=1, frame_ctr=0x08), RUN.replace(overspeed=1, frame_ctr=0x07),
        RUN.replace(speed_bcd=0x0A5, dist_bcd=0xFABC),
        a.replace(err_bcd=0x015), a.replace(err_bcd=0x008, err_over=1), a.replace(err_bcd=0),
        a.replace(err_bcd=0x999, err_over=1), a.replace(err_bcd=0x0F0),
        RUN.replace(mode=Mode.M_SCORE, err_bcd=0x999, err_over=1, dist_bcd=0),
        View(mode=Mode.M_RESULT, rank=2, score_bcd=0x030200),
        View(mode=Mode.M_RESULT, rank=7, score_bcd=0x999999),
        View(mode=Mode.M_RESULT, rank=0, score_bcd=0x0B0000),
        View(mode=Mode.M_DEPART, speed_bcd=0, dist_bcd=0x2400),
    ]
    # deterministic pseudo-random fields, bad nibbles included
    x = 12345
    for k in range(20):
        vals = []
        for _ in range(8):
            x = (x * 1103515245 + 12345) & 0x7FFFFFFF
            vals.append(x >> 7)
        out.append(View(mode=Mode(vals[0] & 7 if vals[0] & 7 < 6 else 2),
                        banner=Banner(vals[1] & 1), speed_bcd=vals[2] & 0xFFF,
                        dist_bcd=vals[3] & 0xFFFF, err_bcd=vals[4] & 0xFFF,
                        err_over=vals[5] & 1, dock=(vals[5] >> 1) & 1,
                        overspeed=(vals[5] >> 2) & 1, frame_ctr=vals[6] & 0xFF,
                        p_notch=vals[7] & 7, b_notch=(vals[7] >> 3) & 15,
                        sw=(vals[7] >> 7) & 0xFFFF, score_bcd=vals[6] & 0xFFFFFF,
                        rank=(vals[2] >> 12) & 7))
    return out


def compare(want, got):
    bad, first = first_difference(want, got, "change")
    assert bad == 0, "{} of {} changes differ; first: {}".format(
        bad, max(len(want), len(got)), first)


@pytest.mark.nvc
def test_seg_fast_all_views_equal_twin():
    slot, blank = 50, 9
    period = 8 * slot
    vs = views()
    # each view for about 1.5 refreshes, so changes land mid-scan as well as at its start
    stim = [(k * (period + period // 2 + 7), v) for k, v in enumerate(vs)]
    n = stim[-1][0] + 2 * period
    resets = (stim[5][0] + 33, stim[20][0] + 2)
    want = S.scan(stim, n, slot, blank, resets)
    got, secs = run(stim, n, "s4_seg_fast", slot, blank, resets)
    assert len(want) > 1000
    compare(want, got)


@pytest.mark.nvc
def test_seg_real_rate_refresh_and_slot():
    """Three refreshes at the real 40,000/2,000 cycles: the slot is exactly 1.000 kHz,
    the refresh 125 Hz, each digit lit 38,000 contiguous cycles."""
    n = 3 * 8 * S.SLOT_CYCLES
    stim = [(0, RUN), (S.SLOT_CYCLES * 11 + 5, RUN.replace(speed_bcd=0x088))]
    want = S.scan(stim, n)
    got, secs = run(stim, n, "s4_seg_real", S.SLOT_CYCLES, S.BLANK_CYCLES)
    compare(want, got)
    falls = dict((d, []) for d in range(8))
    lit = dict((d, []) for d in range(8))
    prev = 0xFF
    for t, an, seg, dp in got:
        for d in range(8):
            if (prev >> d) & 1 and not (an >> d) & 1:
                falls[d].append(t)
            if not (prev >> d) & 1 and (an >> d) & 1:
                lit[d].append(t - falls[d][-1])
        prev = an
    periods = set(f[i + 1] - f[i] for f in falls.values() for i in range(len(f) - 1))
    slots = set(falls[d + 1][0] - falls[d][0] for d in range(7))
    assert periods == {320_000} and slots == {40_000}
    assert set(x for v in lit.values() for x in v) == {38_000}
    print("refresh %.3f Hz, slot %.3f Hz, nvc %.1f s" % (
        40e6 / 320_000, 40e6 / 40_000, secs))
