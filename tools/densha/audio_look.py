"""Densha 99 Stage 4 Look and sound analysis (offline: floats and numpy allowed).

Drafted with generative AI (Claude Opus, Stage 4 coder session).

  python3 tools/densha/audio_look.py           write docs/s4/ (WAVs, display PNG, README)
  python3 tools/densha/audio_look.py --gate    print the numeric sound gate (ruling R57)

The WAVs are the twin's sample stream (the average the board's low-pass filter
recovers from the PWM), written with the standard-library wave module at 39,062 Hz
(the true rate is 39,062.5 Hz: 0.02 cents flat).
"""
import os
import struct
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from densha import audio as A                 # noqa: E402
from densha import audio_tables as T          # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(PROJECT, "docs", "s4")
FS = T.FS
SEC = int(FS)                                 # samples in about one second


def snd(**kw):
    return A.SND_ZERO._replace(**kw)


def hold(s, n):
    return [s] * n


# ------------------------------------------------------------------ sound builders
def horn_only(n=SEC, lead=1000):
    return A.render(hold(snd(horn=1), lead + n))[lead:]


def overspeed_tone(which, n=SEC, lead=3000):
    """One tone of the warble held: the sequencer is forced by holding the level and
    taking the samples of one half (the test of the warble itself is separate)."""
    out = []
    a = A.Audio()
    s = snd(overspeed=1)
    for k in range(lead + n):
        a.oseq = (which << T.OS_HALF_LOG2)      # pin the half: a steady tone
        out.append(a.sample(s, 0, 0, 0))
    return out[lead:]


def pip_tone(n=SEC, lead=3000):
    out = []
    a = A.Audio()
    s = snd(power_cut=1)
    for k in range(lead + n):
        a.pseq = 0                               # pin "on": a steady tone
        out.append(a.sample(s, 0, 0, 0))
    return out[lead:]


def blip_tone(n=SEC, lead=3000):
    out = []
    a = A.Audio()
    for k in range(lead + n):
        a.xact, a.xkind, a.xcnt, a.xinc = 1, 0, 0, T.BLIP_INC   # held on: steady tone
        out.append(a.sample(A.SND_ZERO, 0, 0, 0))
    return out[lead:]


def everything(n=SEC):
    """Every level on, a jingle and a chirp started, the hiss burst: the mix bound."""
    seq = [snd(horn=1, emg_hiss=1, overspeed=1, power_cut=1, jingle=2, jingle_go=1,
               ok_chirp=1)] + hold(snd(horn=1, emg_hiss=1, overspeed=1, power_cut=1,
                                       jingle=2), n)
    without = [snd(emg_hiss=1, overspeed=1, power_cut=1, jingle=2, jingle_go=1,
                   ok_chirp=1)] + hold(snd(emg_hiss=1, overspeed=1, power_cut=1,
                                           jingle=2), n)
    lead = 2 * T.BIAS * T.BIAS_STEP              # past the bias ramp after reset
    return A.render(hold(A.SND_ZERO, lead) + seq)[lead:], \
        A.render(hold(A.SND_ZERO, lead) + without)[lead:]


# ------------------------------------------------------------------ analysis
def spectrum(x):
    import numpy as np
    x = np.asarray(x, dtype=float)
    x = x - x.mean()
    n = len(x)
    k = np.arange(n)
    w = (0.35875 - 0.48829 * np.cos(2 * np.pi * k / n) + 0.14128 * np.cos(4 * np.pi * k / n)
         - 0.01168 * np.cos(6 * np.pi * k / n))       # Blackman-Harris, -92 dB sidelobes
    mag = np.abs(np.fft.rfft(x * w))
    freqs = np.fft.rfftfreq(n, 1.0 / FS)
    return freqs, mag


def peak_hz(freqs, mag, near, width=20.0):
    import numpy as np
    sel = (freqs > near - width) & (freqs < near + width)
    i = np.argmax(np.where(sel, mag, 0))
    return freqs[i], mag[i]


def spur(x, f0s, guard=8.0):
    """(achieved f per tone, strongest non-harmonic component in dB below the weakest
    fundamental, its frequency). Harmonics k*f0 below Nyquist and DC are excluded
    within +-guard Hz."""
    import numpy as np
    freqs, mag = spectrum(x)
    fund = []
    for f0 in f0s:
        # refine the peak by parabolic interpolation on log magnitude
        f, m = peak_hz(freqs, mag, f0)
        i = int(np.argmin(np.abs(freqs - f)))
        a, b, c = np.log(mag[i - 1]), np.log(mag[i]), np.log(mag[i + 1])
        d = 0.5 * (a - c) / (a - 2 * b + c)
        fund.append((f + d * (freqs[1] - freqs[0]), m))
    keep = np.ones(len(freqs), dtype=bool)
    keep &= freqs > guard
    for f0 in f0s:
        k = 1
        while k * f0 < FS / 2 + guard:
            keep &= np.abs(freqs - k * f0) > guard
            k += 1
    i = int(np.argmax(np.where(keep, mag, 0)))
    ref = min(m for _, m in fund)
    return [f for f, _ in fund], 20 * np.log10(mag[i] / ref), freqs[i]


def cents(a, b):
    import math
    return 1200 * math.log(a / b, 2)


def gate():
    rows = []
    tones = [("horn F#4+B4", horn_only(), T.HORN_HZ),
             ("overspeed 1000", overspeed_tone(0), (1000.0,)),
             ("overspeed 1500", overspeed_tone(1), (1500.0,)),
             ("power-cut 600", pip_tone(), (600.0,)),
             ("gap blip 800", blip_tone(), (800.0,))]
    for name, x, f0s in tones:
        got, db, at = spur(x, f0s)
        rows.append((name, [(f0, g, cents(g, f0)) for f0, g in zip(f0s, got)], db, at))
    allv, nohorn = everything()
    return rows, (min(allv), max(allv)), (min(nohorn), max(nohorn))


def print_gate():
    rows, (lo, hi), (lo2, hi2) = gate()
    for name, fs, db, at in rows:
        tones = ", ".join("%.3f Hz for %.3f (%+.3f cents)" % (g, f0, c) for f0, g, c in fs)
        print("%-16s %s; strongest non-harmonic %.1f dB at %.0f Hz" % (name, tones, db, at))
    print("all voices (horn on): min %d max %d; without horn: min %d max %d; "
          "bound 512 +- %d" % (lo, hi, lo2, hi2, T.AMP_SUM))


# ------------------------------------------------------------------ WAV
def write_wav(path, samples):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(FS))
        w.writeframes(b"".join(struct.pack("<h", (s - T.BIAS) * 64) for s in samples))


if __name__ == "__main__":
    if "--gate" in sys.argv:
        print_gate()
