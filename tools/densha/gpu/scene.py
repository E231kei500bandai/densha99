"""Scene build (§7b): the instance list for one frame from pos_mm alone.

The hardware is a small sequencer that walks the route from the camera
outwards, one category at a time, and emits instances:
  ground     the ladder of track-bed segments, each in its section's kind
             (level or embankment) and with a 2-bit grass variant from its
             index; a cap where an embankment ends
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
SCENE_Z_FAR, or outside the side planes, or whose box (model-space
extents, rotated) lies wholly nearer than the near plane, are not emitted.

The instance list (M5, ruling R54). Every emitted instance is written to a
list RAM (LIST_ENTRIES x LIST_BITS: model, camera-space offset, relative
yaw, mirror, tone, protected bit, triangle bound) while a running total
adds its triangle bound: the model's triangles, doubled when its sphere
reaches the near plane (a triangle the near clip cuts becomes at most two).
The total is therefore an upper bound on the triangles the frame sets up.
The per-model far depths keep it at or under MAX_SETUP_TRIS on the whole
route (a 4 m sweep asserts the drop rule never fires). The drop rule is the
safety net: while the total is over the limit, one linear scan of the list
(one entry a cycle, a strict greater-than, so the first maximum wins) finds
the farthest instance that is not ground or sleepers, and it is dropped
whole. Because the bound covers clipping, the engine's set-up count can
never pass the limit once the rule has run, provided the protected
instances alone fit, which a test asserts for the largest protected set the
ladder can emit; engine.LimitError is an assertion that cannot fire.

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

PROTECTED = ("ground", "sleepers")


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
        hm = geom.pose(hw.u(min(d + (1 << (chord - 1)), T.CL_REACH - 1), 24, "route.dm"))[2]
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
    if given, receives the candidates the sequencer placed (emitted or not),
    the list length and the drop rule's scans."""
    cam = geom.pose(pos)
    out = []
    cand = [0]

    def emit(d, name, dx=0, dy=0, yaw=0, mirror=0, tone=0, chord=0):
        if d < 0 or d >= T.CL_REACH:
            return
        cand[0] += 1
        m = MODEL_ID[name]
        inst, off = _place(d, m, eye_h, cam, dx, dy, yaw, mirror, tone, chord)
        if _visible(off, MODELS[m].radius, MODELS[m].zfar) and \
                box_z(m, off, mirror)[1] >= G.Z_NEAR:
            geom.list_entry(off)
            out.append((inst, off[2], name.startswith(PROTECTED), tri_bound(m, off, mirror)))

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

    # the stop target: the bar beyond each stopping platform's stop line, the sign on it
    mark = stop_mark_z(eye_h)
    for pf in C.ROUTE:
        if pf.stopping:
            emit(pf.stop_line + mark, "stopbar")
            emit(pf.stop_line, "stopmarker")          # R151: the sign at the line itself

    # sleepers, in groups of eight
    d = ((pos - (1 << G.SLEEPER_GROUP_LOG2)) >> G.SLEEPER_GROUP_LOG2) << G.SLEEPER_GROUP_LOG2
    while d < pos + G.SLEEPER_END:
        emit(d, "sleepers", chord=G.SLEEPER_GROUP_LOG2)
        d += 1 << G.SLEEPER_GROUP_LOG2

    # catenary towers, the cantilever at the stagger of the wire at that mast
    d = (pos >> G.TOWER_PITCH_LOG2) << G.TOWER_PITCH_LOG2
    while d < pos + G.TOWER_END:
        st = "p" if ((d >> G.TOWER_PITCH_LOG2) & 1) == 0 else "m"
        lvl = "near_" if d - pos < G.TOWER_NEAR else ("far_" if d - pos < G.TOWER_DIST else "dist_")
        emit(d, "tower_" + lvl + st, G.TOWER_X)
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

    if len(out) > G.LIST_ENTRIES:
        raise hw.WidthError("instance list: {} entries".format(len(out)))
    stats = {}
    out = drop_to_limit(out, stats=stats)
    if cnt is not None:
        cnt["candidates"] = cnt.get("candidates", 0) + cand[0]
        cnt["list"] = len(out) + stats["dropped"]
        cnt["drops"] = cnt.get("drops", 0) + stats["dropped"]
        cnt["drop_scan"] = cnt.get("drop_scan", 0) + stats["scanned"]
        if stats["dropped"]:
            cnt["gaps"] = stats["gaps"]        # engine.draw_instances: the head search's wait
    return cam, [(i, z) for i, z, _, _ in out]


# per model, its box in model space (x min, x max, z min, z max): four 18-bit fields
# of the model record
BOX = tuple((int(m.verts[:, 0].min()), int(m.verts[:, 0].max()),
             int(m.verts[:, 2].min()), int(m.verts[:, 2].max())) for m in MODELS)


def box_z(m, off, mirror):
    """Bounds on the camera-space z of every vertex of the instance: the
    box corners that rotate nearest and farthest, z cos - x sin with the
    corners chosen by the signs (4 products, on the yaw DSPs in the cycle
    after the offset's rotation). Exact as bounds: the vertex rotation
    floors the same sums."""
    tx, ty, tz, rel = off
    x0, x1, z0, z1 = BOX[m]
    if mirror:
        x0, x1 = -x1, -x0
    c, s = T.COS[rel], T.SIN[rel]
    near = ((z0 if c >= 0 else z1) * c - (x1 if s >= 0 else x0) * s) >> G.TRIG_FRAC
    far = ((z1 if c >= 0 else z0) * c - (x0 if s >= 0 else x1) * s) >> G.TRIG_FRAC
    return tz + near, tz + far


def tri_bound(m, off, mirror):
    """The most triangles the instance can set up: the model's, twice over
    if a vertex can be nearer than the near plane (the near clip makes at
    most two of one triangle). One compare and a shift."""
    n = len(MODELS[m].tris)
    return n << 1 if box_z(m, off, mirror)[0] < G.Z_NEAR else n


def drop_to_limit(out, limit=G.MAX_SETUP_TRIS, stats=None):
    """The setup limit's safety net, as the hardware does it. out: (instance,
    rel z, protected, triangle bound) entries in list order. While the
    total bound is over the limit: one pass over the whole list, one entry a
    cycle, keeping the first entry whose z is strictly greater than the best
    so far among those not protected and not yet dropped; drop it.
    stats, if given, receives the drops, the entries scanned, and gaps: per
    kept entry, the dropped entries after it before the next kept one (the
    last: before the list's end), which the head search walks one a cycle."""
    total = sum(e[3] for e in out)
    keep = [True] * len(out)
    dropped = scanned = 0
    while total > limit:
        best = -1
        bz = -(1 << G.LIST_Z_BITS)
        for k in range(len(out)):
            scanned += 1
            if keep[k] and not out[k][2] and out[k][1] > bz:
                best, bz = k, out[k][1]
        if best < 0:
            raise hw.WidthError("setup limit: the protected instances alone exceed it")
        keep[best] = False
        total -= out[best][3]
        dropped += 1
    if stats is not None:
        stats["dropped"] = dropped
        stats["scanned"] = scanned
        gaps = []
        for k in range(len(out)):
            if keep[k]:
                gaps.append(0)
            elif gaps:
                gaps[-1] += 1
        stats["gaps"] = gaps
    return [o for k, o in enumerate(out) if keep[k]]
