"""Densha 99 twin: game_fsm, the rules step run once per frame after physics
(architecture §6 game_fsm, ruling R53).

Drafted with generative AI (Claude Opus, Stage 3 coder session).

Hardware path: integer only, every register width-checked through hw.*.
One call of step() is one `step` pulse of src/game_fsm.vhd, in its stage order:
  G1 geometry  dist = STOP(leg) - pos_mm (signed 25), e = -dist, |e|
  G2 clock     running modes (old mode M_RUN / M_APPROACH): acc += FRAME_CYCLES;
               if acc >= TENTH_CYCLES: acc -= TENTH_CYCLES and the clock ticks once
  G3 burst     old mode M_DEPART / M_SCORE: up to TICKS_PER_STEP pending ticks,
               one per cycle (credit: toward early; debit: toward late)
  G4 rules     modes, ATS, stand, scoring, flags (one cycle)
  G5 view      dist of the (new) leg, the two reciprocal multiplies
  G6 bcd       three bin2bcd in parallel (dist m, err cm, score)
  G7 out       vw, snd, run_en, pos_clr, ats_brake, strobe_en registered; done
The clock is sign-magnitude: `late` and a BCD magnitude M:SS.T (16 bits). A tick
"toward late" (the running clock, a debit) counts the magnitude down while early and
up while late; at 0:00.0 it becomes late 0:00.1. A credit is the inverse.
"""
from collections import namedtuple

from . import consts as C
from . import hw
from . import physics as P
from .view import View, Mode, Aspect, Banner, Jingle

# ------------------------------------------------------------------ widths
DIST_BITS = 25                  # signed mm, architecture §3
ABS_BITS = 24
ACC_BITS = 23                   # phase accumulator, < TENTH_CYCLES + FRAME_CYCLES
CLK_BITS = 16                   # BCD M SS T
PEND_BITS = 12                  # signed pending ticks
SCORE_BITS = 20
MT_MAX = 255                    # mtimer, 8 bits
STAND_MAX = 63                  # stand, 6 bits
STILL_MAX = 1023                # still, 10 bits
FX_FRAMES = 60                  # the crash flash and shake: the first 60 frames of M_RESULT
DISTM_BITS = 12                 # metres to go fed to bin2bcd (<= 2 550)
CM_BITS = 8                     # centimetres fed to bin2bcd (<= 200)
DISTM_PROD_BITS = 46            # 22-bit dist x 24-bit DIV1000_K
CM_PROD_BITS = 35               # 12-bit |e| x 24-bit DIV10_K (R146: cm rounded down)
BCD_CYCLES = SCORE_BITS + 1     # the longest of the three conversions
FIXED_CYCLES = 6                # step to the bcd start: latch, geometry, burst exit, rules, view, multiply
OUT_CYCLES = 1

# ------------------------------------------------------------ route table
STOPS = tuple(pf.stop_line for pf in C.ROUTE[1:] if pf.stopping)
LAST_LEG = len(STOPS) - 1
POSTURE = 0x03FE                # SW15..10 down, SW9..1 up, SW0 down (R138)
OPEN = 2 * C.WIPE_CENTRE        # wipe fully open
GAP_THR = 0xFC00
GAP_BRK = 0x03FC
BTNU_BIT = 17

PERFECT, GREAT, LATE, SHORT, OVERRUN = range(5)
TIER_OK = (PERFECT, GREAT, LATE)


def tenths_bcd(t):
    """Tenths of a second to BCD M:SS.T by repeated subtraction (no divide)."""
    hw.u(t, 13, "tenths")
    m = s1 = s0 = 0
    while t >= 600:
        t -= 600
        m += 1
    while t >= 100:
        t -= 100
        s1 += 1
    while t >= 10:
        t -= 10
        s0 += 1
    return hw.u((m << 12) | (s1 << 8) | (s0 << 4) | t, CLK_BITS, "bcd time")


LATE_MAX_BCD = tenths_bcd(C.LATE_MAX_TENTHS)
PASS_REST = tuple(l - p for l, p in zip(C.LEG_TENTHS, C.PASS_TENTHS))   # R152: credited at the pass
ONTIME_BCD = tenths_bcd(C.ONTIME_TENTHS)
LIMIT_BCD = (0x120, 0x95, 0x45)  # by limit index; checked against LIMIT_*_KMH in the tests
LI_BITS = 2


# ------------------------------------------------------------ BCD clock
def _digits(v):
    return [(v >> 12) & 0xF, (v >> 8) & 0xF, (v >> 4) & 0xF, v & 0xF]


def _pack(d):
    return (d[0] << 12) | (d[1] << 8) | (d[2] << 4) | d[3]


RADIX = (10, 6, 10, 10)         # M, S tens, S units, T


def bcd_inc(v):
    """+0.1 s on M:SS.T. 9:59.9 + 0.1 cannot happen (bounds asserted): raises."""
    d = _digits(hw.u(v, CLK_BITS, "clk"))
    for i in (3, 2, 1, 0):
        if d[i] + 1 < RADIX[i]:
            d[i] += 1
            return _pack(d)
        d[i] = 0
    raise hw.WidthError("clock magnitude past 9:59.9")


def bcd_dec(v):
    """-0.1 s on M:SS.T; the caller never decrements 0:00.0."""
    d = _digits(hw.u(v, CLK_BITS, "clk"))
    if v == 0:
        raise hw.WidthError("clock magnitude below 0:00.0")
    for i in (3, 2, 1, 0):
        if d[i] > 0:
            d[i] -= 1
            return _pack(d)
        d[i] = RADIX[i] - 1
    raise hw.WidthError("unreachable")


def tick_late(late, mag):
    """One tenth toward late (running clock, debit)."""
    if late:
        return 1, bcd_inc(mag)
    if mag == 0:
        return 1, 1
    return 0, bcd_dec(mag)


def tick_early(late, mag):
    """One tenth toward early (credit)."""
    if not late:
        return 0, bcd_inc(mag)
    m = bcd_dec(mag)
    return (1 if m else 0), m


# ------------------------------------------------------------------ state
Inp = namedtuple("Inp", "sw btnc btnu p b armed dump gap vel pos speed_bcd power_cut frame_ctr")
St = namedtuple("St", "mode leg wipe mtimer stand still mov acc late clk pend arr arr_late score ats ovl "
                      "tier clean horn crash tover rank btnc_q btnu_q p_prev b_prev gap_prev "
                      "ok_prev jingle passed pass_ok pass_t fast")
Ctl = namedtuple("Ctl", "run_en pos_clr ats_brake strobe_en")
Snd = namedtuple("Snd", "horn emg_hiss overspeed power_cut gap_blip ok_chirp jingle jingle_go")
Out = namedtuple("Out", "ctl view snd cycles")

RESET = St(mode=Mode.M_CALIB, leg=0, wipe=0, mtimer=0, stand=0, still=0, mov=0, acc=0, late=0,
           clk=0, pend=0, arr=0, arr_late=0, score=0, ats=0, ovl=0, tier=0, clean=0, horn=0, crash=0, tover=0,
           rank=0, btnc_q=1, btnu_q=0, p_prev=0, b_prev=0, gap_prev=0, ok_prev=0,
           jingle=Jingle.J_NONE, passed=0, pass_ok=0, pass_t=C.PASS_BANNER_FRAMES, fast=0)
CTL_RESET = Ctl(0, 1, 0, 0)
SND_ZERO = Snd(0, 0, 0, 0, 0, 0, Jingle.J_NONE, 0)
RUNNING = (Mode.M_RUN, Mode.M_APPROACH)
STROBING = (Mode.M_DEPART, Mode.M_RUN, Mode.M_APPROACH)


def check_inp(i):
    hw.u(i.sw, 16, "sw")
    for n in ("btnc", "btnu", "armed", "dump", "power_cut"):
        hw.u(getattr(i, n), 1, n)
    hw.u(i.p, 3, "p")
    hw.u(i.b, 4, "b")
    hw.u(i.gap, 16, "gap")
    hw.u(i.vel, P.VEL_BITS, "vel")
    hw.u(i.pos, 24, "pos_mm")
    hw.u(i.speed_bcd, 12, "speed_bcd")
    hw.u(i.frame_ctr, 8, "frame_ctr")


def geometry(leg, pos):
    """(dist, e, |e|) for the leg's stop line."""
    stop = hw.rom(STOPS, leg, "STOPS")
    dist = hw.sub(stop, pos, DIST_BITS, signed=True, name="dist")
    e = hw.s(-dist, DIST_BITS, "e")
    return dist, e, hw.u(e if e >= 0 else -e, ABS_BITS, "|e|")


def tier_of(e):
    if e <= -(C.TIER_GREAT_MM + 1):
        return SHORT
    if e <= -(C.TIER_PERFECT_MM + 1):
        return GREAT
    if e <= C.TIER_PERFECT_MM:
        return PERFECT
    if e <= C.TIER_GREAT_MM:                       # R146: GREAT either side
        return GREAT
    if e <= C.TIER_LATE_MM:
        return LATE
    return OVERRUN


def rank_of(score, crash, tover):
    if crash or tover:
        return 4
    r = 4
    for i in (3, 2, 1, 0):          # parallel compares; the highest band reached wins
        if score >= C.RANK_PTS[i]:
            r = i
    return r


def _yellow(dist):
    return 1 if dist <= C.YELLOW_AT_MM else 0


def on_curve(pos):
    """The front of the train on one of the route's curves (eight compares)."""
    return 1 if any(a <= pos < b for a, b in C.CURVES) else 0


def curve_warn(pos):
    """R140 (4): from CURVE_WARN_MM before a curve to its end."""
    return 1 if any(a - C.CURVE_WARN_MM <= pos < b for a, b in C.CURVES) else 0


def limit_index(appr, pos):
    """R140: 2 in the brake zone (M_APPROACH), else 1 on a curve, else 0 (straight)."""
    return 2 if appr else (1 if on_curve(pos) else 0)


def eco_bonus(fast):
    """R155: ECO_PTS less 10 a tenth run above 100 km/h (x 10 = x 8 + x 2); the
    counter saturates at ECO_MAX_TENTHS, where this is 0."""
    hw.u(fast, 9, "fast")
    return C.ECO_PTS - ((fast << 3) + (fast << 1))


# ------------------------------------------------------------------- step
def step(s, i):
    """One rules step: (new state, Out)."""
    check_inp(i)
    cycles = FIXED_CYCLES
    m = s.mode
    # G1
    dist, e, ae = geometry(s.leg, i.pos)
    # G2: the running clock
    acc, late, clk, fast = s.acc, s.late, s.clk, s.fast
    if m in RUNNING:
        acc = hw.add(acc, C.FRAME_CYCLES, ACC_BITS, name="acc")
        if acc >= C.TENTH_CYCLES:
            acc = hw.u(acc - C.TENTH_CYCLES, ACC_BITS, "acc")
            late, clk = tick_late(late, clk)
            if i.vel >= C.ECO_UV and fast < C.ECO_MAX_TENTHS:     # R155: a tenth run fast
                fast += 1
    # G3: pending credit / debit, one per cycle
    pend = hw.s(s.pend, PEND_BITS, "pend")
    if m in (Mode.M_DEPART, Mode.M_SCORE) or m in RUNNING:     # R152: the pass credit rolls in running
        n = 0
        while pend != 0 and n < C.TICKS_PER_STEP:
            if pend > 0:
                late, clk = tick_early(late, clk)
                pend -= 1
            else:
                late, clk = tick_late(late, clk)
                pend += 1
            n += 1
        cycles += n
    # G4: rules
    btnc_rise = i.btnc and not s.btnc_q
    btnu_rise = i.btnu and not s.btnu_q
    moving = i.vel != 0
    thr_ok = 1 if (i.sw >> 10) & 0x3F == 0 else 0
    brk_ok = 1 if i.sw & 0x3FF == POSTURE & 0x3FF else 0
    ok_now = (thr_ok << 1) | brk_ok
    ats_old = s.ats | s.ovl                           # the brake physics applied this frame
    brake_on = 1 if (i.b > 0 or i.dump or ats_old) else 0
    li = limit_index(m == Mode.M_APPROACH, i.pos)       # R140: the track's limit, 45 in the zone
    ovr = 1 if i.vel >= C.OVERSPEED_UV[li] else 0
    ats_hi = 1 if i.vel >= C.ATS_UV[li] else 0
    ovr45 = 1 if i.vel >= C.OVERSPEED_UV[2] else 0

    mode, leg, wipe, stand, still = m, s.leg, s.wipe, s.stand, s.still
    arr, arr_late, score = s.arr, s.arr_late, hw.u(s.score, SCORE_BITS, "score")
    ats, ovl, tier, clean, horn = s.ats, s.ovl, s.tier, s.clean, s.horn
    crash, tover, rank, jingle = s.crash, s.tover, s.rank, s.jingle
    passed, pass_ok = s.passed, s.pass_ok
    pass_t = min(s.pass_t + 1, C.PASS_BANNER_FRAMES)
    go = 0
    chirp = 0

    def add(pts):
        return hw.u(score + pts, SCORE_BITS, "score")

    def to_result(why_crash, why_tover):
        return Mode.M_RESULT, why_crash, why_tover, rank_of(score, why_crash, why_tover)

    if m == Mode.M_CALIB:
        chirp = 1 if ok_now & ~s.ok_prev & 3 else 0
        if i.sw == POSTURE and btnc_rise:
            mode, leg, wipe, stand, still = Mode.M_DEPART, 0, 0, 0, 0
            acc, late, clk = 0, 0, 0
            pend = C.PASS_TENTHS[0]                     # R152: the time to the pass
            arr, arr_late, score = 0, 0, 0
            passed = pass_ok = 0
            pass_t = C.PASS_BANNER_FRAMES
            fast = 0
            ats = ovl = tier = horn = crash = tover = rank = 0
            clean = 1
            jingle, go = Jingle.J_DEPART, 1
    elif m == Mode.M_DEPART:
        wipe = min(wipe + C.WIPE_STEP, OPEN)
        if s.mtimer == C.DEPART_FRAMES - 1:
            mode = Mode.M_RUN
    elif m in RUNNING:
        trip = 0
        if m == Mode.M_RUN:
            stand = still = 0
            if dist <= C.BRAKE_ZONE_MM:
                mode = Mode.M_APPROACH
                trip = ovr45                            # entering the zone above 45
            else:
                trip = ats_hi
        else:
            trip = ats_hi
        # ATS: release when no longer overspeed, else trip once
        if ats:
            if not ovr:
                ats = 0
        elif trip:
            ats = 1
            score = hw.u(score - C.PTS_ATS, SCORE_BITS, "score") if score >= C.PTS_ATS else 0
            clean = 0
        # horn at the whistle signs
        if btnu_rise:
            for k, w in enumerate(C.WHISTLE):
                if w <= i.pos < w + C.HORN_WINDOW_MM and not (horn >> k) & 1:
                    horn |= 1 << k
                    score = add(C.PTS_HORN)
        # R152: the timed pass, judged on the frame the front passes the platform's end
        if not passed and i.pos >= hw.rom(C.PASS_AT, s.leg, "PASS_AT"):
            passed, pass_t = 1, 0
            pass_ok = 1 if clk <= C.PASS_TOL_BCD else 0
            if pass_ok:
                score = add(C.PTS_PASS)
            pend = hw.s(pend + hw.rom(PASS_REST, s.leg, "PASS_REST"), PEND_BITS, "pend")
        # a clean leg: no gap formed while its bank's notch rose, no EB dump while moving
        if (i.gap & GAP_THR and i.p > s.p_prev) or (i.gap & GAP_BRK and i.b > s.b_prev):
            clean = 0
        if i.dump and moving:
            clean = 0
        if m == Mode.M_APPROACH:
            # the arrival: each time the train comes to a stand, brake or not (R56)
            if not moving and (s.mov or s.mtimer == 0):
                arr, arr_late = clk, late
            if moving or not brake_on:
                stand = 0
            else:
                stand = min(stand + 1, STAND_MAX)
            still = 0 if moving else min(still + 1, STILL_MAX)
        if e >= C.BUFFER_MM and m == Mode.M_APPROACH and not ovl:
            ovl, clean = 1, 0                           # R145: past the platform's end, any station
        if mode == Mode.M_APPROACH and (stand == C.STAND_FRAMES or still == C.STAND_MAX_FRAMES):
            t = tier_of(e)
            ok = t in TIER_OK
            score = add(C.TIER_PTS[t])
            if ok and not arr_late:
                score = add(eco_bonus(fast))                # R155: steady and on time
            if ok and clean:
                score = add(C.PTS_SMOOTH)
            pend = C.TIER_TENTHS[t]
            mode, tier, ats, ovl, stand, still = Mode.M_SCORE, t, 0, 0, 0, 0
            jingle, go = (Jingle.J_VICTORY if ok else Jingle.J_FAIL), 1
        elif mode in RUNNING and late and clk >= LATE_MAX_BCD:
            mode, crash, tover, rank = to_result(0, 1)
            ats = ovl = 0
            jingle, go = Jingle.J_FAIL, 1
    elif m == Mode.M_SCORE:
        if s.mtimer >= C.SCORE_HOLD - 1 and pend == 0:
            if s.leg == LAST_LEG:                       # a finished course is never TIME OVER
                mode, crash, tover, rank = to_result(0, 0)
            elif late and clk >= LATE_MAX_BCD:
                mode, crash, tover, rank = to_result(0, 1)
                jingle, go = Jingle.J_FAIL, 1
            else:
                mode, leg = Mode.M_DEPART, s.leg + 1
                if not late:
                    clk = 0                             # an early train waits (R53)
                pend = hw.rom(C.PASS_TENTHS, leg, "PASS_TENTHS")      # R152
                passed = pass_ok = fast = 0
                clean = 1
                jingle, go = Jingle.J_DEPART, 1
    elif m == Mode.M_RESULT:
        if s.mtimer >= C.RESULT_HOLD - 1 and btnc_rise:
            mode, leg, wipe = Mode.M_CALIB, 0, 0
    else:
        raise ValueError("mode")

    gap_blip = 1 if (m in STROBING and i.gap & ~s.gap_prev & 0xFFFF) else 0
    mtimer = 0 if mode != m else min(s.mtimer + 1, MT_MAX)
    ns = St(mode=mode, leg=leg, wipe=hw.u(wipe, 10, "wipe"), mtimer=mtimer,
            stand=hw.u(stand, 6, "stand"), still=hw.u(still, 10, "still"), mov=1 if moving else 0,
            acc=hw.u(acc, ACC_BITS, "acc"), late=late,
            clk=hw.u(clk, CLK_BITS, "clk"), pend=hw.s(pend, PEND_BITS, "pend"),
            arr=arr, arr_late=arr_late, score=hw.u(score, SCORE_BITS, "score"), ats=ats,
            ovl=ovl, tier=tier, clean=clean, horn=horn, crash=crash, tover=tover, rank=rank,
            btnc_q=i.btnc, btnu_q=i.btnu, p_prev=i.p, b_prev=i.b, gap_prev=i.gap,
            ok_prev=ok_now, jingle=jingle, passed=passed, pass_ok=pass_ok,
            pass_t=hw.u(pass_t, 7, "pass_t"), fast=hw.u(fast, 9, "fast"))

    # G7 controls (from the new mode)
    running = mode in RUNNING
    ats_out = 1 if (running and (ats or ovl)) else 0
    ctl = Ctl(1 if running else 0, 1 if mode == Mode.M_CALIB else 0, ats_out,
              1 if mode in STROBING else 0)

    # G5, G6: the view from the new state
    calib = mode == Mode.M_CALIB
    vdist, ve, vae = geometry(leg, i.pos)
    vyel = _yellow(vdist)
    # R152: before the pass the readout counts to the pass point
    # (only while the line says PASS: M_DEPART and M_RUN, as hud2._derived's pdue)
    pdue = not ns.passed and mode in (Mode.M_DEPART, Mode.M_RUN)
    shown = hw.rom(C.PASS_AT, leg, "PASS_AT") - i.pos if pdue else vdist
    if calib or shown <= 0:
        dist_m = 0
    else:
        prod = hw.mul(hw.u(shown, 22, "dist"), C.DIV1000_K, DISTM_PROD_BITS, name="dist*K")
        dist_m = hw.u(prod >> C.DIV1000_S, DISTM_BITS, "dist_m")
    judged = mode in (Mode.M_APPROACH, Mode.M_SCORE, Mode.M_RESULT)    # R141: kept for the result page
    dock = 1 if (judged and vae <= C.DOCK_MM) else 0
    a = vae if vae < C.DOCK_MM else C.DOCK_MM
    prod = hw.mul(hw.u(a, 12, "|e|"), C.DIV10_K, CM_PROD_BITS, name="cm*K")   # R146: rounded down
    cm = hw.u(prod >> C.DIV10_S, CM_BITS, "cm")
    if not judged:
        err_bcd = 0
    elif dock:
        err_bcd = P.bcd(cm, CM_BITS, 3)
    else:
        err_bcd = 0x999
    vli = limit_index(mode == Mode.M_APPROACH, i.pos)
    vovr = 1 if (running and i.vel >= C.OVERSPEED_UV[vli]) else 0
    if calib:
        banner = Banner.BN_CONTROLLER_READY if i.sw == POSTURE else Banner.BN_NONE
    elif mode == Mode.M_DEPART:
        banner = Banner.BN_READY_GO
    elif running:
        if ats_out:
            banner = Banner.BN_ATS
        elif i.dump:
            banner = Banner.BN_EMERGENCY
        elif ns.pass_t < C.PASS_BANNER_FRAMES:
            banner = Banner.BN_PASS_OK if ns.pass_ok else Banner.BN_PASS_MISS     # R152
        elif mode == Mode.M_APPROACH:
            banner = Banner.BN_BRAKE_ZONE
        elif vyel:
            banner = Banner.BN_STATION_AHEAD    # the caution aspect: slow to 45 for the station
        else:
            banner = Banner.BN_NONE
    elif mode == Mode.M_SCORE:
        banner = Banner(Banner.BN_PERFECT + tier)
    elif tover:
        banner = Banner.BN_TIME_OVER
    else:
        banner = Banner(Banner.BN_PERFECT + tier)
    result = mode == Mode.M_RESULT
    fx = 1 if (result and crash and mtimer < FX_FRAMES) else 0
    view = View(
        mode=mode, frame_ctr=i.frame_ctr, pos_mm=i.pos, leg=leg, speed_bcd=i.speed_bcd,
        dist_bcd=P.bcd(dist_m, DISTM_BITS, 4), err_bcd=err_bcd,
        err_over=1 if (judged and ve > 0) else 0, dock=dock, sw=i.sw,
        gap_mask=0 if calib else i.gap, p_notch=i.p, b_notch=i.b, eb_armed=i.armed,
        eb_dump=i.dump, power_cut=i.power_cut if running else 0, overspeed=vovr, ats=ats_out,
        aspect=(Aspect.A_GREEN if calib else
                Aspect.A_RED if mode in (Mode.M_DEPART, Mode.M_SCORE, Mode.M_RESULT) else   # R142: stand
                Aspect.A_YELLOW if vyel else
                Aspect.A_CURVE if curve_warn(i.pos) else Aspect.A_GREEN),
        limit_bcd=0 if calib else LIMIT_BCD[vli],
        time_bcd=0 if calib else ns.clk, time_late=0 if calib else ns.late,
        score_bcd=0 if calib else P.bcd(ns.score, SCORE_BITS, 6), banner=banner,
        wipe=0 if calib else ns.wipe, rank=rank if result else 0,
        fx_flash=fx, fx_shake=fx)
    snd = Snd(horn=i.btnu, emg_hiss=1 if (running and (i.dump or ats_out) and moving) else 0,
              overspeed=vovr, power_cut=view.power_cut, gap_blip=gap_blip, ok_chirp=chirp,
              jingle=jingle, jingle_go=go)
    cycles += BCD_CYCLES + OUT_CYCLES
    return ns, Out(ctl, view, snd, cycles)


def inp(snap, pstate, frame_ctr):
    """Inputs of one step from a console snapshot and a physics state."""
    return Inp(sw=snap.sw, btnc=snap.btnc, btnu=snap.btnu, p=snap.p, b=snap.b, armed=snap.armed,
               dump=snap.dump, gap=snap.gap, vel=pstate.vel, pos=pstate.pos_q >> 16,
               speed_bcd=pstate.speed_bcd, power_cut=pstate.power_cut, frame_ctr=frame_ctr)
