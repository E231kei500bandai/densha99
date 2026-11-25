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


# The one warning a clean run may print: at time 0, before vga_timing's first
# clock, the renderer's concurrent line_tick/row compare sees 'U' on row.
ALLOWED_WARNINGS = (
    lambda block: block[0].startswith('** Warning: 0ms+0: NUMERIC_STD."=": metavalue detected'),
)


def warning_blocks(out):
    """Each '** Warning' message with its indented context lines."""
    blocks, cur = [], None
    for line in out.splitlines():
        if line.startswith("** "):
            cur = [line] if line.startswith("** Warning") else None
            if cur is not None:
                blocks.append(cur)
        elif cur is not None and line.startswith(" "):
            cur.append(line)
        else:
            cur = None
    return blocks


def check_warnings(out):
    """Fail on any run-time warning (numeric_std truncation, metavalues, ...)
    not on the allowlist."""
    bad = [b for b in warning_blocks(out) if not any(ok(b) for ok in ALLOWED_WARNINGS)]
    if bad:
        raise NvcError("{} unexpected warning(s) in the run; first:\n{}".format(
            len(bad), "\n".join(bad[0])))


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
    check_warnings(out)
    return out, secs, d


def timing_generics():
    """vga_timing generics from consts.py (the one source of truth)."""
    from densha import consts as C
    return dict(H_ACTIVE=C.H_ACTIVE, H_FP=C.H_FP, H_SYNC=C.H_SYNC, H_TOTAL=C.H_TOTAL,
                V_ACTIVE=C.V_ACTIVE, V_FP=C.V_FP, V_SYNC=C.V_SYNC, V_TOTAL=C.V_TOTAL,
                SYNC_ACTIVE=C.SYNC_ACTIVE)
