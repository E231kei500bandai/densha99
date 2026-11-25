"""Stage 4: the game twin's snd_t (a perfect game, tools/densha/game_drive.py) drives
src/audio_pwm.vhd and the audio twin; the samples are equal.

Drafted with generative AI (Claude Opus, Stage 4 coder session).

Two windows of one game, each from reset with ten silent frames first: the start
(calibration chirp, departure jingle, the run) and the first stop (victory, the next
departure). Frames are 663,168 cycles scaled to TICK = 16 (exactly 10,362 cycles), so
every snd change lands on the same sample as at the real rate.
"""
import pytest

from densha import audio_look as L
from densha.view import Mode

from test_vhdl_s4_audio import compare


@pytest.mark.nvc
def test_game_windows_vhdl_equal_twin():
    recs = L.game_recs("perfect")
    k_score = next(k for k, r in enumerate(recs) if r.out.view.mode == Mode.M_SCORE)
    total = 0
    for name, k0, k1 in (("start", 0, 400), ("stop", k_score - 30, k_score + 330)):
        stim, n = L.game_stim(recs, k0, k1, lead=10, tick=16)
        want, secs = compare(stim, n, "s4_game_" + name, 16)
        assert len(want[0]) > 200_000
        total += secs
    print("game windows: nvc %.1f s" % total)
