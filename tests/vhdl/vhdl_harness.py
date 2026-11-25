"""Frame harness: write a view file, run tb_render_frame under nvc, read the
.rgb12 dumps, compare frames without ever asserting == on a large object.

Drafted with generative AI (Claude Opus, Stage 1 coder session)."""
import os
import re

import numpy as np

import nvc_util
from densha import gen_vhdl as G
from densha import view as V

W, H = 800, 600


def write_view(view, path):
    with open(path, "w") as f:
        for name, _ in V.FIELDS:
            f.write("{} {}\n".format(int(getattr(view, name)), name))
    return path


def write_const_pkg(d, edit=None, camera=None):
    """Generate densha_const_pkg.vhd (for `camera`, default C) into build dir
    `d`; `edit(text) -> text` may alter it (tests that vary a constant)."""
    text = G.generate(camera)
    if edit is not None:
        text = edit(text)
    path = os.path.join(d, "densha_const_pkg.vhd")
    with open(path, "w") as f:
        f.write(text)
    return path


def sources(pkg):
    src = nvc_util.SRC
    here = nvc_util.HERE
    return [os.path.join(src, "densha_pkg.vhd"), pkg, os.path.join(src, "vga_timing.vhd"),
            os.path.join(src, "densha_render.vhd"), os.path.join(here, "tb_util_pkg.vhd"),
            os.path.join(here, "tb_render_frame.vhd")]


def read_dump(path):
    """(600, 800) uint16 from a .rgb12 dump; raises on a malformed file."""
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) != W * H * 4:
        raise ValueError("{}: {} bytes, want {}".format(path, len(raw), W * H * 4))
    a = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 4)
    if not (a[:, 3] == 10).all():
        raise ValueError(path + ": not one 3-digit pixel per line")
    d = a[:, :3].astype(np.int64)
    v = np.where(d >= 65, d - 55, d - 48)
    if ((v < 0) | (v > 15)).any():
        raise ValueError(path + ": non-hex digit")
    return ((v[:, 0] << 8) | (v[:, 1] << 4) | v[:, 2]).astype(np.uint16).reshape(H, W)


def compare(want, got):
    """(count of differing pixels, first difference as (row, col, want, got) or None)."""
    diff = np.asarray(want) != np.asarray(got)
    n = int(diff.sum())
    if n == 0:
        return 0, None
    r, c = np.argwhere(diff)[0]
    return n, (int(r), int(c), "{:03X}".format(int(want[r, c])), "{:03X}".format(int(got[r, c])))


def assert_same(want, got, what):
    n, first = compare(want, got)
    assert n == 0, "{}: {} pixels differ, first (row, col, want, got) = {}".format(what, n, first)


def run(name, view_a, view_b=None, scenario="normal", frames=1, edit_pkg=None, camera=None,
        **generics):
    """Run one tb_render_frame scenario. Returns (frames, stats, seconds).
    A list for view_a runs the "sequence" scenario: frame k from view_a[k]."""
    d = nvc_util.build_dir(name)
    pkg = write_const_pkg(d, edit_pkg, camera)
    if isinstance(view_a, (list, tuple)):
        scenario, frames = "sequence", len(view_a)
        for k, v in enumerate(view_a):
            write_view(v, os.path.join(d, "view_s{}".format(k)))
        va = os.path.join(d, "view_s")
    else:
        va = write_view(view_a, os.path.join(d, "view_a.txt"))
    g = dict(VIEW_A=va, DUMP_PREFIX=os.path.join(d, "frame"), SCENARIO=scenario, FRAMES=frames)
    if view_b is not None:
        g["VIEW_B"] = write_view(view_b, os.path.join(d, "view_b.txt"))
    g.update(generics)
    for i in range(frames):
        p = os.path.join(d, "frame{}.rgb12".format(i))
        if os.path.exists(p):
            os.remove(p)
    out, secs, _ = nvc_util.simulate(sources(pkg), "tb_render_frame", name, generics=g)
    m = re.search(r"TB_RENDER PASS fs_max=(\d+) ls_max=(\d+)", out)
    assert m, out[-2000:]
    stats = {"fs_max": int(m.group(1)), "ls_max": int(m.group(2)),
             "fs": [int(x) for x in re.findall(r"TB_FS (\d+)", out)],
             "ls": [int(x) for x in re.findall(r"TB_LS (\d+)", out)]}
    got = [read_dump(os.path.join(d, "frame{}.rgb12".format(i))) for i in range(frames)]
    return got, stats, secs


def save_png(frame, path):
    from PIL import Image
    f = frame.astype(np.uint16)
    rgb = (np.stack([(f >> 8) & 0xF, (f >> 4) & 0xF, f & 0xF], axis=-1) * 17).astype(np.uint8)
    Image.fromarray(rgb).save(path)
    return path
