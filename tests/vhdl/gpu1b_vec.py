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
