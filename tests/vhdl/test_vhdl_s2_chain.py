"""Stage 2 under nvc: the whole frame chain on real frames and on long drives.

Drafted with generative AI (Claude Opus, Stage 2 coder session).
test_s2_drive_pass prints "S2 DRIVE PASS: ..." (run with -s or -rP to see it).
"""
import pytest

from test_vhdl_s2_harness import CHAIN_LATENCY, assert_same, run_chain, twin_chain

from densha import consts as C
from densha import drive as D
from densha import physics as P

SW = lambda *bits: sum(1 << b for b in bits)          # noqa: E731
F, N = 64, 8
FRAME_CHAIN_BUDGET = 1 + 256                           # console snapshot + physics step


def offpath_drive():
    """Every off-path case of design section A2 that a drive can show."""
    w = [0xFC00] * 400                                   # P6 to about 32 km/h
    w += [0xFC00 | SW(9)] * 20                           # power and brake together
    w += [0xFC00 | SW(1)] * 10                           # EB armed with power: traction stays
    w += [0xFC00 | SW(0)] * 60                           # EB dump (R138): power cut, EB rate
    w += [SW(0)] * 5 + [0] * 5                           # released
    w += [SW(15, 13, 12)] * 60                           # throttle gap: P3, SW14 flagged
    w += [SW(9, 7, 6)] * 400                             # brake gap: B3 to a stand
    w += [0x03FC] * 10 + [SW(0)] * 5                     # braking at zero
    ctrl = [D.CTRL_DRIVE] * len(w)
    for i in range(560, 570):
        ctrl[i] = D.Ctrl(1, 1, 0, 1)                     # ATS brake
    for i in range(600, 605):
        ctrl[i] = D.Ctrl(1, 0, 0, 0)                     # run_en low: held
    ctrl[700] = D.Ctrl(1, 1, 1, 0)                       # pos_clr
    return D.from_frames(w, F, N, ctrl)


def p6_settle_drive():
    """Speed at the limit: P6 for 4 000 frames, settling on the 120 km/h cut-out (R140)."""
    return D.from_frames([0xFC00] * 4000, F, N)


def landing_drives():
    """Exact cut-out landings through the console (p words per frame)."""
    word = {0: 0, 3: SW(10, 11, 12), 6: 0xFC00}                  # R138: P1 is SW10
    words = []
    for p in (2, 4, 5):
        for target in (P.CUT_UV[p], P.TRAC_LIM_UV[p]):      # R49: both sides of the limit
            words += [word[n] for n in D.landing_drive(target)]
            words += [((1 << p) - 1) << (16 - p)] * 3 + [0x03FC] * 3000
    return D.from_frames([0] + words, F, N)


def compare(script, name):
    frames, rgb, _, out = run_chain(script, name)
    want_f, want_rgb = twin_chain(script)
    assert_same(want_f, frames, "frame")
    keys = sorted(want_rgb)
    assert_same([want_rgb[k] for k in keys], [rgb.get(k) for k in keys], "rgb frame")
    assert all(r[15] == CHAIN_LATENCY for r in frames)
    assert max(r[11] for r in frames) <= P.VEL_MAX
    return frames


@pytest.mark.nvc
def test_s2_drive_pass():
    scripts = [("reference", D.reference_drive(F, N)), ("offpath", offpath_drive()),
               ("p6_settle", p6_settle_drive()), ("landings", landing_drives())]
    total = 0
    for name, s in scripts:
        frames = compare(s, "s2_drive_" + name)
        total += len(frames)
        if name == "reference":
            assert (frames[1893][11], frames[1893][12] >> 16) == (24154680, 349036)
        if name == "p6_settle":
            assert max(r[11] for r in frames) == 36230800     # R140 (R49: 30194500)
            assert frames[-1][13] == 0x120
    print("\nS2 DRIVE PASS: {} scripts, {} frames, twin == VHDL".format(len(scripts), total))


@pytest.mark.nvc
def test_s2_realframe_chain():
    """vga_timing's frame_tick, the 400 000-cycle debounce, F = 663 168: the chain
    finishes CHAIN_LATENCY cycles after frame_tick, far inside the budget."""
    fl = C.FRAME_CYCLES
    ev = [(10, 0xFC00 | SW(0)), (4 * fl + 1000, 0xFC00 | SW(9, 8)), (5 * fl + 50, SW(9, 7))]   # R138: SW0 alone fires
    script = D.Script(fl, C.DEBOUNCE_CYCLES, ev, [D.CTRL_DRIVE] * 7)
    frames, rgb, _, out = run_chain(script, "s2_realframe", use_vga=True, use_default_deb=True)
    want_f, want_rgb = twin_chain(script)
    assert_same(want_f, frames, "frame")
    for k, n in want_rgb.items():                        # blink moves one cycle earlier
        assert abs(rgb[k] - n) <= 1, (k, rgb[k], n)
    assert rgb[4] > 0 and frames[4][8] == 1              # the dump strobes on the board
    chain = [r[15] for r in frames]
    assert chain == [CHAIN_LATENCY] * 7 and CHAIN_LATENCY <= FRAME_CHAIN_BUDGET
    assert "chain_max={}".format(CHAIN_LATENCY) in out
