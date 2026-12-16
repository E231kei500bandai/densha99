"""Hand-written View fixtures for the Stage 0 shots. No physics runs in Stage 0;
each View is what game_fsm would have built for that moment."""
from . import consts as C
from . import hw
from .view import View, Mode, Aspect, Banner

# 85 km/h in UV (2^-16 mm per frame), 26 bits
VEL_85 = hw.mul(85, C.UV_PER_KMH, 26, name="vel_85")

# P5 = SW10..14 up (R138); B0; EB pair down
SW_P5_B0 = 0b0111_1100_0000_0000

CRUISING = View(
    mode=Mode.M_RUN,
    frame_ctr=0x2C,
    pos_mm=500_000,               # 500 m: mid-leg, on curve 0 (R140), no station within 700 m
    leg=0,
    speed_bcd=0x085,
    dist_bcd=0x0860,              # 860 m to the CASTLE POINT pass point (R152)
    sw=SW_P5_B0,
    p_notch=5,
    b_notch=0,
    aspect=Aspect.A_CURVE,
    limit_bcd=0x95,
    time_bcd=0x1324,              # 1:32.4
    score_bcd=0x001250,
    banner=Banner.BN_NONE,
    wipe=600,
)


def motion_frames(base=CRUISING, vel=VEL_85, n=4, step=1):
    """n frames, `step` frames apart: pos_q advances by vel per frame
    (architecture §3), pos_mm = pos_q >> 16, frame_ctr counts."""
    pos_q = hw.u(base.pos_mm << 16, 40, "pos_q")
    out = []
    for k in range(n):
        out.append(base.replace(pos_mm=pos_q >> 16,
                                frame_ctr=hw.u((base.frame_ctr + k * step) & 0xFF, 8)))
        for _ in range(step):
            pos_q = hw.add(pos_q, vel, 40, name="pos_q")
    return out


# B3 = SW9..7 up; P0; EB pair down
SW_P0_B3 = 0b0000_0011_1000_0000

STATION_STOP = View(
    mode=Mode.M_APPROACH,
    frame_ctr=0x51,
    pos_mm=C.ROUTE[2].stop_line - 8_000,     # 8 m short of the STEVENS stop line
    leg=0,
    speed_bcd=0x012,
    dist_bcd=0x0008,
    err_bcd=0x999,                            # 800 cm short saturates at 999
    sw=SW_P0_B3,
    p_notch=0,
    b_notch=3,
    aspect=Aspect.A_YELLOW,
    limit_bcd=0x45,
    time_bcd=0x2471,                          # 2:47.1
    score_bcd=0x001250,
    banner=Banner.BN_BRAKE_ZONE,
    wipe=600,
)


PERFECT_STOP = View(
    mode=Mode.M_SCORE,
    frame_ctr=0x90,
    pos_mm=C.ROUTE[2].stop_line - 5,          # 5 mm short: the TV reads 0 cm (R146)
    leg=0,
    speed_bcd=0x000,
    dist_bcd=0x0000,
    err_bcd=0x000,
    err_over=0,
    dock=1,
    sw=0b0000_0011_1100_0000,                 # B4 held
    p_notch=0,
    b_notch=4,
    aspect=Aspect.A_RED,                      # R142: red while standing
    limit_bcd=0x120,
    time_bcd=0x2534,
    score_bcd=0x002250,
    banner=Banner.BN_PERFECT,
    wipe=600,
)


# throttle bank correct (all down), brake bank one switch short: SW5 still down
CALIBRATION = View(
    mode=Mode.M_CALIB,
    frame_ctr=0x04,                           # blink phase on: the wrong receptor shows red
    sw=0b0000_0011_1101_1110,                 # R138: SW1 up, SW0 down
    p_notch=0,
    b_notch=7,
    eb_armed=1,
    eb_dump=0,
    banner=Banner.BN_NONE,
    wipe=0,
)

# the required shots, by file stem
SHOTS = {
    "sim_cruising": CRUISING,
    "sim_station_stop": STATION_STOP,
    "sim_perfect_stop": PERFECT_STOP,
    "sim_calibration": CALIBRATION,
}
