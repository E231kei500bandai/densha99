"""The flat renderer's fixtures (tools/densha/fixtures.py) against the game's own view.

Drafted with generative AI (Claude Opus, Stage 3 coder session).

Each fixture is reached by playing the rules from reset; the view the step returns
must equal the fixture on every field the rules decide at that moment. The clock and
score are left out where a fixture shows a value from a game that is not this one
(1:32.4 and 1 250 points are not reachable on these steps); CALIBRATION has neither
and must match whole.
"""
from densha import consts as C
from densha import game as G
from densha import game_cases as GC
from densha import physics as P
from densha.view import FIELDS
from densha.fixtures import CALIBRATION, CRUISING, PERFECT_STOP, STATION_STOP, VEL_85

GAME_ONLY = ("time_bcd", "time_late", "score_bcd")


def last_view(seq, final):
    """Play seq, then one step on `final` (an Inp); its view."""
    st = G.RESET
    for kind, *rest in seq.items:
        if kind == "R":
            st = G.RESET
        elif kind != "M":
            st, _ = G.step(st, rest[0])
    _, out = G.step(st, final)
    return out.view


def differ(view, fixture, skip=()):
    bad = [(f, getattr(view, f), getattr(fixture, f)) for f, *_ in FIELDS
           if f not in skip and getattr(view, f) != getattr(fixture, f)]
    return len(bad), bad[:1]


def past_pass(seq):
    """R152: STATION_STOP is a view past the pass point: take the pass first (one step
    there, then until its 2 s banner is gone)."""
    p = C.PASS_AT[0]
    return seq.i(sw=0, pos=p).i(C.PASS_BANNER_FRAMES, sw=0, pos=p)


def test_calibration_fixture_is_the_calib_view():
    v = last_view(GC.Seq(), GC.inp(sw=CALIBRATION.sw, frame_ctr=CALIBRATION.frame_ctr))
    assert differ(v, CALIBRATION) == (0, [])


def test_cruising_fixture_is_a_run_view():
    v = last_view(GC.Seq().to_run(), GC.inp(sw=CRUISING.sw, vel=VEL_85, pos=CRUISING.pos_mm,
                                            frame_ctr=CRUISING.frame_ctr))
    assert P.kmh(VEL_85) == 85
    assert differ(v, CRUISING, GAME_ONLY) == (0, [])


def test_station_stop_fixture_is_the_brake_zone_view():
    vel = 12 * C.UV_PER_KMH
    assert P.kmh(vel) == 12
    v = last_view(past_pass(GC.Seq().to_run()), GC.inp(sw=STATION_STOP.sw, vel=vel,
                                            pos=STATION_STOP.pos_mm,
                                            frame_ctr=STATION_STOP.frame_ctr))
    assert differ(v, STATION_STOP, GAME_ONLY) == (0, [])


def test_perfect_stop_fixture_is_the_judged_view():
    pos = PERFECT_STOP.pos_mm
    # one step enters M_APPROACH, then STAND_FRAMES standing steps, the last judged
    seq = GC.Seq().to_run().stand(pos, C.STAND_FRAMES, sw=PERFECT_STOP.sw)
    v = last_view(seq, GC.inp(sw=PERFECT_STOP.sw, pos=pos, frame_ctr=PERFECT_STOP.frame_ctr))
    assert differ(v, PERFECT_STOP, GAME_ONLY) == (0, [])
