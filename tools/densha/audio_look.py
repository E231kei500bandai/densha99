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


# ------------------------------------------------------------------ the game
_RECS = {}


def game_recs(name):
    """Every frame of one game twin game (tools/densha/game_drive.py), cached."""
    if name not in _RECS:
        from densha import game_drive as GD
        _RECS[name] = GD.GAMES[name]()[1]
    return _RECS[name]


def to_audio_snd(s):
    """game.Snd -> audio.Snd, field for field (same names, same order)."""
    return A.Snd(*[int(v) for v in s])


def game_stim(recs, k0, k1, lead=10, tick=T.TICK_CYCLES):
    """snd of frames k0..k1-1 after `lead` silent frames, as an audio stimulus: frame j
    of the window applies at cycle j * FRAME_CYCLES + 64 (game_fsm's done comes about
    60 cycles after frame_tick), scaled by tick / 1024. Returns (stim, cycles)."""
    from densha import consts as C
    if (C.FRAME_CYCLES * tick) % 1024 or (64 * tick) % 1024:
        raise ValueError("tick must scale the frame exactly")
    fc = C.FRAME_CYCLES * tick // 1024
    off = 64 * tick // 1024
    snds = [A.SND_ZERO] * lead + [to_audio_snd(recs[k].out.snd) for k in range(k0, k1)]
    stim = [(0, A.SND_ZERO)] + [(j * fc + off, s) for j, s in enumerate(snds)]
    return stim, len(snds) * fc


def sample_of_frame(j, tick=T.TICK_CYCLES):
    from densha import consts as C
    c = j * C.FRAME_CYCLES * tick // 1024 + 64 * tick // 1024
    return -(-c // tick)


def game_excerpts(name="perfect"):
    """One game played continuously by the twin from reset, cut into the windows worth
    hearing, joined by 0.4 s of silence. Returns (samples, [(label, seconds)])."""
    from densha.view import Mode
    recs = game_recs(name)
    k_score = next(k for k, r in enumerate(recs) if r.out.view.mode == Mode.M_SCORE)
    horn = next(k for k, r in enumerate(recs) if r.out.snd.horn)
    over = next(k for k, r in enumerate(recs) if r.out.snd.overspeed)
    end = k_score + 330
    lead = 10
    stim, n = game_stim(recs, 0, end, lead=lead)
    x = A.run(stim, n)[0]
    wins = [("calibration chirp, departure jingle, pulling away", 0, 400),
            ("the horn at a whistle sign", horn - 60, horn + 120),
            ("over the limit on the yellow: the warble", over - 60, over + 240),
            ("the stop, the victory jingle, the next departure", k_score - 60, end)]
    out, marks = [], []
    gap = [T.BIAS] * int(0.4 * FS)
    for label, a, b in wins:
        marks.append((label, len(out) / FS))
        out += x[sample_of_frame(lead + a):sample_of_frame(lead + b)] + gap
    return out, marks


# ------------------------------------------------------------------ the display
def display_views():
    from densha.view import View, Mode, Banner
    run = View(mode=Mode.M_RUN, speed_bcd=0x065, dist_bcd=0x1500)
    app = run.replace(mode=Mode.M_APPROACH, speed_bcd=0x003, dist_bcd=0, dock=1)
    return [
        ("calibration, notches P2 B6, one corner switch up",
         View(mode=Mode.M_CALIB, p_notch=2, b_notch=6, sw=0x0001)),
        ("calibration, posture: rEdy PASS",
         View(mode=Mode.M_CALIB, banner=Banner.BN_CONTROLLER_READY, sw=0x03FF, b_notch=8)),
        ("depart: standing, 2,400 m to go", View(mode=Mode.M_DEPART, dist_bcd=0x2400)),
        ("run: 65 km/h, 1,500 m", run),
        ("overspeed, blink on (frame_ctr bit 3 = 0)",
         run.replace(speed_bcd=0x099, overspeed=1, frame_ctr=0)),
        ("overspeed, blink off (3.77 Hz)",
         run.replace(speed_bcd=0x099, overspeed=1, frame_ctr=8)),
        ("docking: 15 cm short", app.replace(err_bcd=0x015)),
        ("docking: 8 cm over", app.replace(err_bcd=0x008, err_over=1)),
        ("docking: dead centre", app.replace(err_bcd=0)),
        ("past the docking window (overrun)",
         app.replace(mode=Mode.M_SCORE, speed_bcd=0, dock=0, err_bcd=0x999, err_over=1)),
        _result_row(),
    ]


def _result_row():
    """The result screen of a real game: the perfect game's last frame (R62: the rank
    must be the one its score earns)."""
    from densha.view import Mode
    v = [r.out.view for r in game_recs("perfect") if r.out.view.mode == Mode.M_RESULT][-1]
    score = int("%x" % v.score_bcd)
    return ("result of a perfect game: rank %s, %s points" % ("ABCDE"[v.rank], format(score, ",")),
            v)


def display_rows():
    """[(label, seg by digit AN0..AN7, dp by digit)], read back from the twin's scan:
    each digit's segments are those driven while its anode is on."""
    from densha import sevenseg as S
    rows = []
    slot, blank = 50, 5
    for label, v in display_views():
        ch = S.scan([(0, v)], 8 * slot, slot, blank)
        segs, dps = [None] * 8, [None] * 8
        for t, an, seg, dp in ch:
            for d in range(8):
                if an == 0xFF ^ (1 << d):
                    segs[d], dps[d] = seg, dp
        rows.append((label, segs, dps))
    return rows


def draw_display(path):
    from PIL import Image, ImageDraw
    rows = display_rows()
    dw, dh, gap = 34, 58, 10
    left = 330
    w = left + 8 * (dw + gap) + 30
    rh = dh + 24
    img = Image.new("RGB", (w, rh * len(rows) + 20), (12, 12, 14))
    g = ImageDraw.Draw(img)
    on, off = (255, 40, 30), (48, 14, 12)
    t = 5                                       # segment thickness
    for r, (label, segs, dps) in enumerate(rows):
        y0 = 14 + r * rh
        g.text((14, y0 + dh // 2 - 6), label, fill=(210, 210, 210))
        for i in range(8):
            d = 7 - i                           # AN7 on the left
            x0 = left + i * (dw + gap) + (12 if i >= 4 else 0)
            seg, dp = segs[d], dps[d]
            boxes = {"a": (x0 + t, y0, x0 + dw - t, y0 + t),
                     "b": (x0 + dw - t, y0 + t, x0 + dw, y0 + dh // 2),
                     "c": (x0 + dw - t, y0 + dh // 2, x0 + dw, y0 + dh - t),
                     "d": (x0 + t, y0 + dh - t, x0 + dw - t, y0 + dh),
                     "e": (x0, y0 + dh // 2, x0 + t, y0 + dh - t),
                     "f": (x0, y0 + t, x0 + t, y0 + dh // 2),
                     "g": (x0 + t, y0 + dh // 2 - t // 2, x0 + dw - t, y0 + dh // 2 + t // 2)}
            for k, name in enumerate("abcdefg"):
                lit = not (seg >> (6 - k)) & 1          # active-low
                g.rectangle(boxes[name], fill=on if lit else off)
            g.rectangle((x0 + dw + 2, y0 + dh - t, x0 + dw + 2 + t, y0 + dh),
                        fill=on if dp == 0 else off)
    img.save(path)


# ------------------------------------------------------------------ the Look
def _clip(seq):
    """Render after the bias ramp, with 0.2 s of silence at the end."""
    lead = 2 * T.BIAS * T.BIAS_STEP
    return A.render([A.SND_ZERO] * lead + seq + [A.SND_ZERO] * int(0.2 * FS))[lead:]


def _pulses(field, n, every, **lv):
    seq = []
    for k in range(n):
        seq += [snd(**dict(lv, **{field: 1}))] + hold(snd(**lv), every - 1)
    return seq


def _jingle(j, extra=0.3, **lv):
    dur = sum(d for _, _, d in T.JINGLES[j]) * T.JTICK
    return [snd(jingle=j, jingle_go=1, **lv)] + hold(snd(jingle=j, **lv), dur + int(extra * FS))


SOUNDS = [
    ("horn.wav", "the two-tone horn, F#4 + B4, held 1 s and released",
     "while BTNU is held, in every mode",
     lambda: _clip(hold(snd(horn=1), SEC))),
    ("overspeed.wav", "overspeed warble, 1,000 / 1,500 Hz every 105 ms, 2 s",
     "while the displayed speed is above the line limit",
     lambda: _clip(hold(snd(overspeed=1), 2 * SEC))),
    ("power_cut.wav", "power-cut pip, 600 Hz, 52 ms in every 210 ms, 1.5 s",
     "while a brake notch and a power notch are both on",
     lambda: _clip(hold(snd(power_cut=1), int(1.5 * SEC)))),
    ("gap_blip.wav", "gap blip, 800 Hz for 40 ms, three of them 0.3 s apart",
     "when a switch is skipped (a new gap in the notch chain)",
     lambda: _clip(_pulses("gap_blip", 3, int(0.3 * FS)))),
    ("ok_chirp.wav", "calibration chirp, 1,200 -> 2,421 Hz in 52 ms, twice",
     "on the calibration screen when a switch bank reaches its posture",
     lambda: _clip(_pulses("ok_chirp", 2, int(0.4 * FS)))),
    ("hiss.wav", "emergency air hiss, a burst decaying to a steady hiss, 2 s, then released",
     "while the emergency brake (or ATS) is on and the train is moving",
     lambda: _clip(hold(snd(emg_hiss=1), 2 * SEC))),
    ("j_depart.wav", "departure jingle, D major, 1.1 s",
     "at READY... GO!, when each leg starts",
     lambda: _clip(_jingle(1))),
    ("j_victory.wav", "victory jingle, C major, five notes, 1.1 s",
     "at the station stop when the stop scores PERFECT, GREAT or LATE (game.TIER_OK)",
     lambda: _clip(_jingle(2))),
    ("j_fail.wav", "fail jingle, A minor, 1.5 s",
     "at a SHORT or OVERRUN stop, at a buffer collision, and at TIME OVER",
     lambda: _clip(_jingle(3))),
    ("horn_over_jingle.wav", "the victory jingle with the horn held over it",
     "whenever the driver sounds the horn during a jingle: the horn mutes the warning tones, never a jingle",
     lambda: _clip(_jingle(2, horn=1))),
]


def build(out=OUT, game=True):
    os.makedirs(out, exist_ok=True)
    names, readme = [], ["Densha 99 Stage 4 sounds, from the audio twin (tools/densha/audio.py),",
                         "bit for bit what src/audio_pwm.vhd plays. 16-bit mono, 39,062 Hz.",
                         "Regenerate: python3 tools/densha/audio_look.py", ""]
    for name, what, when, make in SOUNDS:
        write_wav(os.path.join(out, name), make())
        names.append(name)
        readme.append("%s - %s. Played %s." % (name, what, when))
    if game:
        x, marks = game_excerpts()
        write_wav(os.path.join(out, "game_perfect.wav"), x)
        names.append("game_perfect.wav")
        readme.append("game_perfect.wav - one perfect game played by the game twin, its snd_t "
                      "driving the audio twin frame by frame, cut to four moments: " +
                      "; ".join("%.1f s %s" % (t, l) for l, t in marks) + ".")
    draw_display(os.path.join(out, "sevenseg_modes.png"))
    names.append("sevenseg_modes.png")
    readme += ["", "sevenseg_modes.png - the eight-digit display in each mode, drawn from the "
               "segment and anode outputs of the display twin's scan."]
    with open(os.path.join(out, "README.txt"), "w") as f:
        f.write("\n".join(readme) + "\n")
    names.append("README.txt")
    return names


if __name__ == "__main__":
    if "--gate" in sys.argv:
        print_gate()
    else:
        for n in build():
            print("wrote", os.path.join(OUT, n))
