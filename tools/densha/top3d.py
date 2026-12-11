"""Densha 99 twin: the 3D picture behind densha_top's pins (Stage 5b, ruling R73).

Drafted with generative AI (Claude Opus, Coder99 session).

tools/densha/top_drive.py gives, for each reset segment of a pin plan, the view the
flat renderer sets frame k up from (recs[k].out.view). With G_3D true, gpu_video starts
an engine job at every frame_tick (architecture §7b): job k draws view k's pos_mm into
the back buffer, and the buffers swap at the first tick after it finishes. So, as in
gpu/engine.run_frames:

  frame 0 of a segment   no picture yet: scanout.compose of an empty buffer, view 0's HUD
  frame k >= 1           the front buffer (job k - 1 on the route, where every job ends
                         inside its frame) under view k's HUD, shutter and sight
  the HUD's state        stepped once a frame from reset with that frame's view
                         (scanout.hud_seq; Stage 5c, R136)

and the engine's control signals, in absolute cycles (segment start e0, F a frame):

  job start   e0 + k*F for every tick k of the segment (the engine is idle at each)
  job done    e0 + k*F + cycles(view k) - 1 (a job's first cycle is its tick's)
  swap        e0 + k*F for k >= 1, when job k - 1 is done before tick k
  front_valid in tick k's cycle: '0' after reset, '1' from the cycle after the first swap

frames() repeats run_frames' sequencing step for step and keeps each job's cycle count;
a test holds it equal to run_frames. Drawing depends only on pos_mm, so each distinct
position is drawn once.
"""
import numpy as np

from . import consts as C
from .gpu import consts as G
from .gpu import engine as E
from .gpu import raster as R
from .gpu import scanout as SO

F = C.FRAME_CYCLES
assert G.FRAME_CYCLES == F


class _Jobs(object):
    """Engine jobs by pos_mm: (colour buffer, heading, cycles), each drawn once."""

    def __init__(self, look):
        self.look = look
        self.done = {}

    def get(self, view):
        if view.pos_mm not in self.done:
            pair = E.FramePair()
            cyc = pair.draw(view, self.look)
            b = pair.back()
            self.done[view.pos_mm] = (b, cyc)
        return self.done[view.pos_mm]


def sequence(views, look=G.LOOK_DEFAULT, jobs=None):
    """run_frames' sequencing over one segment's views (views[k] set up for frame k).
    Returns (shown, cycles, swaps): shown[k] the view index whose picture frame k shows
    (-1 none), cycles[k] job k's cycles (None if no job started at tick k), swaps the
    ticks at which the buffers swap."""
    jobs = jobs or _Jobs(look)
    shown, cycles, swaps = [-1], [None] * len(views), []
    job = 0
    cycles[0] = jobs.get(views[0])[1]
    left = cycles[0]
    front = -1
    for k in range(1, len(views)):
        left -= F
        if job >= 0 and left <= 0:
            front = job
            swaps.append(k)
            job = k
            cycles[k] = jobs.get(views[k])[1]
            left = cycles[k]
        shown.append(front)
    return shown, cycles, swaps


def frames(views, ks, look=G.LOOK_DEFAULT):
    """{k: 800 x 600 frame} for the frames ks of a segment whose views are views."""
    jobs = _Jobs(look)
    shown, _, _ = sequence(views, look, jobs)
    hud = SO.hud_seq(views[:max(ks) + 1])
    out = {}
    for k in ks:
        if shown[k] < 0:
            buf = R.Buffers()
        else:
            buf = jobs.get(views[shown[k]])[0]
        out[k] = SO.compose(buf, views[k], look, hud_state=hud[k])
    return out


def probes(views, e0, look=G.LOOK_DEFAULT):
    """The engine's control signals for one segment, absolute cycles:
    {"J": [job starts], "JD": [job done], "W": [swaps], "FV": [(tick, front_valid, busy)]}:
    at every tick of the route the last job has finished, so busy is 0."""
    shown, cycles, swaps = sequence(views, look)
    out = {"J": [], "JD": [], "W": [], "FV": []}
    valid = 0
    for k in range(len(views)):
        t = e0 + k * F
        out["FV"].append((t, valid, 0))       # a register: the swap in this cycle shows next
        if k in swaps:
            out["W"].append(t)
            valid = 1
        if cycles[k] is not None:
            out["J"].append(t)
            out["JD"].append(t + cycles[k] - 1)
    return out


def equal_frames(a, b):
    return bool(np.array_equal(a, b))


def look_sheet3d(rows, path):
    """The Look of Stage 5b: per row, the frame rebuilt from densha_top's VGA pins (3D
    build, nvc), the twin's frame (top_drive's views through the engine twin) and their
    difference (black where equal, magenta where not). rows: [(label, pins, twin)]."""
    import os
    from PIL import Image, ImageDraw

    def rgb(f):
        f = np.asarray(f).astype(np.uint16)
        return (np.stack([(f >> 8) & 0xF, (f >> 4) & 0xF, f & 0xF], axis=-1) * 17).astype(np.uint8)

    w, h, top = 400, 300, 22
    sheet = Image.new("RGB", (3 * w + 40, len(rows) * (h + top + 8) + 30), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    d.text((10, 8), "VGA pins of densha_top, 3D build (nvc)            twin (game twins -> engine twin)"
                    "                     difference", fill=(230, 230, 230))
    for i, (label, got, want) in enumerate(rows):
        y = 30 + i * (h + top + 8)
        diff = np.asarray(got) != np.asarray(want)
        n = int(diff.sum())
        d.text((10, y), "{}: {}".format(label, "identical" if n == 0 else "{} pixels differ".format(n)),
               fill=(230, 230, 230))
        dim = np.zeros(diff.shape + (3,), dtype=np.uint8)
        dim[diff] = (255, 0, 255)
        for j, im in enumerate((rgb(got), rgb(want), dim)):
            sheet.paste(Image.fromarray(im).resize((w, h), Image.NEAREST), (10 + j * (w + 10), y + top))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sheet.save(path)
    return path
