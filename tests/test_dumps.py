"""Stage 0 exit: the committed .rgb12 dumps are what the twin renders now, and
both interpreters (pytest's 3.9 and python3) render identical bytes (R16)."""
import hashlib
import os
import subprocess
import sys

import numpy as np
import pytest

from conftest import ROOT
from densha import render
from densha.fixtures import SHOTS

SHOT_DIR = os.path.join(ROOT, "docs", "shots")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import densha_sim  # noqa: E402


@pytest.mark.parametrize("name", sorted(SHOTS))
def test_committed_dump_matches_a_fresh_render(name):
    path = os.path.join(SHOT_DIR, name + ".rgb12")
    with open(path) as f:
        want = f.read()
    got = densha_sim.rgb12_text(render.render(SHOTS[name]))
    # never assert == on the texts: pytest's difflib explanation over 480 000
    # lines runs for hours (roadmap Stage 1 carry-in 9)
    same = want == got
    if not same:
        w, g = want.split("\n"), got.split("\n")
        bad = [i for i in range(min(len(w), len(g))) if w[i] != g[i]]
        i = bad[0] if bad else min(len(w), len(g))
        msg = "{} pixels differ; first (row {}, col {}) want {} got {}; regenerate with " \
              "python3 tools/densha_sim.py".format(len(bad), i // 800, i - (i // 800) * 800,
                                                  w[i] if i < len(w) else None,
                                                  g[i] if i < len(g) else None)
    assert same, msg if not same else ""


def test_dump_format():
    text = densha_sim.rgb12_text(render.render(SHOTS["sim_cruising"]))
    lines = text.split("\n")
    assert lines[-1] == "" and len(lines) == 600 * 800 + 1
    assert all(len(l) == 3 and l == l.upper() for l in lines[:2000])
    assert int(lines[0], 16) == int(render.render(SHOTS["sim_cruising"])[0, 0])


def _digest_here():
    h = hashlib.sha256()
    for name in sorted(SHOTS):
        h.update(render.render(SHOTS[name]).astype(np.uint16).tobytes())
    return h.hexdigest()


def test_python3_renders_the_same_bytes():
    """R16: the frames come from python3, the tests from the system 3.9."""
    code = ("import sys, hashlib; sys.path.insert(0, {tools!r}); import numpy as np; "
            "from densha import render; from densha.fixtures import SHOTS; "
            "h = hashlib.sha256(); "
            "[h.update(render.render(SHOTS[n]).astype(np.uint16).tobytes()) for n in sorted(SHOTS)]; "
            "print(sys.version_info[:2], h.hexdigest())").format(tools=os.path.join(ROOT, "tools"))
    try:
        out = subprocess.run(["python3", "-c", code], capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        pytest.skip("no python3 on PATH")
    if out.returncode != 0 and "numpy" in out.stderr:
        pytest.skip("python3 has no numpy")
    assert out.returncode == 0, out.stderr
    other_version, digest = out.stdout.rsplit(" ", 1)
    assert digest.strip() == _digest_here(), other_version
