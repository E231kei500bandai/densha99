"""Densha 99 twin: audio_pwm, the synthesiser and its 1-bit PWM (architecture §6,
ruling R57). The specification src/audio_pwm.vhd is built to.

Drafted with generative AI (Claude Opus, Stage 4 coder session).

Hardware path: integer only; every register is width-checked once per sample.
Numbers and tables come from audio_tables.py (offline) and nothing else.

One sample period is TICK_CYCLES clock cycles, counted by c = 0..TICK-1:
  c = 0        CONTROL   levels read and pending events taken; jingle start or stop;
                         horn and hiss envelopes; sequencer clears; one-shot restart;
                         LFSR step; bias ramp (down from 1,023 after reset)
  c = 1..OSF   OSCILLATE the four oversampled squares (overspeed, power cut, one-shot,
                         jingle melody) step their 23-bit phase and add +amp or -amp;
                         at c = 1 also the two horn phases and the bass phase (20 bits)
  c = OSF + 1  MIX       the voices, the horn muting the warning voices (warble, pip and
                         the blip/chirp one-shot), a two-tap average,
                         bias -> the next sample; ADVANCE sequencers, one-shot,
                         jingle steps and the melody envelope
  c = TICK - 1           the sample goes to the PWM, which plays it in the next period:
                         aud_bit = '1' for the first `sample` cycles of that period, and
                         for the whole period when the sample is 1,023 (the reset value).
In reset the sample is 1,023 and the pin is released; the bias then ramps down to 512
and the voices stay muted until it arrives (ruling R62).
Levels (horn, emg_hiss, overspeed, power_cut, jingle) are the values at c = 0. An event
(gap_blip, ok_chirp, jingle_go) counts at the first c = 0 at or after its rising edge;
after reset the value at the first cycle is compared with '0'.
"""
from collections import namedtuple

from . import audio_tables as T
from . import hw

Snd = namedtuple("Snd", "horn emg_hiss overspeed power_cut gap_blip ok_chirp jingle jingle_go")
SND_ZERO = Snd(0, 0, 0, 0, 0, 0, 0, 0)

PH_MASK = (1 << T.PH_BITS) - 1
PHO_MASK = (1 << T.PHO_BITS) - 1
SEQ_MASK = (1 << T.SEQ_BITS) - 1
PH_MSB = T.PH_BITS - 1
PHO_MSB = T.PHO_BITS - 1
ACC_BITS = 12                   # signed sum of OSF values of +-80 at most: +-640
MIX_BITS = 11                   # signed voice sum: +-503
SMP_BITS = T.PWM_BITS


def _sq(ph, msb, amp):
    return amp if (ph >> msb) & 1 else -amp


def lfsr_step(x):
    """23-bit Galois LFSR, x^23 + x^18 + 1, shifting right (audio_tables)."""
    lsb = x & 1
    x = x >> 1
    if lsb:
        x ^= T.LFSR_TAPS
    return x


def tri(ph):
    """Lab 5 tone fold of the top 12 phase bits, magnitude >> BASS_SHIFT: -63..63."""
    q = (ph >> (T.PH_BITS - 2)) & 3
    idx = (ph >> (T.PH_BITS - 12)) & 1023
    m = idx if q in (0, 2) else 1023 - idx
    t = m >> T.BASS_SHIFT
    return -t if q >= 2 else t


class Audio(object):
    """The register state of audio_pwm; sample() is one sample period."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.henv = self.hpre = 0
        self.hph = [0, 0]
        self.nenv = self.npre = 0
        self.e_q = 0
        self.lfsr = T.LFSR_SEED
        self.os_on = self.oseq = 0
        self.pc_on = self.pseq = 0
        self.xact = self.xkind = self.xcnt = 0
        self.xinc = 0
        self.jact = self.jstep = self.tleft = self.tpre = 0
        self.menv = self.mpre = 0
        self.bph = self.binc = self.bon = 0
        self.ph = [0, 0, 0, 0]          # overspeed, power cut, one-shot, melody (23 bits)
        self.tot_q = 0
        self.bias = T.BIAS_START
        self.bpre = 0
        self.nxt = T.BIAS_START

    # ---------------------------------------------------------------- helpers
    def _start_note(self):
        self.tleft = hw.rom(T.STEP_DUR, self.jstep, "STEP_DUR")
        self.tpre = 0
        self.menv = T.MEL_AMP
        self.mpre = 0
        self.ph[3] = 0

    @staticmethod
    def _ramp(env, pre, period, up, lim):
        """One envelope step toward lim: (env, pre)."""
        if (up and env < lim) or (not up and env > lim):
            pre = pre + 1
            if pre >= period:
                return (env + 1 if up else env - 1), 0
            return env, pre
        return env, 0

    # ---------------------------------------------------------------- one sample
    def sample(self, s, blip_ev, chirp_ev, go_ev):
        """s: the levels at c = 0 (an Snd; its event fields are ignored here). The three
        *_ev are the latched events. Returns the sample computed in this period."""
        # CONTROL
        if go_ev:
            if s.jingle == 0:
                self.jact = 0
            else:
                self.jact = 1
                self.jstep = hw.rom(T.JSTART, s.jingle, "JSTART")
                self._start_note()
        if s.horn:
            self.henv, self.hpre = self._ramp(self.henv, self.hpre, T.HORN_ATK, True, T.HORN_AMP)
        else:
            self.henv, self.hpre = self._ramp(self.henv, self.hpre, T.HORN_REL, False, 0)
        if s.emg_hiss and not self.e_q:
            self.nenv, self.npre = T.HISS_AMP, 0
        elif s.emg_hiss:
            self.nenv, self.npre = self._ramp(self.nenv, self.npre, T.HISS_DEC, False, T.HISS_SUS)
        else:
            self.nenv, self.npre = self._ramp(self.nenv, self.npre, T.HISS_REL, False, 0)
        self.e_q = s.emg_hiss
        self.os_on = s.overspeed
        if not s.overspeed:
            self.oseq = 0
        self.pc_on = s.power_cut
        if not s.power_cut:
            self.pseq = 0
        if chirp_ev:
            self.xact, self.xkind, self.xcnt, self.xinc = 1, 1, 0, T.CHIRP_INC0
        elif blip_ev:
            self.xact, self.xkind, self.xcnt, self.xinc = 1, 0, 0, T.BLIP_INC
        self.lfsr = lfsr_step(self.lfsr)
        if self.bias > T.BIAS:
            self.bias, self.bpre = self._ramp(self.bias, self.bpre, T.BIAS_STEP, False, T.BIAS)

        # OSCILLATE (c = 1: the per-sample voices)
        for k in (0, 1):
            self.hph[k] = (self.hph[k] + T.HORN_INC[k]) & PH_MASK
        bnote = hw.rom(T.STEP_BASS, self.jstep, "STEP_BASS")
        want = 1 if (self.jact and bnote != 0) else 0
        if want:
            self.binc = hw.rom(T.NOTE_INC, bnote, "NOTE_INC")
        old = self.bph
        self.bph = (self.bph + self.binc) & PH_MASK
        if ((old ^ self.bph) >> PH_MSB) & 1:
            self.bon = want                     # on and off only at a zero crossing
        # (c = 1..OSF: the oversampled squares)
        mnote = hw.rom(T.STEP_MEL, self.jstep, "STEP_MEL")
        incs = (T.OS_INC[(self.oseq >> T.OS_HALF_LOG2) & 1], T.PC_INC, self.xinc,
                hw.rom(T.NOTE_INC, mnote, "NOTE_INC") if self.jact else 0)
        amps = (T.OS_AMP if self.os_on else 0,
                T.PC_AMP if (self.pc_on and self.pseq < T.PC_ON) else 0,
                T.X1_AMP if self.xact else 0,
                self.menv if (self.jact and mnote != 0) else 0)
        acc = [0, 0, 0, 0]
        for k in range(4):
            p, i, a = self.ph[k], incs[k], amps[k]
            if a == 0:
                p = (p + (i << T.OSF_LOG2)) & PHO_MASK
            else:
                total = 0
                for _ in range(T.OSF):
                    p = (p + i) & PHO_MASK
                    total += a if (p >> PHO_MSB) & 1 else -a
                acc[k] = hw.s(total, ACC_BITS, "acc")
            self.ph[k] = p

        # MIX
        v = [a >> T.OSF_LOG2 for a in acc]
        horn = _sq(self.hph[0], PH_MSB, self.henv) + _sq(self.hph[1], PH_MSB, self.henv)
        noise = self.nenv if self.lfsr & 1 else -self.nenv
        bass = tri(self.bph) if self.bon else 0
        tot = horn + v[3] + bass + noise
        if self.henv == 0:                      # the horn mutes the warning voices
            tot += v[0] + v[1] + v[2]
        tot = hw.s(tot, MIX_BITS, "tot")
        if self.bias == T.BIAS:
            nxt = T.BIAS + hw.s((tot + self.tot_q) >> 1, MIX_BITS, "avg")
        else:
            nxt = self.bias
        self.tot_q = tot
        self.nxt = hw.u(nxt, SMP_BITS, "sample")

        # ADVANCE
        if self.os_on:
            self.oseq = (self.oseq + 1) & SEQ_MASK
        if self.pc_on:
            self.pseq = (self.pseq + 1) & SEQ_MASK
        if self.xact:
            self.xcnt += 1
            if self.xkind:
                self.xinc += T.CHIRP_DINC
            if self.xcnt == (T.CHIRP_LEN if self.xkind else T.BLIP_LEN):
                self.xact = 0
        if self.jact:
            self.menv, self.mpre = self._ramp(self.menv, self.mpre, T.MEL_DEC, False, T.MEL_SUS)
            self.tpre += 1
            if self.tpre == T.JTICK:
                self.tpre = 0
                self.tleft -= 1
                if self.tleft == 0:
                    if hw.rom(T.STEP_LAST, self.jstep, "STEP_LAST"):
                        self.jact = 0
                    else:
                        self.jstep += 1
                        self._start_note()
        self._check()
        return self.nxt

    def _check(self):
        for v, b, n in ((self.henv, 7, "henv"), (self.hpre, 4, "hpre"),
                        (self.nenv, 6, "nenv"), (self.npre, 8, "npre"),
                        (self.lfsr, T.LFSR_BITS, "lfsr"), (self.oseq, T.SEQ_BITS, "oseq"),
                        (self.pseq, T.SEQ_BITS, "pseq"), (self.xcnt, T.X1_CNT_BITS, "xcnt"),
                        (self.xinc, T.INC_BITS, "xinc"), (self.jstep, 5, "jstep"),
                        (self.tleft, 5, "tleft"), (self.tpre, 10, "tpre"),
                        (self.menv, 7, "menv"), (self.mpre, 6, "mpre"),
                        (self.binc, T.INC_BITS, "binc"), (self.bias, 10, "bias"),
                        (self.bpre, 2, "bpre")):
            hw.u(v, b, n)
        hw.s(self.tot_q, MIX_BITS, "tot_q")


# -------------------------------------------------------------------- cycle level
def _value(stim, j, t):
    """Advance index j over stim (sorted (cycle, Snd)) to the last entry <= t."""
    while j + 1 < len(stim) and stim[j + 1][0] <= t:
        j += 1
    return j


def run(stim, n, tick=T.TICK_CYCLES, resets=()):
    """The samples of every complete period, per reset segment.

    stim: [(cycle, Snd)] sorted, the first at cycle 0; cycle t is the t-th rising edge
    after the first reset is released, and an entry is in effect from its edge on.
    resets: edges with rst = '1' (each restarts the period count at the next edge).
    n: edges simulated. Returns [samples of segment 0, samples of segment 1, ...];
    a period counts if its last edge (c = TICK - 1) comes before the segment ends."""
    if tick < T.OSF + 3 or tick > T.TICK_CYCLES:
        raise ValueError("tick must be OSF + 3 .. TICK_CYCLES")
    segs = []
    starts = [0] + [r + 1 for r in sorted(resets)]
    ends = sorted(resets) + [n]
    for s, e in zip(starts, ends):
        a = Audio()
        out = []
        j = 0
        prev_t0 = None
        t0 = s
        while t0 + tick - 1 < e:
            j_prev = j
            j = _value(stim, j, t0)
            lv = stim[j][1]
            ev = [0, 0, 0]
            if prev_t0 is None:                 # first tick: compare with '0'
                ev = [lv.gap_blip, lv.ok_chirp, lv.jingle_go]
            else:
                # a rising edge at an entry k with prev_t0 < cycle_k <= t0
                for k in range(j_prev + 1, j + 1):
                    if stim[k][0] <= prev_t0:
                        continue
                    o, w = stim[k - 1][1], stim[k][1]
                    if w.gap_blip and not o.gap_blip:
                        ev[0] = 1
                    if w.ok_chirp and not o.ok_chirp:
                        ev[1] = 1
                    if w.jingle_go and not o.jingle_go:
                        ev[2] = 1
            out.append(a.sample(lv, ev[0], ev[1], ev[2]))
            prev_t0 = t0
            t0 += tick
        segs.append(out)
    return segs


def bits(samples, tick=T.TICK_CYCLES):
    """High cycles of aud_bit in each period of one segment: period 0 plays the reset
    value 1,023, then sample p plays in period p + 1; 1,023 means the whole period,
    anything else is capped at the period."""
    full = T.BIAS_START
    return [tick] + [tick if (x == full or x >= tick) else x for x in samples[:-1]]


def render(levels_per_sample, events=None):
    """Sample-level driver for tools and tests: levels_per_sample is a list of Snd (one
    per sample); an event field set in a sample's Snd fires once at that sample when
    it was clear in the previous one. Returns the samples."""
    a = Audio()
    out = []
    prev = SND_ZERO
    for s in levels_per_sample:
        out.append(a.sample(s, 1 if s.gap_blip and not prev.gap_blip else 0,
                            1 if s.ok_chirp and not prev.ok_chirp else 0,
                            1 if s.jingle_go and not prev.jingle_go else 0))
        prev = s
    return out
