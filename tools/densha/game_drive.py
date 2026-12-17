"""Densha 99 twin: whole games, console -> physics -> game_fsm in a closed loop.

Drafted with generative AI (Claude Opus, Stage 3 coder session).

Frame k: the console snapshot of frame k; physics step k with the game controls
registered at the end of frame k-1 (CTL_RESET before the first); game step k with
that snapshot, physics state k and frame_ctr = k & 255. The controls of step k
reach physics at frame k+1 (architecture §2, one frame of latency).

A Script is drive.Script (F, N, pin events); its ctrl list is unused here and only
its length counts frames. The stimulus file is the Stage 2 one with no C lines:
"S F N FRAMES", then "E cycle word" (bits 15..0 switches, 16 BTNC, 17 BTNU).

Pilots: a pilot looks at the twin after frame k and returns the next pin word
(applied in cycle k*F + 1, seen by the snapshot of frame k+1), or None to end the
game. fly() steps the loop with the console reduced to "the snapshot of
frame k is the word of frame k-1", which holds when a word is held one frame and
N + 3 < F; run() replays the resulting Script through the full console model and
the tests hold the two equal.
"""
from collections import namedtuple

from . import consts as C
from . import console as K
from . import drive as D
from . import game as G
from . import physics as P
from .view import Mode

Rec = namedtuple("Rec", "frame snap phys gst out led")
BTNC = 1 << K.BTNC_BIT
BTNU = 1 << K.BTNU_BIT


def run(script):
    """Every frame of a Script through console, physics and game: list of Rec."""
    tracks = K.deb_tracks(script.events, script.N)
    ps, gs, ctl = P.ZERO, G.RESET, G.CTL_RESET
    recs = []
    for k in range(len(script.ctrl)):
        snap = K.snapshot(K.debounced(tracks, k * script.F))
        ps = P.step(ps, snap.p, snap.b, eb_dump=snap.dump, ats=ctl.ats_brake,
                    run_en=ctl.run_en, pos_clr=ctl.pos_clr)
        led = K.leds(snap, ctl.strobe_en, D.blink(k))
        gs, out = G.step(gs, G.inp(snap, ps, k & 0xFF))
        recs.append(Rec(k, snap, ps, gs, out, led))
        ctl = out.ctl
    return recs


def fly(pilot, F=128, N=8, max_frames=60_000):
    """Fly a pilot. Returns (Script, recs)."""
    words, recs = [], []
    ps, gs, ctl = P.ZERO, G.RESET, G.CTL_RESET
    word_prev = 0
    for k in range(max_frames):
        snap = K.snapshot(word_prev)
        ps = P.step(ps, snap.p, snap.b, eb_dump=snap.dump, ats=ctl.ats_brake,
                    run_en=ctl.run_en, pos_clr=ctl.pos_clr)
        led = K.leds(snap, ctl.strobe_en, D.blink(k))
        gs, out = G.step(gs, G.inp(snap, ps, k & 0xFF))
        recs.append(Rec(k, snap, ps, gs, out, led))
        ctl = out.ctl
        w = pilot(k, recs[-1])
        if w is None:
            break
        words.append(w)
        word_prev = w
    # the word chosen after frame k is applied in frame k's cycle 1 and so is in
    # the snapshot of frame k + 1; the script runs as many frames as were flown
    words += [words[-1] if words else 0] * (len(recs) - len(words))
    return D.from_frames(words, F, N), recs


# ------------------------------------------------------------- switch words
ARM = 0x0002                    # R138: the emergency brake at rest (SW1 up, SW0 down)


def throttle(p):
    """P1 is SW10, P6 adds SW15 (R138); the emergency brake held at rest."""
    return (((1 << p) - 1) << 10) | ARM


def brake(b):
    return (((1 << b) - 1) << (10 - b)) | ARM


EB = 0x0001                     # R138: SW1 down, SW0 up


def brake_dist(ps, target_uv, b):
    """mm run while braking at notch b from ps until vel <= target_uv."""
    p0 = ps.pos_q >> 16
    while ps.vel > target_uv:
        ps = P.step(ps, 0, b)
    return (ps.pos_q >> 16) - p0


CURVE_AIM_KMH = 93              # the pilot meets a curve at this or less (limit 95, R140)
MARGIN_MM = 25_000              # braking starts this much before it is needed


def stop_error(ps, b, coast=0, p=0):
    """Where the train stands (e, mm) if it runs `coast` frames at notch p and then
    brakes at b, from physics state ps; and the stop line it is measured to."""
    for _ in range(coast):
        ps = P.step(ps, p, 0)
    while ps.vel > 0:
        ps = P.step(ps, 0, b)
    return ps.pos_q >> 16


class Pilot(object):
    """A driver that follows a plan per leg.

    plan per leg: dict with
      cruise   power notch on the straights (default 6; R140: P6 holds 120)
      yellow   brake notch for the station, until `slow` km/h (default 5)
      slow     km/h to enter the brake zone at (default 44; R140: over 45 trips the ATS)
      curves   slow for the curves (default True); on a curve P5 holds 95
      final    brake notch for the stop (default 4)
      trim     re-pick the brake notch every frame to land on `aim` (default True, R146)
      aim      target e in mm for the stop (default 0); None: never brake (overrun)
      late_by  frames to brake later than the best frame (default 0)
      short    stop this many mm short first, release, wait `wait` frames, creep in
      wait     frames standing with the brakes released (default 300)
      hold     frames to stand on B1 after the start before taking power (default 0; R152)
      idle     never move: stand at B1 until the clock runs out
    horn: press BTNU in each whistle window.
    """

    def __init__(self, plans, horn=True, btnc_at=3, end_after_result=200):
        self.plans = list(plans)
        self.horn = horn
        self.btnc_at = btnc_at
        self.end_after = end_after_result
        self.phase = None
        self.leg = -1
        self.late_ctr = 0
        self.honked = set()
        self.wait = 0

    def cruise(self, ps, pos, pl):
        """R140: the track's limit; P5 on a curve, brake for one ahead. With
        `vmax` (km/h), coast at or above it (a steady driver, R155)."""
        if pl["vmax"] and ps.vel >= pl["vmax"] * C.UV_PER_KMH:
            return throttle(0)
        if not pl["curves"]:
            return throttle(pl["cruise"])
        aim = CURVE_AIM_KMH * C.UV_PER_KMH
        for a, b in C.CURVES:
            if a <= pos < b:
                return throttle(min(5, pl["cruise"]))
            if pos < a and ps.vel > aim and a - pos <= 700_000 and \
                    a - pos <= brake_dist(ps, aim, 5) + MARGIN_MM:
                return brake(5)
        return throttle(pl["cruise"])

    def plan(self):
        d = dict(cruise=6, yellow=5, slow=44, curves=True, final=4, aim=0, late_by=0, short=None, wait=300,
                 idle=False, trim=True, hold=0, vmax=None)
        d.update(self.plans[self.leg])
        return d

    def __call__(self, k, r):
        g, ps = r.gst, r.phys
        if g.mode == Mode.M_CALIB:
            if k >= self.btnc_at and r.snap.sw == G.POSTURE and not r.snap.btnc:
                return G.POSTURE | BTNC
            return G.POSTURE
        if g.mode == Mode.M_RESULT:
            if g.mtimer >= self.end_after:
                return None
            return brake(4)
        if g.mode in (Mode.M_DEPART, Mode.M_SCORE):
            self.phase = None
            return G.POSTURE if g.mode == Mode.M_DEPART else brake(4)
        if self.phase is None:
            self.leg += 1
            self.phase = "cruise"
            self.late_ctr = 0
            self.wait = 0
            self.held = 0
        pl = self.plan()
        if pl["idle"]:
            return brake(1)
        if self.held < pl["hold"]:
            self.held += 1
            return brake(1)
        stop = G.STOPS[g.leg]
        pos = ps.pos_q >> 16
        dist = stop - pos
        extra = 0
        if self.horn:
            for j, w in enumerate(C.WHISTLE):
                if w + 20_000 <= pos < w + C.HORN_WINDOW_MM and j not in self.honked:
                    if r.snap.btnu:
                        self.honked.add(j)
                    else:
                        extra = BTNU
        if self.phase == "cruise":
            slow_uv = pl["slow"] * C.UV_PER_KMH
            to_zone = dist - C.BRAKE_ZONE_MM
            if ps.vel > slow_uv and to_zone <= 900_000 and \
                    to_zone <= brake_dist(ps, slow_uv, pl["yellow"]) + MARGIN_MM:
                self.phase = "yellow"
            elif to_zone <= 0:
                self.phase = "yellow"
            else:
                return self.cruise(ps, pos, pl) | extra
        if self.phase == "yellow":
            if ps.vel <= pl["slow"] * C.UV_PER_KMH:
                self.phase = "coast"
            else:
                return brake(pl["yellow"]) | extra
        if self.phase == "coast":
            target = pl["aim"]
            if pl["short"] is not None:
                target = -pl["short"]
            if target is None or dist > 170_000:
                return 0 | extra
            now = stop_error(ps, pl["final"]) - stop
            nxt = stop_error(ps, pl["final"], coast=1) - stop
            if abs(nxt - target) < abs(now - target) and now < target:
                return 0 | extra
            if self.late_ctr < pl["late_by"]:
                self.late_ctr += 1
                return 0 | extra
            self.phase = "brake"
        if self.phase == "brake":
            if pl["short"] is not None and ps.vel == 0 and r.snap.b > 0:
                self.phase = "release"
                return 0
            if not pl["trim"] or ps.vel == 0:
                return brake(pl["final"]) | extra
            # R146: PERFECT is within 9 mm, so the pilot trims the notch every frame:
            # the one whose stop lands nearest the target, the lower notch on a tie
            target = pl["aim"] if pl["short"] is None else -pl["short"]
            best = min(range(1, 9), key=lambda b: (abs(stop_error(ps, b) - stop - target), b))
            return brake(best) | extra
        if self.phase == "release":
            self.wait += 1
            if self.wait < pl["wait"]:
                return 0
            self.phase = "creep"
        if self.phase == "creep":
            now = stop_error(ps, 2) - stop
            if ps.vel > 0 and now >= -150:
                self.phase = "creep_brake"
            else:
                return throttle(1)
        if self.phase == "creep_brake":
            if ps.vel == 0:
                return brake(2)
            best = min(range(1, 9), key=lambda b: (abs(stop_error(ps, b) - stop), b))
            return brake(best)
        return 0


# ------------------------------------------------------------ the games
def perfect_game():
    return fly(Pilot([{}, {}]))


def overrun_game():
    """STEVENS overrun by 5 m, past LATE's 2 m and short of the platform's end (R145)."""
    return fly(Pilot([dict(aim=5_000), {}]))


def through_game():
    """STEVENS passed at 40 km/h with no brake: the ATS latch stops it (R53 change 1)."""
    return fly(Pilot([dict(slow=40, aim=None), {}]))


def on_time_game():
    """R152: stand 10.3 s at each start, so both passes fall within 1.0 s of 0."""
    return fly(Pilot([dict(hold=620), dict(hold=620)]))


def late_game():
    """P4 all the way: both stops PERFECT, both late."""
    return fly(Pilot([dict(cruise=4), dict(cruise=4)]))


def creep_game():
    """Stop 5 m short, release the brakes for 300 frames, creep to the line."""
    return fly(Pilot([dict(short=5_000), {}]))


def last_overrun_game():
    """WEEHAWKEN passed at 40 km/h: no buffer (R145); the latch stops it, OVERRUN, the end."""
    return fly(Pilot([{}, dict(slow=40, aim=None)]))


def ats_game():
    """P6 into a curve without slowing (ATS at 100 there, R140), then the brake zone
    entered above 45."""
    return fly(Pilot([dict(cruise=6, curves=False, slow=60), {}]))


def time_over_game():
    """Departs and never moves: TIME OVER 1:30.0 after the schedule."""
    return fly(Pilot([dict(idle=True)]))


GAMES = {"on_time": on_time_game, "perfect": perfect_game, "overrun": overrun_game, "through": through_game,
         "late": late_game, "creep": creep_game, "last_overrun": last_overrun_game, "ats": ats_game,
         "time_over": time_over_game}
