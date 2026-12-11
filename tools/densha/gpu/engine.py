"""The 3D engine's frame: instances in, buffer and cycle count out (§7b).

  draw_instances   the geometry front end and the rasteriser over a list of
                   instances, in their order (the draw order is fixed)
  cycles           the frame's cycle count from consts.COST
"""
import numpy as np

from .. import hw
from . import consts as G
from . import geom
from . import raster
from . import units as U
from .meshes import MODELS
from .textures import TEXTURES


class LimitError(hw.WidthError):
    """A §7b limit was exceeded."""


# M5: models whose camera x saturates to the 18-bit format instead of dropping the triangle
# (one bit of the model record). The ground's strips are level, so a saturated vertex stays in
# its strip's plane; a far segment seen past the curve reaches 208 m to the side, and dropping
# its triangles left holes at the edge of the view (the 4 m sweep, 392 positions).
SATURATE = ("ground",)


def draw_instances(instances, cam, look, buf=None, cnt=None):
    """Transform, clip, project, set up and rasterise every triangle of every
    instance into buf. Returns (buf, counters)."""
    buf = buf or raster.Buffers()
    cnt = cnt or raster.new_counters()
    gaps = cnt.pop("gaps", None)
    for k, inst in enumerate(instances):
        if gaps is not None:
            before = _draw_cycles(cnt)
        m = MODELS[inst.model]
        cnt["instances"] += 1
        off = geom.list_entry(geom.instance_offset(inst, cam, look.eye_h))
        x, y, z = geom.vertices(m, off, inst.mirror)
        if m.name.startswith(SATURATE):
            x = geom.saturate_x(x)
        cnt["vertices"] += int(x.size)
        ok = geom.in_formats(x, y, z)
        front = z >= G.Z_NEAR
        good = ok & front
        rz = np.zeros(x.shape, dtype=np.int64)
        if good.any():
            rz[good] = U.udiv_vec(G.RZ_NUM_LOG2, z[good])
        sx, sy = geom.project(np.where(good, x, 0), np.where(good, y, 0), rz)
        if m.sdx.any():
            sx, sy = line_offsets(sx, sy, m.sdx)
        uv = m.uvs
        for t in range(len(m.tris)):
            i0, i1, i2 = (int(k) for k in m.tris[t])
            idx = (i0, i2, i1) if inst.mirror else (i0, i1, i2)
            if not (ok[i0] and ok[i1] and ok[i2]):
                cnt["skipped"] += 1
                continue                                   # outside the vertex formats: dropped
            fr = int(front[i0]) + int(front[i1]) + int(front[i2])
            if fr == 0 or (fr < 3 and int(m.flags[t]) & G.FLAG_LINE):
                cnt["skipped"] += 1
                continue
            if fr == 3:
                tris = [tuple((int(sx[i]), int(sy[i]), int(rz[i]), int(uv[i, 0]), int(uv[i, 1]))
                              for i in idx)]
            else:
                cv = [(int(x[i]), int(y[i]), int(z[i]), int(uv[i, 0]), int(uv[i, 1])) for i in idx]
                ctris, divs = geom.clip_near(cv)
                cnt["clip_divides"] += divs
                cnt["clipped"] += max(len(ctris) - 1, 0)
                tris = []
                for ct in ctris:
                    pv = []
                    for (vx, vy, vz, vu, vv) in ct:
                        r = U.rz_of(vz)
                        px, py = geom.project(vx, vy, r)
                        pv.append((px, py, r, vu, vv))
                    tris.append(tuple(pv))
            sh = int(m.shade[t, 1 if inst.mirror else 0])
            pc = int(m.patch[t])
            if pc:
                sh = sh - G.PATCH_DARK[inst.tone][pc]          # grass patches: a 4 x 6 LUT
                sh = 0 if sh < 0 else sh
            for tri in tris:
                cnt["setup"] += 1
                if cnt["setup"] > G.MAX_SETUP_TRIS:
                    # unreachable from scene.build: its triangle bound covers clipping and
                    # the drop rule holds it to the limit (scene.py); kept as an assertion
                    raise LimitError("more than {} triangles set up".format(G.MAX_SETUP_TRIS))
                st = raster.setup(tri, TEXTURES[int(m.tex[t])], sh, int(m.flags[t]))
                if st is None:
                    cnt["culled"] += 1
                    continue
                raster.draw(st, buf, look, cnt)
        if gaps is not None:
            cnt["head_wait"] = cnt.get("head_wait", 0) + head_wait(
                gaps[k], _draw_cycles(cnt) - before, k == len(instances) - 1)
    if cnt["rast"] > G.MAX_RAST_TRIS:
        raise LimitError("more than {} triangles rasterised".format(G.MAX_RAST_TRIS))
    return buf, cnt


# Stage 1b R71: after the drop rule, the scene's head search walks the list one entry a
# cycle from the entry being drawn; the next kept entry is at the head 6 + m cycles after
# the instance starts (m dropped entries between), the list's end (fin) 2 + m cycles after.
# An instance of P cycles ends in its cycle P - 1; the engine waits there for the head.
HEAD_NEXT = 7
HEAD_FIN = 3
DRAW_PHASES = ("instances", "vertices", "skip", "clip", "setup", "spans", "pixels", "drain")


def _draw_cycles(cnt):
    ph = phases(cnt)
    return sum(ph[k] for k in DRAW_PHASES)


def head_wait(gap, p, last):
    """The cycles the engine waits after an instance of p cycles for the next
    head (or, after the last kept entry, for fin) with `gap` dropped entries
    between: charged to the drop phase, since only the drop rule leaves gaps."""
    w = gap + (HEAD_FIN if last else HEAD_NEXT) - p
    return w if w > 0 else 0


def line_offsets(sx, sy, sdx):
    """Screen-space lines: in each group of four vertices (a-, a+, b+, b-)
    move each vertex LINE_HALF subpixels across the minor axis of a -> b,
    and the ends LINE_HALF out along the major axis (M5): where one piece of
    a wire is steep and the next shallow, the two caps overlap over the
    joint, so the wire has no gap where the axis flips (tested)."""
    sx = sx.copy()
    sy = sy.copy()
    for g in range(0, sdx.size, 4):
        dx = sx[g + 2] - sx[g]
        dy = sy[g + 2] - sy[g]
        steep = (dx if dx >= 0 else -dx) < (dy if dy >= 0 else -dy)
        major = dy if steep else dx
        out = G.LINE_HALF if major >= 0 else -G.LINE_HALF
        for i in range(g, g + 4):
            cap = -out if i < g + 2 else out              # a end back, b end on
            if steep:
                sx[i] = sx[i] + sdx[i] * G.LINE_HALF
                sy[i] = sy[i] + cap
            else:
                sy[i] = sy[i] + sdx[i] * G.LINE_HALF
                sx[i] = sx[i] + cap
    return sx, sy


def phases(cnt):
    """The frame's cycles by phase, from the cost model in consts.COST
    (serial worst case: nothing is assumed to overlap)."""
    c = G.COST
    n = dict(raster.new_counters(), **cnt)
    return dict(
        clear=c.clear * G.BUF_PIXELS,
        scene=c.candidate * n["candidates"] + c.scene_latency,
        drop=c.drop * n["drop_scan"] + n.get("head_wait", 0),
        instances=c.instance * n["instances"],
        vertices=c.vertex * n["vertices"] + c.vertex_latency * n["instances"],
        skip=c.tri_skip * n["skipped"],
        clip=c.clip * n["clip_divides"],
        setup=c.setup * (n["setup"] - n["culled"]) + c.setup_reject * n["culled"],
        spans=c.span * n["rows"],
        pixels=c.pixel * n["tested"],
        drain=c.drain * n["rast"])


def cycles(cnt):
    """The frame's cycles by the cost model in consts.COST."""
    return sum(phases(cnt).values())


def swap_sequence(cycles_per_view, frame_cycles=G.FRAME_CYCLES):
    """§7b frame sequencing. At each frame_tick the buffers swap only if the
    engine has finished the back buffer; otherwise the front buffer is shown
    again and the engine carries on. After a swap the engine starts on the
    newest view (views that arrived while it was late are never drawn).

    cycles_per_view[k]: the engine's cycles for the view latched at tick k.
    Returns, for each tick k = 1 .. n, the index of the view on screen in
    the frame that tick starts (a repeat when it equals the one before)."""
    shown = []
    front = -1
    job = 0
    left = cycles_per_view[0]
    for k in range(1, len(cycles_per_view) + 1):
        left = left - frame_cycles
        if job >= 0 and left <= 0:
            front = job                                 # swap
            if k < len(cycles_per_view):
                job = k
                left = cycles_per_view[k]
            else:
                job = -1
        shown.append(front)
    return shown


class FramePair(object):
    """The engine's two colour buffers (and the depth buffer, which the
    twin keeps one per colour buffer for simplicity: the back one is the
    only one written) across frames, §7b with ruling R54: the engine clears
    the back buffer and draws into it; at each frame_tick the buffers swap
    only if it has finished. Scan-out reads the front buffer and writes
    nothing, so a front buffer shown twice shows the same picture twice."""

    def __init__(self):
        self.bufs = [raster.Buffers(), raster.Buffers()]
        self.front = 0

    def back(self):
        return self.bufs[1 - self.front]

    def draw(self, view, look=G.LOOK_DEFAULT):
        """The engine's job for one view: clear the back buffer, build the
        scene, draw; the heading is latched with the picture. Returns the
        job's cycles."""
        from . import scene
        b = self.back()
        b.clear()
        cnt = raster.new_counters()
        cam, insts = scene.build(view.pos_mm, look.eye_h, cnt)
        draw_instances([i for i, _ in insts], cam, look, buf=b, cnt=cnt)
        b.heading = cam[2]
        return cycles(cnt)

    def swap(self):
        self.front = 1 - self.front


def run_frames(views, look=G.LOOK_DEFAULT, cycles_override=None,
               frame_cycles=G.FRAME_CYCLES, hud=None):
    """§7b frame sequencing with real buffers: views[k] is latched at tick
    k; the engine draws a view into the back buffer, the buffers swap at
    the first tick after it finishes, and the next job is the newest view.
    cycles_override, if given, replaces the drawn job's cycle count (a
    synthetic slow frame). Returns, per tick 1 .. n, the 800 x 600 frame
    scan-out shows during the frame that tick starts (views[k] as the
    current view_t: its HUD; the 3D picture and the sky's pan are the
    front buffer's). The HUD's state is stepped once a frame from reset, frame 0
    (before tick 1) being the first: hud, if given, is the list of states for
    frames 0 .. n (scanout.hud_seq), else the views' own sequence."""
    from . import scanout
    if hud is None:
        hud = scanout.hud_seq(list(views) + [views[-1]])
    pair = FramePair()
    job = 0
    cyc = pair.draw(views[0], look)
    left = cycles_override[0] if cycles_override else cyc
    out = []
    for k in range(1, len(views) + 1):
        left = left - frame_cycles
        if job >= 0 and left <= 0:
            pair.swap()
            if k < len(views):
                job = k
                cyc = pair.draw(views[k], look)
                left = cycles_override[k] if cycles_override else cyc
            else:
                job = -1
        cur = views[min(k, len(views) - 1)]
        out.append(scanout.compose(pair.bufs[pair.front], cur, look, hud_state=hud[k]))
    return out


def repeats(shown):
    """Ticks at which the front buffer was shown again."""
    return [k for k in range(1, len(shown)) if shown[k] == shown[k - 1]]


def render_view(view, look=G.LOOK_DEFAULT):
    """One sim3d frame: scene build, draw, scan-out. Returns
    (800 x 600 frame, buffers, counters, cycles)."""
    from . import scanout, scene
    cnt = raster.new_counters()
    cam, insts = scene.build(view.pos_mm, look.eye_h, cnt)
    buf, cnt = draw_instances([i for i, _ in insts], cam, look, cnt=cnt)
    buf.heading = cam[2]
    return scanout.compose(buf, view, look), buf, cnt, cycles(cnt)
