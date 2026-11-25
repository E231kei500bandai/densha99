"""Stage 2 VHDL harness helpers: sources, running the Stage 2 testbenches,
reading their output, comparing with the twin without whole-list asserts.

Drafted with generative AI (Claude Opus, Stage 2 coder session).
"""
import os
import re

import nvc_util

PKGS = [os.path.join(nvc_util.SRC, "densha_pkg.vhd"),
        os.path.join(nvc_util.SRC, "densha_const_pkg.vhd")]


def src(*names):
    return [os.path.join(nvc_util.SRC, n) for n in names]


def tb(*names):
    return [os.path.join(nvc_util.HERE, n) for n in names]


def write_rows(rows, path):
    with open(path, "w") as f:
        for r in rows:
            f.write(" ".join(str(int(x)) for x in r) + "\n")
    return path


def first_difference(want, got, what):
    """(count of differing items, message naming the first)."""
    n = max(len(want), len(got))
    bad, first = 0, None
    for i in range(n):
        w = want[i] if i < len(want) else None
        g = got[i] if i < len(got) else None
        if w != g:
            bad += 1
            if first is None:
                first = "{} {}: want {} got {}".format(what, i, w, g)
    return bad, first


def assert_same(want, got, what):
    bad, first = first_difference(want, got, what)
    assert bad == 0, "{} of {} differ; first: {}".format(bad, max(len(want), len(got)), first)


def run_phys(rows, name, **generics):
    """Run tb_phys_step. Returns (records, max_cycles, seconds); a record is
    ("F", row, vel, pos_q, speed_bcd, power_cut, cycles) or ("R", row)."""
    from densha import physics as P
    d = nvc_util.build_dir(name)
    stim = write_rows(rows, os.path.join(d, "stim.txt"))
    outf = os.path.join(d, "out.txt")
    if os.path.exists(outf):
        os.remove(outf)
    g = dict(STIM=stim, OUTF=outf, VEL_MAX=P.VEL_MAX)
    g.update(generics)
    files = PKGS + src("bin2bcd.vhd", "train_physics.vhd") + tb("tb_phys_step.vhd")
    out, secs, _ = nvc_util.simulate(files, "tb_phys_step", name, generics=g)
    m = re.search(r"TB_PHYS_STEP PASS rows=(\d+) max_cycles=(\d+)", out)
    assert m, out[-2000:]
    recs = []
    with open(outf) as f:
        for line in f:
            t = line.split()
            if t[0] == "F":
                recs.append(("F", int(t[1]), int(t[2]), int(t[3], 16), int(t[4], 16),
                             int(t[5].strip("'")), int(t[6])))
            else:
                recs.append(("R", int(t[1])))
    return recs, int(m.group(2)), secs


def twin_phys(rows, reset_row=None):
    """The twin's records for the same rows, in run_phys's format (cycles omitted)."""
    from densha import physics as P
    st, out = P.ZERO, []
    for i, r in enumerate(rows):
        if i == reset_row:
            st = P.ZERO
            out.append(("R", i))
            continue
        st = P.step(st, r[0], r[1], eb_dump=r[2], ats=r[3], run_en=r[4], pos_clr=r[5])
        out.append(("F", i, st.vel, st.pos_q, st.speed_bcd, st.power_cut))
    return out


def strip_cycles(recs):
    return [r[:6] if r[0] == "F" else r for r in recs]


# ------------------------------------------------------------ the frame chain
CHAIN_LATENCY = 1 + 15          # console done, then the physics step (twin STEP_CYCLES)


def run_chain(script, name, use_vga=False, use_default_deb=False, rst_at=-1):
    """Run tb_s2_chain on a drive.Script. Returns (frames, rgb, resets, out):
    frames are ("F", k, sw, btnc, btnu, p, b, armed, dump, gap, led, vel, pos_q,
    speed_bcd, power_cut, chain), rgb maps frame -> lit cycles, resets lists k."""
    from densha import drive as D
    from densha import physics as P
    d = nvc_util.build_dir(name)
    stim = os.path.join(d, "stim.txt")
    D.write_stim(script, stim)
    outf = os.path.join(d, "out.txt")
    if os.path.exists(outf):
        os.remove(outf)
    g = dict(STIM=stim, OUTF=outf, VEL_MAX=P.VEL_MAX, F=script.F, DEB=script.N,
             USE_VGA="true" if use_vga else "false",
             USE_DEFAULT_DEB="true" if use_default_deb else "false", RST_AT=rst_at)
    files = PKGS + src("vga_timing.vhd", "console_input.vhd", "bin2bcd.vhd",
                       "train_physics.vhd") + tb("tb_s2_chain.vhd")
    out, secs, _ = nvc_util.simulate(files, "tb_s2_chain", name, generics=g)
    assert re.search(r"TB_S2_CHAIN PASS frames=\d+ chain_max=\d+", out), out[-2000:]
    frames, rgb, resets = [], {}, []
    with open(outf) as f:
        for line in f:
            t = line.split()
            if t[0] == "F":
                v = [int(x) for x in t[1:12]] + [int(t[12], 16), int(t[13], 16)] + \
                    [int(x) for x in t[14:16]]
                frames.append(tuple(["F"] + v))
            elif t[0] == "G":
                rgb[int(t[1])] = int(t[2])
            elif t[0] == "R":
                resets.append(int(t[1]))
    return frames, rgb, resets, out


def _twin_recs(script, base=0):
    from densha import drive as D
    frames, rgb = [], {}
    for r in D.run(script):
        s, st = r.snap, r.state
        frames.append(("F", base + r.frame, s.sw, s.btnc, s.btnu, s.p, s.b, s.armed, s.dump,
                       s.gap, r.led, st.vel, st.pos_q, st.speed_bcd, st.power_cut,
                       CHAIN_LATENCY))
        rgb[base + r.frame] = r.rgb * (script.F >> 2)
    return frames, rgb


def twin_chain(script, rst_at=-1):
    """What tb_s2_chain must print for `script` (see its header)."""
    from densha import drive as D
    if rst_at < 0:
        return _twin_recs(script)
    F = script.F
    kbase = rst_at // F + 1
    assert rst_at % F not in (0, 1), "reset on a tick or control cycle"
    assert all(c <= rst_at for c, _ in script.events)
    before = [e for e in script.events if e[0] <= rst_at]
    fr, rgb = _twin_recs(D.Script(F, script.N, before, script.ctrl[:kbase]))
    fr = [r for r in fr if r[1] * F + CHAIN_LATENCY <= rst_at]
    rgb = {k: n for k, n in rgb.items() if (k + 1) * F + 1 <= rst_at}
    word = before[-1][1] if before else 0
    after = [(-1, word)] if word else []
    fr2, rgb2 = _twin_recs(D.Script(F, script.N, after, script.ctrl[kbase:]), base=kbase)
    rgb.update(rgb2)
    return fr + fr2, rgb
