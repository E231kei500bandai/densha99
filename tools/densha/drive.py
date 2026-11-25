"""Densha 99 twin: scripted drives through console_input and train_physics.

Drafted with generative AI (Claude Opus, Stage 2 coder session).

A Script is the frame length F and debounce length N (the testbench generics),
the pin events (cycle, 18-bit word) and one Ctrl per frame. Frame k's
frame_tick is in cycle k*F; that frame's Ctrl levels and blink (frame_ctr bit 2,
frame_ctr = k) are driven from that cycle on. The console snapshot of frame k
feeds physics step k. The same Script is written as a stimulus file for the
VHDL testbench, which prints one record per frame for comparison.

Stimulus file: "S F N FRAMES", then "E cycle word" per pin event, then
"C strobe_en run_en pos_clr ats" per frame, all decimal.
"""
from collections import namedtuple

from . import consts as C
from . import console as K
from . import physics as P

Ctrl = namedtuple("Ctrl", "strobe_en run_en pos_clr ats")
CTRL_DRIVE = Ctrl(1, 1, 0, 0)
Script = namedtuple("Script", "F N events ctrl")
Rec = namedtuple("Rec", "frame snap led rgb state")
APPLY_AT = 1                    # from_frames drives frame k's switches in cycle k*F + 1


def from_frames(words, F, N, ctrl=None, apply_at=APPLY_AT):
    """One console word per frame, applied early in that frame (seen the next frame)."""
    events, last = [], 0
    for k, w in enumerate(words):
        if w != last:
            events.append((k * F + apply_at, w))
            last = w
    if ctrl is None:
        ctrl = [CTRL_DRIVE] * len(words)
    return Script(F, N, events, list(ctrl))


def blink(k):
    return (k >> 2) & 1


def run(script, state=P.ZERO):
    tracks = K.deb_tracks(script.events, script.N)
    recs = []
    for k, c in enumerate(script.ctrl):
        snap = K.snapshot(K.debounced(tracks, k * script.F))
        state = P.step(state, snap.p, snap.b, eb_dump=snap.dump, ats=c.ats,
                       run_en=c.run_en, pos_clr=c.pos_clr)
        recs.append(Rec(k, snap, K.leds(snap, c.strobe_en, blink(k)),
                        K.rgb_gate(snap, c.strobe_en, blink(k)), state))
    return recs


def run_physics(rows, state=P.ZERO):
    """Physics alone: rows of (p, b, eb_dump, ats, run_en, pos_clr)."""
    out = []
    for r in rows:
        state = P.step(state, r[0], r[1], eb_dump=r[2], ats=r[3], run_en=r[4], pos_clr=r[5])
        out.append(state)
    return out


def write_stim(script, path):
    with open(path, "w") as f:
        f.write("S {} {} {}\n".format(script.F, script.N, len(script.ctrl)))
        for c, w in script.events:
            f.write("E {} {}\n".format(c, w))
        for c in script.ctrl:
            f.write("C {} {} {} {}\n".format(*c))


def read_stim(path):
    F = N = 0
    events, ctrl = [], []
    with open(path) as f:
        for line in f:
            t = line.split()
            if not t:
                continue
            if t[0] == "S":
                F, N = int(t[1]), int(t[2])
            elif t[0] == "E":
                events.append((int(t[1]), int(t[2])))
            elif t[0] == "C":
                ctrl.append(Ctrl(*(int(x) for x in t[1:5])))
    return Script(F, N, events, ctrl)


def landing_drive(target):
    """Throttle notches per frame from rest that leave vel exactly on `target`:
    c frames of P3, k of P6, e of coasting, then the rest of a P6 frames, so that
    c*(P3 - drag) + a*(P6 - drag) - e*drag = target with no overshoot. Checked by stepping."""
    up3 = C.POWER_UV[3] - C.DRAG_UV
    up6 = C.POWER_UV[6] - C.DRAG_UV
    for c in range(60):
        a = 1
        while c * up3 + a * up6 < target:
            a += 1
        for a in range(a, a + 60):
            r = c * up3 + a * up6 - target
            e, rem = 0, r
            while rem >= C.DRAG_UV:
                rem -= C.DRAG_UV
                e += 1
            if rem:
                continue
            k = 1
            while k < a and k * up6 < (e + 1) * C.DRAG_UV:
                k += 1
            notches = [3] * c + [6] * k + [0] * e + [6] * (a - k)
            st = P.ZERO
            for n in notches:
                st = P.step(st, n, 0)
            if st.vel == target:
                return notches
    raise ValueError("no landing drive for {}".format(target))


THROTTLE_FULL = 0xFC00          # SW15..10 up: P6
BRAKE_FULL = 0x03FC             # SW9..2 up: B8


def reference_drive(F, N):
    """The Look drive: P6 from rest until 80 km/h, coast 603 frames (10.0 s),
    B8 until the train stands, then 30 frames at rest. Built by stepping the twin,
    so the switch changes land where the speeds say."""
    words = []

    def speed_after(ws):
        recs = run(from_frames(ws, F, N))
        return recs[-1].state.vel if recs else 0

    words = [THROTTLE_FULL]
    while speed_after(words) < 80 * C.UV_PER_KMH:
        words += [THROTTLE_FULL] * 50
    while speed_after(words) >= 80 * C.UV_PER_KMH:
        words.pop()
    words.append(THROTTLE_FULL)
    words += [0] * 603
    while speed_after(words) > 0:
        words += [BRAKE_FULL] * 100
    while speed_after(words[:-1]) == 0:
        words.pop()
    words += [BRAKE_FULL] * 30
    return from_frames(words, F, N)
