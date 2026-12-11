"""Densha 99 twin: the whole board as densha_top sees it through its pins (Stage 5a).

Drafted with generative AI (Claude Opus, Stage 5 coder session).

Absolute cycles. Cycle A is the time just after rising edge A of clk_pix (edge 0 is
the stand-in clock's first, tests/vhdl/sim_clk_wiz_0.vhd). A pin event at A is
driven after edge A and first sampled at edge A + 1.

Reset (architecture §1 rule 2, ruling R63). ok(A) = CPU_RESETN and locked as they
stand after edge A. rst_s1 at edge E is ok(E - 1), rst_s2 at E is ok(E - 2), and
rst = not rst_s2, so edge E runs the design (sees rst = '0') exactly when
ok(E - 3) = 1. A run of ok = 1 over cycles a..b is a segment: its cycle 0 is the
time after edge e0 = a + 3 (vga_timing's frame_tick), it has n = b - a + 1 edges,
and every block starts from reset. Pins held before e0 act as an event at segment
cycle -1 (sampled first at edge e0). The stand-in's locked: after a hold released
after edge r (r = -1 at power-up) it is 1 from cycle r + LOCK_EDGES; a hold set
after edge s makes it 0 from cycle s.

In a segment the game twins run exactly as tools/densha/game_drive.run(), with the
frame counter that vga_timing gives frame k (k + FCTR_OFFSET) for the view and the
blink, and the reference for each output pin:
  frame k's picture    twin view k; its first pixel in cycle k*F + FIRST_PIXEL
  VGA_VS falls         in cycle k*F + VS_FALL
  seven-segment, audio sevenseg.scan / audio.run on the view / snd stream, each
                       value in effect from edge k*F + CHAIN_LATENCY + cycles + 1
  LED[15:0]            console.leds of frame k, read at cycle k*F + LED_AT
"""
import os
from collections import namedtuple

from . import consts as C
from . import console as K
from . import game as G
from . import game_drive as GD
from . import physics as P
from .view import Mode

F = C.FRAME_CYCLES
N = C.DEBOUNCE_CYCLES
LOCK_EDGES = 100                # tests/vhdl/sim_clk_wiz_0.vhd SIM_LOCK_EDGES
RESET_EDGES = 3                 # ok seen after edge a -> cycle 0 after edge a + 3
CHAIN_LATENCY = 1 + 15          # console done, then the physics step (test_vhdl_s3_chain)
FCTR_OFFSET = 0                 # vga_timing's frame_ctr in frame k is k + FCTR_OFFSET
FIRST_PIXEL = (C.V_TOTAL - C.V_ACTIVE) * C.H_TOTAL + C.RENDER_LATENCY
VS_FALL = C.V_FP * C.H_TOTAL + C.RENDER_LATENCY
# the 3D build (Stage 5c, R136): gpu_video ends in gpu_hud, whose pixel stage runs
# HUD_FACE_LAT - HUD_BASE_LAT (src/gpu_k_hud_b_pkg.vhd) cycles past densha_render's
# base, with the syncs delayed to match; tests/test_s5c_hw.py holds the figure
HUD_TAIL = 18
FIRST_PIXEL_3D = FIRST_PIXEL + HUD_TAIL
VS_FALL_3D = VS_FALL + HUD_TAIL
LED_AT = 10                     # after the snapshot (cycle 1) and before the game's done
EB = GD.EB
BTNC, BTNU = GD.BTNC, GD.BTNU
POSTURE = G.POSTURE
GAP_BRAKE = 0x02C0              # SW9, SW7, SW6 up: B3 with SW8 skipped

Rec = namedtuple("Rec", "frame snap phys gst out led ctl_in done")
Seg = namedtuple("Seg", "e0 n events recs")


def fctr(k):
    return (k + FCTR_OFFSET) & 0xFF


def run_segment(events, frames):
    """console -> physics -> game for `frames` frames of one segment (events in segment
    cycles, the first may be at -1). Returns a list of Rec; done = the cycle in which the
    game's done pulse (and the new vw and snd) appears."""
    tracks = K.deb_tracks(events, N)
    ps, gs, ctl = P.ZERO, G.RESET, G.CTL_RESET
    recs = []
    for k in range(frames):
        snap = K.snapshot(K.debounced(tracks, k * F))
        ps = P.step(ps, snap.p, snap.b, eb_dump=snap.dump, ats=ctl.ats_brake,
                    run_en=ctl.run_en, pos_clr=ctl.pos_clr)
        f = fctr(k)
        led = K.leds(snap, ctl.strobe_en, (f >> 2) & 1)
        gs, out = G.step(gs, G.inp(snap, ps, f))
        recs.append(Rec(k, snap, ps, gs, out, led, ctl, k * F + CHAIN_LATENCY + out.cycles))
        ctl = out.ctl
    return recs


# ------------------------------------------------------------------ reset model
def ok_intervals(pins, end):
    """[(a, b)] inclusive runs of cycles after which CPU_RESETN and locked are both 1.
    pins: [(A, kind, value)] with kinds 'R' (CPU_RESETN level) and 'L' (lock hold)."""
    cpu = [(-1, 0)] + sorted((a, v) for a, k, v in pins if k == "R")
    hold = [(-1, 0)] + sorted((a, v) for a, k, v in pins if k == "L")

    def level(changes, a):
        v = changes[0][1]
        for t, x in changes:
            if t <= a:
                v = x
        return v

    # locked: 1 on [r + LOCK_EDGES, s - 1] for each hold-free run (r, s)
    lock_runs = []
    r = None
    for i, (t, v) in enumerate(hold):
        if v == 0 and r is None:
            r = t
        elif v == 1 and r is not None:
            lock_runs.append((r + LOCK_EDGES, t - 1))
            r = None
    if r is not None:
        lock_runs.append((r + LOCK_EDGES, end))
    times = sorted(set([t for t, _ in cpu] + [lo for lo, _ in lock_runs]
                       + [hi + 1 for _, hi in lock_runs] + [end + 1]))
    out = []
    start = None
    for i, t in enumerate(times):
        if t > end:
            break
        on = level(cpu, t) == 1 and any(lo <= t <= hi for lo, hi in lock_runs)
        if on and start is None:
            start = t
        if not on and start is not None:
            out.append((start, t - 1))
            start = None
    if start is not None:
        out.append((start, end))
    return out


def segment_bounds(pins, end):
    """[(e0, n)] for every segment up to cycle `end` (the last one may be cut off)."""
    return [(a + RESET_EDGES, min(b + RESET_EDGES, end) - (a + RESET_EDGES) + 1)
            for a, b in ok_intervals(pins, end) if a + RESET_EDGES <= end]


# ------------------------------------------------------------------ scripted runs
class Plan(object):
    """Absolute pin lines for tb_s5_top and the segments the twin compares."""

    def __init__(self):
        self.pins = []          # (A, kind, value): E word, R level, L level
        self.dumps = []         # (A, k, seg index, frame)
        self.segs = []          # Seg
        self.end = None

    def lines(self):
        rows = [(a, "{} {} {}".format(k, a, v)) for a, k, v in self.pins]
        rows += [(a, "D {} {}".format(a, k)) for a, k, _, _ in self.dumps]
        for s in self.segs:
            for r in s.recs:
                rows.append((s.e0 + r.frame * F, "F {}".format(s.e0 + r.frame * F)))
            rows.append((s.e0 + len(s.recs) * F, "F {}".format(s.e0 + len(s.recs) * F)))
        rows.append((self.end, "T {}".format(self.end)))
        rows.sort(key=lambda r: r[0])
        return [r for _, r in rows]

    def write(self, path):
        with open(path, "w") as f:
            for l in self.lines():
                f.write(l + "\n")


def fly_words(pilot):
    """Words for frames of a pilot (game_drive.fly's closed loop): [(cycle, word)], the
    first word applied at -1 (before the segment starts) instead of cycle 1."""
    script, recs = GD.fly(pilot, F, N)
    ev = list(script.events)
    if ev and ev[0][0] == 1:
        ev[0] = (-1, ev[0][1])
    return ev, recs


def add_segment(plan, e0, events, frames, n=None, held=False):
    """Run the twin on a segment whose cycle 0 is after edge e0; events in segment cycles
    are added to the pins (an event at -1 lands at e0 - 1). held: the -1 word is already
    on the pins from earlier (a power-on position, or the word held through a reset)."""
    for c, w in events:
        if c == -1 and held:
            continue
        plan.pins.append((e0 + c, "E", w))
    recs = run_segment(events, frames)
    plan.segs.append(Seg(e0, n, events, recs))
    return recs


class StartPilot(object):
    """A switch at power-on in an arbitrary position and BTNC held from before reset;
    the park posture, a new press of BTNC, the departure; then `run` scripted frames
    of driving (P5, the horn, a skipped brake switch, the emergency brake)."""

    def __init__(self, frames=None, run=None):
        self.frames = frames
        self.run = run
        self.k_run = None

    def __call__(self, k, r):
        if self.frames is not None and k >= self.frames - 1:
            return None
        if k == 0:
            return 0xA5A5 | BTNC
        if k < 3:
            return POSTURE
        if k == 3:
            return POSTURE | BTNC
        if r.gst.mode in (Mode.M_CALIB, Mode.M_DEPART):
            return POSTURE
        if self.k_run is None:
            self.k_run = k
        j = k - self.k_run
        if self.run is not None and j >= self.run:
            return None
        if j < 6:
            return GD.throttle(5)
        if j < 10:
            return GD.throttle(5) | BTNU
        if j < 13:
            return GAP_BRAKE
        return EB


RELEASE_AT = LOCK_EDGES + 20


def early_plan(frames=12):
    """The Early Run: power-on through the start press into the departure."""
    p = Plan()
    p.pins.append((-1, "R", 0))
    p.pins.append((RELEASE_AT, "R", 1))
    e0 = RELEASE_AT + RESET_EDGES
    ev, _ = fly_words(StartPilot(frames=frames))
    p.pins.append((-1, "E", ev[0][1]))           # in place at power-on, before any edge
    add_segment(p, e0, ev, frames, held=True)
    p.end = e0 + frames * F - 1
    p.segs[0] = p.segs[0]._replace(n=p.end - e0 + 1)
    for k in (0, 3, 6):
        p.dumps.append((e0 + k * F, len(p.dumps), 0, k))
    return p


class HoldPilot(object):
    """Fixed words: `words[k]` after frame k, then None after the last."""

    def __init__(self, words):
        self.words = list(words)

    def __call__(self, k, r):
        if k >= len(self.words):
            return None
        return self.words[k]


def full_plan(run=17, after=7):
    """The full sequence: early_plan's start, the departure (120 frames), `run` frames of
    driving (P5, horn, a skipped brake switch, the emergency brake), then CPU_RESETN pressed
    mid-frame for 10 ms and released with three bounces, and `after` frames from the new
    start (the emergency brake still up, then the park posture)."""
    p = Plan()
    p.pins.append((-1, "R", 0))
    p.pins.append((RELEASE_AT, "R", 1))
    e0 = RELEASE_AT + RESET_EDGES
    ev, frecs = fly_words(StartPilot(run=run))
    p.pins.append((-1, "E", ev[0][1]))
    nfr = len(frecs)
    press = e0 + (nfr - 1) * F + 200_000
    rel = press + 400_000
    p.pins.append((press, "R", 0))
    for dt, v in ((0, 1), (1_500, 0), (5_000, 1), (6_000, 0), (9_000, 1)):
        p.pins.append((rel + dt, "R", v))
    add_segment(p, e0, ev, nfr, n=press + 2 - e0 + 1, held=True)
    e0b = rel + 9_000 + RESET_EDGES
    ev2, _ = fly_words(HoldPilot([ev[-1][1]] * 2 + [POSTURE] * (after - 3)))
    assert ev2[0] == (-1, ev[-1][1])
    add_segment(p, e0b, ev2, after, held=True)
    p.end = e0b + after * F - 1
    p.segs[1] = p.segs[1]._replace(n=p.end - e0b + 1)
    k_run = next(r.frame for r in p.segs[0].recs if r.gst.mode == Mode.M_RUN)
    for si, k in ((0, 0), (0, 3), (0, 6), (0, 70), (0, k_run + 1), (0, k_run + 14), (1, 3)):
        p.dumps.append((p.segs[si].e0 + k * F, len(p.dumps), si, k))
    return p


def lock_never_plan(frames=2):
    """The MMCM never locks: the design must stay in reset."""
    p = Plan()
    p.pins += [(-1, "R", 1), (-1, "L", 1), (-1, "E", POSTURE | BTNC)]
    p.end = frames * F - 1
    return p


def lock_drop_plan():
    """Lock lost for 50 cycles in the departure; the design restarts on the relock."""
    p = Plan()
    p.pins.append((-1, "R", 1))
    e0 = LOCK_EDGES - 1 + RESET_EDGES
    ev, _ = fly_words(HoldPilot([POSTURE, POSTURE | BTNC, POSTURE, POSTURE]))
    p.pins.append((-1, "E", ev[0][1]))
    drop = e0 + 3 * F + 300_000
    p.pins += [(drop, "L", 1), (drop + 50, "L", 0)]
    add_segment(p, e0, ev, 4, n=drop - 1 + RESET_EDGES - e0 + 1, held=True)
    e0b = drop + 50 + LOCK_EDGES + RESET_EDGES
    ev2, _ = fly_words(HoldPilot([POSTURE] * 2))
    add_segment(p, e0b, ev2, 3, held=True)
    p.end = e0b + 3 * F - 1
    p.segs[1] = p.segs[1]._replace(n=p.end - e0b + 1)
    p.dumps.append((e0b + 1 * F, 0, 1, 1))
    return p


def look_sheet(pairs, path):
    """The Look: each frame captured from the simulated VGA pins beside the twin's.
    pairs: [(label, pins (600, 800), twin (600, 800))], 12-bit pixels."""
    from PIL import Image, ImageDraw
    import numpy as np

    def rgb(f):
        f = np.asarray(f).astype(np.uint16)
        return (np.stack([(f >> 8) & 0xF, (f >> 4) & 0xF, f & 0xF], axis=-1) * 17).astype(np.uint8)

    w, h, top = 400, 300, 22
    sheet = Image.new("RGB", (2 * w + 30, len(pairs) * (h + top + 8) + 30), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    d.text((10, 8), "VGA pins of densha_top (nvc)                       twin (Stage 0 flat renderer)",
           fill=(230, 230, 230))
    for i, (label, got, want) in enumerate(pairs):
        y = 30 + i * (h + top + 8)
        same = int((np.asarray(got) != np.asarray(want)).sum())
        d.text((10, y), "{}: {}".format(label, "identical" if same == 0 else
                                         "{} pixels differ".format(same)), fill=(230, 230, 230))
        for j, f in enumerate((got, want)):
            im = Image.fromarray(rgb(f)).resize((w, h), Image.NEAREST)
            sheet.paste(im, (10 + j * (w + 10), y + top))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    sheet.save(path)
    return path
