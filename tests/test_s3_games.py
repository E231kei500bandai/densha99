"""Stage 3 twin: whole games in the closed loop console -> physics -> game_fsm
(tools/densha/game_drive.py), with the reference numbers pinned.

Drafted with generative AI (Claude Opus, Stage 3 coder session).
"""
import pytest

from densha import consts as C
from densha import game as G
from densha import game_drive as GD
from densha.view import Mode, Banner

_CACHE = {}


def steady_game():
    """R155: a steady driver, coasting at 80 km/h on both legs (not yet in GD.GAMES)."""
    return GD.fly(GD.Pilot([dict(vmax=80), dict(vmax=80)]))


def game(name):
    if name not in _CACHE:
        _CACHE[name] = steady_game() if name == "steady" else GD.GAMES[name]()
    return _CACHE[name]


def entries(recs, mode):
    """Frames at which `mode` is entered."""
    return [b.frame for a, b in zip(recs, recs[1:]) if b.gst.mode == mode and a.gst.mode != mode]


def arrival(recs, k):
    """The last step before k that took the arrival snapshot: in M_APPROACH, standing,
    and moving at the step before or the first step of the mode (R56)."""
    for j in range(k, 0, -1):
        a, b = recs[j - 1].gst, recs[j].gst
        if a.mode == Mode.M_APPROACH and not b.mov and (a.mov or a.mtimer == 0):
            return j
    raise AssertionError("no arrival before frame {}".format(k))


def stops(recs):
    """(frame, e mm, banner, arrival late, arrival BCD, score) per judged stop."""
    out = []
    for k in entries(recs, Mode.M_SCORE):
        r = recs[k]
        e = (r.phys.pos_q >> 16) - G.STOPS[r.gst.leg]
        a = recs[arrival(recs, k)].gst
        assert a.clk == r.gst.arr
        out.append((k, e, r.out.view.banner, a.late, r.gst.arr, r.gst.score))
    return out


def test_perfect_game():
    _, recs = game("perfect")
    # P6 on the straights, P5 on the curves (R140), B5 to 44 for the zone, coast, then
    # the notch trimmed every frame onto the line (R146); 20 s early as the timetable
    # intends. R155: flat out, so the steady bonus is nearly or wholly spent: leg 0 runs
    # 29.4 s above 100 km/h (3 000 - 2 940 = 60), leg 1 30 s or more (0); 10 000 +
    # 2 000 smooth + 100 horn a leg, no on-time pass. Was 14 100 / 28 200, rank 0 (R143).
    assert stops(recs) == [(7845, 0, Banner.BN_PERFECT, 0, 0x0200, 12_160),
                           (15814, 0, Banner.BN_PERFECT, 0, 0x0209, 24_260)]
    k = entries(recs, Mode.M_SCORE)
    assert [recs[j].gst.fast for j in k] == [294, 300]
    end = recs[-1]
    assert end.gst.mode == Mode.M_RESULT and end.out.view.rank == 1      # 21 000 <= 24 260 < 29 000
    assert max(r.out.cycles for r in recs) <= 4096


def test_overrun_at_steven_then_on():
    _, recs = game("overrun")
    st = stops(recs)
    assert st[0][2] == Banner.BN_OVERRUN and C.TIER_LATE_MM < st[0][1] < C.BUFFER_MM
    assert st[0][5] == 100                              # the horn, nothing for the stop
    assert st[1][2] == Banner.BN_PERFECT and (st[1][3], st[1][4]) == (0, 0x0207)   # 20.7 s early
    # R155: leg 1 flat out (fast 300): 10 000 + 2 000 smooth + 0 steady + 100 horn
    assert st[1][5] == 100 + 12_100 and recs[-1].out.view.rank == 3     # 5 000 <= 12 200 < 13 000


def test_through_station_overrun_at_40_continues_and_the_second_stop_can_be_perfect():
    _, recs = game("through")
    st = stops(recs)
    assert st[0][2] == Banner.BN_OVERRUN and st[0][1] >= C.BUFFER_MM
    latch = [r for r in recs if r.gst.ovl]
    assert latch and all(r.out.ctl.ats_brake for r in latch)
    first = latch[0]
    kmh = first.phys.speed_bcd
    assert 0x038 <= kmh <= 0x040                         # 38 to 40 km/h at the latch
    # the latch at the platform's end, 30 m past (R145); 39 km/h stops 38 m further on
    assert st[0][1] == 68_245
    assert first.gst.score == 100                        # no points taken for the latch
    assert entries(recs, Mode.M_DEPART)[1] > st[0][0]
    assert st[1][2] == Banner.BN_PERFECT
    run1 = recs[entries(recs, Mode.M_RUN)[1]]
    # measured from where it stood (2 468 245 mm) to leg 1's pass point (R152: before the
    # pass the readout counts to it): 3 760 000 - 2 468 245 = 1 291 755 mm
    assert run1.out.view.dist_bcd == 0x1291


def test_late_game():
    _, recs = game("late")
    st = stops(recs)
    assert [s[2] for s in st] == [Banner.BN_PERFECT] * 2
    assert [(s[3], s[4]) for s in st] == [(1, 0x0141), (1, 0x0193)]   # 14.1 s, 19.3 s late
    # R155: P4 never reaches 101 km/h, but the steady bonus is paid only on time, so a
    # late train takes none: 2 x (10 000 + 2 000 + 100) = 24 200, rank 1 (B)
    assert [recs[j].gst.fast for j in entries(recs, Mode.M_SCORE)] == [0, 0]
    assert recs[-1].gst.score == 24_200 and recs[-1].out.view.rank == 1


def test_creeping_after_standing_released():
    _, recs = game("creep")
    approach = [r for r in recs if r.gst.mode == Mode.M_APPROACH and r.gst.leg == 0]
    stood = [r for r in approach if r.phys.vel == 0 and r.snap.b == 0 and not r.snap.dump]
    assert len(stood) >= 300 and all(r.gst.stand == 0 for r in stood)
    assert stops(recs)[0][2] == Banner.BN_PERFECT


def test_overrun_at_the_terminal_ends_the_game_normally():
    # R145: no buffer; the latch stops it past the platform's end, OVERRUN, the result
    _, recs = game("last_overrun")
    st = stops(recs)
    assert st[1][2] == Banner.BN_OVERRUN and st[1][1] >= C.BUFFER_MM
    end = recs[-1]
    assert end.gst.mode == Mode.M_RESULT and end.out.view.banner == Banner.BN_OVERRUN
    # R155: leg 0 as the perfect game's (12 160, steady 60), leg 1 the horn's 100: 12 260,
    # rank 3 (was 14 200, rank 2, with R143's 2 000 early on leg 0)
    assert end.gst.crash == 0 and end.out.view.rank == 3 and end.gst.score == 12_260


def test_ats_game():
    _, recs = game("ats")
    trips = [b.frame for a, b in zip(recs, recs[1:]) if b.gst.ats and not a.gst.ats]
    assert len(trips) >= 2 and recs[trips[0]].out.view.mode == Mode.M_RUN
    zone = entries(recs, Mode.M_APPROACH)[0]
    assert recs[zone].gst.ats == 1
    assert all(r.gst.score >= 0 for r in recs)


def test_time_over():
    _, recs = game("time_over")
    k = entries(recs, Mode.M_RESULT)[0]
    run = entries(recs, Mode.M_RUN)[0]
    # R152: an idle train never reaches the pass, so only PASS_TENTHS (76.0 s) is credited:
    # 760 + 900 = 1660 ticks, ceil(1660 x 4e6 / 663168) = 10 013 (was 1470 + 900: 14 296)
    assert C.PASS_TENTHS[0] + C.LATE_MAX_TENTHS == 1660
    assert k - run == 10_013
    assert recs[k].out.view.banner == Banner.BN_TIME_OVER and recs[k].out.view.rank == 4


def test_steady_driving_outscores_flat_out():
    """R155: the steady 80 km/h pilot never runs above 100 km/h: both legs PERFECT,
    clean, the whole steady bonus and the on-time pass each: 2 x (10 000 + 3 000 +
    2 000 + 1 000 + 100) = 32 200, the best a game can score, rank 0; the flat-out
    perfect game takes 24 260, rank 1."""
    _, recs = game("steady")
    st = stops(recs)
    assert [s[2] for s in st] == [Banner.BN_PERFECT] * 2 and [s[3] for s in st] == [0, 0]
    assert [recs[j].gst.fast for j in entries(recs, Mode.M_SCORE)] == [0, 0]
    assert max(r.phys.speed_bcd for r in recs) < 0x101
    assert [s[5] for s in st] == [16_100, 32_200]
    end = recs[-1]
    assert end.gst.mode == Mode.M_RESULT and end.out.view.rank == 0
    fast_end = game("perfect")[1][-1]
    assert (fast_end.gst.score, fast_end.out.view.rank) == (24_260, 1)
    assert end.gst.score > fast_end.gst.score


@pytest.mark.parametrize("name", ["perfect", "through"])
def test_the_script_replays_through_the_full_console(name):
    script, recs = game(name)
    again = GD.run(script)
    n = max(len(recs), len(again))
    bad = [i for i in range(min(len(recs), len(again)))
           if (recs[i].out, recs[i].phys, recs[i].led) != (again[i].out, again[i].phys, again[i].led)]
    assert len(recs) == len(again) and not bad, "{} of {} differ; first {}".format(
        len(bad), n, bad[:1])
