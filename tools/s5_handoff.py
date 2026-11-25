"""Write the build hand-off zip for Master's PC: dist/densha99_build_<date>.zip (ruling R63).

Drafted with generative AI (Claude Opus, Stage 5 coder session).

Contents: src/ (with src/xilinx/, without src/gpu_*.vhd until Stage 5b), constraints/,
scripts/ (build, program, probe; without Stage 1b's scripts/synth_gpu*.tcl until 5b), docs/BUILD.md, all under one folder densha99/ so it
unzips into a single directory. Usage: python3 tools/s5_handoff.py [--date YYYY-MM-DD]
"""
import argparse
import datetime
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOP = "densha99"


def members():
    """(path in the project, path in the zip), sorted."""
    out = []
    for d in ("src", "constraints", "scripts"):
        for base, dirs, files in os.walk(os.path.join(ROOT, d)):
            dirs[:] = sorted(x for x in dirs if not x.startswith((".", "__")))
            for f in sorted(files):
                rel = os.path.relpath(os.path.join(base, f), ROOT)
                if d == "src" and os.path.dirname(rel) == "src" and f.startswith("gpu_"):
                    continue
                if d == "scripts" and os.path.dirname(rel) == "scripts" and f.startswith("synth_gpu"):
                    continue
                if f.endswith((".pyc", "~")) or f.startswith("."):
                    continue
                out.append(rel)
    out.append(os.path.join("docs", "BUILD.md"))
    return [(p, TOP + "/" + p.replace(os.sep, "/")) for p in sorted(out)]


def write(date=None, dist=None):
    date = date or datetime.date.today().isoformat()
    dist = dist or os.path.join(ROOT, "dist")
    os.makedirs(dist, exist_ok=True)
    path = os.path.join(dist, "densha99_build_{}.zip".format(date))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for src, arc in members():
            z.write(os.path.join(ROOT, src), arc)
    return path


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date")
    a = ap.parse_args()
    p = write(a.date)
    n = len(members())
    print("wrote {} ({} files)".format(p, n))
    sys.exit(0)
