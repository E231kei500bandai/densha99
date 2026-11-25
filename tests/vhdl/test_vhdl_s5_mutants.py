"""Stage 5a: wiring mistakes in densha_top are caught by the pin-level system test
(ruling R63, condition e).

Drafted with generative AI (Claude Opus, Stage 5 coder session).

Each mutant is densha_top.vhd with one wiring mistake applied as a text edit, run
through the Early Run (12 frames, tests/vhdl/test_vhdl_s5_top.py); the test passes when
the mistake is caught and prints which check caught it. A mutant that needs a moving
train is run on the full sequence instead (MUTANTS_FULL). Gate-only: about 1 minute
per mutant, so it runs with S5_GATE=1 set.
"""
import os
import re

import pytest

import nvc_util
import test_vhdl_s5_top as S5

from densha import top_drive as T

GATE = bool(os.environ.get("S5_GATE"))
TOP = os.path.join(nvc_util.SRC, "densha_top.vhd")


def gen_rev(dst, src, n):
    return "  g_{0} : for i in 0 to {1} generate {0}(i) <= {2}({1} - i); end generate;\n".format(
        dst, n - 1, src)


# name: (what, [(old, new)], declarations, statements)
MUTANTS = {
    "buttons_swapped": ("BTNC and BTNU swapped at console_input",
                        [("btnc_raw => BTNC, btnu_raw => BTNU", "btnc_raw => BTNU, btnu_raw => BTNC")],
                        "", ""),
    "sw_reversed": ("SW bus reversed into console_input",
                    [("sw_raw => SW,", "sw_raw => m_sw,")],
                    "  signal m_sw : std_logic_vector(15 downto 0);\n", gen_rev("m_sw", "SW", 16)),
    "led_reversed": ("LED bus reversed out of console_input",
                     [("led => LED,", "led => m_led,")],
                     "  signal m_led : std_logic_vector(15 downto 0);\n", gen_rev("LED", "m_led", 16)),
    "red_blue_swapped": ("VGA_R and VGA_B swapped",
                         [("VGA_R <= std_logic_vector(rgb(11 downto 8));",
                           "VGA_R <= std_logic_vector(rgb(3 downto 0));"),
                          ("VGA_B <= std_logic_vector(rgb(3 downto 0));",
                           "VGA_B <= std_logic_vector(rgb(11 downto 8));")], "", ""),
    "segments_reversed": ("CA..CG reversed (seg(0) to CA)",
                          [("CA <= seg(6);", "CA <= seg(0);"), ("CG <= seg(0);", "CG <= seg(6);"),
                           ("CB <= seg(5);", "CB <= seg(1);"), ("CF <= seg(1);", "CF <= seg(5);")],
                          "", ""),
    "hsync_inverted": ("VGA_HS polarity inverted",
                       [("hsync => VGA_HS,", "hsync => m_hs,")],
                       "  signal m_hs : std_logic;\n", "  VGA_HS <= not m_hs;\n"),
    "anodes_inverted": ("AN polarity inverted",
                        [("an => AN);", "an => m_an);")],
                        "  signal m_an : std_logic_vector(7 downto 0);\n", "  AN <= not m_an;\n"),
    "reset_not_inverted": ("rst = rst_s2 (reset polarity wrong)",
                           [("rst <= not rst_s2;", "rst <= rst_s2;")], "", ""),
    "audio_push_pull": ("AUD_PWM driven push-pull from aud_bit",
                        [("AUD_PWM <= '0' when aud_bit = '0' else 'Z';", "AUD_PWM <= aud_bit;")],
                        "", ""),
    "blink_bit": ("console blink from frame_ctr(3) instead of (2)",
                  [("blink => frame_ctr(2)", "blink => frame_ctr(3)")], "", ""),
    "setup_from_physics": ("renderer setup from physics done (one stage early: the old view)",
                           [("setup => game_done", "setup => phys_done")], "", ""),
    "game_before_console": ("frame chain order: game step on frame_tick, before the snapshot",
                            [("rst => rst, step => phys_done", "rst => rst, step => frame_tick")],
                            "", ""),
}
MUTANTS_FULL = {
    "game_skips_physics": ("frame chain: game step from console done (physics a frame behind)",
                           [("rst => rst, step => phys_done", "rst => rst, step => con_done")],
                           "", ""),
}


def mutate(name, spec):
    what, edits, decls, stmts = spec
    with open(TOP) as f:
        text = f.read()
    for old, new in edits:
        assert text.count(old) == 1, (name, old)
        text = text.replace(old, new)
    marker = "\nbegin\n"
    assert text.count(marker) == 1
    text = text.replace(marker, "\n" + decls + "begin\n" + stmts)
    d = nvc_util.build_dir("s5_mut_" + name)
    path = os.path.join(d, "densha_top.vhd")
    with open(path, "w") as f:
        f.write(text)
    return [path if os.path.basename(p) == "densha_top.vhd" else p for p in S5.FILES]


def caught_by(plan, name, files):
    """The name of the check that catches the mutant, or None if it survives."""
    try:
        rec, dumps, _ = S5.run_top(plan, "s5_mut_" + name, files)
    except (nvc_util.NvcError, AssertionError) as e:
        m = re.search(r"(S5_[A-Z_]+)", str(e))
        return m.group(1) if m else "tb did not finish: " + str(e).strip().splitlines()[-1][:120]
    res, _ = S5.compare(plan, rec, dumps)
    bad = sorted(k for k, v in res.items() if v[0])
    return ",".join("%s(%d)" % (k, res[k][0]) for k in bad) or None


@pytest.mark.nvc
@pytest.mark.skipif(not GATE, reason="gate only: set S5_GATE=1")
@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_s5_mutant_caught(name):
    got = caught_by(T.early_plan(), name, mutate(name, MUTANTS[name]))
    print("\nS5 MUTANT {:20s} {:60s} caught by {}".format(name, MUTANTS[name][0], got))
    assert got, name + " survived"


@pytest.mark.nvc
@pytest.mark.skipif(not GATE, reason="gate only: set S5_GATE=1")
@pytest.mark.parametrize("name", sorted(MUTANTS_FULL))
def test_s5_mutant_caught_full(name):
    got = caught_by(T.full_plan(), name, mutate(name, MUTANTS_FULL[name]))
    print("\nS5 MUTANT {:20s} {:60s} caught by {}".format(name, MUTANTS_FULL[name][0], got))
    assert got, name + " survived"
