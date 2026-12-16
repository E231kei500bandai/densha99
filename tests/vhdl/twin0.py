"""The flat twin the VHDL renderer is held to, run in its own interpreter. Until
Stage 5d this was tools/densha exactly as tagged at densha99-stage0; Stage 5d
changed the flat picture's rules (R138 to R146: the curve aspect, the three-digit
limit, the posture), so it is now the live twin, whose flat frames
tests/test_flat_pinned.py pins by hash.

Drafted with generative AI (Claude Opus, Stage 1 coder session)."""
import io
import json
import os
import subprocess
import sys
import tarfile

import numpy as np

import nvc_util

TAG = "densha99-stage0"
PROJ = "work/cpe-487/final-project/"
ROOT = os.path.dirname(os.path.dirname(nvc_util.HERE))      # the project directory

_SCRIPT = r"""
import json, sys
import numpy as np
from densha import render, tables, view as V
req = json.load(open(sys.argv[1]))
p = tables.CAMERAS[sys.argv[3]]
out = {}
for name, fields in req.items():
    kw = {}
    for f, kind in V.FIELDS:
        v = fields[f]
        kw[f] = v if isinstance(kind, int) else kind(v)
    vw = V.View(**kw)
    np.save(sys.argv[2] + name + ".npy", render.render(vw, p))
    out[name] = render.stats(vw, p)
json.dump(out, open(sys.argv[2] + "stats.json", "w"), default=str)
"""


def tools_dir():
    """The live twin's tools/ (Stage 5d)."""
    return os.path.join(ROOT, "tools")


def tag_tools_dir():
    """tools/ of the tag, extracted once into build/stage0/tools (before Stage 5d)."""
    d = nvc_util.build_dir("stage0")
    tools = os.path.join(d, "tools")
    if not os.path.isdir(os.path.join(tools, "densha")):
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout.strip()
        raw = subprocess.run(["git", "archive", "--format=tar", TAG, PROJ + "tools/densha"],
                             cwd=top, check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            for m in t.getmembers():
                if m.isfile():
                    rel = m.name[len(PROJ):]
                    dst = os.path.join(d, rel)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    with open(dst, "wb") as f:
                        f.write(t.extractfile(m).read())
    return tools


def render_many(views, tag="twin", camera="C"):
    """{name: (600, 800) frame} and {name: stats} from the tagged twin, drawn
    with that camera's tables."""
    d = nvc_util.build_dir("stage0_{}_{}".format(tag, camera))
    req = {n: {f: int(getattr(v, f)) for f in v.__slots__} for n, v in views.items()}
    rp = os.path.join(d, "req.json")
    with open(rp, "w") as f:
        json.dump(req, f)
    env = dict(os.environ, PYTHONPATH=tools_dir())
    subprocess.run([sys.executable, "-c", _SCRIPT, rp, d + os.sep, camera], check=True, env=env,
                   cwd=d, capture_output=True)
    frames = {n: np.load(os.path.join(d, n + ".npy")) for n in views}
    with open(os.path.join(d, "stats.json")) as f:
        stats = json.load(f)
    return frames, stats
