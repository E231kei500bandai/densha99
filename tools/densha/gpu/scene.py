"""Scene build (§7b): the instance list for one frame from pos_mm alone.

The hardware is a small sequencer that walks the route from the camera
outwards, one category at a time (ground ladder, sleepers, towers, wires),
and emits instances near to far. Each one is placed on the centreline by
the same table lookup as the camera pose, so a curve (M4) needs no new
logic here. Instances whose bounding sphere is behind the near plane,
beyond SCENE_Z_FAR or outside the side planes are not emitted; if the kept
triangles would pass the setup limit the farthest instances are dropped
whole.
"""
from .. import hw
from . import consts as G
from . import geom
from .meshes import MODELS, MODEL_ID

SETUP_MARGIN = 64            # set-up triangles kept free for near-plane clipping


def _place(d, model, eye_h, cam, dx=0, dy=0):
    """An instance at route distance d (mm), offset dx across the track."""
    x, z, h = geom.pose(hw.u(d, 24, "route.d"))
    inst = G.Instance(model, x + dx, dy, z, h, 0)
    return inst, geom.instance_offset(inst, cam, eye_h)


def _visible(off, radius):
    tx, ty, tz, _ = off
    if tz + radius < G.Z_NEAR or tz - radius > G.SCENE_Z_FAR:
        return False
    ax = tx if tx >= 0 else -tx
    # |x| - r beyond the side plane |x| = z * CXB / F, with r of slack
    return ((ax - radius) << G.FOCAL_LOG2) <= (tz + radius) * G.CXB


def _width_class(z_far):
    """The smallest wire width class at least one buffer pixel wide at z_far."""
    need = z_far >> G.FOCAL_LOG2
    for wl2 in G.WIRE_W_LOG2:
        if (1 << wl2) >= need:
            return wl2
    return G.WIRE_W_LOG2[-1]


def build(pos, eye_h=G.EYE_H_DEFAULT):
    """(camera pose, list of (instance, rel z)) for the frame at pos_mm."""
    cam = geom.pose(pos)
    out = []

    def emit(d, name, dx=0):
        m = MODEL_ID[name]
        inst, off = _place(d, m, eye_h, cam, dx)
        if _visible(off, MODELS[m].radius):
            out.append((inst, off[2]))

    # ground ladder: each level's segments start on its own size, so the joins line up
    lo = pos + G.LADDER[0][1]
    lo = (lo >> G.LADDER[0][0]) << G.LADDER[0][0]
    for lvl, (lg, _, z1) in enumerate(G.LADDER):
        nxt = G.LADDER[lvl + 1][0] if lvl + 1 < len(G.LADDER) else lg
        hi = ((pos + z1) >> nxt) << nxt
        d = lo
        while d < hi:
            emit(d, "ground{}".format(lvl))
            d += 1 << lg
        lo = hi

    # sleepers, in groups of eight
    d = ((pos - (1 << G.SLEEPER_GROUP_LOG2)) >> G.SLEEPER_GROUP_LOG2) << G.SLEEPER_GROUP_LOG2
    while d < pos + G.SLEEPER_END:
        emit(d, "sleepers")
        d += 1 << G.SLEEPER_GROUP_LOG2

    # catenary towers
    d = (pos >> G.TOWER_PITCH_LOG2) << G.TOWER_PITCH_LOG2
    while d < pos + G.TOWER_END:
        emit(d, "tower_near" if d - pos < G.TOWER_NEAR else "tower_far", G.TOWER_X)
        d += 1 << G.TOWER_PITCH_LOG2

    # wires: 8 m pieces, each in the width class its far end needs
    d = (pos >> G.WIRE_PIECE_LOG2) << G.WIRE_PIECE_LOG2
    while d < pos + G.WIRE_END:
        wl2 = _width_class(d + (1 << G.WIRE_PIECE_LOG2) - pos)
        emit(d, "wire_c0_{}".format(wl2))
        k = (d >> G.WIRE_PIECE_LOG2) & 3
        emit(d, "wire_m{}_{}".format(k, wl2))
        d += 1 << G.WIRE_PIECE_LOG2

    # the setup limit: drop the farthest instances whole
    total = sum(len(MODELS[i.model].tris) for i, _ in out)
    limit = G.MAX_SETUP_TRIS - SETUP_MARGIN
    if total > limit:
        order = sorted(range(len(out)), key=lambda k: -out[k][1])
        drop = set()
        for k in order:
            if total <= limit:
                break
            drop.add(k)
            total -= len(MODELS[out[k][0].model].tris)
        out = [o for k, o in enumerate(out) if k not in drop]
    return cam, out
