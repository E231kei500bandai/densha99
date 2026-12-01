"""Write the build hand-off zip for Master's PC: dist/densha99_3d_build_<date>.zip
(rulings R63, R73).

Drafted with generative AI (Claude Opus, Stage 5 coder session; Stage 5b by Coder99).

Contents: src/ (with src/xilinx/ and the 3D engine src/gpu_*.vhd), constraints/,
scripts/ (build, program, probe, and Stage 1b's synth_gpu.tcl and synth_gpu_expect.tcl),
docs/BUILD.md and VERSION.txt (the commit and date, written here), all under one folder
densha99/ so it unzips into a single directory. One zip builds both pictures: the 3D
build, or the flat fallback with -tclargs flat.

The zip is always a commit: the writer refuses when git reports any change (modified,
deleted, untracked or ignored-but-shipped) in the paths it ships, and refuses outside a
git checkout, where it could not tell (ruling R76).

The flat-only zip Master was handed for his first build (Stage 5a) is never written,
overwritten or deleted here: dist/densha99_build_2026-11-25.zip and its copy
dist/densha99_stage5a_flat_first_build.zip, reproducible from the tag
densha99-stage5a-handoff (ruling R73 b). Usage: python3 tools/s5_handoff.py [--date YYYY-MM-DD]
"""
import argparse
import datetime
import os
import subprocess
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


SHIPPED = ("src", "constraints", "scripts", "docs/BUILD.md")


class DirtyTree(Exception):
    pass


class NoGit(Exception):
    pass


def git(*args):
    p = subprocess.run(["git", "-C", ROOT] + list(args), stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True)
    if p.returncode:
        raise NoGit("git {}: {}".format(args[0], p.stderr.strip()))
    return p.stdout


def dirty():
    """The shipped paths git reports as changed, as "XY path" lines. Ignored files are
    listed too (a file .gitignore hides would still be zipped) and count only when they
    would be shipped."""
    prefix = git("rev-parse", "--show-prefix").strip()
    ship = set(src.replace(os.sep, "/") for src, _ in members())
    out = []
    for l in git("status", "--porcelain", "--untracked-files=all", "--ignored", "--", *SHIPPED).splitlines():
        code, path = l[:2], l[3:].strip('"')
        rel = path[len(prefix):] if path.startswith(prefix) else path
        if code == "!!" and rel not in ship:
            continue
        out.append("{} {}".format(code, rel))
    return out


def version(date):
    """VERSION.txt: the commit the shipped files are at (the tree is clean, so HEAD)."""
    head, when = git("log", "-1", "--format=%H %cI").split()
    return ("Densha 99, commit {} ({}), zip made {}\n"
            "Full commit hash: {}\n".format(head[:12], when[:10], date, head))


def write(date=None, dist=None):
    date = date or datetime.date.today().isoformat()
    dist = dist or os.path.join(ROOT, "dist")
    os.makedirs(dist, exist_ok=True)
    path = os.path.join(dist, NAME.format(date))
    if os.path.basename(path) in PROTECTED or os.path.basename(path).startswith(
            ("densha99_build_", "densha99_3d_synth_check_")):
        raise ValueError("refusing to write the Stage 5a hand-off name " + path)
    changed = dirty()
    if changed:
        raise DirtyTree("not written: uncommitted changes in what the zip ships; commit them first "
                        "(or ask whose they are):\n  " + "\n  ".join(changed))
    ver = version(date)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(TOP + "/VERSION.txt", ver)
        for src, arc in members():
            z.write(os.path.join(ROOT, src), arc)
    return path


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--date")
    a = ap.parse_args()
    try:
        p = write(a.date)
    except (DirtyTree, NoGit, ValueError) as e:
        print("s5_handoff: {}".format(e))
        sys.exit(1)
    n = len(members()) + 1
    print("wrote {} ({} files)".format(p, n))
    sys.exit(0)
