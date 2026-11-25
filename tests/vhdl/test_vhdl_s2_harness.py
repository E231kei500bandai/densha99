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
