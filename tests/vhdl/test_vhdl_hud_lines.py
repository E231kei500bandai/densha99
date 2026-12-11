"""Stage 5c build phase, milestone M2 (design section 22.6): the HUD's frame
side in VHDL (src/gpu_k_hud_*: the flags unit, the frame-setup sequencer, the
shape and text line rasterisers) against the twin's hardware model.

Behaviours:
- over whole frames on the look-ahead beam, every row's shape buffer and text
  buffer (colour, code, the readout's layer) equal hudhw.shape_line and
  hudhw.text_line on the frame hudseq builds from the packed program (itself
  held equal to hud2.frame_setup in tests/test_s5c_hw.py);
- each row's rasteriser cycles and each frame's setup cycles equal the
  model's count, state for state;
- no line overruns its line, and the setup ends inside vertical blanking.

Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session).

    pytest tests/vhdl/test_vhdl_hud_lines.py      (about 1 minute; -m slow: more)
"""
import pytest

import hud_vec as H


def _check(name, cases):
    views, secs = H.run_lines(name, cases)
    bad, worst = H.compare_lines(cases, views)
    print("{} frames, {} rows differ; worst clocks shape {}, text {}, setup {}; nvc {:.0f} s".format(
        len(cases), len(bad), worst[0], worst[1], worst[2], secs))
    assert not bad, bad[:5]
    assert worst[0] < 1000 and worst[1] < 1000 and worst[2] < 26 * 1056


@pytest.mark.nvc
def test_the_frame_side_equals_the_model_on_eight_look_moments():
    """Cruising, the brake zone, the emergency bar, a stop, the result page,
    the calibration page, the departure card: a frame of each."""
    mom = {n: (v, s) for n, v, s in H.moments()}
    names = [n for n in mom if n in ("cruising", "brake_zone", "emergency", "perfect_stop", "buffer",
                                     "overspeed", "ats", "late")]
    names += [n for n in mom if "calib" in n][:1] + [n for n in mom if "depart" in n][:1]
    _check("hud_lines_fast", [mom[n] for n in names])


@pytest.mark.nvc
@pytest.mark.slow
def test_the_frame_side_equals_the_model_on_every_look_moment():
    _check("hud_lines_moments", [(v, s) for _, v, s in H.moments()])


@pytest.mark.nvc
@pytest.mark.slow
def test_the_frame_side_equals_the_model_while_the_doors_open():
    """The departure card's runs ride the doors over the strip's and the
    shelf's: overlapping runs of one face, the later one winning."""
    from densha.view import Mode
    views, sts = H.game()
    dep = [i for i, v in enumerate(views) if v.mode == Mode.M_DEPART]
    pick = dep[::max(1, len(dep) // 10)][:10]
    _check("hud_lines_doors", [(views[i], sts[i]) for i in pick])


@pytest.mark.nvc
@pytest.mark.slow
def test_the_frame_side_equals_the_model_on_frames_a_game_never_shows():
    """Calibration postures, the result page's frames, every banner's punch-in
    and flash, the low limits (red figures), standing without the brake."""
    import test_s5c_hw as T
    sw = T._sweeps()
    pick = sw[::max(1, len(sw) // 24)][:24]
    _check("hud_lines_sweeps", pick)
