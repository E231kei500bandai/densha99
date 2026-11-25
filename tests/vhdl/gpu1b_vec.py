"""Stage 1b helpers: run nvc on the 3D engine, and record the twin's stimulus
and results at each unit boundary (ruling R59).

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: tests/vhdl/nvc_util.py (same layout of build directories and the same
warning rule, plus nvc's -M for the ROM packages and a per-test file list).

Vector files are plain text, one record per line, integers separated by
spaces; the testbenches read them with textio and print one result line:
"<NAME> PASS n=<count> ..." or "<NAME> FAIL n=<count> first=<...>". Tests assert
on that line (a bool and a short message), never `==` on large data.
"""
import os
import subprocess
import sys
import time

import nvc_util

HERE = nvc_util.HERE
PROJECT = nvc_util.PROJECT
SRC = nvc_util.SRC
TOOLS = os.path.join(PROJECT, "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

NVC = nvc_util.NVC
HEAP = "256m"

# The engine's sources in analysis order. tests/vhdl/test_vhdl_lint.py analyses
# src/*.vhd in name order, so each file's name carries its layer after "gpu_":
# a generated constants, b hand-written types, c ROM data, d memories, e
# arithmetic units, then the pipelines in later layers; a file only uses
# units of earlier layers (or earlier names in its own layer).
GPU_PKGS = ["gpu_a_const_pkg.vhd", "gpu_b_pkg.vhd", "gpu_c_rom_pkg.vhd", "gpu_d_mems.vhd"]


def src(*names):
    return [os.path.join(SRC, n) for n in names]


def tb(name):
    return os.path.join(HERE, name)


def _run(cmd, cwd, timeout):
    t0 = time.time()
    p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=timeout)
    return p.returncode, p.stdout, time.time() - t0


def simulate(files, top, name, generics=None, timeout=3600, stop_time=None):
    """Analyse `files`, elaborate `top` with generics, run. Returns (output,
    run seconds, build dir). Any warning outside nvc_util's allowlist fails."""
    d = nvc_util.build_dir(name)
    work = os.path.join(d, "work")
    base = [NVC, "-M", HEAP, "--std=2008", "--work=work:" + work]
    rc, out, _ = _run(base + ["-a"] + [os.path.abspath(f) for f in files], d, timeout)
    if rc != 0:
        raise nvc_util.NvcError("nvc analysis failed:\n" + out[-4000:])
    gen = ["-g{}={}".format(k, v) for k, v in sorted((generics or {}).items())]
    rc, out, _ = _run(base + ["-e"] + gen + [top], d, timeout)
    if rc != 0:
        raise nvc_util.NvcError("nvc elaboration failed:\n" + out[-4000:])
    run = base + ["-r", top]
    if stop_time:
        run += ["--stop-time=" + stop_time]
    rc, out, secs = _run(run, d, timeout)
    if rc != 0:
        raise nvc_util.NvcError("nvc run failed (rc {}):\n{}".format(rc, out[-4000:]))
    nvc_util.check_warnings(out)
    return out, secs, d


def write_vectors(path, rows):
    """rows: iterables of ints, one line each."""
    with open(path, "w") as f:
        for r in rows:
            f.write(" ".join(str(int(v)) for v in r))
            f.write("\n")
    return path


def result_line(out, name):
    """The testbench's '<NAME> PASS|FAIL ...' line, or None."""
    for line in out.splitlines():
        if line.startswith(name + " ") and (" PASS" in line or " FAIL" in line):
            return line
    return None


def assert_pass(out, name):
    line = result_line(out, name)
    assert line is not None, "{}: no result line; tail:\n{}".format(name, out[-1500:])
    assert " PASS" in line, line
    return line


def field(line, key):
    """Integer value of key=<n> in a result line."""
    for tok in line.split():
        if tok.startswith(key + "="):
            return int(tok.split("=", 1)[1])
    raise KeyError(key)


# ------------------------------------------------------------------ M2: raster replay
# The record gpu_setup hands gpu_raster and gpu_pixel (the boundary of M2 and M3):
# everything the rasteriser walks, as raster.row_starts and raster.edge_px compute
# it. Every field is written as 16 hex digits of its 64-bit two's complement.
RREC_FIELDS = (
    ["first", "mid", "end", "b_right"] +
    ["L_" + f for f in ("q", "r", "qs", "rs", "D")] +
    ["S1_" + f for f in ("q", "r", "qs", "rs", "D")] +
    ["S2_" + f for f in ("q", "r", "qs", "rs", "D")] +
    ["E1_{}{}".format(f, k) for f in ("e", "s0", "s1") for k in range(3)] +
    ["E2_{}{}".format(f, k) for f in ("e", "s0", "s1") for k in range(3)] +
    ["col0_{}".format(k) for k in range(3)] + ["cstep_{}".format(k) for k in range(3)] +
    ["pstep_{}".format(k) for k in range(3)] +
    ["lo_{}".format(k) for k in range(3)] + ["hi_{}".format(k) for k in range(3)] +
    ["s", "lod", "tex", "shade", "cut", "emit"] +
    ["want_rows", "want_tested"])


def _edge(P, Q, py0):
    """The DDA state of edge P -> Q at row py0 (raster.edge_px's start)."""
    from densha.gpu import consts as G
    from densha.gpu import units as U
    dy = Q[1] - P[1]
    dx = Q[0] - P[0]
    D = dy << G.SUB_BITS
    y = (py0 << G.SUB_BITS) + (G.SUB >> 1)
    n0 = (P[0] - (G.SUB >> 1)) * dy + (y - P[1]) * dx + D - 1
    nb = 2 * G.SCREEN_BITS + 4
    q, r = U.floordiv(n0, D, nb, G.SCREEN_BITS)
    qs, rs = U.floordiv(dx << G.SUB_BITS, D, nb, G.SCREEN_BITS)
    return [q, r, qs, rs, D]


def _row_start(st, P, Q, r0):
    """e, s0, s1 of a left segment from row r0 (raster.row_starts)."""
    from densha.gpu import consts as G
    q, _, qs, _, _ = _edge(P, Q, r0)
    e = [(a0 << G.GRAD_FRAC) + st.grad[k][0] * ((q << G.SUB_BITS) + (G.SUB >> 1) - st.x0) +
         st.grad[k][1] * ((r0 << G.SUB_BITS) + (G.SUB >> 1) - st.y0)
         for k, a0 in enumerate((st.iw0, st.uw0, st.vw0))]
    s0 = [(st.grad[k][1] + st.grad[k][0] * qs) << G.SUB_BITS for k in range(3)]
    s1 = [s0[k] + (st.grad[k][0] << G.SUB_BITS) for k in range(3)]
    return e + s0 + s1


def raster_record(st, tex_id, want_rows, want_tested):
    """The rasteriser's record of a Setup, or None when it has no rows."""
    from densha.gpu import consts as G
    from densha.gpu import raster as R
    v = sorted(st.verts, key=lambda t: (t[1], t[0]))
    A, B, C = v
    cross = (C[0] - A[0]) * (B[1] - A[1]) - (C[1] - A[1]) * (B[0] - A[0])
    if cross == 0:
        return None
    b_right = cross < 0
    first = max(R._ceil16(A[1] - (G.SUB >> 1)), 0)
    end = min(R._ceil16(C[1] - (G.SUB >> 1)), G.BH)
    mid = min(max(R._ceil16(B[1] - (G.SUB >> 1)), first), end)
    if first >= end:
        return None
    z5, z9 = [0] * 5, [0] * 9
    L = _edge(A, C, first)
    S1 = _edge(A, B, first) if mid > first else z5
    S2 = _edge(B, C, mid) if end > mid else z5
    if b_right:
        E1, E2 = _row_start(st, A, C, first), z9
    else:
        E1 = _row_start(st, A, B, first) if mid > first else z9
        E2 = _row_start(st, B, C, mid) if end > mid else z9
    a0s = (st.iw0, st.uw0, st.vw0)
    col0 = [(a0s[k] << G.GRAD_FRAC) + st.grad[k][0] * ((G.SUB >> 1) - st.x0) +
            st.grad[k][1] * ((first << G.SUB_BITS) + (G.SUB >> 1) - st.y0) for k in range(3)]
    cstep = [st.grad[k][1] << G.SUB_BITS for k in range(3)]
    pstep = [st.grad[k][0] << G.SUB_BITS for k in range(3)]
    rec = ([first, mid, end, int(b_right)] + L + S1 + S2 + E1 + E2 + col0 + cstep + pstep +
           list(st.lo) + list(st.hi) +
           [st.s, st.lod, tex_id, st.shade, int(st.cut), int(st.emit), want_rows, want_tested])
    assert len(rec) == len(RREC_FIELDS)
    return rec


def hex64(v):
    return "{:016X}".format(int(v) & ((1 << 64) - 1))


def record_frame(view, look=None):
    """Render `view` in the twin with raster.draw wrapped: returns (records,
    twin Buffers, counters). records: one raster record per triangle the
    twin rasterised or charged rows for, in draw order."""
    from densha.gpu import consts as G
    from densha.gpu import engine as E
    from densha.gpu import raster as R
    from densha.gpu.textures import TEXTURES
    look = look or G.LOOK_DEFAULT
    ids = {id(t): i for i, t in enumerate(TEXTURES)}
    recs = []
    orig = R.draw

    def spy(st, buf, lk, cnt):
        r0, t0 = cnt["rows"], cnt["tested"]
        orig(st, buf, lk, cnt)
        rec = raster_record(st, ids[id(st.tex)], cnt["rows"] - r0, cnt["tested"] - t0)
        if rec is not None:
            recs.append(rec)
        else:
            assert cnt["rows"] == r0
    R.draw = spy
    try:
        _, buf, cnt, _ = E.render_view(view, look)
    finally:
        R.draw = orig
    return recs, buf, cnt


def write_raster_vectors(path, recs):
    with open(path, "w") as f:
        for r in recs:
            f.write(" ".join(hex64(v) for v in r))
            f.write("\n")
    return path


def read_buffer_dump(path):
    """The TB's dump: one line per buffer word, '<colour hex> <depth hex>'."""
    import numpy as np
    col = np.zeros(84000, dtype=np.int64)
    dep = np.zeros(84000, dtype=np.int64)
    n = 0
    with open(path) as f:
        for i, line in enumerate(f):
            a, b = line.split()
            col[i] = int(a, 16)
            dep[i] = int(b, 16)
            n += 1
    assert n == 84000, "dump has {} words".format(n)
    return col.reshape(210, 400), dep.reshape(210, 400)


def compare_buffers(col, dep, buf):
    """(pixels whose colour differs, whose depth differs, first (x, y) or None)."""
    import numpy as np
    dc = col != buf.colour
    dd = dep != buf.depth
    bad = np.argwhere(dc | dd)
    first = None if bad.size == 0 else (int(bad[0][1]), int(bad[0][0]))
    return int(dc.sum()), int(dd.sum()), first


# the M2 edge cases the four frames lack or hold only a few of (tie, emissive,
# cut-out, clipping on every side, solid fog, a one-row mip level, deep
# guard-band vertices, u/v far from 0): (tri, texture id, shade, flags)
def _t(*v):
    return tuple(v)


EDGE_CASES = [
    # an opaque triangle, then the same one again with another shade: a depth tie,
    # the first drawn keeps the pixel (nothing of the second is written)
    ((_t(800, 400, 60000, 0, 0), _t(5000, 600, 60000, 2048, 0), _t(2000, 3000, 60000, 0, 2048)), 2, 9, 0),
    ((_t(800, 400, 60000, 0, 0), _t(5000, 600, 60000, 2048, 0), _t(2000, 3000, 60000, 0, 2048)), 2, 3, 0),
    # a nearer one over it, B left of A -> C (the left edge reloads at the middle row)
    ((_t(3000, 200, 90000, 0, 0), _t(4200, 3200, 70000, 1024, 0), _t(1200, 1800, 80000, 512, 1024)), 15, 12, 0),
    # emissive (a lamp lens)
    ((_t(5200, 500, 120000, 0, 0), _t(5900, 600, 120000, 128, 0), _t(5500, 1300, 120000, 0, 128)), 29, 15, 8),
    # cut-out (lattice, chain-link), two-sided and wound backwards
    ((_t(2400, 1000, 100000, 0, 0), _t(4400, 1100, 100000, 4096, 0), _t(3000, 2800, 100000, 0, 4096)), 10, 11, 2),
    ((_t(4800, 1600, 50000, 0, 0), _t(3600, 3300, 50000, 0, 1024), _t(6200, 2500, 50000, 1024, 512)), 17, 14, 3),
    # off the left, top and right edges at once, vertices deep in the guard band
    ((_t(-90000, -40000, 30000, 0, 0), _t(95000, -1000, 40000, 30000, 0), _t(3000, 2500, 50000, 0, 30000)), 15, 10, 0),
    # off the bottom, B right
    ((_t(1000, 2900, 70000, 0, 0), _t(6000, 3100, 70000, 900, 0), _t(2500, 9000, 70000, 0, 900)), 2, 7, 0),
    # solid fog (a far triangle) and partial fog
    ((_t(50, 2600, 2100, 0, 0), _t(850, 2620, 2100, 512, 0), _t(400, 3300, 2100, 0, 512)), 15, 15, 0),
    ((_t(6100, 2600, 9000, 0, 0), _t(6390, 2620, 9000, 512, 0), _t(6200, 3300, 9000, 0, 512)), 15, 15, 0),
    # a one-row level: a small triangle with a large texel area (sleeper, lod 4: 1 x 4)
    ((_t(300, 3000, 200000, 0, 0), _t(500, 3010, 200000, 30000, 0), _t(320, 3200, 200000, 0, 30000)), 7, 15, 0),
    # u, v far from 0 (rebased), steep depth ratio (x 30)
    ((_t(1500, 2000, 6000, 61000, 50000), _t(3900, 2100, 180000, 63000, 50200), _t(2000, 3300, 9000, 61200, 52000)), 49, 13, 0),
    # a sliver and a one-pixel triangle
    ((_t(100, 50, 40000, 0, 0), _t(6300, 70, 40000, 4000, 0), _t(100, 66, 40000, 0, 16)), 15, 8, 0),
    ((_t(3208, 1608, 40000, 0, 0), _t(3224, 1608, 40000, 16, 0), _t(3208, 1624, 40000, 0, 16)), 15, 8, 0),
]


def record_cases(cases=None, look=None):
    """The edge cases through the twin's setup and draw on fresh buffers.
    Returns (records, Buffers, counters); a case setup rejects is left out
    (and must not be one of the above: the caller checks the count)."""
    from densha.gpu import consts as G
    from densha.gpu import raster as R
    from densha.gpu.textures import TEXTURES
    look = look or G.LOOK_DEFAULT
    buf = R.Buffers()
    cnt = R.new_counters()
    recs = []
    for tri, tex, shade, flags in (cases or EDGE_CASES):
        st = R.setup(tri, TEXTURES[tex], shade, flags)
        if st is None:
            continue
        r0, t0 = cnt["rows"], cnt["tested"]
        R.draw(st, buf, look, cnt)
        rec = raster_record(st, tex, cnt["rows"] - r0, cnt["tested"] - t0)
        if rec is not None:
            recs.append(rec)
    return recs, buf, cnt


RASTER_SRC = src(*GPU_PKGS) + src("gpu_e_mul.vhd", "gpu_f_fb.vhd", "gpu_f_pixel.vhd",
                                  "gpu_g_raster.vhd")


def sim3d():
    """tools/densha_sim.py's four 3D shots: {stem: view}."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("densha_sim", os.path.join(TOOLS, "densha_sim.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.SIM3D


def replay(name, recs, look, flat=True):
    """Raster records through tb_gpu_raster; returns (result line, nvc colour,
    nvc depth, seconds)."""
    d = nvc_util.build_dir(name)
    vec = write_raster_vectors(os.path.join(d, "recs.txt"), recs)
    dump = os.path.join(d, "dump.txt")
    from densha.gpu import consts as G
    out, secs, _ = simulate(RASTER_SRC + [tb("tb_gpu_raster.vhd")], "tb_gpu_raster", name,
                            {"VEC": vec, "DUMP": dump, "DITHER": G.DITHERS.index(look.dither),
                             "FLAT": "true" if flat else "false"})
    line = result_line(out, "TB_GPU_RASTER")
    assert line is not None, out[-2000:]
    col, dep = read_buffer_dump(dump)
    return line, col, dep, secs


# ------------------------------------------------------------------ M3: instances
DRAW_SRC = src(*GPU_PKGS) + src("gpu_e_div.vhd", "gpu_e_div_rz.vhd", "gpu_e_mul.vhd",
                                "gpu_e_trig.vhd", "gpu_f_clip.vhd", "gpu_f_fb.vhd",
                                "gpu_f_pixel.vhd", "gpu_f_setup.vhd", "gpu_f_trifetch.vhd",
                                "gpu_f_vertex.vhd", "gpu_g_raster.vhd", "gpu_h_draw.vhd")
PHASES = ("instances", "vertices", "skip", "clip", "setup", "spans", "pixels", "drain")


def record_draw(view, look=None):
    """The twin's frame with its instance list entries and every setup's outcome.
    Returns (entries, setups, Buffers, counters): entries (model, tx, ty, tz, rel,
    mirror, tone) in draw order; setups: ('R',) culled, ('N',) no rows, or
    ('A', record fields 0 .. 57)."""
    from densha.gpu import consts as G
    from densha.gpu import engine as E
    from densha.gpu import geom
    from densha.gpu import raster as R
    from densha.gpu import scene
    from densha.gpu.textures import TEXTURES
    look = look or G.LOOK_DEFAULT
    ids = {id(t): i for i, t in enumerate(TEXTURES)}
    cnt = R.new_counters()
    cam, insts = scene.build(view.pos_mm, look.eye_h, cnt)
    entries = []
    for inst, _ in insts:
        tx, ty, tz, rel = geom.list_entry(geom.instance_offset(inst, cam, look.eye_h))
        entries.append((inst.model, tx, ty, tz, rel, inst.mirror, inst.tone))
    setups = []
    orig = R.setup

    def spy(tri, tex, shade, flags):
        st = orig(tri, tex, shade, flags)
        if st is None:
            setups.append(("R",))
        else:
            rec = raster_record(st, ids[id(st.tex)], 0, 0)
            setups.append(("N",) if rec is None else tuple(["A"] + rec[:58]))
        return st
    R.setup = spy
    try:
        buf, cnt = E.draw_instances([i for i, _ in insts], cam, look, cnt=cnt)
    finally:
        R.setup = orig
    return entries, setups, buf, cnt


def write_entries(path, entries):
    return write_vectors(path, [[e[0], e[1] & ((1 << 20) - 1), e[2] & 0xFFFF, e[3] & ((1 << 20) - 1),
                                 e[4], e[5], e[6]] for e in entries])


def read_setup_trace(path):
    out = []
    with open(path) as f:
        for line in f:
            t = line.split()
            if t[0] == "A":
                vals = []
                for h in t[1:]:
                    v = int(h, 16)
                    vals.append(v - (1 << 64) if v >> 63 else v)
                out.append(tuple(["A"] + vals))
            else:
                out.append((t[0],))
    return out


def compare_setups(got, want):
    """(differing setups, first index, first field name or None)."""
    n = abs(len(got) - len(want))
    first = None
    for i, (g, w) in enumerate(zip(got, want)):
        if g != w:
            n += 1
            if first is None:
                fld = None
                if g[0] == w[0] == "A":
                    for j, (a, b) in enumerate(zip(g[1:], w[1:])):
                        if a != b:
                            fld = "{} got {} want {}".format(RREC_FIELDS[j], a, b)
                            break
                else:
                    fld = "{} vs {}".format(g[0], w[0])
                first = (i, fld)
    return n, first


def replay_draw(name, entries, look, flat=True):
    """Instances through tb_gpu_draw. Returns (result line, colour, depth, setup
    trace, phase counts dict, seconds)."""
    from densha.gpu import consts as G
    d = nvc_util.build_dir(name)
    vec = write_entries(os.path.join(d, "insts.txt"), entries)
    dump = os.path.join(d, "dump.txt")
    trace = os.path.join(d, "setups.txt")
    out, secs, _ = simulate(DRAW_SRC + [tb("tb_gpu_draw.vhd")], "tb_gpu_draw", name,
                            {"VEC": vec, "DUMP": dump, "TRACE": trace,
                             "DITHER": G.DITHERS.index(look.dither),
                             "FLAT": "true" if flat else "false"})
    line = result_line(out, "TB_GPU_DRAW")
    assert line is not None, out[-3000:]
    col, dep = read_buffer_dump(dump)
    counts = {k: field(line, k) for k in PHASES}
    return line, col, dep, read_setup_trace(trace), counts, secs


# Off the booked path: instances the scene build never emits, placed by hand in
# camera space (cam = (0, 0, 0), heading 0: instance_offset is the identity).
# (name, tx, ty, tz, rel, mirror, tone, what it reaches)
OFF_PATH = (
    ("wire_c00", -200, 0, -1000, 0, 0, 0, "a line partly behind the near plane: skipped"),
    ("wire_m13", 300, -1500, 1000, 40, 0, 0, "a line partly behind the near plane: skipped"),
    ("ground0f", 0, -1800, -6000, 0, 0, 1, "ground across the near plane: one and two vertices in front"),
    ("ground0e", 1200, -2000, -9000, 3900, 1, 2, "mirrored, yawed ground across the near plane"),
    ("tower_near_p", -2500, -1800, 1500, 1024, 1, 0, "a mirrored tower turned a quarter, clipped"),
    ("sleepers", 0, -1800, -3000, 4000, 0, 0, "sleepers across the near plane"),
    ("stopbar", (1 << 19) - 1000, 0, 30000, 0, 0, 0, "outside the camera x format: skipped"),
    ("stopbar", 0, 0, -30000, 0, 0, 0, "wholly behind: skipped"),
    ("stopmarker", 0, -1500, 2100, 2048, 0, 3, "a two-sided marker turned half round, just in front"),
)


def record_entries(entries, look=None):
    """The twin's draw of list entries (model, tx, ty, tz, rel, mirror, tone) with
    the camera at the origin. Returns (setups, Buffers, counters) as record_draw."""
    from densha.gpu import consts as G
    from densha.gpu import engine as E
    from densha.gpu import raster as R
    from densha.gpu.textures import TEXTURES
    look = look or G.LOOK_DEFAULT
    ids = {id(t): i for i, t in enumerate(TEXTURES)}
    insts = [G.Instance(m, tx, ty + look.eye_h, tz, rel, mir, tone)
             for m, tx, ty, tz, rel, mir, tone in entries]
    setups = []
    orig = R.setup

    def spy(tri, tex, shade, flags):
        st = orig(tri, tex, shade, flags)
        if st is None:
            setups.append(("R",))
        else:
            rec = raster_record(st, ids[id(st.tex)], 0, 0)
            setups.append(("N",) if rec is None else tuple(["A"] + rec[:58]))
        return st
    R.setup = spy
    try:
        buf, cnt = E.draw_instances(insts, (0, 0, 0), look)
    finally:
        R.setup = orig
    return setups, buf, cnt


def off_path_entries():
    from densha.gpu.meshes import MODEL_ID
    return [(MODEL_ID[n], tx, ty, tz, rel, mir, tone) for n, tx, ty, tz, rel, mir, tone, _ in OFF_PATH]



# ------------------------------------------------------------------ M4: scene build
LIST_FIELDS = ("model", "tx", "ty", "tz", "rel", "mirror", "tone", "prot", "bound")


def record_scene(pos, eye_h=None, limit=None, empty=False):
    """scene.build at pos_mm (and the drop rule at `limit`, default the twin's).
    Returns (entries, cnt, heading): the list entries the engine draws, in order,
    as LIST_FIELDS tuples; cnt with candidates, list, drops, drop_scan; and the
    camera heading. `empty`: every candidate found invisible (scene._visible false)."""
    from densha.gpu import consts as G
    from densha.gpu import geom
    from densha.gpu import scene
    eye_h = G.EYE_H_DEFAULT if eye_h is None else eye_h
    orig = scene.drop_to_limit
    kept = []

    def drop(out, limit_=G.MAX_SETUP_TRIS, stats=None):
        res = orig(out, limit if limit is not None else limit_, stats)
        kept.extend(res)
        return res
    scene.drop_to_limit = drop
    vis = scene._visible
    if empty:
        scene._visible = lambda *a, **k: False
    try:
        cnt = {}
        cam, insts = scene.build(pos, eye_h, cnt)
    finally:
        scene.drop_to_limit = orig
        scene._visible = vis
    entries = []
    for inst, tz, prot, bound in kept:
        tx, ty, tz2, rel = geom.list_entry(geom.instance_offset(inst, cam, eye_h))
        assert tz2 == tz
        entries.append((inst.model, tx, ty, tz, rel, inst.mirror, inst.tone, int(prot), bound))
    return entries, cnt, cam[2]


def scene_positions(n=40):
    """n positions over the whole route, including both ends, a platform's stop
    line, and the curve (every one a pos_mm the game can reach)."""
    from densha.gpu import tables as T
    from densha.gpu import consts as G
    top = T.POS_MAX
    out = [0, 1, top, top - 1]
    out += [G_STOP + d for G_STOP in (2400000, 4800000) for d in (-9216, 0)]
    # where an embankment ends (a ground cap) inside the ladder's reach, and on it
    secs = list(T.SECTIONS)
    for i in range(1, len(secs)):
        if secs[i - 1] == G.SEC_HOUSES and secs[i] != G.SEC_HOUSES:
            d = i << G.SECTION_LOG2
            out += [d - 200000, d - 3]
    k = 0
    while len(out) < n:
        out.append((k * 1234567 + 89) % top)
        k += 1
    return out[:n]


def read_list_dump(path):
    """The TB's dump: per position a 'P <heading> <scene> <drop>' line, then one
    line of LIST_FIELDS integers per entry."""
    out = []
    with open(path) as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0] == "P":
                out.append({"heading": int(t[1]), "scene": int(t[2]), "drop": int(t[3]),
                            "entries": []})
            else:
                out[-1]["entries"].append(tuple(int(v) for v in t))
    return out


SCENE_SRC = src(*GPU_PKGS) + src("gpu_e_mul.vhd", "gpu_e_trig.vhd", "gpu_g_scene.vhd")


def replay_scene(name, positions, limit=None, flat=True, empty=False):
    """Positions through tb_gpu_scene. Returns (result line, per-position dicts, s)."""
    from densha.gpu import consts as G
    d = nvc_util.build_dir(name)
    vec = write_vectors(os.path.join(d, "pos.txt"), [[p] for p in positions])
    dump = os.path.join(d, "list.txt")
    out, secs, _ = simulate(SCENE_SRC + [tb("tb_gpu_scene.vhd")], "tb_gpu_scene", name,
                            {"VEC": vec, "DUMP": dump,
                             "LIMIT": G.MAX_SETUP_TRIS if limit is None else limit,
                             "FLAT": "true" if flat else "false",
                             "EMPTY": "true" if empty else "false"})
    line = result_line(out, "TB_GPU_SCENE")
    assert line is not None, out[-3000:]
    return line, read_list_dump(dump), secs


# ------------------------------------------------------------------ M4: the engine's job
ENGINE_PHASES = ("clear", "scene", "drop") + PHASES
ENGINE_SRC = src(*GPU_PKGS) + src("gpu_e_div.vhd", "gpu_e_div_rz.vhd", "gpu_e_mul.vhd",
                                  "gpu_e_trig.vhd", "gpu_f_clip.vhd", "gpu_f_fb.vhd",
                                  "gpu_f_pixel.vhd", "gpu_f_setup.vhd", "gpu_f_trifetch.vhd",
                                  "gpu_f_vertex.vhd", "gpu_g_raster.vhd", "gpu_g_scene.vhd",
                                  "gpu_h_draw.vhd", "gpu_i_engine.vhd")


def record_job(pos, look=None, limit=None, empty=False, slow=0):
    """FramePair.draw's job at pos_mm: (Buffers, counters, heading), with the drop
    rule at `limit`; `empty`: every candidate found invisible (scene._visible
    false: placed and charged, never listed), the empty list of off-path case F3;
    `slow`: the test-only G_HEAD_SLOW, each dropped entry the head search walks
    takes 1 + slow cycles (engine.head_wait's gaps scaled)."""
    from densha.gpu import consts as G
    from densha.gpu import engine as E
    from densha.gpu import raster as R
    from densha.gpu import scene
    look = look or G.LOOK_DEFAULT
    orig = scene.drop_to_limit

    def drop(out, limit_=G.MAX_SETUP_TRIS, stats=None):
        return orig(out, limit if limit is not None else limit_, stats)
    scene.drop_to_limit = drop
    vis = scene._visible
    if empty:
        scene._visible = lambda *a, **k: False
    try:
        cnt = R.new_counters()
        cam, insts = scene.build(pos, look.eye_h, cnt)
    finally:
        scene.drop_to_limit = orig
        scene._visible = vis
    if "gaps" in cnt:
        cnt["gaps"] = [g * (1 + slow) for g in cnt["gaps"]]
    buf, cnt = E.draw_instances([i for i, _ in insts], cam, look, cnt=cnt)
    return buf, cnt, cam[2]


def replay_job(name, pos, look, limit=None, flat=True, empty=False, slow=0, rst_at=-1,
               pos_b=0):
    """One job through tb_gpu_engine: (result line, colour, depth, seconds)."""
    from densha.gpu import consts as G
    d = nvc_util.build_dir(name)
    dump = os.path.join(d, "dump.txt")
    out, secs, _ = simulate(ENGINE_SRC + [tb("tb_gpu_engine.vhd")], "tb_gpu_engine", name,
                            {"POS": pos, "DUMP": dump, "DITHER": G.DITHERS.index(look.dither),
                             "LIMIT": G.MAX_SETUP_TRIS if limit is None else limit,
                             "FLAT": "true" if flat else "false",
                             "EMPTY": "true" if empty else "false", "SLOW": slow,
                             "RST_AT": rst_at, "POS_B": pos_b})
    line = result_line(out, "TB_GPU_ENGINE")
    assert line is not None, out[-3000:]
    col, dep = read_buffer_dump(dump)
    return line, col, dep, secs


def replay_frameseq(name, cycles, frame, rst_at=-1):
    """tb_gpu_frameseq: (result line, shown list)."""
    d = nvc_util.build_dir(name)
    vec = write_vectors(os.path.join(d, "cyc.txt"), [[c] for c in cycles])
    out, secs, _ = simulate(src("gpu_e_frameseq.vhd") + [tb("tb_gpu_frameseq.vhd")],
                            "tb_gpu_frameseq", name, {"VEC": vec, "FRAME": frame,
                                                       "RST_AT": rst_at})
    line = result_line(out, "TB_GPU_FRAMESEQ")
    assert line is not None, out[-3000:]
    shown = [int(v) for v in line.split("shown=")[1].split()[0].split(",")]
    return line, shown


# ------------------------------------------------------------------ M5: scan-out, sky, face
def m5_sources(d, *units):
    """densha_pkg, a fresh densha_const_pkg in build dir d, the engine's packages
    and memories, then `units` (src names) in the order given."""
    import vhdl_harness as VH
    pkg = VH.write_const_pkg(d)
    return src("densha_pkg.vhd") + [pkg] + src(*GPU_PKGS) + src(*units)


def read_rows(path, n=800):
    """A dump of lines 'r v0 v1 .. v799' (ints) -> {r: [800 ints]} (several lines for
    one r are kept in order as a list of rows)."""
    out = []
    with open(path) as f:
        for ln in f:
            p = ln.split()
            if not p:
                continue
            vals = [int(v) for v in p[1:]]
            assert len(vals) == n, (path, len(vals))
            out.append((int(p[0]), vals))
    return out


SKY_HEADINGS = (0, 1, 2047, 2048, 4095, 300, 3776, 4000, 4055)


def sky_cases():
    """(heading, row) pairs: every sky row at two headings, a spread at the rest,
    and rows below the horizon (the fog colour)."""
    from densha.gpu import sky as SK
    from densha.gpu import consts as G
    cases = []
    for h in SKY_HEADINGS:
        if h in (0, 4055):
            rows = list(range(G.VIEW_TOP, SK.HORIZON_ROW + 2))
        else:
            rows = [80, 81, 100, 139, 140, 141, 147, 150, 155, 160, 163, 168, 171, 176,
                    200, 238, 239, 240, 241, 499]
        cases += [(h, y) for y in rows]
    return cases


def replay_sky(name, cases):
    """tb_gpu_sky over (heading, row) cases: (result line, [(heading, y, got, want)])."""
    from densha.gpu import sky as SK
    d = nvc_util.build_dir(name)
    vec = write_vectors(os.path.join(d, "cases.txt"), cases)
    dump = os.path.join(d, "dump.txt")
    out, secs, _ = simulate(m5_sources(d, "gpu_e_mul.vhd", "gpu_k_sky.vhd") + [tb("tb_gpu_sky.vhd")],
                            "tb_gpu_sky", name, {"VEC": vec, "DUMP": dump})
    line = result_line(out, "TB_GPU_SKY")
    assert line is not None, out[-3000:]
    got = read_rows(dump)
    res = []
    for (h, y), (gy, vals) in zip(cases, got):
        assert gy == y
        res.append((h, y, vals, [int(v) for v in SK.row(y, h)]))
    return line, res, secs


def face_views():
    """Views for the HUD face: the four shots, then every banner (blink on and
    off), overspeed, and distance/speed values with leading zeros."""
    from densha.view import Banner
    base = sim3d()["sim3d_cruising"]
    vs = [sim3d()[k] for k in ("sim3d_cruising", "sim3d_station_stop", "sim3d_perfect_stop",
                               "sim3d_curve")]
    for i, b in enumerate(Banner):
        vs.append(base.replace(banner=b, frame_ctr=4 * (i & 1)))
    for dist, speed, over in ((0x0000, 0x000, 0), (0x0005, 0x007, 1), (0x1234, 0x105, 1),
                              (0x0090, 0x080, 0), (0x9999, 0x999, 1)):
        vs.append(base.replace(dist_bcd=dist, speed_bcd=speed, overspeed=over))
    vs.append(base.replace(banner=Banner(10), frame_ctr=0))     # a blinking banner, off phase
    vs.append(base.replace(banner=Banner(10), frame_ctr=4))
    return vs


FACE_ROWS = [88, 89, 95, 106, 107, 115, 127, 128, 135, 300, 524, 525, 526, 527, 540,
             542, 543, 550, 557, 558, 559, 560]


def face_twin(view, y):
    """(on, colour) of the HUD face over row y: hud.overlay's layers over a
    sentinel (4096: no colour), in overlay's order."""
    import numpy as np
    from densha.gpu import hud as H
    from densha.gpu import scanout as SO
    from densha.gpu import hudart as A
    fr = SO.frame_setup3d(view)
    out = np.full(800, 4096, dtype=np.int64)
    if H.NUM_Y0 <= y < H.NUM_Y0 + H.NUM_ROWS + H.NUM_SHADOW:
        out = H._num_layer(y, H.num_cells(fr), out)
    if H.LABEL_Y0 <= y < H.LABEL_Y0 + 16:
        out = H._label(y, "M", H.DIST_LABEL_X0, out)
        out = H._label(y, "KM/H", H.SPEED_LABEL_X0, out)
    if H.PILL_Y0 <= y < H.PILL_Y0 + A.PILL_H:
        out = H._pill(y, fr, out)
    on = [int(v != 4096) for v in out]
    return on, [int(v) if v != 4096 else 0 for v in out]


def replay_face(name, views, rows):
    """tb_gpu_face: every view at every row; returns (line, [(k, y, got_on, got_c,
    want_on, want_c)])."""
    import vhdl_harness as VH
    d = nvc_util.build_dir(name)
    for k, v in enumerate(views):
        VH.write_view(v, os.path.join(d, "view{}".format(k)))
    rv = write_vectors(os.path.join(d, "rows.txt"), [[y] for y in rows])
    dump = os.path.join(d, "dump.txt")
    out, secs, _ = simulate(m5_sources(d, "gpu_k_face.vhd") + [tb("tb_util_pkg.vhd"), tb("tb_gpu_face.vhd")],
                            "tb_gpu_face", name, {"VIEWS": os.path.join(d, "view"), "NVIEWS": len(views),
                                                  "ROWS": rv, "DUMP": dump})
    line = result_line(out, "TB_GPU_FACE")
    assert line is not None, out[-3000:]
    got = read_rows(dump, 1600)
    res = []
    i = 0
    for k, v in enumerate(views):
        for y in rows:
            gy, vals = got[i]
            i += 1
            assert gy == y
            won, wc = face_twin(v, y)
            res.append((k, y, vals[0::2], vals[1::2], won, wc))
    return line, res, secs


def scan_twin(colour, heading, sight, valid=True):
    """{screen row: 800 pixels} of scanout.scene_rows with the sight marks (when
    on) over them; an invalid front buffer is all key."""
    import numpy as np
    from densha.gpu import consts as G
    from densha.gpu import scanout as SO
    if not valid:
        colour = np.full((G.BH, G.BW), G.KEY, dtype=np.int64)
        heading = 0
    rows = SO.scene_rows(colour, heading, G.LOOK_DEFAULT)
    if sight:
        marks = SO.sight_masks(G.LOOK_DEFAULT.eye_h)
        for y, (g, e) in marks.items():
            if y in rows:
                rows[y] = np.where(g, SO.SIGHT_GOLD, np.where(e, SO.SIGHT_EDGE, rows[y]))
    return {y: [int(v) for v in r] for y, r in rows.items()}


def replay_scan(name, colour, heading, sight, valid, first, last):
    """tb_gpu_scanout: a front buffer (the TB's model of gpu_fb's read port) and a
    beam over screen rows first .. last; returns (line, [(y, got, want)])."""
    from densha.gpu import consts as G
    d = nvc_util.build_dir(name)
    buf = write_vectors(os.path.join(d, "buf.txt"), [[int(v)] for v in colour.reshape(-1)])
    dump = os.path.join(d, "dump.txt")
    out, secs, _ = simulate(m5_sources(d, "gpu_e_mul.vhd", "gpu_k_sky.vhd", "gpu_l_scanout.vhd") + [tb("tb_gpu_scanout.vhd")],
                            "tb_gpu_scanout", name,
                            # before the first swap gpu_core's front heading is its reset 0
                            {"BUF": buf, "DUMP": dump, "HEADING": heading if valid else 0,
                             "SIGHT": int(sight),
                             "VALID": int(valid), "FIRST": first, "LAST": last})
    line = result_line(out, "TB_GPU_SCANOUT")
    assert line is not None, out[-3000:]
    want = scan_twin(colour, heading, sight, valid)
    got = read_rows(dump)
    return line, [(y, vals, want[y]) for y, vals in got], secs


def first_row_diff(res):
    """(rows differing, first (key.., column, got, want)) over (.., got, want) tuples."""
    n, first = 0, None
    for r in res:
        got, want = r[-2], r[-1]
        if got != want:
            n += 1
            if first is None:
                c = next(i for i, (a, b) in enumerate(zip(got, want)) if a != b)
                first = tuple(r[:-2]) + (c, got[c], want[c])
    return n, first


VIDEO_UNITS = ["gpu_e_div.vhd", "gpu_e_div_rz.vhd", "gpu_e_frameseq.vhd", "gpu_e_mul.vhd",
               "gpu_e_trig.vhd", "gpu_f_clip.vhd", "gpu_f_fb.vhd", "gpu_f_pixel.vhd",
               "gpu_f_setup.vhd", "gpu_f_trifetch.vhd", "gpu_f_vertex.vhd", "gpu_g_raster.vhd",
               "gpu_g_scene.vhd", "gpu_h_draw.vhd", "gpu_i_engine.vhd", "gpu_j_core.vhd",
               "gpu_k_face.vhd", "gpu_k_sky.vhd", "gpu_l_scanout.vhd", "gpu_m_video.vhd"]


def replay_video(name, views, frames=2, g3d=True, view_b=None, **generics):
    """tb_gpu_video: a view (normal, late, reset) or a list of views (sequence, one
    a frame); view_b: the late scenario's second view; returns ((600, 800) frames,
    seconds)."""
    import vhdl_harness as VH
    d = nvc_util.build_dir(name)
    files = m5_sources(d, *VIDEO_UNITS[:-1])
    files = files[:1] + files[1:2] + src("vga_timing.vhd", "densha_render.vhd") + files[2:] \
        + src(VIDEO_UNITS[-1]) + [tb("tb_util_pkg.vhd"), tb("tb_gpu_video.vhd")]
    if isinstance(views, (list, tuple)):
        for k, v in enumerate(views):
            VH.write_view(v, os.path.join(d, "view_s{}".format(k)))
        g = dict(VIEW_A=os.path.join(d, "view_s"), SCENARIO="sequence", FRAMES=len(views))
    else:
        g = dict(VIEW_A=VH.write_view(views, os.path.join(d, "view_a.txt")), FRAMES=frames)
    g.update(DUMP_PREFIX=os.path.join(d, "frame"), G3D="true" if g3d else "false")
    if view_b is not None:
        g["VIEW_B"] = VH.write_view(view_b, os.path.join(d, "view_b.txt"))
    g.update(generics)
    for i in range(g["FRAMES"]):
        p = os.path.join(d, "frame{}.rgb12".format(i))
        if os.path.exists(p):
            os.remove(p)
    out, secs, _ = simulate(files, "tb_gpu_video", name, g)
    assert result_line(out, "TB_GPU_VIDEO") is not None, out[-3000:]
    return [VH.read_dump(os.path.join(d, "frame{}.rgb12".format(i))) for i in range(g["FRAMES"])], secs


def shot(stem):
    """The pinned 3D frame docs/shots/<stem>.rgb12 as (600, 800)."""
    import vhdl_harness as VH
    return VH.read_dump(os.path.join(PROJECT, "docs", "shots", stem + ".rgb12"))


def frame_diff(want, got):
    """(pixels differing, first (row, col, got, want))."""
    import numpy as np
    w = np.asarray(want, dtype=np.int64)
    g = np.asarray(got, dtype=np.int64)
    bad = np.argwhere(w != g)
    if len(bad) == 0:
        return 0, None
    r, c = bad[0]
    return len(bad), (int(r), int(c), int(g[r, c]), int(w[r, c]))
