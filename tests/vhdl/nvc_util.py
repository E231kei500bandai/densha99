"""Run nvc from pytest: analyse, elaborate with generics, run, return output.

Drafted with generative AI (Claude Opus, Stage 1 coder session).
Every run gets its own work directory under tests/vhdl/build/ (gitignored).
"""
import os
import shutil
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(os.path.dirname(HERE))
SRC = os.path.join(PROJECT, "src")
BUILD = os.path.join(HERE, "build")
NVC = shutil.which("nvc") or "/home/opc/.local/bin/nvc"
STD = "--std=2008"


class NvcError(AssertionError):
    pass


def build_dir(name):
    d = os.path.join(BUILD, name)
    os.makedirs(d, exist_ok=True)
    return d


def _run(cmd, cwd, timeout):
    t0 = time.time()
    p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=timeout)
    return p.returncode, p.stdout, time.time() - t0


def analyse(files, name, timeout=300):
    """Analyse `files` (in order) into build/<name>/work. Returns (dir, output)."""
    d = build_dir(name)
    work = os.path.join(d, "work")
    files = [os.path.abspath(f) for f in files]
    rc, out, _ = _run([NVC, STD, "--work=work:" + work, "-a"] + files, d, timeout)
    if rc != 0:
        raise NvcError("nvc analysis failed:\n" + out[-4000:])
    return d, out


def simulate(files, top, name, generics=None, timeout=1800):
    """Analyse, elaborate `top` with generics and run it. Returns (output, seconds, dir)."""
    d, _ = analyse(files, name, timeout)
    work = os.path.join(d, "work")
    gen = ["-g{}={}".format(k, v) for k, v in sorted((generics or {}).items())]
    rc, out, _ = _run([NVC, STD, "--work=work:" + work, "-e"] + gen + [top], d, timeout)
    if rc != 0:
        raise NvcError("nvc elaboration failed:\n" + out[-4000:])
    rc, out, secs = _run([NVC, STD, "--work=work:" + work, "-r", top], d, timeout)
    if rc != 0:
        raise NvcError("nvc run failed (rc {}):\n{}".format(rc, out[-4000:]))
    return out, secs, d


def timing_generics():
    """vga_timing generics from consts.py (the one source of truth)."""
    from densha import consts as C
    return dict(H_ACTIVE=C.H_ACTIVE, H_FP=C.H_FP, H_SYNC=C.H_SYNC, H_TOTAL=C.H_TOTAL,
                V_ACTIVE=C.V_ACTIVE, V_FP=C.V_FP, V_SYNC=C.V_SYNC, V_TOTAL=C.V_TOTAL,
                SYNC_ACTIVE=C.SYNC_ACTIVE)
