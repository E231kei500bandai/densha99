"""Densha 99 3D engine: every number the engine twin and the Stage 1b VHDL share.

Architecture §7b (rulings R37, R40). The flat renderer's numbers stay in
../consts.py; this file is the 3D engine's own (R39, R40 condition 3).
Integers only; importable with no side effects (R30). Tables that need
division or floats are built offline in gpu/tables.py, gpu/textures.py and
gpu/meshes.py.
"""
from collections import namedtuple

# ------------------------------------------------------------------ buffers
BW = 400                        # buffer columns: screen col >> 1
BH = 210                        # buffer rows: (screen row - 80) >> 1
VIEW_TOP = 80                   # first screen row of the 3D view
VIEW_BOT = 499
BUF_PIXELS = 84_000             # BW x BH
COLOUR_BITS = 12                # RGB444 after the write dither
KEY = 0x000                     # empty pixel: the scanline sky shows through
KEY_SUBST = 0x001               # a drawn 0x000 is written as this

# ------------------------------------------------------------------ camera
SUB_BITS = 4                    # screen coordinates carry 4 subpixel bits
SUB = 16
FOCAL_LOG2 = 9                  # focal length 512 buffer px (= camera C's 1024 screen px)
CXB = 200                       # buffer column of the optical axis
HZB = 80                        # buffer row whose top edge is the horizon (screen row 240)
EYE_H_DEFAULT = 1800            # mm above the rail top (R44); every eye-dependent placement
                                # (the stop mark, the sight, the horizon curtain) derives from it
EYE_H_CHOICES = (1024, 1800, 2400)   # heights the tests run at
Z_NEAR = 2048                   # mm, near clip plane
RZ_NUM_LOG2 = 30                # rz = floor(2^30 / z)
RZ_BITS = 20                    # z >= Z_NEAR  ->  rz <= 2^19
PROJ_SHIFT = RZ_NUM_LOG2 - SUB_BITS - FOCAL_LOG2     # 17: sx = CXB*16 + ((x*rz) >> 17)

# ------------------------------------------------------------------ formats
MODEL_BITS = 18                 # model vertex x, y, z: signed mm (7b said 16: ground
                                # segments are 64 m long and the grass 98 m wide)
UV_BITS = 16                    # model u, v: unsigned 12.4 texels
WORLD_BITS = 25                 # world x, z: signed mm (route <= 16.7 km)
CAM_X_BITS = 18                 # camera space x, signed mm (+-131 m)
CAM_Y_BITS = 16                 # camera space y, signed mm (+-32 m)
CAM_Z_BITS = 20                 # camera space z, signed mm (+-524 m)
SCREEN_BITS = 21                # sx, sy: signed, 4 subpixel bits; |x| < 2^17 at z = Z_NEAR
                                # projects to 2^19 subpixels, plus CXB*16: needs 21 (7b said 20)
CLIP_T_BITS = 16                # near-clip parameter: 16-bit fraction (t = 2^16 is 1)
UREL_BITS = 16                  # u, v after per-triangle rebasing: signed 12.4 (|u| < 2048 texels)
TRI_UV_SPAN = 528 << SUB_BITS   # a triangle's u (or v) span, 12.4; meshes are built inside it
                                # (512 texels and a ground segment's overlap)
IW_BITS = 20                    # interpolated 1/w after the per-triangle normalising shift
UW_SHIFT = 14                   # u/w = (u * iw) >> 14
UW_BITS = 23                    # signed
GRAD_FRAC = 12                  # gradient fraction bits (per subpixel)
GRAD_SAT = 1 << 30              # gradients saturate here (only slivers reach it)
ACC_BITS = 56                   # attribute accumulators: start values reach a far guard-band vertex
                                # the per-pixel value is clamped to the vertices' range (2 compares)
AREA_REC_BITS = 22              # floor(2^40 / m), m = |area2| normalised to [2^19, 2^20)
AREA_REC_NUM_LOG2 = 40

# yaw: sine/cosine ROM, Q1.14, YAW_STEPS per full turn
YAW_LOG2 = 12
YAW_STEPS = 1 << YAW_LOG2
TRIG_FRAC = 14
TRIG_BITS = 16

# route centreline (the camera pose is a function of pos_mm alone, R40)
CL_LOG2 = 13                    # one entry per 8,192 mm of route
# the curve (M4): one constant-radius left curve per leg, in the houses section. The
# heading turns CURVE_DH yaw steps per centreline entry, exactly, so a curved segment
# of any ladder length ends on a whole heading: radius 8192 * 4096 / (2 pi * 8)
# = 667,544 mm. It starts and ends on 64 m boundaries, so every ground segment is
# wholly straight or wholly curved.
CURVE_DH = -8                   # yaw steps per 8,192 mm (negative: left)
CURVE_SECTIONS = 3              # 192 m of curve: 188 steps, 16.5 degrees

# pixel reciprocal ROM: 2048 x 18, index = 12-bit rounded mantissa - 2048
REC_PIX_ENTRIES = 2048
REC_PIX_BITS = 18
REC_PIX_NUM_LOG2 = 29           # entry = floor((2^29 - 1) / m)
TEX_U_BOUND_Q4 = 4              # tested bound: |u - exact| <= 0.25 texel (4 in 12.4) for |u| <= 1024

# depth: 12 bits, exponent 4 (of the true 1/w = rz), mantissa 8; nearer = larger; clear = 0
DEPTH_BITS = 12
DEPTH_E_BIAS = 11              # field = floor(log2 rz) - 10 for rz in [2^11, 2^20): 1..9;
                                # rz below 2^11 is code 1, so 0 stays the clear value (7b's
                                # bias 10 let a code of 0 be drawn)
DEPTH_MANT_BITS = 8

# texture sampling
TEX_FRAC_BITS = 3               # bilinear fractions
SHADE_BITS = 4                  # colour * (shade + 1) >> 4
FOG_BITS = 4                    # c + (((fog - c) * f) >> 4)
FOG_INDEX_SHIFT = 5             # fog table index = depth code >> 5 (128 entries)
C6 = 6                          # internal channel bits (RGB666)
FOG_RGB12 = 0x8AB               # R43 fog and haze; written as is (no dither) at FOG_SOLID
HAZE = (34, 42, 46)             # RGB666 of FOG_RGB12 (4h + 2): partial fog heads for it
FOG_SOLID = 15                  # fog table value meaning 'the fog colour, exactly' (R43)
FOG_START = 25000               # mm: no fog nearer
FOG_SOLID_Z = 327680            # mm: solid fog from here (= SCENE_Z_FAR: nothing drawn beyond
                                # it can be told from the horizon curtain)
DRAIN_DEPTH = 16                # pixel pipeline stages between depth read and depth write

# ------------------------------------------------------------------ limits (§7b, asserted)
MAX_SETUP_TRIS = 1536
MAX_RAST_TRIS = 1024
FRAME_CYCLE_BUDGET = 600_000
FRAME_CYCLES = 663_168

# ------------------------------------------------------------------ cost model
# The twin counts cycles with exactly these per-unit costs (R40 condition 6);
# Stage 1b asserts the VHDL against the same table.
Cost = namedtuple("Cost", "clear cull instance vertex vertex_latency clip setup span pixel drain")
COST = Cost(
    clear=1,            # per depth word: one write per cycle, 84,000 per frame
    cull=2,             # per candidate the scene build tests and does not emit (ROM read, compare)
    instance=8,         # per instance in scene build: cull test, pose, yaw pair, 4 multiplies
    vertex=1,           # per vertex: the vertex pipeline takes one vertex per cycle
    vertex_latency=24,  # once per frame: rotation 2, projection divider 21, multiply 1
    clip=4,             # per extra triangle made by the near clip (divider + lerps)
    setup=24,           # per triangle set up (area, edges, 6 divides, 12 products, normalise)
    span=4,             # per (triangle, row): edge DDA steps and the row's start values
    pixel=1,            # per pixel tested: one per cycle through the pixel pipeline
    drain=DRAIN_DEPTH,  # per rasterised triangle: the depth pipeline drains between triangles
)

# ------------------------------------------------------------------ resources (§7b)
RAMB36_BITS = 36_864
BUFFER_RAMB36 = 90              # two colour buffers and one depth buffer, 30 each
# one 12-bit buffer as RAMB36 lanes (width, depth): 9 bits in 4K x 9 (21 blocks), 2 in
# 16K x 2 (6), 1 in 32K x 1 (3) = 30; address = y * 400 + x (shift-add)
BUFFER_LANES = ((9, 4096), (2, 16384), (1, 32768))
LINE_RAM_RAMB18 = 1            # smooth 'hv' only: one 400 x 12 row held for the next line
BUFFER_RAMB36_MAX = 90
ROM_RAMB36_MAX = 32             # textures + meshes + tables
DSP_MAX = 64
# DSP multipliers by unit (a 38-bit product counts 2): the sum is asserted <= DSP_MAX
DSP_UNITS = (
    ("instance pose: 4 multiplies (shared with the vertex yaw in scene build)", 0),
    ("vertex yaw: 4 multiplies", 4),
    ("projection: x*rz, y*rz, 38-bit", 4),
    ("near clip lerps", 2),
    ("setup: edge products and gradients, 66-bit, time-shared", 12),
    ("pixel: u = uw*w, v = vw*w, 41-bit", 4),
    ("scan-out", 0),
    ("scene build on the curve: pose interpolation 3, lateral offset 2 (time-shared)", 1),
    ("sky line setup: gradient 3 multiplies on one time-shared DSP", 1),
    ("sky pixel: cloud blend, three 6 x 4-bit products in LUTs", 0),
    ("HUD face", 0),
)

# ------------------------------------------------------------------ cost table (M4, against §7b)
# Every figure below is computed or asserted by a test (test_gpu_frame, test_gpu_m4,
# the 16 m route sweep in test_gpu_scene); this block is the summary.
#
# Buffers (RAMB36)                                   used   limit
#   colour x 2, depth x 1 (lanes 4Kx9, 16Kx2, 32Kx1)    90      90
#   smoothing 'hv' line RAM (not in the default)          0      (one RAMB18 if chosen)
# ROMs (bits -> RAMB36)                              bits    RAMB36
#   textures (51 palettes, 4-bit texels, all mips)   447,108   13
#   meshes (56 models; test fixtures excluded)       190,928    6
#   pixel reciprocal 2048 x 18                        36,864    1
#   sine, quarter wave 1,025 x 15                     15,375    1
#   lineside 1,039 x 79 + index + sections 3 bits     85,676    3
#   centreline 2,049 x 62                            127,038    4
#   fog 128 x 4                                          512    1
#   sky hills 2 x 1,024 x 6 + numerals 10 x 24 x 32 x 2  27,648    1  (two RAMB18 halves)
#   banner font 55 x 16 x 16 x 2                      28,160    1
#   total                                                      31 of 32
# DSP multipliers: DSP_UNITS above, 28 of 64.
# Dividers: two, as §7b: the reciprocal-depth divider (unrolled, one per cycle) and the
#   shared divider (setup's area reciprocal and 6 edge quotients per triangle, near-clip t).
#   The sky and HUD layers divide nothing (the gradient's 1/160 is a multiply by 205 >> 15).
# Pipeline stages: vertex 24 (rotation 2, divider 21, multiply 1); setup 24 cycles a triangle
#   (sequential); pixel DRAIN_DEPTH = 16; scan-out smoothing 1; sky layer 4; HUD face 3.
# Scanline layers (per screen row, in the 256-cycle blanking): flat text engine (unchanged),
#   sky 19 cycles (gradient 3, cloud lobe rows 15, pan 1), HUD face 4. Line buffers: HUD
#   numerals 7 codes x 5 bits; banners reuse the flat engine's 25-cell line buffer.
# Worst frame on the route (16 m sweep, eye 1,800, pos 4,308,992 mm), cycles by phase:
#   clear 84,000 | scene cull 52 | instances 912 | vertices 2,048 | near clip 56 |
#   setup 23,856 | spans 76,152 | pixels 252,068 | drain 8,976 | total 448,120 of 600,000
#   (frame 663,168). Worst on a curve 417,610. Set up at most 1,444 of 1,536;
#   rasterised at most 857 of 1,024. The swap never repeats a buffer on the route.

# ------------------------------------------------------------------ look choices (R40 condition 4)
Look = namedtuple("Look", "dither eye_h smooth")
DITHERS = ("bayer4", "bayer2", "none")
SMOOTHS = ("off", "h", "hv")     # scan-out: none, horizontal 2-tap, horizontal + vertical 2-tap
LOOK_DEFAULT = Look(dither="bayer4", eye_h=EYE_H_DEFAULT, smooth="h")   # R44
BAYER4 = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
BAYER2 = ((0, 2), (3, 1))

# ------------------------------------------------------------------ data shapes
# A texture: levels[L] is an (h >> L, w >> L) array of 4-bit indices, palette 16 RGB666
# triples; cut = index 0 is transparent (cut-out triangles sample nearest).
Texture = namedtuple("Texture", "name levels palette cut")
# A model: verts (n, 3) signed mm, uvs (n, 2) 12.4 texels, tris (m, 3) indices,
# tex (m,) texture ids, shade (m, 2) 4-bit shades (plain, mirrored), flags (m,) bit 0
# two-sided, bit 1 cut-out.
Model = namedtuple("Model", "name verts uvs tris tex shade flags radius zfar patch sdx")
# zfar: the model is not emitted beyond this depth (small things stop at a few pixels).
# patch (m,): a triangle's patch class, 0 for none; the shade is darkened by
# PATCH_DARK[instance tone][class] (grass in patches, one 4 x 6 x 2-bit LUT).
# sdx (n,): -1, 0 or +1 per vertex. A line model (wires) is groups of four vertices
# a-, a+, b+, b- with FLAG_LINE triangles: after projection each vertex moves
# LINE_HALF subpixels across the line's minor screen axis (x when the line is
# steeper than 45 degrees, y otherwise), so a wire is one buffer pixel wide at
# every depth. Line triangles are never near-clipped; one that crosses the near
# plane is dropped.
# An instance: model id, world x / y / z (mm), yaw (YAW_STEPS index), mirror bit, and a
# 2-bit variant that selects the row of PATCH_DARK.
Instance = namedtuple("Instance", "model wx wy wz yaw mirror tone", defaults=(0,))
FLAG_TWO_SIDED = 1
FLAG_CUT = 2
FLAG_LINE = 4
FLAG_EMIT = 8                   # a lamp lens: its palette colour is written exactly (no shade,
                                # fog or dither): one mux before the write
LINE_HALF = 8                   # subpixels: half a buffer pixel

# ------------------------------------------------------------------ the world (mm, rail top = 0)
BED_Y = -200                    # ballast top
SHOULDER_X = 1700               # ballast top edge
TOE_X = 2500                    # foot of the ballast slope
BEVEL_X = 2200                  # the dark shoulder (#444) runs SHOULDER_X .. BEVEL_X
BEVEL_Y = -520
GRASS_Y = -600                  # embankment ground level
RAIL_X = 533                    # rail centre (1067 mm gauge)
RAIL_HALF = 32                  # rail head half width (near segments)
RAIL_H = 170                    # rail top above the sleeper top
SLEEPER_Y = -170                # sleeper top
SLEEPER_HALF = 1000
SLEEPER_LEN = 400               # along the track
SLEEPER_PITCH_LOG2 = 11         # 2,048 mm
# ground ladder: (segment length log2, first z, end z) relative to the camera. Segment
# lengths keep every triangle inside TRI_UV_SPAN at that level's texel size.
LADDER = ((14, -16384, 65536), (16, 65536, 393216))
GROUND_OVERLAP = (128, 1024)    # mm per ladder level: each ground segment runs on this far
                                # under the next (an eighth of a pixel or more at its depth)
GRASS_VARIANTS = 4              # grass shade patterns, picked per ground segment
PATCH_DARK = ((0, 0, 2, 1, 0, 2), (0, 1, 0, 2, 1, 0), (0, 2, 1, 0, 2, 1), (0, 0, 1, 2, 0, 1))
# embankment (houses section): a berm to BERM_X, then a slope down to LOW_Y at LOW_X
BERM_X = 3500
LOW_X = 6500
LOW_Y = -3000
SLEEPER_GROUP_LOG2 = 14         # one sleeper model = 8 sleepers, 16,384 mm
SLEEPER_END = 40960             # sleepers as geometry nearer than this (beyond it a sleeper
                                # is under half a buffer row)
TOWER_PITCH_LOG2 = 15           # 32,768 mm, as the flat picture's gantries
TOWER_X = -3000                 # mast centre, left of the track
TOWER_NEAR = 40960              # lattice model nearer than this; the far model shares its
                                # texture, whose mips are solid by the level used here
WIRE_Y = 5000                   # contact wire height
MESS_Y = 6300                   # messenger wire height at the masts
MESS_SAG = 900                  # messenger sag at mid-span
STAGGER = 150                   # contact wire offset from the centreline at the masts, alternating
WIRE_PIECE_LOG2 = 13            # wires are drawn in 8,192 mm pieces
WIRE_END = 196608               # wires past 200 m are mostly fog
WIRE_START = 16384              # wires start at the first mast at least this far ahead
SCENE_Z_FAR = 327680            # nothing is built beyond this depth (solid fog)
TOWER_END = SCENE_Z_FAR
CURTAIN_Z = SCENE_Z_FAR         # the horizon curtain: one fogged quad from CURTAIN_LOW up
                                # to eye height, so every buffer row under the horizon is drawn
CURTAIN_LOW = -30000            # mm below the eye: to buffer row 126 (camera y is s16)
SCENE_BEHIND = 16384            # lineside entries are read from this far behind the camera

# route sections (ROUTE3D): one kind per 64 m of route
SECTION_LOG2 = 16
SEC_OUTSKIRTS, SEC_HOUSES, SEC_BLOCKS, SEC_STATION = 0, 1, 2, 3
SECTION_NAMES = ("outskirts", "houses", "blocks", "station")
OUTSKIRTS_LEN = 327680          # after each platform
BLOCKS_LEN = 327680             # before each platform
APPROACH_SIGNAL = 600000        # the yellow aspect stands this far before a stop line (§3.6)
# lineside instance ROM entry: d 24, dx s18, dy s16, model 8, yaw 12, mirror 1
LINESIDE_BITS = 24 + 18 + 16 + 8 + 12 + 1

# the station (platform on the right of the track)
PF_LEN_LOG2 = 14                # platform sections of 16,384 mm
PF_TOP = 1000                   # platform top above the rail top
PF_EDGE = 1600                  # coping face
PF_RECESS = 1780                # wall face under the coping: the shadow line
PF_LIP = 820                    # coping underside
PF_YELLOW = 1900                # yellow edge strip 1600 .. 1900
PF_TACT0, PF_TACT1 = 2200, 2500 # tactile strip
PF_BACK = 7600
STOP_BAR_HALF = 150             # the stop bar is 300 mm deep along the track (R25)
STOP_BAR_Y = -120               # it lies on the sleepers (50 mm above their tops: no depth ties)
STOP_BAR_X = 1300               # and reaches 1.3 m each side
STOP_MARGIN_ROWS = 8            # a 1 m overrun keeps the bar this many rows above the view bottom
STOP_TOL = 300                  # the sight's arms: the bar's edges at +-300 mm error (R25)
SIGHT_X = 1550                  # sight brackets stand on the ballast, inside its edge (R27)
