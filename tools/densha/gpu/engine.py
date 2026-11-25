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


def draw_instances(instances, cam, look, buf=None, cnt=None):
    """Transform, clip, project, set up and rasterise every triangle of every
    instance into buf. Returns (buf, counters)."""
    buf = buf or raster.Buffers()
    cnt = cnt or raster.new_counters()
    for inst in instances:
        m = MODELS[inst.model]
        cnt["instances"] += 1
        off = geom.instance_offset(inst, cam, look.eye_h)
        x, y, z = geom.vertices(m, off, inst.mirror)
        cnt["vertices"] += int(x.size)
        ok = geom.in_formats(x, y, z)
        front = z >= G.Z_NEAR
        good = ok & front
        rz = np.zeros(x.shape, dtype=np.int64)
        if good.any():
            rz[good] = U.udiv_vec(G.RZ_NUM_LOG2, z[good])
        sx, sy = geom.project(np.where(good, x, 0), np.where(good, y, 0), rz)
        uv = m.uvs
        for t in range(len(m.tris)):
            i0, i1, i2 = (int(k) for k in m.tris[t])
            idx = (i0, i2, i1) if inst.mirror else (i0, i1, i2)
            if not (ok[i0] and ok[i1] and ok[i2]):
                continue                                   # outside the vertex formats: dropped
            fr = front[i0] + front[i1] + front[i2]
            if fr == 0:
                continue
            if fr == 3:
                tris = [tuple((int(sx[i]), int(sy[i]), int(rz[i]), int(uv[i, 0]), int(uv[i, 1]))
                              for i in idx)]
            else:
                cv = [(int(x[i]), int(y[i]), int(z[i]), int(uv[i, 0]), int(uv[i, 1])) for i in idx]
                ctris, divs = geom.clip_near(cv)
                cnt["divides"] += divs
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
                    raise LimitError("more than {} triangles set up".format(G.MAX_SETUP_TRIS))
                st = raster.setup(tri, TEXTURES[int(m.tex[t])], sh, int(m.flags[t]))
                if st is None:
                    cnt["culled"] += 1
                    continue
                raster.draw(st, buf, look, cnt)
    if cnt["rast"] > G.MAX_RAST_TRIS:
        raise LimitError("more than {} triangles rasterised".format(G.MAX_RAST_TRIS))
    return buf, cnt


def cycles(cnt):
    """The frame's cycles by the cost model in consts.COST (serial worst case:
    nothing is assumed to overlap)."""
    c = G.COST
    return (c.clear * G.BUF_PIXELS + c.cull * cnt.get("scene_culled", 0) +
            c.instance * cnt["instances"] +
            c.vertex * cnt["vertices"] + c.vertex_latency + c.clip * cnt["clipped"] +
            c.setup * cnt["setup"] + c.span * cnt["rows"] + c.pixel * cnt["tested"] +
            c.drain * cnt["rast"])


def render_view(view, look=G.LOOK_DEFAULT):
    """One sim3d frame: scene build, draw, scan-out. Returns
    (800 x 600 frame, buffers, counters, cycles)."""
    from . import scanout, scene
    cnt = raster.new_counters()
    cam, insts = scene.build(view.pos_mm, look.eye_h, cnt)
    buf, cnt = draw_instances([i for i, _ in insts], cam, look, cnt=cnt)
    return scanout.compose(buf.colour, view, look), buf, cnt, cycles(cnt)
