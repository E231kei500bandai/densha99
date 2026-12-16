"""Stage 2 under nvc: console_input through the frame chain, against the twin.

Drafted with generative AI (Claude Opus, Stage 2 coder session).
Each test names the off-path case of the Stage 2 design (section A2) it covers.
"""
import random

import pytest

from test_vhdl_s2_harness import assert_same, run_chain, twin_chain

from densha import console as K
from densha import consts as C
from densha import drive as D

SW = lambda *bits: sum(1 << b for b in bits)          # noqa: E731
F, N = 64, 8
OFF = D.Ctrl(0, 1, 0, 0)


def check(script, name, **kw):
    frames, rgb, resets, _ = run_chain(script, name, **kw)
    want_f, want_rgb = twin_chain(script, kw.get("rst_at", -1))
    assert_same(want_f, frames, "frame")
    keys = sorted(set(want_rgb) | set(rgb))
    assert_same([want_rgb.get(k) for k in keys], [rgb.get(k) for k in keys], "rgb frame")
    return frames, rgb, resets


def sweep_words():
    """Throttle and brake bars up and down, gaps in both banks, buttons, EB."""
    w = []
    for p in range(7):
        w += [(((1 << p) - 1) << 10) & 0xFC00] * 3                            # R138: from SW10
    for b in range(9):
        w += [((((1 << b) - 1) << (10 - b)) & 0x3FC) | 0xFC00] * 3
    w += [SW(9, 7, 6)] * 9 + [SW(10, 12, 13)] * 9 + [SW(11, 9, 2)] * 9        # gaps
    # R138 EB: armed (SW1), dump (SW0), both up and both down do nothing, armed, clear
    w += [SW(1)] * 4 + [SW(0)] * 9 + [SW(1, 0)] * 4 + [0] * 3 + [SW(1)] * 3
    w += [SW(0, 10, 11) | 0x3FC] * 9 + [SW(9, 0)] * 9                         # dump with power, with a gap
    w += [SW(K.BTNC_BIT)] * 3 + [SW(K.BTNU_BIT, 3)] * 3 + [0] * 3
    return w


@pytest.mark.nvc
def test_s2_console_sweep_gaps_eb_leds():
    w = sweep_words()
    ctrl = [D.CTRL_DRIVE] * len(w)
    for i in range(60, 75):
        ctrl[i] = OFF                                     # strobes off: LEDs mirror (R7)
    for i in range(len(w) - 30, len(w) - 20):
        ctrl[i] = OFF
    frames, rgb, _ = check(D.from_frames(w, F, N, ctrl), "s2_con_sweep")
    assert max(rgb.values()) == F >> 2 and len(frames) == len(w)


@pytest.mark.nvc
def test_s2_console_bounce():
    """Switches bouncing: runs shorter than N never reach the snapshot."""
    rnd = random.Random(487)
    ev, c, word = [], 3, 0
    for frame in range(1, 40):
        base = frame * F
        target = rnd.randrange(1 << 18)
        c = base + 2
        for _ in range(rnd.randrange(1, 6)):              # bounces on random bits
            word ^= 1 << rnd.randrange(18)
            ev.append((c, word))
            c += rnd.randrange(1, N)
        if frame % 3:
            word = target
            ev.append((c, word))
    script = D.Script(F, N, ev, [D.CTRL_DRIVE] * 42)
    check(script, "s2_con_bounce")


@pytest.mark.nvc
@pytest.mark.parametrize("length,seen", [(N - 1, 0), (N, 1)])
def test_s2_console_debounce_boundary(length, seen):
    """A pulse of N-1 cycles never appears; one of N appears, timed so that q is
    up exactly on the snapshot edge (pin to q is N + 2 cycles)."""
    ev = []
    for i, bit in enumerate((0, 5, 9, 10, 15, K.BTNC_BIT, K.BTNU_BIT)):
        t = (2 + i) * F                                   # the snapshot edge of frame 2+i
        p = t - N - 2
        ev += [(p, 1 << bit), (p + length, 0)]
    frames, _, _ = check(D.Script(F, N, ev, [D.CTRL_DRIVE] * 10), "s2_con_bnd{}".format(length))
    lit = sum(1 for r in frames if r[2] or r[3] or r[4])
    assert lit == 7 * seen


@pytest.mark.nvc
def test_s2_console_both_hands_straddle():
    """Both banks move in one frame: same snapshot, or split by one cycle."""
    late = 2 * F - N - 1
    s = D.Script(F, N, [(F + 5, SW(15)), (late, SW(15, 9)), (3 * F + 3, SW(15, 14, 9, 8)),
                        (5 * F - N - 2, SW(15, 14, 13, 9, 8, 7))], [D.CTRL_DRIVE] * 7)
    frames, _, _ = check(s, "s2_con_hands")
    assert [(r[5], r[6]) for r in frames] == [(0, 0), (0, 0), (1, 0), (1, 1), (2, 2), (3, 3),
                                              (3, 3)]


@pytest.mark.nvc
def test_s2_console_full_length_debounce():
    """The default generic: DEBOUNCE_CYCLES = 400 000 cycles exactly."""
    n = C.DEBOUNCE_CYCLES
    fl = 200_000
    t1, t2 = 3 * fl, 5 * fl
    ev = [(t1 - n - 2, SW(9)), (t1 - n - 2 + n - 1, 0),            # N-1: never seen
          (t2 - n - 2, SW(10)), (t2 + 100, 0)]                     # N: seen at frame 5
    frames, _, _ = check(D.Script(fl, n, ev, [D.CTRL_DRIVE] * 7), "s2_con_full",
                         use_default_deb=True)
    assert [r[2] for r in frames] == [0, 0, 0, 0, 0, SW(10), SW(10)]


@pytest.mark.nvc
@pytest.mark.parametrize("offset", [5, 40])
def test_s2_console_reset_mid_frame(offset):
    """Reset during the physics step (offset 5) and during a debounce count
    (offset 40, an input changed 3 cycles before): everything clears, then the
    console reads the held pins afresh."""
    w = [0xFC00] * 20 + [0xFC00 | SW(9, 1, 0)] * 10
    s = D.from_frames(w, F, N)
    rst_at = 29 * F + offset
    s = D.Script(F, N, s.events + [(rst_at - 3, 0xFC00 | SW(9, 8, 1, 0))], [D.CTRL_DRIVE] * 40)
    frames, _, resets = check(s, "s2_con_rst{}".format(offset), rst_at=rst_at)
    assert resets == [30]
    after = [r for r in frames if r[1] >= 30]
    assert after[0][11] == 0 and after[0][6] == 0 and after[1][6] == 2
