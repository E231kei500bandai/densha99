"""Stage 1b M1: the generated VHDL packages (tools/gen_vhdl_gpu.py) are fresh,
hold exactly the twin's numbers and data, and their block mapping is the one
tools/densha/gpu/resources.py counts (ruling R59).

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: none.
"""
import glob
import importlib.util
import os
import re

import pytest

from densha.gpu import consts as G
from densha.gpu import meshes as M
from densha.gpu import resources as RES
from densha.gpu import tables as T
from densha.gpu import textures as X

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")


def _gen():
    spec = importlib.util.spec_from_file_location(
        "gen_vhdl_gpu", os.path.join(ROOT, "tools", "gen_vhdl_gpu.py"))
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    return g


@pytest.fixture(scope="module")
def gen():
    return _gen()


@pytest.fixture(scope="module")
def mems(gen):
    return {m[0]: m for m in gen.memories()}


def _diff(a, b):
    """(count of differing positions incl. length, first index)."""
    n = abs(len(a) - len(b))
    first = None
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            n += 1
            if first is None:
                first = i
    return n, first


def test_committed_packages_are_fresh(gen):
    stale = [p for p, text in gen.generate().items()
             if not os.path.exists(p) or open(p).read() != text]
    assert not stale, "stale (run python3 tools/gen_vhdl_gpu.py): {}".format(stale)


def test_rom_package_decodes_to_the_generator_words(gen, mems):
    text = open(gen.OUT_ROM).read()
    for name, m in mems.items():
        if m[4] != "rom":
            continue
        body = re.search(r"constant ROM_{} : chunk_array\(0 to \d+\) := \((.*?)\);".format(
            name.upper()), text, re.S).group(1)
        chunks = [int(h, 16) for h in re.findall(r'x"([0-9A-F]+)"', body)]
        stream = 0
        for c, v in enumerate(chunks):
            stream |= v << (256 * c)
        width = m[2]
        words = [(stream >> (i * width)) & ((1 << width) - 1) for i in range(m[1])]
        n, first = _diff(words, m[5])
        assert n == 0, "{}: {} words differ, first {}".format(name, n, first)


def _field(word, fields, k):
    """field k of a word packed MSB first (gen_vhdl_gpu._pack)."""
    lo = sum(b for _, b in fields[k + 1:])
    return (word >> lo) & ((1 << fields[k][1]) - 1)


def _s(v, b):
    return v - (1 << b) if v >> (b - 1) else v


def test_mesh_roms_hold_every_rom_model(gen, mems):
    vbase, tbase, nv, nt = gen.model_layout()
    vf = [(None, G.MODEL_BITS)] * 3 + [(None, G.UV_BITS)] * 2 + [(None, 2)]
    bad = 0
    for k, m in enumerate(gen.ROM_MODELS):
        for i in range(len(m.verts)):
            w = mems["mvert"][5][vbase[k] + i]
            got = [_s(_field(w, vf, j), G.MODEL_BITS) for j in range(3)]
            got += [_field(w, vf, 3), _field(w, vf, 4), _s(_field(w, vf, 5), 2)]
            want = [int(c) for c in m.verts[i]] + [int(c) for c in m.uvs[i]] + [int(m.sdx[i])]
            bad += got != want
        for t in range(len(m.tris)):
            w = mems["mtri"][5][tbase[k] + t]
            got = [_field(w, gen.TRI_FIELDS, j) for j in range(8)]
            want = [int(c) for c in m.tris[t]] + [int(m.tex[t]), int(m.shade[t, 0]),
                                                   int(m.shade[t, 1]), int(m.flags[t]),
                                                   int(m.patch[t])]
            bad += got != want
    assert bad == 0, "{} mesh records differ".format(bad)
    assert len(gen.ROM_MODELS) == len(M.MODELS) - len(M.TEST_ONLY)


def test_texel_banks_give_back_every_texel_of_every_level(gen, mems):
    even, odd, base = mems["texe"][5], mems["texo"][5], gen.texture_layout()[2]
    bad = total = 0
    for ti, t in enumerate(X.TEXTURES):
        if t.name in X.TEST_ONLY:
            continue
        for li, lv in enumerate(t.levels):
            be, bo = base[(ti, li)]
            h, w = lv.shape
            for r in range(h):
                for c in range(w):
                    a = (r >> 1) * w + c
                    want = int(lv[r][c])
                    if r & 1 == 0:
                        bad += even[be + a] != want
                    if r & 1 or h == 1:
                        bad += odd[bo + a] != want
                    total += 1
    assert bad == 0 and total > 0, "{} of {} texels differ".format(bad, total)


def test_small_tables_are_the_twins(mems):
    for name, want in (("sine", list(T.SIN[:G.YAW_STEPS >> 2])), ("rec", list(T.REC_PIX))):
        n, first = _diff(mems[name][5], [int(v) for v in want])
        assert n == 0, "{}: {} differ, first {}".format(name, n, first)


def test_block_mapping_is_the_resource_table(gen, mems):
    roms = 0
    for name, m in mems.items():
        if m[4] != "rom":
            continue
        want, _ = RES.lanes(m[1], m[2], m[3])
        got = gen.halves(m[6])
        assert got == want, "{}: {} halves, the table counts {}".format(name, got, want)
        roms += got
    assert roms <= 64                   # 30 + headroom of 32 RAMB36
    assert gen.halves(mems["fb"][6]) == 2 * 30   # 30 RAMB36 a buffer, 3 buffers = 90


def test_every_integer_of_gpu_consts_is_in_the_constant_package(gen):
    text = open(gen.OUT_CONST).read()
    have = dict(re.findall(r"constant (G_\w+) : integer := (-?\d+);", text))
    missing = []
    for k, v in vars(G).items():
        if k.isupper() and isinstance(v, int) and not isinstance(v, bool):
            if have.get("G_" + k) != str(v):
                missing.append(k)
    assert not missing, "{} constants absent or different: {}".format(len(missing), missing[:8])


def test_gpu_vhdl_headers():
    files = sorted(glob.glob(os.path.join(SRC, "gpu_*.vhd")))
    assert files
    bad = []
    for p in files:
        head = open(p).read(3000)
        if "generative AI" not in head or "starting point" not in head:
            bad.append(os.path.basename(p))
        elif "GENERATED" not in head and "Equals" not in head:
            bad.append(os.path.basename(p) + " (no 'Equals' line)")
    assert not bad, bad


STUBS = r"""
foreach c {read_vhdl read_xdc report_utilization close_design report_timing_summary} {
    proc $c {args} {}
}
set ::CUR {}
# synthesis appends LOGTEXT to the Vivado log, as each real run adds its messages
proc synth_design {args} {
    set ::CUR [lindex $args [expr {[lsearch $args -top] + 1}]]
    set fh [open $::env(SYNTH_GPU_LOG) a]
    puts -nonewline $fh $::LOGTEXT
    close $fh
}
set ::LOGTEXT {%(log)s}
proc get_files {args} { return {a.vhd} }
proc get_ports {args} { return clk }
# FAKE: "<top>|<filter>" or "*|<filter>" -> the cells that filter finds
proc get_cells {args} {
    set f [lindex $args end]
    if {[dict exists $::FAKE "$::CUR|$f"]} { return [dict get $::FAKE "$::CUR|$f"] }
    if {[dict exists $::FAKE "*|$f"]} { return [dict get $::FAKE "*|$f"] }
    return {}
}
proc get_timing_paths {args} { return $::PATHS }
proc get_property {name obj} { return [dict get $::PROPS $obj $name] }
set ::FAKE [dict create %(fake)s]
set ::PATHS {%(paths)s}
set ::PROPS [dict create %(props)s]
set argv {%(mode)s}
cd {%(root)s}
source scripts/synth_gpu.tcl
"""


def _cells(n, tag="c"):
    return "{" + " ".join("{}{}".format(tag, k) for k in range(n)) + "}"


def _run_synth(tmp_path, mode, fake, paths=(), props=None, root=ROOT, log=""):
    """scripts/synth_gpu.tcl under tclsh with Vivado's commands stubbed; returns the
    summary's PASS / CHECK lines."""
    import shutil
    import subprocess
    tclsh = shutil.which("tclsh")
    if tclsh is None:
        pytest.skip("no tclsh")
    fk = " ".join('"{}" {}'.format(k, v) for k, v in fake.items())
    pr = " ".join("{} {{SLACK {} STARTPOINT_PIN a/C ENDPOINT_PIN b/D}}".format(p, sl)
                  for p, sl in (props or {}).items())
    stub = tmp_path / "stub.tcl"
    stub.write_text(STUBS % dict(fake=fk, paths=" ".join(paths), props=pr, mode=mode, root=root,
                                 log=log))
    vlog = tmp_path / "vivado.log"
    vlog.write_text("WARNING: [Synth 8-5858] before the run: not this run's\n")
    env = dict(os.environ, SYNTH_GPU_OUT=str(tmp_path / "out"), SYNTH_GPU_LOG=str(vlog))
    r = subprocess.run([tclsh, str(stub)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=60, env=env)
    assert r.returncode == 0 and "==== END" in r.stdout, r.stdout[-2000:]
    return [l for l in r.stdout.splitlines() if l.startswith(("PASS", "CHECK"))]


def _expect():
    text = open(os.path.join(ROOT, "scripts", "synth_gpu_expect.tcl")).read()
    mems = {k: int(v) for k, v in re.findall(r"dict set GPU_MEM_EXPECT (\w+) (\d+)", text)}
    units = {k: int(v) for k, v in re.findall(r"dict set GPU_DSP_UNIT (\w+) (\d+)", text)}
    dsp = int(re.search(r"set GPU_DSP_EXPECT (\d+)", text).group(1))
    lutram = int(re.search(r"set GPU_LUTRAM_EXPECT (\d+)", text).group(1))
    return mems, units, dsp, lutram


def _good_top():
    _, units, dsp, lutram = _expect()
    fake = {"gpu_video|REF_NAME =~ DSP48E1": _cells(dsp),
            "gpu_video|REF_NAME =~ RAMB36E1": _cells(120),
            "gpu_video|REF_NAME =~ LUT*": _cells(20000), "gpu_video|REF_NAME =~ FD*": _cells(30000),
            "gpu_video|REF_NAME =~ RAM*M": _cells(lutram)}
    for ent, n in units.items():
        fake["*|REF_NAME =~ {}*".format(ent)] = "{u_" + ent + "}"
        fake["*|NAME =~ u_{}/* && REF_NAME =~ DSP48E1".format(ent)] = _cells(n)
    paths = ["p{}".format(k) for k in range(5)]
    return fake, paths, {p: 0.4 for p in paths}


def test_synth_script_all_pass_when_synthesis_matches_the_table(tmp_path):
    """Stubbed Vivado reporting exactly the table: every memory line, every top line
    (totals against the part, DSP total and per unit, latches, BRAM, LUT-RAM, the 5
    worst paths, the log search) and every shipped generic is PASS."""
    mems, units, _, _ = _expect()
    fake, paths, props = _good_top()
    for name, halves in mems.items():
        fake["{}|REF_NAME =~ RAMB36E1".format(name)] = _cells(halves // 2)
        fake["{}|REF_NAME =~ RAMB18E1".format(name)] = _cells(halves % 2)
    lines = _run_synth(tmp_path, "all", fake, paths, props, log="INFO: [Synth 8-7075] fine\n")
    assert lines and all(l.startswith("PASS") for l in lines), [l for l in lines if l.startswith("CHECK")]
    assert sum(1 for l in lines if " ships " in l and "every" not in l) == 11
    assert any("every G_FLAT" in l for l in lines)
    assert sum(1 for l in lines if "setup path" in l) == 5
    assert sum(1 for l in lines if "DSP48E1" in l and "table" in l) == 1 + len(units)
    assert sum(1 for l in lines if "no memory-in-registers" in l) == len(mems) + 1


def test_synth_script_no_injected_error_prints_pass(tmp_path):
    """Every CHECK condition reached: each memory with the wrong block count, LUT-RAM,
    a latch and too many flip-flops; the top over 80 % of the part, DSP over the
    table and the limit, a unit over its entry, a latch, too much BRAM, LUT-RAM far
    from the table, negative slack, and every message kind in the log; and a copy of
    the sources shipping a test generic and G_FLAT off their defaults. Only the
    untouched shipped-generic lines may say PASS."""
    import shutil
    mems, units, dsp, lutram = _expect()
    root = tmp_path / "proj"
    shutil.copytree(os.path.join(ROOT, "scripts"), str(root / "scripts"))
    shutil.copytree(SRC, str(root / "src"))
    eng = root / "src" / "gpu_i_engine.vhd"
    eng.write_text(eng.read_text().replace("G_STALL : natural := 0;", "G_STALL : natural := 9;"))
    vid = root / "src" / "gpu_m_video.vhd"
    vid.write_text(re.sub(r"G_FLAT(\s*):(\s*)boolean(\s*):=(\s*)false", r"G_FLAT\1:\2boolean\3:=\4true",
                          vid.read_text(), count=1))
    fake = {"*|REF_NAME =~ DSP48E1": _cells(241), "*|REF_NAME =~ RAMB36E1": _cells(136),
            "*|REF_NAME =~ LUT*": _cells(60000), "*|REF_NAME =~ FD*": _cells(110000),
            "*|REF_NAME =~ RAM*M": _cells(lutram * 6), "*|REF_NAME =~ LD*": _cells(1)}
    for name, halves in mems.items():
        fake["{}|REF_NAME =~ RAMB36E1".format(name)] = _cells(halves // 2 + 1)
        fake["{}|REF_NAME =~ FD*".format(name)] = _cells(2001)
    for ent, n in units.items():
        fake["*|REF_NAME =~ {}*".format(ent)] = "{u_" + ent + "}"
        fake["*|NAME =~ u_{}/* && REF_NAME =~ DSP48E1".format(ent)] = _cells(n + 1)
    log = "".join("WARNING: [{}] something\n".format(i) for i in
                  ("Synth 8-5858", "Synth 8-4767", "Synth 8-327", "Synth 8-3332", "Synth 8-6014"))
    lines = _run_synth(tmp_path, "all", fake, ["p0"], {"p0": -0.1}, root=str(root), log=log)
    passes = [l for l in lines if l.startswith("PASS")]
    assert all(" ships " in l for l in passes), [l for l in passes if " ships " not in l]
    assert any("does not ship G_STALL" in l and "gpu_i_engine" in l for l in lines)
    assert any(l.startswith("CHECK") and "G_FLAT not false" in l for l in lines)
    for kind in ("LUT ", "FF ", "DSP48E1 ", "latches", "RAMB36 ", "LUT-RAM primitives",
                 "setup path 1", "Synth 8-5858", "Synth 8-4767", "Synth 8-327]",
                 "Synth 8-3332", "Synth 8-6014"):
        assert any(kind in l for l in lines), kind
    for ent in units:
        assert any(l.startswith("CHECK") and " {} DSP48E1".format(ent) in l for l in lines), ent
    # LUT-RAM below the band, and no timing path at all, are CHECK too
    fake2, _, _ = _good_top()
    fake2["gpu_video|REF_NAME =~ RAM*M"] = _cells(lutram // 2)
    lines2 = _run_synth(tmp_path, "top", fake2, [], {})
    assert any(l.startswith("CHECK") and "LUT-RAM primitives" in l for l in lines2)
    assert any(l.startswith("CHECK") and "no timing path" in l for l in lines2)


def _mul_instances():
    """(file, AW, BW, count) for every gpu_mul instance in src/gpu_*.vhd: widths
    evaluated from the twin's constants (G_<NAME>) and the file's own integer
    constants; count from an enclosing `for .. in A to B generate`."""
    import glob
    import re
    from densha.gpu import consts as G
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, "src", "gpu_*.vhd"))):
        text = open(path).read()
        env = {}
        for m in re.finditer(r"constant\s+(\w+)\s*:\s*(?:natural|integer|positive)\s*:=\s*([^;]+);", text):
            env[m.group(1)] = m.group(2)

        def ev(expr, depth=0):
            expr = re.sub(r"--.*", "", expr)

            def name(m):
                n = m.group(0)
                if n.startswith("G_") and hasattr(G, n[2:]):
                    return str(getattr(G, n[2:]))
                if n in env and depth < 5:
                    return "(" + str(ev(env[n], depth + 1)) + ")"
                raise AssertionError("cannot evaluate {} in {}".format(n, path))
            return int(eval(re.sub(r"[A-Za-z_]\w*", name, expr)))
        for m in re.finditer(r"entity work\.gpu_mul generic map \(AW => ([^,]+), BW => ([^,)]+)", text):
            before = text[:m.start()]
            g = list(re.finditer(r"for \w+ in (\d+) to (\d+) generate", before))
            n = 1
            if g and "end generate" not in before[g[-1].end():]:
                n = int(g[-1].group(2)) - int(g[-1].group(1)) + 1
            out.append((os.path.basename(path), ev(m.group(1)), ev(m.group(2)), n))
    return out


def test_dsp_table_counts_what_the_vhdl_instantiates():
    """resources.DSP_BY_FILE equals the gpu_mul instances of src/gpu_*.vhd (DSP48E1 by
    product width), and sums to consts.DSP_UNITS (ruling R68, condition a)."""
    from densha.gpu import consts as G
    from densha.gpu import resources as RES
    got = {}
    for f, aw, bw, n in _mul_instances():
        got[f] = got.get(f, 0) + n * RES.dsp_of(aw, bw)
    assert got == dict(RES.DSP_BY_FILE), (got, RES.DSP_BY_FILE)
    assert sum(got.values()) == sum(n for _, n in G.DSP_UNITS) <= G.DSP_MAX


def test_dsp_of_at_the_split_boundary():
    """Ruling R71 (2): a split operand on the 18-bit port carries 17 + 18 = 35 bits in
    two slices; 36 needs a third. On the 25-bit port, 25 in one, 42 in two."""
    from densha.gpu import resources as RES
    assert RES.dsp_of(25, 18) == 1
    assert RES.dsp_of(35, 25) == 2 and RES.dsp_of(36, 25) == 3
    assert RES.dsp_of(25, 35) == 2 and RES.dsp_of(25, 36) == 3
    assert RES.dsp_of(36, 36) == 6
    assert RES.dsp_of(32, 25) == 2 and RES.dsp_of(32, 29) == 4
    assert RES.dsp_of(42, 18) == 2 and RES.dsp_of(43, 19) == 3
