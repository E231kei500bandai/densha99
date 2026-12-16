"""Stage 3 under nvc: whole games through console_input -> train_physics -> game_fsm.

Drafted with generative AI (Claude Opus, Stage 3 coder session).
Each game is flown by a pilot in the twin (tools/densha/game_drive.py) and its pin
events replayed into tests/vhdl/tb_s3_chain.vhd; every frame must equal the twin's.
Run with -s to see "S3 GAME ..." lines with the nvc time per game.
"""
import os
import re

import pytest

import nvc_util
from test_vhdl_s2_harness import PKGS, assert_same, src, tb

from densha import consts as C
from densha import drive as D
from densha import game as G
from densha import game_drive as GD
from densha.view import FIELDS, Mode, Banner

CHAIN_LATENCY = 1 + 15          # console done, then the physics step: the game starts here
F_MODE, F_FCTR, F_BANNER = 0, 1, 23
OFF = 9                         # "F", k, vel, pos_q, led, four controls


def run_chain(script, name, use_vga=False, use_default_deb=False):
    d = nvc_util.build_dir(name)
    stim = os.path.join(d, "stim.txt")
    D.write_stim(script, stim)
    outf = os.path.join(d, "out.txt")
    if os.path.exists(outf):
        os.remove(outf)
    g = dict(STIM=stim, OUTF=outf, F=script.F, DEB=script.N,
             USE_VGA="true" if use_vga else "false",
             USE_DEFAULT_DEB="true" if use_default_deb else "false")
    files = PKGS + src("vga_timing.vhd", "console_input.vhd", "bin2bcd.vhd",
                       "train_physics.vhd", "game_fsm.vhd") + tb("tb_s3_chain.vhd")
    out, secs, _ = nvc_util.simulate(files, "tb_s3_chain", name, generics=g)
    m = re.search(r"TB_S3_CHAIN PASS frames=(\d+) chain_max=(\d+)", out)
    assert m, out[-2000:]
    frames = []
    with open(outf) as f:
        for line in f:
            t = line.split()
            frames.append(tuple(["F", int(t[1]), int(t[2]), int(t[3], 16)]
                                + [int(x) for x in t[4:]]))
    return frames, int(m.group(2)), secs


def twin_chain(script):
    out = []
    for r in GD.run(script):
        v, s = r.out.view, r.out.snd
        out.append(tuple(["F", r.frame, r.phys.vel, r.phys.pos_q, r.led] + list(r.out.ctl)
                         + [int(getattr(v, f[0])) for f in FIELDS]
                         + [int(getattr(s, f)) for f in G.Snd._fields]
                         + [CHAIN_LATENCY + r.out.cycles]))
    return out


GAMES = ["perfect", "overrun", "through", "late", "creep", "last_overrun", "ats", "time_over"]


@pytest.mark.nvc
@pytest.mark.parametrize("name", GAMES)
def test_s3_game(name):
    script, _ = GD.GAMES[name]()
    frames, chain_max, secs = run_chain(script, "s3_game_" + name)
    want = twin_chain(script)
    assert_same(want, frames, "frame")
    assert chain_max <= 1 + 256 + 4096
    last = frames[-1]
    print("\nS3 GAME {}: {} frames, twin == VHDL, chain max {} cycles after frame_tick, "
          "nvc {:.1f} s".format(name, len(frames), chain_max, secs))
    assert last[OFF + F_MODE] == Mode.M_RESULT
    if name == "last_overrun":                          # R145: no buffer
        assert last[OFF + F_BANNER] == Banner.BN_OVERRUN
    if name == "time_over":
        assert last[OFF + F_BANNER] == Banner.BN_TIME_OVER


@pytest.mark.nvc
def test_s3_realframe_chain():
    """vga_timing's frame_tick, the 400 000-cycle debounce, F = 663 168: the chain
    from frame_tick to the game's done, against the twin and the 21 249-cycle sum of
    budgets (architecture §2)."""
    fl = C.FRAME_CYCLES
    post = G.POSTURE
    ev = [(10, post), (2 * fl + 1000, post | GD.BTNC), (3 * fl + 1000, post)]
    script = D.Script(fl, C.DEBOUNCE_CYCLES, ev, [D.CTRL_DRIVE] * 7)
    frames, chain_max, secs = run_chain(script, "s3_realframe", use_vga=True,
                                        use_default_deb=True)
    want = twin_chain(script)
    # vga_timing's frame_ctr counts the tick itself: frame k shows k + 1
    strip = [r[:OFF + F_FCTR] + r[OFF + F_FCTR + 1:] for r in frames]
    wstrip = [r[:OFF + F_FCTR] + r[OFF + F_FCTR + 1:] for r in want]
    # the LEDs blink on vga_timing's frame_ctr bit 2: compare them apart from that
    assert_same([r[:4] + r[5:] for r in wstrip], [r[:4] + r[5:] for r in strip], "frame")
    modes = [r[OFF + F_MODE] for r in frames]
    assert Mode.M_DEPART in modes
    assert chain_max <= 21_249
    print("\nS3 REALFRAME: chain max {} cycles after frame_tick".format(chain_max))
