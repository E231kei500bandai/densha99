"""Stage 5b: wiring mistakes specific to the 3D picture are caught (ruling R73).

Drafted with generative AI (Claude Opus, Coder99 session); starting point:
tests/vhdl/test_vhdl_s5_mutants.py (its text-edit harness is reused).

Each mutant is densha_top.vhd with one mistake applied as a text edit, run in the 3D
build through the pins and compared with the 3D twin and the engine probe; the test
passes when some check catches it and prints which. Several of these change no pixel
at all (frame_tick 60 cycles late still swaps inside vertical blanking), which is why
the probe exists. Gate-only (S5_GATE=1): about 6 minutes each.

The default of G_3D cannot be seen by a simulation that sets G_3D by name; that mutant
is checked by the static test of tests/test_s5b_wiring.py on the mutated text.
"""
import os
import re
import sys

import pytest

import nvc_util
import test_vhdl_s5_mutants as M
import test_vhdl_s5b_top as B

from densha import top_drive as T

GATE = bool(os.environ.get("S5_GATE"))
TOP = os.path.join(nvc_util.SRC, "densha_top.vhd")

TICK_LINE = "frame_tick => frame_tick, setup => game_done"
VIDEO_RST = ("port map (clk => clk_pix, rst => rst, col => col, row => row, active => active,\n"
             "              hsync_in => hsync_raw")

# name: (what, [(old, new)], declarations, statements, plan)
MUTANTS3D = {
    "tick_from_game_done": ("engine frame_tick from game_done (60 cycles late)",
                            [(TICK_LINE, "frame_tick => game_done, setup => game_done")],
                            "", "", "early"),
    "setup_on_tick": ("renderer setup on frame_tick (before the game's step)",
                      [(TICK_LINE, "frame_tick => frame_tick, setup => frame_tick")],
                      "", "", "early"),
    "video_not_reset": ("gpu_video's rst tied to '0'",
                        [(VIDEO_RST, VIDEO_RST.replace("rst => rst", "rst => '0'"))],
                        "", "", "drop"),
    "sync_from_timing": ("VGA_HS/VS from vga_timing, not gpu_video's delayed sync",
                         [("hsync => VGA_HS, vsync => VGA_VS);", "hsync => open, vsync => open);")],
                         "", "  VGA_HS <= hsync_raw;\n  VGA_VS <= vsync_raw;\n", "early"),
}


def plan_of(kind):
    return B.early3d_plan(6) if kind == "early" else T.lock_drop_plan()


def caught_by3d(name, spec):
    files = M.mutate(name, spec[:4])
    plan = plan_of(spec[4])
    try:
        res, _ = B.run3d(plan, "s5_mut_" + name, files)
    except (nvc_util.NvcError, AssertionError) as e:
        m = re.search(r"(S5_[A-Z_]+)", str(e))
        return m.group(1) if m else "tb did not finish: " + str(e).strip().splitlines()[-1][:120]
    bad = sorted(k for k, v in res.items() if v[0])
    return ",".join("%s(%d)" % (k, res[k][0]) for k in bad) or None


def test_every_mutant_edit_applies_once():
    with open(TOP) as f:
        text = f.read()
    for name, (_, edits, _, _, _) in MUTANTS3D.items():
        for old, _ in edits:
            assert text.count(old) == 1, (name, old)


def test_g3d_default_false_is_caught_statically():
    sys.path.insert(0, os.path.join(os.path.dirname(nvc_util.HERE)))
    import test_s5b_wiring as W
    with open(TOP) as f:
        text = f.read()
    old = "G_3D   : boolean := true;\n    -- simulation only"
    assert text.count(old) == 1
    bad = W._text_of(text.replace(old, "G_3D   : boolean := false;\n    -- simulation only"))
    gens, _ = W._entity(bad, "densha_top")
    assert dict((n, d) for n, _, _, d in gens)["g_3d"] == "false"
    with pytest.raises(AssertionError):
        W.check_top_generics(bad)
    W.check_top_generics(W._text(TOP))


@pytest.mark.nvc
@pytest.mark.skipif(not GATE, reason="gate only: about 6 minutes per mutant (S5_GATE=1)")
@pytest.mark.parametrize("name", sorted(MUTANTS3D))
def test_s5b_mutant_caught(name):
    got = caught_by3d(name, MUTANTS3D[name])
    print("\nS5 MUTANT {:20s} {:60s} caught by {}".format(name, MUTANTS3D[name][0], got))
    assert got, name + " survived"
