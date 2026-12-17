"""Stage 4: the game twin's snd_t, frame by frame, drives the audio twin
(tools/densha/audio_look.py game_stim), and the Look writes docs/s4.

Drafted with generative AI (Claude Opus, Stage 4 coder session).
"""
import os
import struct
import wave

import pytest

from densha import audio as A
from densha import audio_look as L
from densha import audio_tables as T
from densha import consts as C
from densha.view import Mode


@pytest.fixture(scope="module")
def recs():
    return L.game_recs("perfect")


def test_frame_to_cycle_scaling_is_exact():
    for tick in (16, 1024):
        stim, n = L.game_stim([], 0, 0, lead=3, tick=tick)
        assert [c for c, _ in stim] == [0] + [k * C.FRAME_CYCLES * tick // 1024 + 64 * tick // 1024
                                             for k in range(3)]
    with pytest.raises(ValueError):
        L.game_stim([], 0, 0, lead=3, tick=12)


def test_game_snd_converts_field_for_field(recs):
    s = recs[4].out.snd
    a = L.to_audio_snd(s)
    assert a.jingle == int(s.jingle) == 1 and a.jingle_go == 1
    assert tuple(a._fields) == tuple(s._fields)


def _sample_of_frame(j, tick=16):
    """First sample whose tick sees frame j's snd."""
    c = j * C.FRAME_CYCLES * tick // 1024 + 64 * tick // 1024
    p = 0
    while p * tick < c:
        p += 1
    return p


def test_departure_jingle_starts_on_the_frame_it_is_ordered(recs):
    lead = 10
    stim, n = L.game_stim(recs, 0, 300, lead=lead, tick=16)
    x = A.run(stim, n, 16)[0]
    start = _sample_of_frame(lead + 4)
    ramp = T.BIAS * T.BIAS_STEP
    # the chirp of frame 0 sounds after the ramp; silence between it and the jingle
    chirp = _sample_of_frame(lead + 0)
    assert chirp > ramp
    assert any(v != T.BIAS for v in x[chirp:chirp + T.CHIRP_LEN])
    assert all(v == T.BIAS for v in x[chirp + T.CHIRP_LEN + 2:start])
    assert x[start] != T.BIAS
    dur = sum(d for _, _, d in T.JINGLES[1]) * T.JTICK
    assert any(v != T.BIAS for v in x[start + dur - 3000:start + dur])


def test_victory_at_the_first_stop(recs):
    k_score = next(k for k, r in enumerate(recs) if r.out.view.mode == Mode.M_SCORE)
    assert recs[k_score].out.snd.jingle_go == 1 and int(recs[k_score].out.snd.jingle) == 2
    lead = 10
    k0 = k_score - 30
    stim, n = L.game_stim(recs, k0, k_score + 60, lead=lead, tick=16)
    x = A.run(stim, n, 16)[0]
    start = _sample_of_frame(lead + 30)
    assert x[start] != x[start - 1] or x[start + 1] != x[start - 1]


def test_look_writes_wavs_png_and_readme(tmp_path):
    names = L.build(str(tmp_path), game=False)
    with open(os.path.join(str(tmp_path), "README.txt")) as f:
        readme = f.read().splitlines()
    wavs = [n for n in names if n.endswith(".wav")]
    assert len(wavs) >= 9
    for n in wavs:
        assert any(line.startswith(n) for line in readme), n
        with wave.open(os.path.join(str(tmp_path), n)) as w:
            assert w.getnchannels() == 1 and w.getsampwidth() == 2
            assert w.getframerate() == 39062 and w.getnframes() > 1000
    assert "sevenseg_modes.png" in names
    assert os.path.getsize(os.path.join(str(tmp_path), "sevenseg_modes.png")) > 2000


def test_display_picture_digits_come_from_the_scan(tmp_path):
    rows = L.display_rows()
    assert len(rows) >= 10
    label, segs, dps = rows[0]
    assert len(segs) == 8 and all(0 <= s < 128 for s in segs)
    # the posture row reads rEdy PASS from the scanned segments, AN7 first
    ready = [r for r in rows if r[0].startswith("calibration, posture")][0]
    from densha import sevenseg as S
    want = [S.decode(g) for g in (S.G_S, S.G_S, S.G_A, S.G_P, S.G_Y, S.G_D, S.G_E, S.G_R)]
    assert ready[1] == want[::-1] or ready[1] == want


def test_result_row_comes_from_a_real_game(recs):
    """R62: the result row pairs a rank with the score that earned it."""
    from densha import sevenseg as S
    last = [r.out.view for r in recs if r.out.view.mode == Mode.M_RESULT][-1]
    row = [r for r in L.display_rows() if r[0].startswith("result")][0]
    g, _ = S.format_view(last)
    assert row[1] == [S.decode(x) for x in g]
    # the flat-out perfect game: 24 260, rank B (R155: was 28 200, rank A under R143)
    assert last.rank == 1 and last.score_bcd == 0x024260
