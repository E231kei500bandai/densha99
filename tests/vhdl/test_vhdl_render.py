"""M4/M5: src/densha_render.vhd against the flat Stage 0 picture.

Drafted with generative AI (Claude Opus, Stage 1 coder session).
References are the .rgb12 dumps at tag densha99-stage0 (read with git show,
never from the working tree, which Stage 0b may change)."""
import os
import subprocess

import numpy as np
import pytest

import nvc_util
import vhdl_harness as VH
from densha import fixtures as FX

TAG = "densha99-stage0"
REPO_PATH = "work/cpe-487/final-project/docs/shots/"
ROOT = os.path.dirname(os.path.dirname(nvc_util.HERE))


def reference(name):
    """The Stage 0 dump `name` (e.g. sim_cruising) from the tag, as (600, 800)."""
    d = nvc_util.build_dir("ref")
    path = os.path.join(d, name + ".rgb12")
    if not os.path.exists(path):
        raw = subprocess.run(["git", "show", "{}:{}{}.rgb12".format(TAG, REPO_PATH, name)],
                             cwd=ROOT, check=True, capture_output=True).stdout
        with open(path, "wb") as f:
            f.write(raw)
    return VH.read_dump(path)


def run_shot(name, view):
    got, stats, secs = VH.run("r_" + name, view)
    VH.save_png(got[0], os.path.join(nvc_util.BUILD, "r_" + name, "frame0.png"))
    print("{}: {:.1f} s nvc, frame setup {} cycles, line setup {} cycles".format(
        name, secs, stats["fs_max"], stats["ls_max"]))
    return got[0], stats


@pytest.mark.nvc
def test_cruising_frame_is_the_stage0_frame():
    got, _ = run_shot("cruising", FX.CRUISING)
    VH.assert_same(reference("sim_cruising"), got, "cruising vs " + TAG)
