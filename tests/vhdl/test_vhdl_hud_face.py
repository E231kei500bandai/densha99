"""Stage 5c build phase, milestones M3 and M4 (design sections 22.7, 22.8):
the HUD's pixel stage and stamp in VHDL (src/gpu_k_hud_l_face.vhd,
gpu_k_hud_k_stamp.vhd, gpu_k_hud_j_state.vhd, gpu_k_hud_m_top.vhd) and the
picture with them (gpu_video, from the switch-over R136).

Behaviours:
- with the frame side, over whole frames and a base picture that varies in
  every channel, the face equals hudhw.face_row (hud2.compose's base rules,
  overlay, stamp and flash) on every pixel, and the stamp's ink rasteriser's
  cycles equal hudhw.z_ink_clocks on every line;
- gpu_video, from reset with a view held: frame 0 (no picture
  yet: the sky alone under the HUD) and frame 1 (the engine's picture) equal
  hud2.compose with the HUD state stepped once a frame (the strip's sky
  continued by gpu_sky, the doors and the stop sight the HUD's).

Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session).

    pytest tests/vhdl/test_vhdl_hud_face.py      (about 3 minutes; -m slow: more)
"""
import pytest

import hud_vec as H


def _check(name, cases):
    frames, secs = H.run_face(name, cases)
    bad = H.compare_face(cases, frames, zk=H.run_face.zk)
    print("{} frames, {} differ; nvc {:.0f} s".format(len(cases), len(bad), secs))
    assert not bad, bad[:5]


@pytest.mark.nvc
def test_the_face_equals_the_model_on_five_look_moments():
    """Cruising (the dial, the needle, the limit's zone), the emergency bar
    and its stamp, the calibration page, the result page (its title and rank
    letter) and the departure card (the station's name on the doors)."""
    mom = {n: (v, s) for n, v, s in H.moments()}
    _check("hud_face_fast", [mom[n] for n in ("cruising", "emergency", "calibration", "result", "departure")])


def _stamp_cases():
    """A departure frame with two stamp windows in use on one row, and a sweep frame
    whose stamp run is cut by its clip rows (blind review R136, finding 3)."""
    from densha.view import Mode
    import test_s5c_hw as T
    from densha.gpu import hudhw, hudseq
    views, sts = H.game()
    two = [i for i, v in enumerate(views) if v.mode == Mode.M_DEPART
           and 1 in hudhw.zrun_slots(hudseq.to_frame(v, sts[i], True).zruns)]
    sw = T._sweeps()
    return [(views[two[0]], sts[two[0]]), sw[1::max(1, len(sw) // 24)][:24][10]]


@pytest.mark.nvc
def test_the_stamp_uses_both_windows_and_cuts_at_its_clip():
    """Both windows on one row (and so the run order between them), and a run whose
    rows reach past its clip: the stimuli are checked to hold both, then the face."""
    from densha.gpu import hudhw, hudseq
    cases = _stamp_cases()
    two = clipped = False
    for v, st in cases:
        zr = hudseq.to_frame(v, st, True).zruns
        slots = hudhw.zrun_slots(zr)
        rows = [hudhw.zrun_rows(r) for r in zr]
        for i in range(len(zr)):
            for j in range(len(zr)):
                if slots[i] != slots[j] and rows[i][0] < rows[j][1] and rows[j][0] < rows[i][1]:
                    two = True
            c = zr[i].clip
            if c is not None and (rows[i][0] < c[2] or rows[i][1] > c[3]):
                clipped = True
    assert two and clipped, (two, clipped)
    _check("hud_face_stamp", cases)


@pytest.mark.nvc
@pytest.mark.slow
def test_the_face_equals_the_model_on_every_look_moment():
    _check("hud_face_moments", [(v, s) for _, v, s in H.moments()])


@pytest.mark.nvc
@pytest.mark.slow
def test_the_face_equals_the_model_on_frames_a_game_never_shows():
    """24 frames sampled from test_s5c_hw's sweeps: the zone's sector rules
    and the marker at the sweeps' limits, the banners' punch-in (twice the
    height) and flash, the rank letters at twice the width, the bars on and
    off the blink."""
    import test_s5c_hw as T
    sw = T._sweeps()
    _check("hud_face_sweeps", sw[1::max(1, len(sw) // 24)][:24])


@pytest.mark.nvc
@pytest.mark.slow
def test_the_face_equals_the_model_while_the_doors_open():
    """The station's name rides the upper door clipped to it, READY... GO!
    in the other window: two stamp windows at once."""
    from densha.view import Mode
    views, sts = H.game()
    dep = [i for i, v in enumerate(views) if v.mode == Mode.M_DEPART]
    pick = dep[::max(1, len(dep) // 8)][:8]
    _check("hud_face_doors", [(views[i], sts[i]) for i in pick])


@pytest.mark.nvc
@pytest.mark.slow
@pytest.mark.parametrize("stem", ["sim3d_cruising", "sim3d_perfect_stop"])
def test_the_picture_with_the_new_hud_equals_the_twin(stem):
    import gpu1b_vec as V
    view = V.sim3d()[stem]
    got, secs = V.replay_video("hv_" + stem, view, frames=2)
    want = H.video_twin(view, 2)
    for k in range(2):
        n, first = V.frame_diff(want[k], got[k])
        print("{} frame {}: {} pixels differ, first {}; nvc {:.0f} s".format(stem, k, n, first, secs))
        assert n == 0, (k, n, first)
