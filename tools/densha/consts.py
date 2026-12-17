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
POWER_CUTOUT_KMH = (0, 15, 30, 50, 70, 95, 120)   # R140: P6 reaches the straight limit
LIMIT_STRAIGHT_KMH = 120        # R140: by limit index 0 straight, 1 curve, 2 station caution
LIMIT_GREEN_KMH = 95            # the curve limit (the old green limit)
LIMIT_YELLOW_KMH = 45
# the route's curves (mm, [start, end)): the 3D scenery's (tools/densha/gpu/tables.CURVED, 64 m
# sections; tests/test_s3_consts.py holds them equal). Legs 1 and 3 have room for 2 sections only.
CURVE_WARN_MM = 300_000         # R140 (4): the HUD's CURVE 95 from this far before a curve
CURVES = ((458_752, 655_360), (1_769_472, 1_900_544), (2_818_048, 3_014_656), (4_194_304, 4_259_840))

# ------------------------------------------------------- console (ruling R47)
DEBOUNCE_CYCLES = 400_000       # 10 ms at CLK_PIX_HZ: an input must be stable this long
RGB_DIM_LOG2 = 2                # LD16/LD17 red lit 1 cycle in 4 during the strobe on-phase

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
LOG2_FOCAL = 10                 # FOCAL = 1024 px  (camera C, R24 working default)
LOG2_CAM_H = 10                 # CAM_H = 1024 mm; lateral px = (w * r) >> 10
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

# register widths shared by the renderer and the VHDL (R34: moved here from render.py)
ROW_BITS = 13                   # signed screen-row values for object extents (-4096..4095)
COL_BITS = 11                   # unsigned column offsets from CX (0..2047)
DEPTH_BITS = 25                 # signed depths relative to the camera, +-16.7 km

PLATFORM_PLANE_SHIFT = 1        # platform top is a plane CAM_H >> 1 below the eye (h = CAM_H / 2)

# track (mm from the centreline)
RAIL_HALF_GAUGE = 533           # 1067 mm gauge
RAIL_HEAD_HALF = 32             # 64 mm rail head
TIE_HALF_LEN = 1_000
BALLAST_HALF = 1_700
LATERAL_BITS = 13               # every lateral dimension above is < 8192 mm (R34: PLATFORM_BACK)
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

# platform: right side, top at h = CAM_H / 2 (512 mm on camera C)
PLATFORM_EDGE = 1_600           # lateral of the edge face
PLATFORM_YELLOW = 300           # safety strip width on the top surface
PLATFORM_BACK = 7_600           # lateral of the far side of the top surface
CHEV_HALF = 300                 # chevron band: sight depth +- 300 mm on the top surface
CHEV_LOG2 = 8                   # chevron stripes 256 mm wide (bit 8 of lateral + |depth offset|)

# the stop sight (R25): the target is painted STOP_SIGHT_Z ahead of the stop line,
# so a train standing on the line sees it at a fixed depth instead of under the cab
STOP_SIGHT_Z = 6_000
STOP_BAR_HALF = 150             # ground-plane stop bar: aim depth +- 150 mm
SIGHT_TOL = 300                 # the sight marks bracket a +-300 mm error
# the sight is a bracket each side of the bed (R27): "[" left, "]" right
SIGHT_ARM_LEN = 24              # px, arms point inward at the two sight rows
SIGHT_ARM_HALF_ROWS = 1         # arms 3 rows thick
SIGHT_STROKE_W = 3              # px, the vertical stroke joining the arms
SIGHT_EDGE_MARGIN = 2           # px inside the ballast edge at the row above the far arm
ACC_BITS = 29                   # chevron lateral accumulator, signed: (col - CX) * z_t;
                                # extreme -400 * 2^19 needs 29 bits

# whistle sign: left side, a post and a board
SIGN_LAT = 2_000
SIGN_POST_HALF_W = 50
SIGN_BOARD_HALF_W = 300
SIGN_BOARD_BOT = 1_800
SIGN_BOARD_TOP = 2_500

# departure shutter (R18): opens from row 300 outwards
WIPE_CENTRE = 300
WIPE_EDGE_ROWS = 4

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
    Platform(2_250_000, 2_430_000, 2_400_000, 1, "STEVENS"),       # R145: ends 30 m past the line
    Platform(3_600_000, 3_760_000, 0,         0, "ELYSIAN"),
    Platform(4_650_000, 4_830_000, 4_800_000, 1, "WEEHAWKEN"),
)
# R145 lengthened the stopping platforms by this past their old ends (10 m past the line);
# the scenery's sections are laid out from the old ends, so nothing else on the route moves
PLATFORM_EXT_MM = 20_000
WHISTLE = (800_000, 3_200_000)  # one sign before each passed local

# ------------------------------------------------------ game rules (Stage 3, R53)
# distances in mm along the route; e = pos - stop line (positive = past it, R3)
YELLOW_AT_MM = 600_000          # yellow aspect, 45 km/h, from this far before a stop line
BRAKE_ZONE_MM = 150_000         # M_APPROACH and BRAKE ZONE! from here
DOCK_MM = 2_000                 # |e| at most this: docking, err_bcd in cm
TIER_PERFECT_MM = 9             # R146: |e| <= 9 (under 1 cm, the TV reads 0 cm): PERFECT
TIER_GREAT_MM = 300             # R146: 10..300 either side: GREAT; beyond short: SHORT
TIER_LATE_MM = 2_000            # R145: 301..2000 past: LATE; beyond: OVERRUN
BUFFER_MM = 30_000              # R145: e >= this (the platform's end): the overrun ATS latch, any station
HORN_WINDOW_MM = 200_000        # a whistle sign's horn window runs this far past the sign
# frames (game steps)
STAND_FRAMES = 60               # standing this long with a brake applied in M_APPROACH: judged
STAND_MAX_FRAMES = 600          # standing this long in M_APPROACH, brake or not: judged (R56)
DEPART_FRAMES = 120             # M_DEPART: READY... GO!, the shutter opens
WIPE_STEP = 10                  # shutter opening per M_DEPART frame (0 .. 600)
SCORE_HOLD = 180                # M_SCORE shows the result at least this long
RESULT_HOLD = 180               # M_RESULT ignores BTNC this long
# the clock, in tenths of a second (time_bcd is M:SS.T)
TENTH_CYCLES = 4_000_000        # phase accumulator: += FRAME_CYCLES per running frame
LEG_TENTHS = (1_470, 1_470)     # R143: the pilot under R140 (126.7 s, 126.3 s) + 20 s
LATE_MAX_TENTHS = 900           # 1:30.0 late: TIME OVER
ONTIME_TENTHS = 20              # within 2.0 s of the schedule at the first standing frame
# R152: timed passes. The pass point is the passing platform's far end; departure credits
# PASS_TENTHS[leg], the pass credits the rest of LEG_TENTHS; on time is |clock| <= 1.0 s
PASS_AT = (1_360_000, 3_760_000)
PASS_TENTHS = (760, 760)        # the pilot's clean run passes at 65.6 s, 65.3 s; + the leg's slack share (10.3 s)
PASS_TOL_BCD = 0x010            # 0:01.0
PTS_PASS = 1_000
PASS_BANNER_FRAMES = 120        # the pass banner's 2 s
TICKS_PER_STEP = 16             # credited / debited tenths applied per frame (M_DEPART, M_SCORE)
# score; tiers in the order PERFECT, GREAT, LATE, SHORT, OVERRUN (banner_t order)
TIER_PTS = (10_000, 5_000, 2_000, 0, 0)
TIER_TENTHS = (100, 50, 0, -50, -100)
# R155 (replaces R143's early bonus): a steady leg, paid at a good stop: ECO_PTS less
# 10 a tenth of a second run at ECO_UV or more (displayed above 100 km/h), not below 0
ECO_PTS = 3_000
ECO_UV = 30_482_166             # the least velocity physics.kmh shows as 101
ECO_MAX_TENTHS = 300            # the counter saturates where the bonus reaches 0
PTS_SMOOTH = 2_000              # a leg with no gap-on-apply, no EB dump while moving, no ATS
PTS_HORN = 100                  # per whistle sign sounded in its window
PTS_ATS = 1_000                 # taken per ATS trip, saturating at 0
RANK_PTS = (29_000, 21_000, 13_000, 5_000)    # rank A..D from at least these; else E (R155: best 32,200)
# speed thresholds in UV, indexed by aspect (A_GREEN, A_YELLOW); each is the least vel
# whose displayed km/h ((vel * KMH_FROM_UV_K) >> 32) exceeds the limit (overspeed) or
# reaches limit + 5 (ATS); tests/test_s3_consts.py proves them
OVERSPEED_UV = (36_518_238, 28_973_148, 13_882_967)    # by limit index (straight, curve, station)
ATS_UV = (37_725_453, 30_180_362, 15_090_181)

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
COL_PLATFORM = 0xCCB            # concrete top, lightest (R26)
COL_WALL = 0x987                # warm concrete face, clearly lighter than the ballast (R26)
COL_YELLOW = 0xFD0              # safety edge
COL_CHEV_RED = 0xE22
COL_CHEV_WHITE = 0xFFE            # distinct from the rails
COL_SIGN_POST = 0x667
COL_SIGN_BOARD = 0xEEF
COL_STOP_WHITE = 0xFFD           # stop bar between the rails
COL_STOP_RED = 0xE11             # stop bar from rail to ballast edge
COL_SIGHT = 0xFC0
COL_SHUTTER = 0x113
COL_GOLD = 0xFC2
FLASH_MASK = 0xF00              # fx_flash forces red full on alternate 4-frame phases

# =================================================================== text
# One 8x8 glyph ROM (font.py), drawn at scale 2 (16 px cells, 50 columns) for
# the HUD and scale 4 (32 px cells, 25 columns) for banners (architecture §8).
# A screen is a tuple of TextLines; at most one line crosses any row. A line
# holds Fields; a field is a start cell and a run of items, one item per cell:
#   Txt(text)                 constant characters, one cell each
#   Sel(field, texts)         text chosen by the value of a view field (enum or bit);
#                             all texts the same length
#   Dig(field, nibble, top)   one BCD nibble of a view field; blanked while it and
#                             every nibble up to `top` are 0 (top = -1: never blank)
#   Notch(field, index)       BLOCK when the view field > index, else BOX in DIM
#   Lamp()                    the LAMP glyph (its colour comes from the field's attr)
# attr is a HUD_PALETTE index, or AttrSel(field, attrs) to colour by a field.
# enable is None (always) or En(field, mask): drawn while (field & mask) != 0.
# blink: drawn only while frame_ctr(2) = 1.  shadow: draw FONT_OUT under the ink.
TextLine = namedtuple("TextLine", "y0 scale fields")
Field = namedtuple("Field", "col items attr enable blink shadow")
Txt = namedtuple("Txt", "text")
Sel = namedtuple("Sel", "field texts")
Dig = namedtuple("Dig", "field nibble top")
Notch = namedtuple("Notch", "field index")
Lamp = namedtuple("Lamp", "")
AttrSel = namedtuple("AttrSel", "field attrs")
En = namedtuple("En", "field mask")

TEXT_SCALE_LOG2 = (1, 2)        # the two scales a line may use: 2x and 4x
LINEBUF_CELLS = 50
GLYPH_CODE_BITS = 6

# HUD palette, indexed by a 4-bit attribute
A_WHITE, A_CYAN, A_GREY, A_DIM, A_GREEN, A_YELLOW, A_RED, A_GOLD, A_SHADOW, A_ORANGE = range(10)
# HUD colours never equal a scene colour, so a frame can be audited layer by layer
HUD_PALETTE = (0xEFF, 0x0DF, 0x9AB, 0x445, 0x0E4, 0xFE0, 0xF22, 0xFC2, 0x112, 0xF80,
               0x000, 0x000, 0x000, 0x000, 0x000, 0x000)

ASPECT_ATTRS = (A_GREEN, A_YELLOW, A_RED, A_YELLOW)   # A_CURVE in amber on the flat HUD (R140)

# ---- the driving screen (every mode except M_CALIB)
HUD_DRIVE = (
    # visor, line 1: signal lamp and aspect, service name, clock
    TextLine(14, 1, (
        Field(1, (Lamp(),), AttrSel("aspect", ASPECT_ATTRS), None, 0, 0),
        Field(3, (Sel("aspect", ("CLEAR  ", "CAUTION", "STOP   ", "CURVE  ")),),
              AttrSel("aspect", ASPECT_ATTRS), None, 0, 0),
        Field(16, (Txt("STEVENS EXPRESS"),), A_CYAN, None, 0, 0),
        Field(37, (Txt("TIME"),), A_GREY, None, 0, 0),
        Field(42, (Sel("time_late", (" ", "+")), Dig("time_bcd", 3, -1), Txt(":"),
                   Dig("time_bcd", 2, -1), Dig("time_bcd", 1, -1), Txt("."),
                   Dig("time_bcd", 0, -1)), AttrSel("time_late", (A_WHITE, A_RED)), None, 0, 0),
    )),
    # visor, line 2: next stop, score (arcade style: leading zeros kept)
    TextLine(42, 1, (
        Field(1, (Txt("NEXT"),), A_GREY, None, 0, 0),
        Field(6, (Sel("leg", ("STEVENS  ", "WEEHAWKEN")),), A_WHITE, None, 0, 0),
        Field(36, (Txt("SCORE"),), A_GREY, None, 0, 0),
        Field(42, tuple(Dig("score_bcd", n, -1) for n in (5, 4, 3, 2, 1, 0)),
              A_GOLD, None, 0, 0),
    )),
    # shelf, line 1: notch brackets
    TextLine(506, 1, (
        Field(1, (Txt("POWER"),), A_GREY, None, 0, 0),
        Field(7, tuple(Notch("p_notch", i) for i in range(6)), A_GREEN, None, 0, 0),
        Field(14, (Txt("P"), Dig("p_notch", 0, -1)), A_GREEN, None, 0, 0),
        Field(19, (Txt("BRAKE"),), A_GREY, None, 0, 0),
        Field(25, tuple(Notch("b_notch", i) for i in range(8)), A_RED, None, 0, 0),
        Field(34, (Txt("B"), Dig("b_notch", 0, -1)), A_RED, None, 0, 0),
        Field(38, (Txt("EB"),), A_RED, En("eb_dump", 1), 1, 0),
        Field(41, (Txt("LIMIT"),), A_GREY, None, 0, 0),
        Field(47, (Dig("limit_bcd", 2, 2), Dig("limit_bcd", 1, 2), Dig("limit_bcd", 0, -1)), A_YELLOW, None, 0, 0),
    )),
    # shelf, line 2 (4x): distance and speed
    TextLine(524, 2, (
        Field(1, (Dig("dist_bcd", 3, 3), Dig("dist_bcd", 2, 3), Dig("dist_bcd", 1, 3),
                  Dig("dist_bcd", 0, -1), Txt("M")), A_WHITE, None, 0, 0),
        Field(13, (Dig("speed_bcd", 2, 2), Dig("speed_bcd", 1, 2), Dig("speed_bcd", 0, -1)),
              AttrSel("overspeed", (A_WHITE, A_RED)), None, 0, 0),
        Field(17, (Txt("KM/H"),), A_GREY, None, 0, 0),
    )),
    # shelf, line 3: bank gap tags, next to their banks (C8)
    TextLine(562, 1, (
        Field(1, (Txt("NOTCH GAP [ ! ]"),), A_ORANGE, En("gap_mask", 0xFC00), 1, 0),
        Field(18, (Txt("NOTCH GAP [ ! ]"),), A_ORANGE, En("gap_mask", 0x03FC), 1, 0),
        Field(34, (Txt("EMG ARMED [ ! ]"),), A_RED, En("eb_armed", 1), 0, 0),
    )),
    # shelf, line 4: status tags
    TextLine(580, 1, (
        Field(1, (Txt("POWER CUT!"),), A_ORANGE, En("power_cut", 1), 0, 0),
        Field(19, (Txt("ATS"),), A_RED, En("ats", 1), 1, 0),
        Field(35, (Txt("OVERSPEED!"),), A_RED, En("overspeed", 1), 1, 0),
    )),
)

# ---- banners: one line, 4x, centred, with the down-right shadow
BANNER_Y0 = 128
BANNER_SCALE = 2                # log2: 4x
Banner = namedtuple("Banner", "text attr blink")
BANNERS = (                     # indexed by banner_t; BN_NONE draws nothing
    None,
    Banner("CONTROLLER READY!", A_GOLD, 0),
    Banner("READY... GO!", A_YELLOW, 0),
    Banner("BRAKE ZONE!", A_YELLOW, 0),
    Banner("PERFECT STOP!", A_GOLD, 0),
    Banner("GREAT STOP!", A_CYAN, 0),
    Banner("LATE STOP", A_ORANGE, 0),
    Banner("SHORT STOP", A_ORANGE, 0),
    Banner("OVERRUN!", A_RED, 0),
    Banner("ON TIME PASS!", A_GOLD, 0),             # R152 (the buffer's slot; R145)
    Banner("EMERGENCY BRAKE!", A_RED, 1),
    Banner("ATS BRAKE!", A_RED, 1),
    Banner("TIME OVER", A_RED, 0),
    Banner("STATION AHEAD", A_YELLOW, 0),
    Banner("OFF SCHEDULE", A_ORANGE, 0),            # R152: a pass not within 1.0 s
)

# ---- the controller check screen (M_CALIB; direction §4, ruling R20)
#   Rcp(bit, want): switch `bit`'s receptor, '!' when up and '.' when down; green
#   when it matches the departure posture `want`, red and blinking when it does not.
# Derived values a field may name besides view fields (computed in frame setup):
#   thr_ok = sw(15..10) all down; brk_ok = sw(9..0) all up; all_ok = both.
Rcp = namedtuple("Rcp", "bit want")
COL_TERM = 0x013                # terminal background
CALIB_BORDER = 4                # px; cyan, gold while all_ok on the blink phase
CALIB_THROTTLE_Y0 = 176
CALIB_BRAKE_Y0 = 208
CALIB_RECEPTOR_Y0 = 288         # the 4x receptor row
CALIB_STATUS_Y0 = 384
CALIB_START_Y0 = 416

HUD_CALIB = (
    TextLine(24, 1, (Field(9, (Txt("DENSHA 99  HARDWARE DIAGNOSTICS"),), A_CYAN, None, 0, 0),)),
    TextLine(48, 1, (Field(8, (Txt("-- CONTROLLER CALIBRATION CHECK --"),), A_WHITE, None, 0, 0),)),
    TextLine(88, 1, (Field(3, (Txt("SET THE CONSOLE FOR DEPARTURE:"),), A_GREY, None, 0, 0),)),
    TextLine(CALIB_THROTTLE_Y0, 1, (
        Field(3, (Txt("THROTTLE"),), A_WHITE, None, 0, 0),
        Field(13, (Txt("SW15-10"),), A_GREY, None, 0, 0),
        Field(22, (Txt("["),), A_GREY, None, 0, 0),
        Field(23, tuple(Rcp(b, 0) for b in range(15, 9, -1)), A_WHITE, None, 0, 0),
        Field(29, (Txt("]"),), A_GREY, None, 0, 0),
        Field(35, (Sel("thr_ok", ("[ NG ]", "[ OK ]")),), AttrSel("thr_ok", (A_RED, A_GREEN)),
              None, 0, 0),
        Field(42, (Txt("NEUTRAL"),), A_GREY, None, 0, 0),
    )),
    TextLine(CALIB_BRAKE_Y0, 1, (
        Field(3, (Txt("BRAKES"),), A_WHITE, None, 0, 0),
        Field(13, (Txt("SW9-0"),), A_GREY, None, 0, 0),
        Field(22, (Txt("["),), A_GREY, None, 0, 0),
        Field(23, tuple(Rcp(b, 1 if b else 0) for b in range(9, -1, -1)), A_WHITE, None, 0, 0),
        Field(33, (Txt("]"),), A_GREY, None, 0, 0),
        Field(35, (Sel("brk_ok", ("[ NG ]", "[ OK ]")),), AttrSel("brk_ok", (A_RED, A_GREEN)),
              None, 0, 0),
        Field(42, (Txt("PARKED"),), A_GREY, None, 0, 0),
    )),
    TextLine(256, 1, (Field(3, (Txt("CONSOLE RECEPTORS"),), A_GREY, None, 0, 0),)),
    TextLine(CALIB_RECEPTOR_Y0, 2, (
        Field(2, tuple(Rcp(b, 0) for b in range(15, 9, -1)), A_WHITE, None, 0, 1),
        Field(9, tuple(Rcp(b, 1) for b in range(9, 1, -1)), A_WHITE, None, 0, 1),
        Field(18, (Rcp(1, 1), Rcp(0, 0)), A_WHITE, None, 0, 1),       # R138
    )),
    TextLine(328, 1, (
        Field(4, (Txt("THROTTLE (P0)"),), A_GREY, None, 0, 0),
        Field(18, (Txt("AIR BRAKES (B8)"),), A_GREY, None, 0, 0),
        Field(35, (Txt("CORNER EB"),), A_GREY, None, 0, 0),
    )),
    TextLine(CALIB_STATUS_Y0, 1, (
        Field(7, (Sel("all_ok", (">> SET THE SWITCHES SHOWN IN RED <<",
                                 ">>  BOTH BANKS VERIFIED - READY  <<")),),
              AttrSel("all_ok", (A_ORANGE, A_GREEN)), None, 0, 0),
    )),
    TextLine(CALIB_START_Y0, 1, (
        Field(11, (Txt("PRESS [START] (BTNC) TO PLAY"),), A_GOLD, En("all_ok", 1), 1, 0),
    )),
)
