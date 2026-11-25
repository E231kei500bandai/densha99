"""Densha 99 twin: train_physics and bin2bcd, one frame per step (architecture §3, R47).

Drafted with generative AI (Claude Opus, Stage 2 coder session).

Hardware path: integer only, every register width-checked through hw.*.
The step, in the order train_physics.vhd does it:
  S1  brake = EB_UV if (eb_dump or ats) else BRAKE_UV(b)
      trac  = POWER_UV(p) if p > 0, b = 0, no eb/ats and vel < CUT_UV(p) + DRAG_UV, else 0
              (R49: under power vel never falls below CUT_UV(p), so the readout holds)
      dec   = DRAG_UV + brake          (drag every frame; the clamp absorbs it at rest)
      power_cut = p > 0 and (b > 0 or eb_dump or ats)
  S2  vel'  = max(0, vel + trac - dec); 0 on pos_clr or run_en = 0
  S3  pos_q' = min(pos_q + vel', 2^40 - 1); 0 on pos_clr; held when run_en = 0
  S4  prod  = vel' * KMH_FROM_UV_K     (40 bits, exact)
  S5  speed_bcd = bcd(prod >> 32)      (double-dabble, 8 bits in, 3 digits out)
"""
from collections import namedtuple

from . import consts as C
from . import hw

VEL_BITS = 26
POS_BITS = 40
P_BITS = 3
B_BITS = 4
RATE_BITS = 16                  # table constants, architecture §3
DEC_BITS = 17                   # drag + brake <= 27 771
ACC_BITS = 27                   # vel + trac
DIFF_BITS = 28                  # signed (vel + trac) - dec
PROD_BITS = 40                  # vel * KMH_FROM_UV_K
KMH_BITS = 8
BCD_DIGITS = 3
# cycles from step to done in train_physics.vhd: 5 states, then bin2bcd (KMH_BITS + 1),
# then the result register; the budget is 256 (architecture §2)
STEP_CYCLES = 5 + KMH_BITS + 1 + 1

CUT_UV = tuple(c * C.UV_PER_KMH for c in C.POWER_CUTOUT_KMH)
# traction applies while vel < TRAC_LIM_UV(p) (ruling R49); P0 never applies it
TRAC_LIM_UV = (0,) + tuple(CUT_UV[p] + C.DRAG_UV for p in range(1, 7))
# highest reachable speed: one notch step taken from just under its traction limit
VEL_MAX = max(TRAC_LIM_UV[p] - 1 + C.POWER_UV[p] - C.DRAG_UV for p in range(1, 7))
POS_MAX = (1 << POS_BITS) - 1

State = namedtuple("State", "vel pos_q power_cut speed_bcd")
ZERO = State(0, 0, 0, 0)


def bcd(n, bin_bits, digits):
    """bin2bcd.vhd: shift-and-add-3, one input bit per iteration, MSB first."""
    hw.u(n, bin_bits, "bcd.in")
    width = 4 * digits
    sh = 0
    for i in range(bin_bits - 1, -1, -1):
        for d in range(digits):
            if (sh >> (4 * d)) & 0xF >= 5:
                sh = hw.u(sh + (3 << (4 * d)), width, "bcd.adj")
        sh = ((sh << 1) | ((n >> i) & 1)) & ((1 << width) - 1)
    return sh


def kmh(vel):
    prod = hw.mul(hw.u(vel, VEL_BITS, "vel"), C.KMH_FROM_UV_K, PROD_BITS, name="prod")
    return hw.u(prod >> C.KMH_FROM_UV_S, KMH_BITS, "kmh")


def step(st, p, b, eb_dump=0, ats=0, run_en=1, pos_clr=0):
    vel = hw.u(st.vel, VEL_BITS, "vel")
    pos_q = hw.u(st.pos_q, POS_BITS, "pos_q")
    p = hw.u(p, P_BITS, "p_notch")
    b = hw.u(b, B_BITS, "b_notch")
    brake_rom = hw.rom(C.BRAKE_UV, b, "BRAKE_UV")
    power_rom = hw.rom(C.POWER_UV, p, "POWER_UV")
    lim = hw.rom(TRAC_LIM_UV, p, "TRAC_LIM_UV")
    emerg = 1 if (eb_dump or ats) else 0
    # S1
    brake = C.EB_UV if emerg else brake_rom
    trac = power_rom if (p > 0 and b == 0 and not emerg and vel < lim) else 0
    trac = hw.u(trac, RATE_BITS, "trac")
    dec = hw.add(C.DRAG_UV, hw.u(brake, RATE_BITS, "brake"), DEC_BITS, name="dec")
    power_cut = 1 if (p > 0 and (b > 0 or emerg)) else 0
    # S2
    acc = hw.add(vel, trac, ACC_BITS, name="acc")
    diff = hw.sub(acc, dec, DIFF_BITS, signed=True, name="diff")
    if pos_clr or not run_en or diff < 0:
        vel_n = 0
    else:
        vel_n = hw.u(diff, VEL_BITS, "vel'")
    # S3
    if pos_clr:
        pos_n = 0
    elif not run_en:
        pos_n = pos_q
    else:
        s = hw.add(pos_q, vel_n, POS_BITS + 1, name="pos_sum")
        pos_n = POS_MAX if s > POS_MAX else s
    # S4, S5
    speed = bcd(kmh(vel_n), KMH_BITS, BCD_DIGITS)
    return State(vel_n, pos_n, power_cut, speed)
