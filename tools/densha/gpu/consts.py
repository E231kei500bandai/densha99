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
                                # (the stop mark, the sight) derives from it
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
VTX_SUM_BITS = 21               # the vertex stage's translate adders (list offset s20 + rotated
                                # s18 model coordinate), range-compared against the formats above
SCREEN_BITS = 21                # sx, sy: signed, 4 subpixel bits; |x| < 2^17 at z = Z_NEAR
                                # projects to 2^19 subpixels, plus CXB*16: needs 21 (7b said 20)
CLIP_T_BITS = 16                # near-clip parameter: 16-bit fraction (t = 2^16 is 1)
UREL_BITS = 16                  # u, v after per-triangle rebasing: signed 12.4 (|u| < 2048 texels)
TRI_UV_SPAN = 576 << SUB_BITS   # a triangle's u (or v) span, 12.4; meshes are built inside it
                                # (512 texels and a ground segment's overlap)
IW_BITS = 20                    # interpolated 1/w after the per-triangle normalising shift
DEPTH_RATIO_LOG2 = 5            # a triangle's largest vertex 1/w is at most 2^5 x its smallest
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
                                # it can be told from the sky layer, which is the fog colour
                                # exactly below the horizon)
DRAIN_DEPTH = 16                # pixel pipeline stages between depth read and depth write

# ------------------------------------------------------------------ limits (§7b, asserted)
MAX_SETUP_TRIS = 1536
MAX_RAST_TRIS = 1024
FRAME_CYCLE_BUDGET = 600_000
FRAME_CYCLES = 663_168

# ------------------------------------------------------------------ cost model
# The twin counts cycles with exactly these per-unit costs (R40 condition 6);
# Stage 1b asserts the VHDL against the same table.
Cost = namedtuple("Cost", "clear candidate scene_latency drop instance vertex vertex_latency "
                         "clip setup setup_reject span pixel drain tri_skip")
COST = Cost(
    clear=1,            # per buffer word: colour (to the key) and depth (to 0) together, one
                        # word a cycle through each memory's own write port: 84,000 a frame
    candidate=6,        # per candidate the scene build places, emitted or not: 2 centreline
                        # reads, pose x, z, heading and the lateral offset (5 products) and a
                        # chord's heading (1) on the scene DSP; then R(-heading) on the 4 yaw
                        # DSPs, the box's near corner (2 more products there), the sphere
                        # test, pipelined: one candidate per 6 cycles
    scene_latency=16,   # once per frame: the scene pipeline's fill
    drop=1,             # per list entry scanned by the drop rule (0 on the route, asserted)
    instance=8,         # per instance drawn: list read, model record, yaw pair, stream start
    vertex=1,           # per vertex: the vertex pipeline takes one vertex per cycle
    vertex_latency=40,  # per instance (Stage 1b, ruling R59: one vertex cache, so an instance's
                        # triangles wait for its last vertex): vertex ROM 2, rotation 3, translate
                        # and format compare 1, projection divider 21, projection multiply 3, the
                        # line primitive's 4-vertex group 4, cache write 1, the first triangle
                        # record's fetch and classify 2; padded to 40 in the VHDL
    clip=20,            # per near-clip crossing edge: t on a setup divider (17 quotient bits,
                        # see SETUP_SCHEDULE) and the 4 lerps on the 2 clip DSPs
    setup=52,           # per triangle set up, nothing overlapped: SETUP_SCHEDULE below
    setup_reject=7,     # per triangle rejected at setup's cycle 6 (no area, back face, off the
                        # buffer): what the triangle cost before the test
    span=4,             # per (triangle, row): edge DDA steps and the row's start values
    pixel=1,            # per pixel tested: one per cycle through the pixel pipeline
    drain=DRAIN_DEPTH,  # per rasterised triangle: the depth pipeline drains between triangles
    tri_skip=1,         # per triangle record of a drawn instance that is not set up (a vertex
                        # outside the formats, all three behind the near plane, a line triangle
                        # not wholly in front): the fetch pipeline classifies one record a cycle
                        # (Stage 1b, R59); the next record is prefetched while a triangle is set
                        # up, so a record that is set up costs nothing here
)
# The sky layer's frame setup (Stage 1b, R59), once per frame at frame_tick in the vertical
# blanking, not engine cycles: the pan from the front buffer's heading (1 cycle), then each
# cloud lobe's column-0 square dx0 * dx0 on the sky DSP (15 issues, the last product
# registered 3 cycles later): 19 cycles. The pixel path steps the square by adds.
SKY_FRAME_CYCLES = 19
# Triangle setup (M5, review item 6): one triangle at a time, not overlapped with the
# rasteriser, every cycle charged. Seven restoring dividers (one shift-subtract unit
# design, instanced seven times) run in parallel; a restoring divider whose quotient
# is known to fit q bits starts with the remainder n >> q (which is below the divisor
# exactly when the quotient fits, the twin's width assertion) and takes q cycles.
# Multipliers: M1..M3 are 2-DSP 25 x 36 products (one a cycle each, latency 2), G1, G2
# are 4-DSP 36 x 36 products (one a cycle each, latency 3).
#   c0       sort the vertices by row, edge deltas (adders)
#   c1..c3   8 products on M1..M3: area2 (2), the three edges' start numerators (6)
#   c4..c5   6 products on M1..M3: u*iw, v*iw at the three vertices (after the 1/w shift)
#   c6       area2, the reject test (no area, back face, off the buffer), the area's
#            normalising shift; the 7 dividers start; a rejected triangle ends here (7)
#   c6..c10  14 products on M1..M3: the 12 attribute cross products and the 2 lod products;
#            the triangle's 16 palette entries are latched (8 cycles, both ports of the
#            palette memory), so the pixel's 4 palette reads are register muxes
#   c6..c27  the 6 edge quotients (q0 and the step, 21 bits each: SCREEN_BITS)
#   c6..c28  the area reciprocal (22 bits: AREA_REC_BITS)
#   c28..c33 6 gradient products g x ra on G1, G2 (3 cycles), saturate: c34
#   c34..c47 the row-start values (RowStart in raster.py), at most 21 products on G1, G2
#            (11 cycles): at each of the first row and the middle vertex's row, the two
#            products of the closed form per attribute; the two step products per left
#            edge; the column-0 start per attribute
#   c48..c51 results registered, handed to the rasteriser: 52 cycles a triangle
SETUP_DIVIDERS = 7
SETUP_SCHEDULE_CYCLES = 52

# ------------------------------------------------------------------ resources (§7b)
RAMB36_BITS = 36_864
BUFFER_RAMB36 = 90              # two colour buffers and one depth buffer, 30 each
# one 12-bit buffer as RAMB36 lanes (width, depth): 9 bits in 4K x 9 (21 blocks), 2 in
# 16K x 2 (6), 1 in 32K x 1 (3) = 30; address = y * 400 + x (shift-add)
BUFFER_LANES = ((9, 4096), (2, 16384), (1, 32768))
LINE_RAM_RAMB18 = 1            # smooth 'hv' only: one 400 x 12 row held for the next line
BUFFER_RAMB36_MAX = 90
# textures + meshes + tables + the HUD: 30 to Stage 5c, then the Stage 1b face's 3 halves out
# and the new HUD's 14 in (R118, R119, R136): 36, so with the buffers 126 of the device's 135
ROM_RAMB36_MAX = 36
DESIGN_RAMB36_MAX = 126
DSP_MAX = 64
# DSP multipliers by unit (a DSP48E1 is 25 x 18 signed; a wider product takes more); the sum
# is asserted <= DSP_MAX. M5: corrected per product width (review item 8).
DSP_UNITS = (
    ("scene build: pose x, z, heading, lateral offset, chord heading, R(-heading) of an "
     "instance's s25 offset and its box corners: four 25 x 18 multipliers of its own "
     "(Stage 1b: gpu_scene does not share the vertex unit's)", 4),
    ("yaw: the vertex yaw s18 x s16, 4 products a cycle", 4),
    ("projection: x * rz and y * rz, s18 x u20, one DSP each", 2),
    ("near clip lerps: delta s21 x t u17, time-shared", 2),
    ("setup M1..M3: three 2-DSP 25 x 36 multipliers (area, edge numerators, u*iw, attribute "
     "cross products, lod)", 6),
    ("setup G1, G2: two 4-DSP 36 x 36 multipliers (gradients g x ra, row starts)", 8),
    ("pixel: u = uw * rec, v = vw * rec, s23 x u18, two DSPs each", 4),
    ("pixel: bilinear lerps 9 (7 x 3 bits), shade 3 (6 x 5), fog 3 (7 x 4): LUT multipliers", 0),
    ("sky line setup: gradient 3 and the 15 cloud lobes' row squares, one time-shared DSP", 1),
    ("sky pixel: cloud blend, three 6 x 4-bit products in LUTs", 0),
    ("scan-out, HUD face", 0),
)

# ------------------------------------------------------------------ cost table (M5, against §7b)
# Every figure below is computed or asserted by a test (test_gpu_frame, test_gpu_m4,
# test_gpu_m5, the 4 m route sweep in test_gpu_scene); this block is the summary.
#
# Buffers (RAMB36)                                   used   limit
#   colour x 2, depth x 1 (lanes 4Kx9, 16Kx2, 32Kx1)    90      90
#   smoothing 'hv' line RAM (not in the default)          0      (one RAMB18 if chosen)
# ROMs and tables by block shape (gpu/resources.py; halves = RAMB18, 2 a RAMB36):
#   memory                depth x width  ports  lanes                     halves
#   texels, even rows     54,122 x 4       2    2 x (8K x 4 RAMB36 x 7)     14
#   texels, odd rows      54,122 x 4       2    the same                    14
#     bilinear: rows v and v + 1 of a level are in different banks (row parity; a
#     one-row level is in both); ports A, B of each bank read columns u and u + 1:
#     4 texels a cycle
#   palettes              784 x 18         2    1K x 18 RAMB18               1
#     latched into 16 registers at setup, so the 4 palette reads are muxes
#   mesh vertices         1,620 x 88       1    10 x (2K x 9 RAMB18)         10
#   mesh triangles        790 x 48         1    3 x (1K x 18 RAMB18)          3
#   lineside              993 x 72         1    4 x (1K x 18 RAMB18)          4
#   centreline            649 x 62         1    9 + 3 x 18 lanes              4
#   sine (quarter wave)   1,024 x 15       2    1K x 18 RAMB18               1
#   pixel reciprocal      2,048 x 18       1    2 x (2K x 9 RAMB18)           2
#   sky hill profiles     2,048 x 6        1    2K x 9 RAMB18                1
#   HUD numerals          7,680 x 2        2    8K x 2 RAMB18                1
#   banner font           14,080 x 2       1    2 x (16K x 1 RAMB18)          2
#   instance list (RAM)   512 x 89         1    18 + 36 + 36 lanes            3
#   in LUTs: fog 128 x 4, model records 55 x 144, lineside index 75 x 10,
#     sections 256 x 3
#   total 60 halves = 30 RAMB36 of 32
# DSP multipliers: DSP_UNITS above, 31 of 64 (Stage 1b: the scene build has its own 4). Bilinear weights: 9 lerps of 7 x 3 bits,
#   shade 3 and fog 3 products, all LUT multipliers (no DSP).
# Dividers: the reciprocal-depth divider (unrolled, one per cycle) and setup's seven
#   restoring dividers (SETUP_SCHEDULE above; one of them also takes the near clip's t).
#   The sky and HUD layers divide nothing (the gradient's 1/160 is a multiply by 205 >> 15).
# Pipeline stages: vertex 40 per instance (COST.vertex_latency); setup 52 cycles a
#   triangle (serial, nothing overlapped); pixel DRAIN_DEPTH = 16; scan-out smoothing 1;
#   sky layer 4; HUD face 3.
# Scanline layers (per screen row, in the 256-cycle blanking): flat text engine (unchanged),
#   sky 19 cycles (gradient 3, cloud lobe rows 15, pan 1), HUD face 4. Line buffers: HUD
#   numerals 7 codes x 5 bits; banners reuse the flat engine's 25-cell line buffer.
# Where each model ends (zfar, and the fog factor of 15 there): sleepers 57 m (1); bench
#   131 m (4); tower lattice -> far model at 41 m (0), far -> distant model at 131 m (4);
#   fence 164 m (6); trees, houses, platform furniture, name boards 197 m (8); wires
#   205 m (8); signals, canopy 262 m (12); ground, masts, walls, blocks, overpass,
#   platforms, stop target 328 m (15).
# Worst frame on the route (4 m sweep, 1,198 positions, eye 1,800, pos 4,315,136 mm),
#   cycles by phase (Stage 1b cost, R59: vertex latency per instance, a cycle per skipped
#   triangle record): clear 84,000 | scene 832 | drop 0 | instances 880 | vertices 6,296
#   (1,896 + 110 x 40) | skipped records 24 | near clip 1,440 | setup 41,109 | spans 81,480 |
#   pixels 257,123 | drain 9,568 | total 482,752 of 600,000 (frame 663,168; 478,352 before
#   R59). At most 78 skipped records in a frame. Set up at most 1,384 of 1,536 (2,762,752);
#   rasterised at most 837 of 1,024 (2,824,192); instance list at most 125 of 512; the
#   drop rule fires nowhere; one triangle's depth ratio at most 14.8 (limit 32); no hole
#   in the ground. The swap never repeats a buffer on the route.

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
LADDER = ((14, -16384, 81920), (16, 81920, 393216))
GROUND_OVERLAP = (2048, 8192)   # mm per ladder level: each ground segment runs on this far
                                # under the next. M5: the band the two segments share must be
                                # several subpixels wide across every edge of the cross-section,
                                # including the bevel and slopes that point nearly at the
                                # vanishing point, at the farthest junction of the level (64 m
                                # for level 0): 128 mm left 1-pixel holes there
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
TOWER_DIST = 131072             # the distant model (mast and tube, 10 triangles) from here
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
SCENE_BEHIND = 16384            # lineside entries are read from this far behind the camera

# route sections (ROUTE3D): one kind per 64 m of route
SECTION_LOG2 = 16
SEC_OUTSKIRTS, SEC_HOUSES, SEC_BLOCKS, SEC_STATION = 0, 1, 2, 3
SECTION_NAMES = ("outskirts", "houses", "blocks", "station")
OUTSKIRTS_LEN = 327680          # after each platform
BLOCKS_LEN = 327680             # before each platform
APPROACH_SIGNAL = 600000        # the yellow aspect stands this far before a stop line (§3.6)
# lineside instance ROM entry (M5: 72 bits, one SDP 512 x 72 lane): d 23 (route to 8.4 km),
# dx s17, dy s13, model 6, yaw 12, mirror 1
LS_D_BITS = 23
LS_DX_BITS = 17
LS_DY_BITS = 13
MODEL_ID_BITS = 6
LINESIDE_BITS = LS_D_BITS + LS_DX_BITS + LS_DY_BITS + MODEL_ID_BITS + 12 + 1
# the scene build's instance list RAM (M5): per emitted instance, model 6, camera-space
# offset x s20, y s16, z s20, relative yaw 12, mirror 1, tone 2, protected 1, triangle
# bound 11 (what the drop rule and the engine read)
LIST_ENTRIES = 512
LIST_X_BITS = 20
LIST_Z_BITS = 20
LIST_BITS = 6 + LIST_X_BITS + 16 + LIST_Z_BITS + 12 + 1 + 2 + 1 + 11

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
