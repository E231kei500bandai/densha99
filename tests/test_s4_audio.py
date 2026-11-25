"""Stage 4 twin: audio_pwm (tools/densha/audio.py), architecture §6 and ruling R57.

Drafted with generative AI (Claude Opus, Stage 4 coder session).

The off-path cases of the Stage 4 design (A_MIX, A_HORN_JINGLE, A_JRESTART, A_EV1,
A_ENV, A_RST) and the numeric sound gate: achieved frequency, strongest non-harmonic
component, mix bounds.
"""
import pytest

from densha import audio as A
from densha import audio_tables as T
from densha import audio_look as L

S0 = A.SND_ZERO
LEAD = 2 * T.BIAS * T.BIAS_STEP            # samples past the bias ramp


def snd(**kw):
    return S0._replace(**kw)


def settle(seq):
    """Render after the bias ramp; returns the samples of seq only."""
    return A.render([S0] * LEAD + seq)[LEAD:]


def diff(a, b):
    """(count of differing items, first index): never assert == on long lists."""
    bad = [i for i, (p, q) in enumerate(zip(a, b)) if p != q]
    bad += list(range(min(len(a), len(b)), max(len(a), len(b))))
    return len(bad), (bad[0] if bad else None)


def same(a, b):
    return diff(a, b)[0] == 0


def quiet(x):
    return [i for i, v in enumerate(x) if v != T.BIAS]


# ------------------------------------------------------------------ tables
def test_horn_increments_and_every_note_within_a_third_of_a_cent():
    assert T.HORN_INC == (9932, 13258)
    worst = 0.0
    for inc, f in list(zip(T.HORN_INC, T.HORN_HZ)) + list(zip(T.OS_INC, T.OS_HZ)) + [
            (T.PC_INC, T.PC_HZ), (T.BLIP_INC, T.BLIP_HZ), (T.CHIRP_INC0, T.CHIRP_HZ0)] + [
            (i, T.note_hz(n)) for i, n in zip(T.NOTE_INC[1:], T.NOTES[1:])]:
        worst = max(worst, abs(T.cents(T.hz_of(inc), f)))
    assert worst < 0.3, worst


def test_jingles_are_short_and_victory_has_five_notes():
    for j, steps in T.JINGLES.items():
        assert sum(d for _, _, d in steps) * T.JTICK / T.FS <= 2.5
    assert len([m for m, _, _ in T.JINGLES[2] if m != "-"]) == 5
    assert T.AMP_SUM == 503


# ------------------------------------------------------------------ the gate
@pytest.mark.parametrize("name, build, f0s", [
    ("horn", L.horn_only, T.HORN_HZ),
    ("os1000", lambda: L.overspeed_tone(0), (1000.0,)),
    ("os1500", lambda: L.overspeed_tone(1), (1500.0,)),
    ("pc600", L.pip_tone, (600.0,)),
    ("blip800", L.blip_tone, (800.0,)),
])
def test_gate_frequency_and_no_spur_above_minus_30db(name, build, f0s):
    got, db, at = L.spur(build(), f0s)
    for g, f in zip(got, f0s):
        assert abs(L.cents(g, f)) < 0.5, (name, g, f)
    assert db < -30.0, "%s: %.1f dB at %.0f Hz" % (name, db, at)


def test_a_mix_everything_at_once_stays_inside_the_bound():
    allv, nohorn = L.everything()
    for x in (allv, nohorn):
        assert T.BIAS - T.AMP_SUM <= min(x) and max(x) <= T.BIAS + T.AMP_SUM
    assert max(allv) > T.BIAS + 300 and min(nohorn) < T.BIAS - 200    # loud, not muted


# ------------------------------------------------------------------ behaviour
def test_reset_ramps_the_bias_then_holds_silence():
    x = A.render([S0] * 4000)
    assert x[0] == 0 and x[T.BIAS * T.BIAS_STEP - 1] == T.BIAS
    assert x[T.BIAS * T.BIAS_STEP - 2] == T.BIAS - 1
    assert all(b >= a for a, b in zip(x, x[1:])) and set(x[2048:]) == {T.BIAS}


def test_horn_envelope_attack_and_release():
    a = A.Audio()
    on, off = snd(horn=1), S0
    for k in range(T.HORN_AMP * T.HORN_ATK):
        assert a.henv < T.HORN_AMP
        a.sample(on, 0, 0, 0)
    assert a.henv == T.HORN_AMP
    seen = [a.henv]
    for k in range(T.HORN_AMP * T.HORN_REL):
        a.sample(off, 0, 0, 0)
        seen.append(a.henv)
    assert seen[-1] == 0 and all(0 <= p - q <= 1 for p, q in zip(seen, seen[1:]))
    assert seen.count(T.HORN_AMP) == T.HORN_REL


def test_horn_mutes_the_warnings_but_not_the_jingle_or_hiss():
    n = 6000
    horn = settle([snd(horn=1)] * n)
    for w in (dict(overspeed=1), dict(power_cut=1)):
        assert diff(settle([snd(horn=1, **w)] * n)[10:], horn[10:]) == (0, None)
    blip = settle([snd(horn=1, gap_blip=1)] + [snd(horn=1)] * (n - 1))
    assert diff(blip[10:], horn[10:]) == (0, None)          # muted once the horn envelope is above zero
    jingle = settle([snd(horn=1, jingle=1, jingle_go=1)] + [snd(horn=1, jingle=1)] * (n - 1))
    hiss = settle([snd(horn=1, emg_hiss=1)] * n)
    assert not same(jingle, horn) and not same(hiss, horn)


def test_a_horn_jingle_steps_keep_time_under_the_horn():
    def steps(horn):
        a = A.Audio()
        seq = []
        a.sample(snd(horn=horn, jingle=2), 0, 0, 1)
        for k in range(50_000):
            seq.append((a.jact, a.jstep))
            a.sample(snd(horn=horn, jingle=2), 0, 0, 0)
        return seq
    assert diff(steps(1), steps(0)) == (0, None)


def test_jingle_lengths_and_end():
    for j in (1, 2, 3):
        a = A.Audio()
        a.sample(snd(jingle=j), 0, 0, 1)
        n = 1
        while a.jact:
            a.sample(snd(jingle=j), 0, 0, 0)
            n += 1
        assert n == sum(d for _, _, d in T.JINGLES[j]) * T.JTICK, j


def test_a_jrestart_new_jingle_restarts_and_none_stops():
    a = A.Audio()
    a.sample(snd(jingle=1), 0, 0, 1)
    for k in range(7000):
        a.sample(snd(jingle=1), 0, 0, 0)
    assert a.jact and a.jstep > T.JSTART[1]
    a.sample(snd(jingle=3), 0, 0, 1)
    assert a.jact and a.jstep == T.JSTART[3] and a.tleft == T.STEP_DUR[T.JSTART[3]]
    a.sample(snd(jingle=0), 0, 0, 1)
    assert not a.jact
    # the level alone (no go) never starts one
    b = A.Audio()
    for k in range(100):
        b.sample(snd(jingle=2), 0, 0, 0)
    assert not b.jact


def test_bass_switches_only_at_a_zero_crossing():
    a = A.Audio()
    a.sample(snd(jingle=3), 0, 0, 1)
    changes = 0
    prev = a.bon
    while a.jact or a.bon:
        a.sample(snd(jingle=3), 0, 0, 0)
        if a.bon != prev:
            changes += 1
            assert abs(A.tri(a.bph)) <= 2, A.tri(a.bph)
        prev = a.bon
    assert changes >= 2


def test_a_env_overspeed_drops_silent_and_restarts_on_the_low_tone():
    a = A.Audio()
    for k in range(5000):
        a.sample(snd(overspeed=1), 0, 0, 0)
    assert (a.oseq >> T.OS_HALF_LOG2) & 1 == 1          # into the high tone
    a.sample(S0, 0, 0, 0)
    assert a.oseq == 0 and not a.os_on
    a.sample(snd(overspeed=1), 0, 0, 0)
    assert a.oseq == 1                                   # it played the low tone


def test_warble_and_pip_timing():
    x = settle([snd(power_cut=1)] * 20_000)
    loud = quiet(x)
    # on for PC_ON samples of each 8,192 (+1 for the two-tap average's tail)
    for start in (0, 8192, 16384):
        inside = [i for i in loud if start <= i < start + 8192]
        assert inside[0] == start and inside[-1] <= start + T.PC_ON
    a = A.Audio()
    tones = []
    for k in range(3 * 4096):
        tones.append((a.oseq >> T.OS_HALF_LOG2) & 1)
        a.sample(snd(overspeed=1), 0, 0, 0)
    assert set(tones[:4096]) == {0} and set(tones[4096:8192]) == {1} and tones[8192] == 0


def test_blip_and_chirp_lengths():
    x = settle([snd(gap_blip=1)] + [S0] * 5000)
    loud = quiet(x)
    assert loud[0] == 0 and T.BLIP_LEN - 1 <= loud[-1] <= T.BLIP_LEN
    a = A.Audio()
    a.sample(S0, 0, 1, 0)
    n = 1
    while a.xact:
        a.sample(S0, 0, 0, 0)
        n += 1
    assert n == T.CHIRP_LEN and a.xinc == T.CHIRP_INC0 + T.CHIRP_LEN * T.CHIRP_DINC


def test_hiss_burst_sustain_release():
    a = A.Audio()
    a.sample(snd(emg_hiss=1), 0, 0, 0)
    assert a.nenv == T.HISS_AMP
    for k in range((T.HISS_AMP - T.HISS_SUS) * T.HISS_DEC + 100):
        a.sample(snd(emg_hiss=1), 0, 0, 0)
    assert a.nenv == T.HISS_SUS
    for k in range(T.HISS_SUS * T.HISS_REL):
        a.sample(S0, 0, 0, 0)
    assert a.nenv == 0


def test_lfsr_is_maximal():
    a = A.Audio()
    seen = a.lfsr
    for k in range(1, 70000):
        a.sample(S0, 0, 0, 0)
        if a.lfsr == seen:
            break
    assert k == 65535


# ------------------------------------------------------------------ cycle level
TICK = 16


def test_a_ev1_one_cycle_event_at_every_phase_counts_at_the_next_tick():
    n = TICK * 3000
    p = 2000
    ref = A.run([(0, S0), (p * TICK, snd(gap_blip=1)), (p * TICK + 1, S0)], n, TICK)[0]
    later = A.run([(0, S0), ((p + 1) * TICK, snd(gap_blip=1)),
                   ((p + 1) * TICK + 1, S0)], n, TICK)[0]
    assert not same(ref, later)
    for off in range(1, TICK):
        t = p * TICK + off
        got = A.run([(0, S0), (t, snd(gap_blip=1)), (t + 1, S0)], n, TICK)[0]
        assert diff(got, later) == (0, None), off


def test_event_held_two_frames_fires_once():
    n = TICK * 6000
    one = A.run([(0, S0), (TICK * 2100 + 3, snd(gap_blip=1)),
                 (TICK * 2100 + 4, S0)], n, TICK)[0]
    two = A.run([(0, S0), (TICK * 2100 + 3, snd(gap_blip=1)),
                 (TICK * 3400, S0)], n, TICK)[0]
    assert diff(one, two) == (0, None)


def test_level_between_ticks_is_not_seen():
    n = TICK * 3000
    base = A.run([(0, S0)], n, TICK)[0]
    blink = A.run([(0, S0), (TICK * 2500 + 1, snd(horn=1)), (TICK * 2501 - 1, S0)],
                  n, TICK)[0]
    assert diff(blink, base) == (0, None)


def test_a_rst_reset_mid_note_restarts_from_reset():
    n = TICK * 9000
    r = TICK * 4000 + 7
    stim = [(0, snd(horn=1, jingle=2, jingle_go=1)), (5, snd(horn=1, jingle=2))]
    segs = A.run(stim, n, TICK, resets=(r,))
    assert len(segs) == 2
    # after the reset: the levels held, no event (jingle_go is low), from reset state
    fresh = A.run([(0, snd(horn=1, jingle=2))], n - r - 1, TICK)[0]
    assert diff(segs[1], fresh) == (0, None) and segs[1][0] == 0
    assert len(segs[0]) == 4000 and not same(segs[0], segs[1][:4000])


def test_pwm_bits_follow_the_previous_sample():
    x = A.run([(0, snd(horn=1))], 1024 * 3000, 1024)[0]
    b = A.bits(x)
    assert b[0] == 0 and diff(b[1:], x[:-1]) == (0, None)


def test_run_matches_render_at_sample_level():
    seq = ([S0] * 2500 + [snd(horn=1, overspeed=1, jingle=1, jingle_go=1)]
           + [snd(horn=1, overspeed=1, jingle=1)] * 3000 + [snd(gap_blip=1)] + [S0] * 3000)
    stim = [(k * TICK, s) for k, s in enumerate(seq)]
    assert diff(A.run(stim, len(seq) * TICK, TICK)[0], A.render(seq)) == (0, None)
