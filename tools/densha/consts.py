"""Densha 99 — every number the twin and the VHDL share, named once.

Architecture §9: this file is the single source of truth. From Stage 1 a
generator writes src/densha_const_pkg.vhd from it, so it holds literals and
named tuples only: no logic, no computed values. Anything that needs
division or a loop to build lives in tables.py, the offline table builder.

Tuning the look means editing this file. Constraints that must survive
tuning: FOCAL x CAM_H and every pitch are powers of two (architecture §7).
"""
from collections import namedtuple

# ---------------------------------------------------------------- §2 timing
CLK_PIX_HZ = 40_000_000
H_ACTIVE = 800
H_FP = 40
H_SYNC = 128
H_BP = 88
H_TOTAL = 1056
V_ACTIVE = 600
V_FP = 1
V_SYNC = 4
V_BP = 23
V_TOTAL = 628
FRAME_CYCLES = 663_168          # H_TOTAL x V_TOTAL; 60.317 Hz
SYNC_ACTIVE = 0                 # active-low (ruling R14)

FRAME_SETUP_BUDGET = 16_896     # cycles (16 lines), architecture §2
LINE_SETUP_BUDGET = 240         # cycles of the 256 in h-blank, architecture §6
RENDER_LATENCY = 3              # pixel pipeline stages (<= 4)

# ----------------------------------------------------------------- §3 units
UV_PER_KMH = 301_815            # 1 km/h in UV (2^-16 mm per frame)
UV_PER_KMHS = 5_004             # 1 km/h/s in UV per frame
KMH_FROM_UV_K = 14_231          # speed_kmh = (vel * K) >> S; rounded up (R22)
KMH_FROM_UV_S = 32

# exact reciprocal multiplies for 0 <= x <= 2^24 (proved exhaustively in tests)
DIV1000_K = 8_589_935           # m  = (x * K) >> 33
DIV1000_S = 33
DIV1000_PRODUCT_BITS = 48
DIV10_K = 13_421_773            # cm = (x * K) >> 27
DIV10_S = 27
DIV10_PRODUCT_BITS = 48

DRAG_UV = 250
BRAKE_UV = (0, 2_002, 4_003, 7_005, 10_008, 13_010, 16_012, 19_015, 22_017)   # B0..B8
EB_UV = 27_521
POWER_UV = (0, 3_002, 5_004, 7_005, 9_007, 11_008, 13_010)                    # P0..P6
POWER_CUTOUT_KMH = (0, 15, 30, 50, 70, 88, 100)
LIMIT_GREEN_KMH = 95
LIMIT_YELLOW_KMH = 45

# ------------------------------------------------------------- §8 layout
VISOR_TOP = 0
VISOR_BOT = 79
VIEW_TOP = 80
VIEW_BOT = 499
SHELF_TOP = 500
SHELF_BOT = 599
VISOR_BORDER_ROWS = 3           # cyan rule at the bottom of the visor
SHELF_BORDER_ROWS = 3           # cyan rule at the top of the shelf

# ----------------------------------------------------------- §7 projection
CX = 400
HORIZON_Y = 240
LOG2_FOCAL = 9                  # FOCAL = 512 px
LOG2_CAM_H = 11                 # CAM_H = 2048 mm; lateral px = (w * r) >> 11
# camera candidates for the look pass (R24): (LOG2_FOCAL, LOG2_CAM_H)
CAMERAS = (("A", 9, 11), ("B", 9, 10), ("C", 10, 10))
R_MAX = 259                     # last ground row: 240 + 259 = 499
ZLUT_BITS = 21                  # floor(2^20 / r), r = 1..260

# objects: r_q = 2^(LOG2_FOCAL + LOG2_CAM_H + RQ_FRAC) / z by a bit-serial
# restoring divide in frame setup (ruling R17), RQ_BITS iterations.
RQ_FRAC = 4                     # r_q is r with 4 fractional bits
RQ_BITS = 13                    # quotient width: r_q < 8192, r < 512
Z_MIN = 2_049                   # nearest object depth; 2^24 / Z_MIN < 2^13
R_OBJ_MIN = 6                   # farthest object row; nearer the horizon gantries nest into noise
Z_FAR = 174_762                 # floor(2^24 / (R_OBJ_MIN << RQ_FRAC))
Z_BITS = 18                     # an object depth that reaches the divide fits 18 bits
DIV_REM_BITS = 19               # divider partial remainder (< 2 * Z_FAR)

PLATFORM_PLANE_SHIFT = 1        # platform top is a plane CAM_H >> 1 below the eye

# track (mm from the centreline)
RAIL_HALF_GAUGE = 533           # 1067 mm gauge
RAIL_HEAD_HALF = 32             # 64 mm rail head
TIE_HALF_LEN = 1_000
BALLAST_HALF = 1_700
LATERAL_BITS = 12               # every lateral dimension above is < 4096 mm
TIE_PITCH_LOG2 = 11             # 2.048 m
TIE_LEN_LOG2 = 9                # 512 mm tie: bits 10..9 of (ZLUT[r] + pos_mm) both 0 (R23)
R_TIE_MIN = 45                  # below this a row spans > 512 mm and can skip a tie; draw the blend

# grass bands on the embankment (R21): two tones, bit 12 of (ZLUT[r] + pos_mm)
GRASS_PITCH_LOG2 = 13           # 8.192 m: two 4.096 m bands
R_GRASS_MIN = 23                # a row spans > 2048 mm (half a band) below this; draw the blend

# gantries: two posts and a cross-beam, every 2^15 mm
GANTRY_PITCH_LOG2 = 15          # 32.768 m
GANTRY_SLOTS = 6                # covers Z_MIN..Z_FAR at the 2^15 pitch
GANTRY_LAT = 2_600
GANTRY_HALF_W = 100
GANTRY_H = 7_000
BEAM_BOT = 6_000
BEAM_TOP = 6_300
HEIGHT_BITS = 13                # every height above is < 8192 mm

# platform (drawn from Stage 0 M3)
PLATFORM_EDGE = 1_600
PLATFORM_YELLOW = 300

SHAKE_DY = 4                    # rows; scene moves +-4 rows when fx_shake

# hills: a static silhouette above the horizon, one entry per 4 columns
HILL_COL_SHIFT = 2
HILL_BITS = 6
HILL_MAX = 44

# ----------------------------------------------------------------- route
# One platform is drawn at a time: the first whose far end is still ahead.
Platform = namedtuple("Platform", "start end stop_line stopping name")
ROUTE = (
    Platform(0,         15_000,    0,         1, "HOBOKEN"),
    Platform(1_200_000, 1_360_000, 0,         0, "CASTLE POINT"),
    Platform(2_250_000, 2_410_000, 2_400_000, 1, "STEVENS"),
    Platform(3_600_000, 3_760_000, 0,         0, "ELYSIAN"),
    Platform(4_650_000, 4_810_000, 4_800_000, 1, "WEEHAWKEN"),
)
WHISTLE = (800_000, 3_200_000)  # one sign before each passed local

# ---------------------------------------------------------------- colours
# 12-bit 0xRGB, from docs/direction.md §2-3 unless noted.
COL_VISOR = 0x112
COL_CYAN = 0x0DF
COL_SHELF = 0x223               # industrial shelf (coder's choice)
SKY_BANDS = (                   # (first row, colour): royal blue to cyan haze
    (80, 0x13B), (100, 0x14C), (120, 0x15D), (140, 0x26E),
    (160, 0x27F), (180, 0x49F), (200, 0x5AF), (220, 0x6BF),
)
COL_HILL = 0x284
COL_EMBANKMENT = 0x1A3          # grass band A (direction's emerald)
COL_EMBANKMENT_DARK = 0x192     # grass band B, one step darker
COL_EMBANKMENT_FAR = 0x193      # grass below R_GRASS_MIN: the two bands blended
COL_BALLAST = 0x556
COL_RAIL = 0xFFF
COL_TIE = 0x743
COL_TIE_FAR = 0x655             # the bed below R_TIE_MIN: 25 % tie, 75 % ballast
COL_GANTRY = 0x334
