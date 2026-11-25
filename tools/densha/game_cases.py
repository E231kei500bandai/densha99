"""Densha 99 twin: step-by-step stimulus for game_fsm alone (no console, no physics).

Drafted with generative AI (Claude Opus, Stage 3 coder session).

A Seq is a list of items, one per step of the unit testbench tests/vhdl/tb_s3_fsm.vhd:
  ("I", Inp)   inputs driven, one step pulse, wait for done
  ("B", Inp)   the same with a second step pulse 3 cycles later (ignored: one done)
  ("M",)       no step pulse this frame: no done, every output held
  ("R",)       rst for one cycle between frames: every output at its reset value
Inputs are physical in form (the console fields are derived from sw) but not in
motion: a case may put the train anywhere at any speed, which is how the rules'
boundaries are reached exactly.

Stimulus file lines: "I sw btnc btnu p b armed dump gap vel pos speed_bcd power_cut
frame_ctr" (decimal), "B ..." the same, "M", "R".
Record per item: ("O", n, run_en, pos_clr, ats_brake, strobe_en, 28 view fields in
record order, 8 snd fields, cycles), ("M", n) or ("R", n).
"""
from . import console as K
from . import consts as C
from . import game as G
from . import physics as P
from .view import FIELDS

SND_FIELDS = G.Snd._fields


def inp(sw=0, btnc=0, btnu=0, vel=0, pos=0, frame_ctr=0, power_cut=None):
    s = K.snapshot(sw | (btnc << K.BTNC_BIT) | (btnu << K.BTNU_BIT))
    if power_cut is None:
        power_cut = 1 if (s.p > 0 and (s.b > 0 or s.dump)) else 0
    return G.Inp(sw=s.sw, btnc=s.btnc, btnu=s.btnu, p=s.p, b=s.b, armed=s.armed, dump=s.dump,
                 gap=s.gap, vel=vel, pos=pos, speed_bcd=P.bcd(P.kmh(vel), P.KMH_BITS, 3),
                 power_cut=power_cut, frame_ctr=frame_ctr)


B1 = 0x0200                     # SW9: brake notch 1


class Seq(object):
    """A unit stimulus being built; `marks` names item indices for the tests."""

    def __init__(self):
        self.items = []
        self.marks = {}

    def mark(self, name):
        self.marks[name] = len(self.items)
        return self

    def i(self, n=1, kind="I", **kw):
        x = inp(frame_ctr=len(self.items) & 0xFF, **kw)
        for _ in range(n):
            self.items.append((kind, x._replace(frame_ctr=len(self.items) & 0xFF)))
        return self

    def missing(self):
        self.items.append(("M",))
        return self

    def reset(self):
        self.items.append(("R",))
        return self

    def start(self):
        """CALIB: posture, a press of BTNC (enters M_DEPART), release."""
        return self.i(sw=G.POSTURE).i(sw=G.POSTURE, btnc=1).mark("depart")

    def depart(self, sw=G.POSTURE, pos=0):
        """The rest of M_DEPART; the next item is the first step in M_RUN as old mode
        (this one enters it)."""
        return self.i(C.DEPART_FRAMES - 1, sw=sw, pos=pos).i(sw=sw, pos=pos).mark("run")

    def to_run(self, pos=0):
        return self.start().depart(pos=pos)

    def stand(self, pos, n=C.STAND_FRAMES, sw=B1):
        """Stand with a brake applied at `pos` for n steps."""
        return self.i(n, sw=sw, pos=pos)


def run_twin(seq):
    st = G.RESET
    recs = []
    for n, it in enumerate(seq.items):
        if it[0] == "R":
            st = G.RESET
            recs.append(("R", n))
        elif it[0] == "M":
            recs.append(("M", n))
        else:
            st, out = G.step(st, it[1])
            recs.append(record(n, out))
    return recs


def run_states(seq):
    """The twin's state and Out after each item (None for M/R)."""
    st = G.RESET
    res = []
    for it in seq.items:
        if it[0] == "R":
            st = G.RESET
            res.append((st, None))
        elif it[0] == "M":
            res.append((st, None))
        else:
            st, out = G.step(st, it[1])
            res.append((st, out))
    return res


def record(n, out):
    v = out.view
    return tuple(["O", n] + list(out.ctl) + [int(getattr(v, f[0])) for f in FIELDS]
                 + [int(getattr(out.snd, f)) for f in SND_FIELDS] + [out.cycles])


def write_stim(seq, path):
    with open(path, "w") as f:
        for it in seq.items:
            if it[0] in ("R", "M"):
                f.write(it[0] + "\n")
            else:
                f.write(it[0] + " " + " ".join(str(int(x)) for x in it[1]) + "\n")
