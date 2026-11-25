"""Vertex stage, near clip and projection (§7b), one function per unit.

Camera space: x right, y up, z forward, mm. The camera pose is a function of
pos_mm alone (R40): the centreline table gives a point and a heading.
"""
import numpy as np

from .. import hw
from . import consts as G
from . import tables as T
from . import units as U


def pose(pos_mm):
    """(x, z, heading) of the centreline at pos_mm: entries k = pos >> CL_LOG2
    and k + 1 of the centreline table, the position and the heading each
    interpolated linearly by the remainder (3 multiplies; the heading step
    between entries is at most |CURVE_DH|, so its product is small)."""
    hw.u(pos_mm, 24, "pos_mm")
    k = pos_mm >> G.CL_LOG2
    d = pos_mm & ((1 << G.CL_LOG2) - 1)
    x0, z0, h0 = hw.rom(T.CENTRELINE, k, "CENTRELINE")
    x1, z1, h1 = hw.rom(T.CENTRELINE, k + 1, "CENTRELINE")
    dh = ((h1 - h0 + (G.YAW_STEPS >> 1)) & (G.YAW_STEPS - 1)) - (G.YAW_STEPS >> 1)
    x = hw.s(x0 + (((x1 - x0) * d) >> G.CL_LOG2), G.WORLD_BITS, "cam.x")
    z = hw.s(z0 + (((z1 - z0) * d) >> G.CL_LOG2), G.WORLD_BITS, "cam.z")
    h = (h0 + ((dh * d) >> G.CL_LOG2)) & (G.YAW_STEPS - 1)
    return x, z, h


def heading_signed(h):
    """A yaw index as a signed angle, -YAW_STEPS/2 .. YAW_STEPS/2 - 1."""
    return ((h + (G.YAW_STEPS >> 1)) & (G.YAW_STEPS - 1)) - (G.YAW_STEPS >> 1)


def instance_offset(inst, cam, eye_h):
    """Scene build, once per instance: its origin in camera space and its yaw
    relative to the camera. R(-heading) on the world offset: 4 multiplies."""
    cx, cz, ch = cam
    dx = hw.sub(inst.wx, cx, G.WORLD_BITS, signed=True, name="inst.dx")
    dz = hw.sub(inst.wz, cz, G.WORLD_BITS, signed=True, name="inst.dz")
    tx, tz = U.rot(dx, dz, -ch)
    # a rotated s25 pair can reach s26 (|x cos + z sin| <= sqrt 2 * 2^24): the
    # rotation's output registers are WORLD_BITS + 1 wide; what an emitted
    # instance keeps in the list is narrower (scene.list_entry)
    hw.s(tx, G.WORLD_BITS + 1, "inst.tx")
    hw.s(tz, G.WORLD_BITS + 1, "inst.tz")
    ty = hw.s(inst.wy - eye_h, G.CAM_Y_BITS + 1, "inst.ty")
    rel = (inst.yaw - ch) & (G.YAW_STEPS - 1)
    return tx, ty, tz, rel


def list_entry(off):
    """Width check of what the scene build's list RAM holds of an emitted
    instance (consts.LIST_BITS): the offset the vertex stage adds."""
    tx, ty, tz, rel = off
    hw.s(tx, G.LIST_X_BITS, "list.tx")
    hw.s(ty, G.CAM_Y_BITS, "list.ty")
    hw.s(tz, G.LIST_Z_BITS, "list.tz")
    return off


def vertices(model, off, mirror):
    """The vertex pipeline over one instance's vertices: mirror, yaw by the
    relative angle (4 multiplies), translate. Returns camera-space (x, y, z)
    arrays. The sums are formed at VTX_SUM_BITS (the list's s20 offset plus
    a rotated s18 model coordinate, at most s19.5) and nothing saturates: a
    vertex outside the camera-space formats is flagged by in_formats (a range
    compare on the wide sum) and every triangle using it is dropped before
    projection."""
    tx, ty, tz, rel = off
    v = model.verts
    mx = np.where(mirror, -v[:, 0], v[:, 0])
    xr, zr = U.rot(mx, v[:, 2], rel)
    x = hw.check_array(xr + tx, G.VTX_SUM_BITS, signed=True, name="vtx.x")
    y = hw.check_array(v[:, 1] + ty, G.VTX_SUM_BITS, signed=True, name="vtx.y")
    z = hw.check_array(zr + tz, G.VTX_SUM_BITS, signed=True, name="vtx.z")
    return x, y, z


def saturate_x(x):
    """Camera x saturated to the CAM_X_BITS format (a ground vertex: see
    engine.SATURATE)."""
    lx = 1 << (G.CAM_X_BITS - 1)
    return np.minimum(np.maximum(x, -lx), lx - 1)


def in_formats(x, y, z):
    """Per vertex: does it fit the camera-space registers?"""
    lx = 1 << (G.CAM_X_BITS - 1)
    ly = 1 << (G.CAM_Y_BITS - 1)
    lz = 1 << (G.CAM_Z_BITS - 1)
    return (x >= -lx) & (x < lx) & (y >= -ly) & (y < ly) & (z >= -lz) & (z < lz)


def clip_near(tri):
    """Sutherland-Hodgman against z >= Z_NEAR on one triangle of
    (x, y, z, u, v) tuples. Each crossing edge costs one divide (t, a 16-bit
    fraction) and four lerps; the new vertex's z is Z_NEAR, so its 1/w is
    the constant 2^30 / Z_NEAR (no divide). The point is always computed
    from the edge's inside vertex toward its outside one, so the two
    triangles that share an edge make the same point bit for bit (no crack
    along the near plane, M5). Returns (list of triangles, divides used)."""
    zn = G.Z_NEAR
    out = []
    divs = 0
    for i in range(3):
        a = tri[i]
        b = tri[(1, 2, 0)[i]]
        ina = a[2] >= zn
        inb = b[2] >= zn
        if ina:
            out.append(a)
        if ina != inb:
            p_in, p_out = (a, b) if ina else (b, a)
            # t = (z_in - zn) / (z_in - z_out) as a 16-bit fraction, from the inside vertex
            num = hw.u((p_in[2] - zn) << G.CLIP_T_BITS, G.CAM_Z_BITS + G.CLIP_T_BITS + 1,
                       "clip.num")
            den = p_in[2] - p_out[2]
            t, _ = U.udiv(num, den, G.CAM_Z_BITS + G.CLIP_T_BITS + 1, G.CLIP_T_BITS + 1, "clip.t")
            divs += 1
            p = []
            for k in range(5):
                if k == 2:
                    p.append(zn)
                else:
                    p.append(p_in[k] + (((p_out[k] - p_in[k]) * t) >> G.CLIP_T_BITS))
            out.append(tuple(p))
    if len(out) < 3:
        return [], divs
    tris = [(out[0], out[i], out[i + 1]) for i in range(1, len(out) - 1)]
    return tris, divs


def project(x, y, rz):
    """sx = CXB*16 + ((x*rz) >> 17), sy = HZB*16 - ((y*rz) >> 17): 4 subpixel
    bits, signed SCREEN_BITS (the guard band holds for every vertex that fits
    the camera-space formats with z >= Z_NEAR)."""
    sx = (G.CXB << G.SUB_BITS) + ((x * rz) >> G.PROJ_SHIFT)
    sy = (G.HZB << G.SUB_BITS) - ((y * rz) >> G.PROJ_SHIFT)
    return sx, sy
