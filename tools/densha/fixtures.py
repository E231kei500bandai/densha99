"""Hand-written View fixtures for the Stage 0 shots. No physics runs in Stage 0;
each View is what game_fsm would have built for that moment."""
from . import consts as C
from . import hw
from .view import View, Mode, Aspect, Banner

# 85 km/h in UV (2^-16 mm per frame), 26 bits
VEL_85 = hw.mul(85, C.UV_PER_KMH, 26, name="vel_85")

# P5 = SW15..11 up; B0; EB pair down
SW_P5_B0 = 0b1111_1000_0000_0000

CRUISING = View(
    mode=Mode.M_RUN,
    frame_ctr=0x2C,
    pos_mm=500_000,               # 500 m: mid-leg, nothing on the route within 700 m
    leg=0,
    speed_bcd=0x085,
    dist_bcd=0x1900,              # 1 900 m to the STEVENS stop line
    sw=SW_P5_B0,
    p_notch=5,
    b_notch=0,
    aspect=Aspect.A_GREEN,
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
