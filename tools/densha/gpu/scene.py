"""Scene build (§7b): the instance list for one frame from pos_mm alone.

The hardware is a small sequencer that walks the route from the camera
outwards, one category at a time, and emits instances:
  ground     the ladder of track-bed segments, each in its section's kind
             (level or embankment) and with a 2-bit grass variant from its
             index; a cap where an embankment ends; the horizon curtain
  stop       the stop bar and stop marker beyond each stopping platform's
             stop line (their distance depends on the eye height)
  sleepers   eight to a model, near only
  towers     one mast per 32 m, its cantilever at the contact wire's stagger
  wires      8 m pieces of contact wire and messenger, staggered
  lineside   the LINESIDE ROM (route3d), read from LS_INDEX at the camera
Each instance is placed on the centreline by the same table lookup as the
camera pose, its offset across the track turned to the heading there (2
multiplies); straight pieces (sleepers, wires, fences, walls) are turned to
their chord, and ground segments on the curve use the bent models (M4). Candidates whose
bounding sphere is behind the near plane, beyond the model's far depth or
SCENE_Z_FAR, or outside the side planes are not emitted. If the kept
triangles would pass the setup limit, the farthest instances that are not
ground (track bed, curtain, caps, sleepers) are dropped whole.

The stop target (R25, extended to 3D): the bar lies STOP_MARK_Z(eye) beyond
the stop line, the nearest distance at which a bar 1 m overrun is still
STOP_MARGIN_ROWS rows above the bottom of the view. The sight brackets'
rows are where the bar's edges fall at +-STOP_TOL of error.
"""
from .. import consts as C
from .. import hw
from . import consts as G
from . import geom
from . import route3d as R3
from . import units as U
from . import tables as T
from .meshes import MODELS, MODEL_ID

SETUP_MARGIN = 64            # set-up triangles kept free for near-plane clipping
PROTECTED = ("ground", "curtain", "sleepers")


def _place(d, model, eye_h, cam, dx=0, dy=0, yaw=0, mirror=0, tone=0, chord=0):
    """An instance at route distance d (mm), offset dx across the track (at
    right angles to the centreline there: 2 multiplies). chord: a straight
    piece of that length (log2) is turned to the chord of the curve, the
    heading half-way along it."""
    x, z, h = geom.pose(hw.u(d, 24, "route.d"))
    if dx:
        x = x + ((dx * T.COS[h]) >> G.TRIG_FRAC)
        z = z - ((dx * T.SIN[h]) >> G.TRIG_FRAC)
    if chord:
        hm = geom.pose(hw.u(min(d + (1 << (chord - 1)), (1 << 24) - 1), 24, "route.dm"))[2]
        yaw = yaw + geom.heading_signed(hm - h)
    inst = G.Instance(model, x, dy, z, (h + yaw) & (G.YAW_STEPS - 1), mirror, tone)
    return inst, geom.instance_offset(inst, cam, eye_h)


def _visible(off, radius, zfar=G.SCENE_Z_FAR):
    tx, ty, tz, _ = off
    if tz + radius < G.Z_NEAR or tz - radius > min(zfar, G.SCENE_Z_FAR):
        return False
    ax = tx if tx >= 0 else -tx
    # |x| - r beyond the side plane |x| = z * CXB / F, with r of slack
    return ((ax - radius) << G.FOCAL_LOG2) <= (tz + radius) * G.CXB


def grass_var(d, lg):
    """The 2-bit grass variant of the ground segment at d (length 2^lg): a few
    XORs of its index bits."""
    k = d >> lg
    return (k ^ (k >> 2) ^ (k >> 5)) & 3


# ---------------------------------------------------------------- the stop target
def _ceil16(a):
    return -((-a) >> G.SUB_BITS)


def bar_rows(eye_h, zc):
    """Buffer rows [first, end) the stop bar covers with its centre zc mm
    ahead of the camera (exact: the rasteriser's rows for a horizontal
    edge)."""
    y = G.STOP_BAR_Y - eye_h
    sy_far = geom.project(0, y, U.rz_of(zc + G.STOP_BAR_HALF))[1]
    sy_near = geom.project(0, y, U.rz_of(zc - G.STOP_BAR_HALF))[1]
    return _ceil16(sy_far - (G.SUB >> 1)), _ceil16(sy_near - (G.SUB >> 1))


_MARK = {}


def stop_mark_z(eye_h):
    """The bar's distance beyond the stop line: the nearest multiple of 256 mm
    at which a 1 m overrun leaves the bar STOP_MARGIN_ROWS above the view's
    bottom row."""
    if eye_h not in _MARK:
        d = 4096
        while bar_rows(eye_h, d - 1000)[1] > G.BH - G.STOP_MARGIN_ROWS:
            d += 256
        _MARK[eye_h] = d
    return _MARK[eye_h]


def sight(eye_h):
    """The HUD sight in buffer coordinates: (far arm row, near arm row,
    left column, right column). The bar is wholly between the arms exactly
    when the stop error is within +-STOP_TOL."""
    d = stop_mark_z(eye_h)
    far = bar_rows(eye_h, d + G.STOP_TOL)[0]
    near = bar_rows(eye_h, d - G.STOP_TOL)[1] - 1
    rz = U.rz_of(d)
    xl = geom.project(-G.SIGHT_X, 0, rz)[0] >> G.SUB_BITS
    xr = geom.project(G.SIGHT_X, 0, rz)[0] >> G.SUB_BITS
    return far, near, xl, xr


# ---------------------------------------------------------------- the build
def build(pos, eye_h=G.EYE_H_DEFAULT, cnt=None):
    """(camera pose, list of (instance, rel z)) for the frame at pos_mm. cnt,
    if given, receives the candidates the sequencer tested and culled."""
    cam = geom.pose(pos)
    out = []
    culled = [0]

    def emit(d, name, dx=0, dy=0, yaw=0, mirror=0, tone=0, chord=0):
        if d < 0 or d >= (1 << 24):
            return
        m = MODEL_ID[name]
        inst, off = _place(d, m, eye_h, cam, dx, dy, yaw, mirror, tone, chord)
        if _visible(off, MODELS[m].radius, MODELS[m].zfar):
            out.append((inst, off[2], name.startswith(PROTECTED)))
        else:
            culled[0] += 1

    # ground ladder: each level's segments start on its own size, so the joins line up
    lo = pos + G.LADDER[0][1]
    lo = (lo >> G.LADDER[0][0]) << G.LADDER[0][0]
    for lvl, (lg, _, z1) in enumerate(G.LADDER):
        nxt = G.LADDER[lvl + 1][0] if lvl + 1 < len(G.LADDER) else lg
        hi = ((pos + z1) >> nxt) << nxt
        d = lo
        while d < hi:
            if d >= 0:
                kind = R3.SECTIONS[d >> G.SECTION_LOG2]
                emb = kind == G.SEC_HOUSES
                arc = "a" if R3.CURVED[d >> G.SECTION_LOG2] else ""
                emit(d, "ground{}{}{}".format(lvl, "e" if emb else "f", arc),
                     tone=grass_var(d, lg))
                if not emb and d >= (1 << G.SECTION_LOG2) and \
                        R3.SECTIONS[(d - 1) >> G.SECTION_LOG2] == G.SEC_HOUSES:
                    emit(d, "ground_cap")
            d += 1 << lg
        lo = hi

    # the horizon curtain, straight ahead of the camera at eye height
    cx, cz, ch = cam
    m = MODEL_ID["curtain"]
    inst = G.Instance(m, cx + ((G.CURTAIN_Z * T.SIN[ch]) >> G.TRIG_FRAC), eye_h,
                      cz + ((G.CURTAIN_Z * T.COS[ch]) >> G.TRIG_FRAC), ch, 0)
    out.append((inst, geom.instance_offset(inst, cam, eye_h)[2], True))

    # the stop target beyond each stopping platform's stop line
    mark = stop_mark_z(eye_h)
    for pf in C.ROUTE:
        if pf.stopping:
            emit(pf.stop_line + mark, "stopbar")
            emit(pf.stop_line + mark, "stopmarker")

    # sleepers, in groups of eight
    d = ((pos - (1 << G.SLEEPER_GROUP_LOG2)) >> G.SLEEPER_GROUP_LOG2) << G.SLEEPER_GROUP_LOG2
    while d < pos + G.SLEEPER_END:
        emit(d, "sleepers", chord=G.SLEEPER_GROUP_LOG2)
        d += 1 << G.SLEEPER_GROUP_LOG2

    # catenary towers, the cantilever at the stagger of the wire at that mast
    d = (pos >> G.TOWER_PITCH_LOG2) << G.TOWER_PITCH_LOG2
    while d < pos + G.TOWER_END:
        st = "p" if ((d >> G.TOWER_PITCH_LOG2) & 1) == 0 else "m"
        emit(d, ("tower_near_" if d - pos < G.TOWER_NEAR else "tower_far_") + st, G.TOWER_X)
        d += 1 << G.TOWER_PITCH_LOG2

    # wires: 8 m pieces of screen-space line from the first mast WIRE_START ahead
    d = ((pos + G.WIRE_START + (1 << G.TOWER_PITCH_LOG2) - 1) >> G.TOWER_PITCH_LOG2) << \
        G.TOWER_PITCH_LOG2
    while d < pos + G.WIRE_END:
        k = (d >> G.WIRE_PIECE_LOG2) & 3
        par = (d >> G.TOWER_PITCH_LOG2) & 1
        emit(d, "wire_c{}{}".format(par, k), chord=G.WIRE_PIECE_LOG2)
        emit(d, "wire_m{}{}".format(par, k), chord=G.WIRE_PIECE_LOG2)
        d += 1 << G.WIRE_PIECE_LOG2

    # lineside ROM from the camera's 64 m bucket
    b = max(pos - G.SCENE_BEHIND, 0) >> G.SECTION_LOG2
    j = R3.LS_INDEX[min(b, len(R3.LS_INDEX) - 1)]
    while j < len(R3.LINESIDE) and R3.LINESIDE[j].d < pos + G.SCENE_Z_FAR:
        e = R3.LINESIDE[j]
        emit(e.d, MODELS[e.model].name, e.dx, e.dy, e.yaw, e.mirror,
             chord=G.PF_LEN_LOG2 if e.model in R3.CHORDED else 0)
        j += 1

    out = drop_to_limit(out)
    if cnt is not None:
        cnt["scene_culled"] = cnt.get("scene_culled", 0) + culled[0]
    return cam, [(i, z) for i, z, _ in out]


def drop_to_limit(out, limit=G.MAX_SETUP_TRIS - SETUP_MARGIN):
    """The setup limit: drop the farthest unprotected instances whole until
    the triangles fit. out: (instance, rel z, protected) triples."""
    total = sum(len(MODELS[i.model].tris) for i, _, _ in out)
    if total <= limit:
        return out
    order = sorted((k for k in range(len(out)) if not out[k][2]), key=lambda k: -out[k][1])
    drop = set()
    for k in order:
        if total <= limit:
            break
        drop.add(k)
        total -= len(MODELS[out[k][0].model].tris)
    return [o for k, o in enumerate(out) if k not in drop]
