"""Write the build hand-off zip for Master's PC: dist/densha99_3d_build_<date>.zip
(rulings R63, R73).

Drafted with generative AI (Claude Opus, Stage 5 coder session; Stage 5b by Coder99).

Contents: src/ (with src/xilinx/ and the 3D engine src/gpu_*.vhd), constraints/,
scripts/ (build, program, probe, and Stage 1b's synth_gpu.tcl and synth_gpu_expect.tcl),
docs/BUILD.md, all under one folder densha99/ so it unzips into a single directory.
One zip builds both pictures: the 3D build, or the flat fallback with -tclargs flat.

The flat-only zip Master was handed for his first build (Stage 5a) is never written,
overwritten or deleted here: dist/densha99_build_2026-11-25.zip and its copy
dist/densha99_stage5a_flat_first_build.zip, reproducible from the tag
densha99-stage5a-handoff (ruling R73 b). Usage: python3 tools/s5_handoff.py [--date YYYY-MM-DD]
"""
import argparse
import datetime
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOP = "densha99"
NAME = "densha99_3d_build_{}.zip"
# the Stage 5a hand-off (flat only), pinned by the tag densha99-stage5a-handoff
# and the zip handed to Master for the engine's synthesis-only check (R74)
PROTECTED = ("densha99_build_2026-11-25.zip", "densha99_stage5a_flat_first_build.zip",
             "densha99_3d_synth_check_2026-11-25.zip")


def members():
    """(path in the project, path in the zip), sorted."""
    out = []
    for d in ("src", "constraints", "scripts"):
        for base, dirs, files in os.walk(os.path.join(ROOT, d)):
            dirs[:] = sorted(x for x in dirs if not x.startswith((".", "__")))
            for f in sorted(files):
                rel = os.path.relpath(os.path.join(base, f), ROOT)
                if f.endswith((".pyc", "~")) or f.startswith("."):
                    continue
                out.append(rel)
    out.append(os.path.join("docs", "BUILD.md"))
    return [(p, TOP + "/" + p.replace(os.sep, "/")) for p in sorted(out)]


def write(date=None, dist=None):
    date = date or datetime.date.today().isoformat()
    dist = dist or os.path.join(ROOT, "dist")
    os.makedirs(dist, exist_ok=True)
    path = os.path.join(dist, NAME.format(date))
    if os.path.basename(path) in PROTECTED or os.path.basename(path).startswith(
            ("densha99_build_", "densha99_3d_synth_check_")):
        raise ValueError("refusing to write the Stage 5a hand-off name " + path)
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
