"""M4/M5: src/densha_render.vhd against the flat Stage 0 picture.

Drafted with generative AI (Claude Opus, Stage 1 coder session).
References are the .rgb12 dumps at tag densha99-stage0 (read with git show,
never from the working tree, which Stage 0b may change)."""
import os
import subprocess

import pytest

import nvc_util
import vhdl_harness as VH
import twin0
from densha import fixtures as FX, tables
from densha.view import Mode, Aspect, Banner

TAG = "densha99-stage0"
REPO_PATH = "work/cpe-487/final-project/docs/shots/"
ROOT = os.path.dirname(os.path.dirname(nvc_util.HERE))


def reference(name):
    """The Stage 0 dump `name` (e.g. sim_cruising) from the tag, as (600, 800)."""
    d = nvc_util.build_dir("ref")
    path = os.path.join(d, name + ".rgb12")
    if not os.path.exists(path):
        raw = subprocess.run(["git", "show", "{}:{}{}.rgb12".format(TAG, REPO_PATH, name)],
                             cwd=ROOT, check=True, capture_output=True).stdout
        with open(path, "wb") as f:
            f.write(raw)
    return VH.read_dump(path)


def run_shot(name, view):
    got, stats, secs = VH.run("r_" + name, view)
    VH.save_png(got[0], os.path.join(nvc_util.BUILD, "r_" + name, "frame0.png"))
    print("{}: {:.1f} s nvc, frame setup {} cycles, line setup {} cycles".format(
        name, secs, stats["fs_max"], stats["ls_max"]))
    return got[0], stats


@pytest.mark.nvc
def test_cruising_frame_is_the_stage0_frame():
    got, _ = run_shot("cruising", FX.CRUISING)
    VH.assert_same(reference("sim_cruising"), got, "cruising vs " + TAG)


# ------------------------------------------------------------------- M5
@pytest.mark.nvc
@pytest.mark.parametrize("shot", ["station_stop", "perfect_stop", "calibration"])
def test_shot_is_the_stage0_frame(shot):
    got, _ = run_shot(shot, FX.SHOTS["sim_" + shot])
    VH.assert_same(reference("sim_" + shot), got, shot + " vs " + TAG)


# Off the booked path: one sequence of views, each frame set up from the one
# before it (so stale slots and line registers would show), all against the
# tagged twin. Every banner appears once.
from densha import consts as _C
FRAME_SETUP_BUDGET = _C.FRAME_SETUP_BUDGET
LINE_SETUP_BUDGET = _C.LINE_SETUP_BUDGET
_ZMIN, _ZFAR = tables.DEFAULT.z_min, tables.DEFAULT.z_far      # camera C
_STEVENS = FX.C.ROUTE[2]
_W0 = FX.C.WHISTLE[0]
_B = list(Banner)


def _edge(d, plane):
    """pos_mm that puts row HORIZON_Y + 100 exactly d mm from the stop-sight aim
    depth, on the platform top (plane=True, depth ZLUT >> 1) or the ground."""
    z = tables.DEFAULT.zlut[100]
    if plane:
        z >>= _C.PLATFORM_PLANE_SHIFT
    return _STEVENS.stop_line + _C.STOP_SIGHT_Z + d - z


def _offpath():
    c = FX.CRUISING
    s = FX.STATION_STOP
    k = FX.CALIBRATION
    return [
        ("depart_wipe0_pos0", c.replace(mode=Mode.M_DEPART, pos_mm=0, wipe=0, banner=_B[1])),
        ("wipe1", c.replace(mode=Mode.M_DEPART, pos_mm=0, wipe=1, banner=_B[2])),
        ("wipe599", c.replace(mode=Mode.M_DEPART, pos_mm=10, wipe=599, banner=_B[3])),
        ("wipe1023_shake_even", c.replace(wipe=1023, fx_shake=1, frame_ctr=0x10, banner=_B[4])),
        ("shake_odd_flash", s.replace(fx_shake=1, fx_flash=1, frame_ctr=0x15, banner=_B[5])),
        ("flash_off_phase", s.replace(fx_flash=1, frame_ctr=0x13, banner=_B[6])),
        ("gantries_behind_platform", s.replace(pos_mm=_STEVENS.start - 100_000, banner=_B[7])),
        ("on_platform", s.replace(pos_mm=_STEVENS.start + 50_000, banner=_B[8])),
        ("platform_far_end", c.replace(pos_mm=_STEVENS.end - 1, banner=_B[9])),
        ("platform_passed", c.replace(pos_mm=_STEVENS.end, banner=_B[10])),
        ("sign_at_z_min", c.replace(pos_mm=_W0 - _ZMIN, banner=_B[11])),
        ("sign_inside_z_min", c.replace(pos_mm=_W0 - _ZMIN + 1, banner=_B[12])),
        ("sign_at_z_far", c.replace(pos_mm=_W0 - _ZFAR)),
        ("sign_near", c.replace(pos_mm=_W0 - 20_000, mode=Mode.M_APPROACH)),
        ("pos_max", c.replace(pos_mm=0xFFFFFF, mode=Mode.M_RESULT, rank=7)),
        ("bcd_over_9", s.replace(speed_bcd=0xFAB, dist_bcd=0xFFFF, err_bcd=0xEDC, err_over=1,
                                 limit_bcd=0xFF, time_bcd=0xABCD, time_late=1,
                                 score_bcd=0xFEDCBA, p_notch=7, b_notch=15, eb_armed=1,
                                 eb_dump=1, power_cut=1, overspeed=1, ats=1,
                                 aspect=Aspect.A_RED, gap_mask=0xFFFF)),
        ("score_zeros", s.replace(mode=Mode.M_SCORE, speed_bcd=0, dist_bcd=0, err_bcd=0,
                                  score_bcd=0, time_bcd=0, limit_bcd=0)),
        ("chevron_edge_far", s.replace(pos_mm=_edge(_C.CHEV_HALF, True))),
        ("chevron_edge_near", s.replace(pos_mm=_edge(-_C.CHEV_HALF, True))),
        ("chevron_just_out", s.replace(pos_mm=_edge(_C.CHEV_HALF + 1, True))),
        ("bar_edge_far", s.replace(pos_mm=_edge(_C.STOP_BAR_HALF, False))),
        ("bar_edge_near", s.replace(pos_mm=_edge(-_C.STOP_BAR_HALF, False))),
        ("bar_just_out", s.replace(pos_mm=_edge(-_C.STOP_BAR_HALF - 1, False))),
        ("calib_all_ok_blink_on", k.replace(sw=0x03FF, frame_ctr=0x04)),
        ("calib_all_ok_blink_off", k.replace(sw=0x03FF, frame_ctr=0x03)),
        ("calib_all_wrong", k.replace(sw=0xFC00, frame_ctr=0x04, eb_armed=1)),
        ("calib_blink_off", k.replace(frame_ctr=0x00)),
    ]


@pytest.mark.nvc
def test_off_path_views_match_the_twin():
    named = _offpath()
    want, wstats = twin0.render_many(dict(named), "offpath")
    got, stats, secs = VH.run("r_offpath", [v for _, v in named])
    print("off-path: {} frames in {:.1f} s nvc".format(len(named), secs))
    bad = []
    for (name, _), g in zip(named, got):
        n, first = VH.compare(want[name], g)
        if n:
            bad.append("{}: {} pixels, first {}".format(name, n, first))
    assert not bad, "; ".join(bad)
    assert len(stats["fs"]) == len(named) + 1, stats["fs"]      # + the reset setup
    for (name, _), fs, ls in zip(named, stats["fs"][1:], stats["ls"]):
        print("  {:26s} frame setup {:4d}  line setup {:3d}   twin {:4d} / {:3d}".format(
            name, fs, ls, wstats[name]["frame_setup_cycles"], wstats[name]["line_setup_worst"]))
    assert max(stats["fs"]) <= FRAME_SETUP_BUDGET and max(stats["ls"]) <= LINE_SETUP_BUDGET


def test_line_setup_worst_case_fits_by_construction():
    """The HUD sequencer takes (entries in the longest text line) + 3 cycles and
    the scene sequencer a fixed 13; both must fit the 240-cycle line budget for
    every line in the program, not only the ones the fixtures reach."""
    from densha import gen_vhdl as G
    consts = {c.name: c.value for c in G.build()[0]}
    hud = max(consts["TLINE_LEN"]) + 3
    assert hud <= LINE_SETUP_BUDGET and 13 <= LINE_SETUP_BUDGET, hud


# ------------------------------------------------- review fixes (s1-m6)
@pytest.mark.nvc
@pytest.mark.parametrize("camera", ["A", "B"])
def test_other_cameras_match_the_twin(camera):
    """The package is generated per camera; the tagged twin draws with the
    same camera's tables. Cruising and one station frame per camera."""
    named = [("cruising", FX.CRUISING), ("station_stop", FX.STATION_STOP)]
    want, _ = twin0.render_many(dict(named), "cam", camera)
    got, stats, secs = VH.run("r_cam" + camera, [v for _, v in named], camera=camera)
    print("camera {}: {:.1f} s nvc, frame setup {}, line setup {}".format(
        camera, secs, stats["fs"][1:], stats["ls"]))
    bad = []
    for (name, _), g in zip(named, got):
        n, first = VH.compare(want[name], g)
        if n:
            bad.append("{}: {} pixels, first {}".format(name, n, first))
    assert not bad, "camera {}: {}".format(camera, "; ".join(bad))


# The start window (R33 + review): a setup starts only while at least
# FRAME_SETUP_BUDGET cycles remain before the line_tick of row V_TOTAL-1.
_LAST = (_C.V_TOTAL - 1) * _C.H_TOTAL + _C.H_ACTIVE - FRAME_SETUP_BUDGET
_LAST_RC = (_LAST // _C.H_TOTAL, _LAST % _C.H_TOTAL)          # (611, 800) at 800x600


@pytest.mark.nvc
@pytest.mark.parametrize("where", [
    ("last_in_window", _LAST_RC),
    ("first_out_of_window", (_LAST_RC[0], _LAST_RC[1] + 1)),
    ("row_626", (626, 0)),
    ("row_627_early", (627, 0)),
    ("row_627_late", (627, 1000)),
], ids=lambda w: w[0])
def test_setup_late_in_vblank_waits_for_the_next_one(where):
    """Frame 0 from A; B pulsed at (row, col) of the vblank after it. Inside the
    window frame 1 is B; outside it frame 1 is still A and B starts in the next
    vblank, so frame 2 is B. The testbench asserts frame setup is idle by the
    line_tick of row V_TOTAL-1 in every frame."""
    name, (r, c) = where
    a, b = FX.CRUISING, FX.STATION_STOP
    want, _ = twin0.render_many({"a": a, "b": b}, "late")
    got, stats, _ = VH.run("r_late_" + name, a, b, scenario="late", frames=3,
                           PULSE_ROW=r, PULSE_COL=c)
    inside = r * _C.H_TOTAL + c <= _LAST
    expect = [want["a"], want["b"] if inside else want["a"], want["b"]]
    bad = []
    for k, (w, g) in enumerate(zip(expect, got)):
        n, first = VH.compare(w, g)
        if n:
            bad.append("frame {}: {} pixels, first {}".format(k, n, first))
    assert not bad, "{} (inside={}): {}".format(name, inside, "; ".join(bad))
