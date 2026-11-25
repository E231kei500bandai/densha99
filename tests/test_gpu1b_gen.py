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
foreach c {read_vhdl synth_design create_clock report_utilization close_design
           report_timing_summary} { proc $c {args} {} }
proc get_ports {args} { return clk }
proc get_cells {args} { return {} }
proc get_timing_paths {args} { return p }
proc get_property {args} { return 0.5 }
set argv {mems}
cd {%s}
source scripts/synth_gpu.tcl
"""


def test_synth_script_runs_on_stubbed_vivado_commands(tmp_path):
    """scripts/synth_gpu.tcl parses and walks every memory of the expected table
    (Vivado's commands replaced by stubs that find no cells: every line CHECK)."""
    import shutil
    import subprocess
    tclsh = shutil.which("tclsh")
    if tclsh is None:
        pytest.skip("no tclsh")
    stub = tmp_path / "stub.tcl"
    stub.write_text(STUBS % ROOT)
    env = dict(os.environ, SYNTH_GPU_OUT=str(tmp_path / "out"))
    r = subprocess.run([tclsh, str(stub)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=60, env=env)
    lines = [l for l in r.stdout.splitlines() if l.startswith(("PASS", "CHECK"))]
    assert r.returncode == 0 and "==== END" in r.stdout, r.stdout[-1500:]
    assert len(lines) == len(_gen().memories()), lines


def test_synth_script_top_checks_the_shipped_test_generics(tmp_path):
    """In top mode the script finds gpu_video, asserts the test-only generics (the
    lowered triangle limit, the stall) ship at their defaults, and walks the top's
    checks (stubbed: DSP against 64 and against the twin's table, latches, BRAM,
    LUTRAM, slack lines)."""
    import shutil
    import subprocess
    tclsh = shutil.which("tclsh")
    if tclsh is None:
        pytest.skip("no tclsh")
    stub = tmp_path / "stub.tcl"
    stub.write_text((STUBS % ROOT).replace("set argv {mems}", "set argv {top}"))
    env = dict(os.environ, SYNTH_GPU_OUT=str(tmp_path / "out"))
    r = subprocess.run([tclsh, str(stub)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=60, env=env)
    lines = [l for l in r.stdout.splitlines() if l.startswith(("PASS", "CHECK"))]
    assert r.returncode == 0 and "==== END" in r.stdout, r.stdout[-1500:]
    ships = [l for l in lines if " ships " in l or "does not ship" in l]
    assert len(ships) == 7 and all(l.startswith("PASS") for l in ships), ships
    assert sum(1 for l in lines if "gpu_video" in l) == 6, lines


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
