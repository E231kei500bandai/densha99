"""Stage 4: src/audio_pwm.vhd against the twin (tools/densha/audio.py), sample for
sample and PWM period for PWM period; the horn's frequency measured on the VHDL output.

Drafted with generative AI (Claude Opus, Stage 4 coder session).
"""
import os

import pytest

import nvc_util
from test_vhdl_s2_harness import first_difference

from densha import audio as A
from densha import audio_look as L
from densha import audio_tables as T

PKGS = [os.path.join(nvc_util.SRC, "densha_pkg.vhd"), os.path.join(nvc_util.SRC, "audio_pkg.vhd")]
DUT = os.path.join(nvc_util.SRC, "audio_pwm.vhd")
TB = os.path.join(nvc_util.HERE, "tb_s4_audio.vhd")
S0 = A.SND_ZERO


def run_tb(stim, n, name, tick, resets=()):
    """[(samples, highs) per segment], nvc seconds."""
    d = nvc_util.build_dir(name)
    rows = [(t, "N %d %s" % (t, " ".join(str(int(v)) for v in s))) for t, s in stim]
    rows += [(t, "R %d" % t) for t in resets]
    rows.sort(key=lambda r: r[0])
    path = os.path.join(d, "stim.txt")
    with open(path, "w") as f:
        for _, r in rows:
            f.write(r + "\n")
    outf = os.path.join(d, "out.txt")
    if os.path.exists(outf):
        os.remove(outf)
    _, secs, _ = nvc_util.simulate(PKGS + [DUT, TB], "tb_s4_audio", name,
                                   dict(STIM=path, OUTF=outf, N=n, TICK=tick))
    with open(outf) as f:
        lines = f.read().splitlines()
    assert lines and lines[-1] == "TB_S4_AUDIO PASS cycles=%d" % n, lines[-1:]
    segs = [([], [])]
    for l in lines[:-1]:
        w = l.split()
        if w[0] == "R":
            segs.append(([], []))
        else:
            assert int(w[1]) == len(segs[-1][0])
            segs[-1][0].append(int(w[2]))
            segs[-1][1].append(int(w[3]))
    return segs, secs


def compare(stim, n, name, tick, resets=()):
    want = A.run(stim, n, tick, resets)
    got, secs = run_tb(stim, n, name, tick, resets)
    assert len(got) == len(want)
    for k, (w, (gs, gh)) in enumerate(zip(want, got)):
        bad, first = first_difference(w, gs, "segment %d sample" % k)
        assert bad == 0, "{} of {} samples differ; first: {}".format(bad, len(w), first)
        hb = [min(x, tick) for x in A.bits(w, tick)]
        bad, first = first_difference(hb, gh, "segment %d high" % k)
        assert bad == 0, "{} of {} periods differ; first: {}".format(bad, len(w), first)
    return want, secs


class Stim(object):
    """Build a stimulus in samples: levels from a sample on, events as one-cycle pulses
    at a chosen cycle offset inside the period."""

    def __init__(self, tick):
        self.tick, self.cur, self.rows = tick, S0, [(0, S0)]

    def level(self, sample, off=0, **kw):
        self.cur = self.cur._replace(**kw)
        self.rows.append((sample * self.tick + off, self.cur))
        return self

    def pulse(self, sample, off, field, **kw):
        t = sample * self.tick + off
        self.cur = self.cur._replace(**kw)
        self.rows.append((t, self.cur._replace(**{field: 1})))
        self.rows.append((t + 1, self.cur))
        return self


@pytest.mark.nvc
def test_audio_fast_off_path_suite_equals_twin():
    """A_MIX, A_HORN_JINGLE, A_JRESTART, A_EV1, A_ENV, A_RST at TICK = 16."""
    tick = 16
    s = (Stim(tick)
         .level(2500, horn=1)                                    # horn alone
         .pulse(4000, 5, "jingle_go", jingle=1)                  # depart under the horn
         .level(9000, 3, overspeed=1)                            # muted by the horn
         .level(12000, horn=0)                                   # release; warble heard
         .pulse(20000, 11, "gap_blip")                           # between ticks
         .level(23000, power_cut=1, overspeed=0)
         .pulse(23000, 0, "ok_chirp")                            # exactly at a tick
         .pulse(26000, 15, "jingle_go", jingle=3)                # restart while playing
         .level(30000, 7, emg_hiss=1)
         .pulse(34000, 9, "jingle_go", jingle=0)                 # J_NONE stops it
         .level(36000, horn=1, emg_hiss=1, overspeed=1, power_cut=1)
         .pulse(36000, 1, "jingle_go", jingle=2)                 # everything at once
         .pulse(36500, 2, "ok_chirp")
         .pulse(37000, 4, "gap_blip")
         .level(50000, horn=0, emg_hiss=0, overspeed=0, power_cut=0)
         .level(51000, horn=1, jingle=1)
         .pulse(51500, 6, "jingle_go"))
    n = 60000 * tick
    resets = (52000 * tick + 7, 55000 * tick)
    want, secs = compare(s.rows, n, "s4_audio_fast", tick, resets)
    ramp = T.BIAS * T.BIAS_STEP                  # each segment starts with the bias ramp
    after = [x for seg in want for x in seg[ramp:]]
    assert len(want) == 3 and max(after) <= T.BIAS + T.AMP_SUM
    assert min(after) >= T.BIAS - T.AMP_SUM and max(after) > T.BIAS + 300
    print("fast suite: %d cycles in %.1f s of nvc" % (n, secs))


@pytest.mark.nvc
def test_audio_real_rate_pwm_bit_stream_equals_twin():
    """At 1,024 cycles per sample: the high time of every PWM period is the previous
    sample, for 4,500 periods with a reset in the middle of one."""
    tick = 1024
    s = (Stim(tick)
         .level(2100, 333, horn=1)
         .pulse(2300, 517, "jingle_go", jingle=2)
         .level(2600, 1023, overspeed=1, horn=0)
         .pulse(3000, 77, "gap_blip"))
    n = 4500 * tick
    _, secs = compare(s.rows, n, "s4_audio_real", tick, resets=(3500 * tick + 400,))
    print("real rate: %d cycles in %.1f s of nvc" % (n, secs))


@pytest.mark.nvc
def test_audio_vhdl_horn_frequency_and_spur():
    """The horn measured on the VHDL samples: F#4 and B4 within 0.5 cent, nothing that
    is not a harmonic above -30 dB."""
    tick = 16
    lead = 6000
    n = (lead + int(T.FS)) * tick
    got, secs = run_tb([(0, S0), (100 * tick, S0._replace(horn=1))], n, "s4_audio_horn", tick)
    x = got[0][0][lead:]
    f, db, at = L.spur(x, T.HORN_HZ)
    for g, h in zip(f, T.HORN_HZ):
        assert abs(L.cents(g, h)) < 0.5, (g, h)
    assert db < -30.0, (db, at)
    print("VHDL horn %.3f / %.3f Hz, spur %.1f dB, nvc %.1f s" % (f[0], f[1], db, secs))
