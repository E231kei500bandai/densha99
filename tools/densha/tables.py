"""Offline table builder — the one file where division, floats and math are
legal (architecture §9). Everything here becomes a ROM or a constant; nothing
here runs in the hardware path.

build_params() gathers the projection tables for one camera. The default
camera is the one in consts.py; the alternate-camera frame asked for at the
Stage 0 taste gate passes log2_cam_h=10 and everything else stays the same.
"""
import math
from collections import namedtuple

from . import consts as C
from . import font as F

Params = namedtuple("Params", [
    "log2_cam_h",   # lateral px = (w * r) >> log2_cam_h
    "log2_fh",      # FOCAL x CAM_H = 2^log2_fh
    "fh",
    "zlut",         # tuple, index 0 unused, 1..R_MAX+1: floor(FH / r) mm
    "z_min",        # nearest depth that may enter the divider
    "z_far",        # farthest object depth drawn (r_q >= R_OBJ_MIN << RQ_FRAC)
    "rq_bits",
    "hill",         # silhouette height (px above horizon) per 4 columns
    "sight_far",    # stop sight rows (R25): ground row of STOP_SIGHT_Z + 1.5 x tolerance
    "sight_near",   #                         and STOP_SIGHT_Z - 1.5 x tolerance
    "sight_kv",     # column offset of the bracket's outer edge (vertical stroke), R27
])


def build_zlut(fh):
    """floor(FH / r). Floor, not round (Stage 0 condition C2): with floor, an
    object whose divider gives f = floor(FH / z) satisfies
    ZLUT[f+1] < z <= ZLUT[f], so its foot lands on the ground row whose depth
    brackets it."""
    return tuple([0] + [fh // r for r in range(1, C.R_MAX + 2)])


def build_hill():
    """Two layers of rolling hills, summed sines, quantised. Static: the line is
    straight in v1, so the horizon never scrolls."""
    n = C.H_ACTIVE >> C.HILL_COL_SHIFT
    out = []
    for i in range(n):
        x = i / n
        h = (14
             + 9 * math.sin(2 * math.pi * (1.3 * x + 0.10))
             + 6 * math.sin(2 * math.pi * (3.1 * x + 0.35))
             + 3 * math.sin(2 * math.pi * (7.0 * x + 0.70))
             + 10 * math.exp(-((x - 0.18) / 0.07) ** 2)
             + 13 * math.exp(-((x - 0.80) / 0.09) ** 2))
        out.append(max(2, min(C.HILL_MAX, int(round(h)))))
    return tuple(out)


def build_params(log2_cam_h=C.LOG2_CAM_H, log2_focal=C.LOG2_FOCAL):
    log2_fh = log2_focal + log2_cam_h
    fh = 1 << log2_fh
    num = fh << C.RQ_FRAC
    z_min = num // (1 << C.RQ_BITS) + 1            # smallest z with quotient < 2^RQ_BITS
    z_far = num // (C.R_OBJ_MIN << C.RQ_FRAC)
    # the bar is STOP_BAR_HALF deep, so at an error of exactly +-SIGHT_TOL its far
    # and near edges sit at STOP_SIGHT_Z +- (SIGHT_TOL + STOP_BAR_HALF)
    # The marks sit on the rows of those edges: far = the nearest-to-horizon row
    # a bar at +SIGHT_TOL reaches, near = the lowest row a bar at -SIGHT_TOL reaches.
    reach = C.SIGHT_TOL + C.STOP_BAR_HALF
    d_far = C.STOP_SIGHT_Z + reach
    r_far = fh // d_far
    if fh // r_far > d_far:
        r_far += 1                                  # smallest r with ZLUT[r] <= d_far
    r_near = fh // (C.STOP_SIGHT_Z - reach)        # largest r with ZLUT[r] >= d_near
    return Params(
        log2_cam_h=log2_cam_h,
        log2_fh=log2_fh,
        fh=fh,
        zlut=build_zlut(fh),
        z_min=z_min,
        z_far=z_far,
        rq_bits=C.RQ_BITS,
        hill=build_hill(),
        sight_far=C.HORIZON_Y + r_far,
        sight_near=C.HORIZON_Y + r_near,
        # inside both the ballast edge and the platform face (B1) at the
        # narrowest row the bracket touches (the row above the far arm), so every
        # bracket pixel stands on ballast whether or not a platform is there
        sight_kv=((min(C.BALLAST_HALF, C.PLATFORM_EDGE) * (r_far - C.SIGHT_ARM_HALF_ROWS))
                  >> log2_cam_h) - 1 - C.SIGHT_EDGE_MARGIN,
    )


# ------------------------------------------------------------------ text
def build_font():
    """FONT[code][row]: 8-bit rows, bit 7 = leftmost column. FONT_OUT is the
    shadow mask: the ink dilated one pixel right and down (a down-right drop
    shadow; a full ring would not fit an 8x8 cell whose art starts at column 0).
    Returns (codes: name -> code, FONT, FONT_OUT)."""
    codes = {}
    font = []
    out = []
    for code, (name, art) in enumerate(F.GLYPHS):
        assert len(art) == 7 and all(len(r) == 7 for r in art), name
        rows = [sum(1 << (7 - c) for c, ch in enumerate(r) if ch == "#") for r in art] + [0]
        codes[name] = code
        font.append(tuple(rows))
        sh = [0] * 8
        for y in range(8):
            ink = rows[y] | (rows[y] >> 1)
            up = rows[y - 1] | (rows[y - 1] >> 1) if y else 0
            sh[y] = (ink | up) & 0xFF
        out.append(tuple(sh))
    assert len(font) <= (1 << C.GLYPH_CODE_BITS)
    return codes, tuple(font), tuple(out)


CODES, FONT, FONT_OUT = build_font()
SPACE = CODES[" "]
NAMES = dict((c, n) for n, c in CODES.items())


def _cells(item):
    """Expand one layout item into per-cell entries the line setup can walk:
       ("c", code)  ("sel", field, codes)  ("dig", field, nibble, top)
       ("notch", field, index)"""
    if isinstance(item, C.Txt):
        return [("c", CODES[ch]) for ch in item.text]
    if isinstance(item, C.Sel):
        n = len(item.texts[0])
        assert all(len(t) == n for t in item.texts), item
        return [("sel", item.field, tuple(CODES[t[i]] for t in item.texts)) for i in range(n)]
    if isinstance(item, C.Dig):
        return [("dig", item.field, item.nibble, item.top)]
    if isinstance(item, C.Notch):
        return [("notch", item.field, item.index)]
    if isinstance(item, C.Lamp):
        return [("c", CODES["LAMP"])]
    if isinstance(item, C.Rcp):
        return [("rcp", item.bit, item.want)]
    raise TypeError(item)


CField = namedtuple("CField", "col cells attr enable blink shadow")
CLine = namedtuple("CLine", "y0 scale fields ncells")


def compile_field(f):
    cells = []
    for it in f.items:
        cells.extend(_cells(it))
    return CField(f.col, tuple(cells), f.attr, f.enable, f.blink, f.shadow)


def compile_screen(lines):
    out = []
    for ln in lines:
        ncells = C.H_ACTIVE >> (3 + ln.scale)
        fields = tuple(compile_field(f) for f in ln.fields)
        out.append(CLine(ln.y0, ln.scale, fields, ncells))
    return tuple(out)


def compile_banners():
    """One centred field per banner_t value (None for BN_NONE)."""
    ncells = C.H_ACTIVE >> (3 + C.BANNER_SCALE)
    out = []
    for b in C.BANNERS:
        if b is None:
            out.append(None)
            continue
        col = (ncells - len(b.text)) // 2
        f = compile_field(C.Field(col, (C.Txt(b.text),), b.attr, None, b.blink, 1))
        out.append(CLine(C.BANNER_Y0, C.BANNER_SCALE, (f,), ncells))
    return tuple(out)


SCREEN_DRIVE = compile_screen(C.HUD_DRIVE)
SCREEN_CALIB = compile_screen(C.HUD_CALIB)
BANNER_LINES = compile_banners()

DEFAULT = build_params()
CAMERAS = dict((name, build_params(log2_cam_h=h, log2_focal=f)) for name, f, h in C.CAMERAS)
