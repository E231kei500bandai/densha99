"""Stage 5c build phase, milestone 1 (design section 22, ruling R133): the
HUD as the hardware computes it (tools/densha/gpu/hudhw.py) equals the twin's
face (hud2) pixel for pixel, and each line's rasterisers fit in the line
before it.

Behaviours:
- the hardware's order (shape and text line buffers drawn the line before,
  the blending layers per pixel) gives hud2.overlay's row on every look
  moment, over a whole game, and on every departure-door frame (where the
  card's text crosses the strip's and the shelf's);
- every line's shape spans and text ink fit the 1,056 clocks of a line,
  with the VHDL's pipeline margin;
- two stamp windows serve every frame of a whole game;
- the ink extents hold every non-zero texel (reading only them is exact).

Drafted with generative AI (Claude Opus 5.5, Stage 5c lead session)."""
import functools

import numpy as np
import pytest

from densha.gpu import consts as G
from densha.gpu import hud2, hudart2 as A, hudhw, scene
from densha.view import Mode

# the VHDL's pipeline fill and the line-buffer bank swap, clocks a line (design 22.4)
LINE_MARGIN = 56
BUDGET = hudhw.LINE_CLOCKS - LINE_MARGIN


@functools.lru_cache(maxsize=None)
def _sight():
    far, near, xl, xr = scene.sight(G.LOOK_DEFAULT.eye_h)
    return (G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1, 2 * xl, 2 * xr + 2)


@functools.lru_cache(maxsize=None)
def _game():
    import s5c_look as L
    views, sts = L.game()
    return views, sts


def _fs(view, st):
    st = st if st is not None else hud2.settle(view)
    sight = _sight() if view.mode in (Mode.M_APPROACH, Mode.M_SCORE) else None
    return hud2.frame_setup(view, st, sight)


def _base(seed):
    """A busy picture under the face: every layer that blends shows it."""
    return np.random.default_rng(seed).integers(0, 4096, size=(600, 800))


def _same(fs, base, rows=range(600)):
    """Rows where the model differs from hud2.overlay, and the worst clocks."""
    bad, sc, tc = [], 0, 0
    for y in rows:
        want = hud2.overlay(y, fs, base[y])
        got, s, t = hudhw.overlay(y, fs, base[y])
        sc, tc = max(sc, s), max(tc, t)
        if not np.array_equal(want, got):
            bad.append(y)
    return bad, sc, tc


def _moments():
    import s5c_look as L
    views, sts = _game()
    return [(n, v, s) for n, _, v, s in L.moments(views, sts)]


def test_the_ink_extents_hold_every_texel():
    for name, f in A.VF.items():
        rom = hud2.VROMS[name]
        for slot in range(rom.shape[0]):
            for k in range(rom.shape[1]):
                c0, c1 = hudhw.VEXT[name][slot][k]
                row = rom[slot, k]
                assert not row[:c0].any() and not row[c1:].any(), (name, slot, k)
    for name in A.ARCADE:
        rom = hud2.AROMS[name]
        for slot in range(rom.shape[0]):
            for k in range(rom.shape[1]):
                c0, c1 = hudhw.AEXT[name][slot][k]
                assert not rom[slot, k, :c0].any() and not rom[slot, k, c1:].any()


@pytest.mark.slow
def test_the_model_equals_the_twin_on_every_look_moment():
    for i, (name, view, st) in enumerate(_moments()):
        bad, sc, tc = _same(_fs(view, st), _base(i))
        assert not bad, (name, bad[:8])
        assert sc <= BUDGET and tc <= BUDGET, (name, sc, tc)


@pytest.mark.slow
def test_the_model_equals_the_twin_over_a_game():
    views, sts = _game()
    for i in range(0, len(views), 250):
        bad, sc, tc = _same(_fs(views[i], sts[i]), _base(i))
        assert not bad, (i, int(views[i].mode), bad[:8])
        assert sc <= BUDGET and tc <= BUDGET, (i, sc, tc)


@pytest.mark.slow
def test_the_model_equals_the_twin_while_the_doors_open():
    """M_DEPART: the card's runs ride the doors and cross other runs of the
    same face; the later run wins, as in vtext_row."""
    views, sts = _game()
    dep = [i for i, v in enumerate(views) if v.mode == Mode.M_DEPART]
    assert dep
    for i in dep[::4]:
        bad, sc, tc = _same(_fs(views[i], sts[i]), _base(i), rows=range(80, 600))
        assert not bad, (i, bad[:8])


def test_every_line_fits_its_line_over_a_game():
    """The rasterisers' clocks (spans 8 px a clock, text one pixel of ink a
    clock, the per-shape, per-run and per-cell costs) on every row of every
    frame of a game, against a line less the pipeline margin."""
    views, sts = _game()
    worst = [0, 0]
    for i in range(0, len(views), 7):
        fs = _fs(views[i], sts[i])
        for y in range(600):
            worst[0] = max(worst[0], hudhw.shape_line(y, fs.shapes)[2])
            worst[1] = max(worst[1], hudhw.text_line(y, fs).clocks)
    assert worst[0] <= BUDGET and worst[1] <= BUDGET, worst


def test_two_stamp_windows_serve_every_frame_of_a_game():
    views, sts = _game()
    for i in range(len(views)):
        hudhw.zrun_slots(_fs(views[i], sts[i]).zruns)


def test_the_stamp_ink_fits_its_line():
    """The ink rasteriser's clocks, both windows' runs on a row together, on
    every look moment and every departure frame (the widest stamp, the rank
    letter at 2x, the punch-in, the station's name beside READY... GO!)."""
    views, sts = _game()
    cases = [(v, s) for _, v, s in _moments()]
    cases += [(views[i], sts[i]) for i, v in enumerate(views) if v.mode == Mode.M_DEPART]
    worst = 0
    for view, st in cases:
        fs = _fs(view, st)
        for y in range(600):
            n = sum(hudhw.z_ink_line(y, run)[1] for run in fs.zruns)
            worst = max(worst, n)
    assert 0 < worst <= BUDGET, worst


# ------------------------------------------------------------------ the screen program (hudprog)
from densha.gpu import hudprog                                         # noqa: E402


def _key_run(q):
    return (q.face, q.y, q.cells, tuple(int(x) for x in q.fill), q.clip, q.vscale, q.hscale)


def _key_arun(q):
    return (q.size, q.y, q.cells, q.vscale, tuple(int(x) for x in q.fill))


def _program_differs(view, st):
    """Where the sequencer's frame differs from hud2.frame_setup's: the
    shapes in order, every run list, the gauge, the alarm bar, the page."""
    st = st if st is not None else hud2.settle(view)
    a = _fs(view, st)
    b = hudprog.frame(view, st)
    out = []
    if a.shapes != b.shapes:
        out.append("shapes")
    for name, f in (("runs", _key_run), ("zruns", _key_run), ("over", _key_run), ("plates", _key_arun)):
        if [f(q) for q in getattr(a, name)] != [f(q) for q in getattr(b, name)]:
            out.append(name)
    if a.gauge != b.gauge:
        out.append("gauge")
    if (a.banner[3] if a.banner else None) != (b.banner[3] if b.banner else None):
        out.append("band")
    if (a.calib, a.calib_gold) != (b.calib, b.calib_gold):
        out.append("page")
    return out


def test_the_program_builds_every_look_moment():
    for name, view, st in _moments():
        assert not _program_differs(view, st), name


@pytest.mark.slow
def test_the_program_builds_every_frame_of_a_game():
    views, sts = _game()
    for i in range(len(views)):
        diff = _program_differs(views[i], sts[i])
        assert not diff, (i, int(views[i].mode), diff)


def _sweeps():
    """Views the game never shows but the hardware must: every switch posture
    class on the calibration page (random postures, both blink phases, with
    and without CONTROLLER READY), random drive-screen postures (notches,
    lamps, aspect, blink), every result-page frame count, the doors at every
    opening."""
    from densha.fixtures import CALIBRATION, PERFECT_STOP
    from densha.view import Banner
    rng = np.random.default_rng(7)
    out = []
    for sw in [0, 0xFFFF, 0x03FF, 0xFC00] + [int(x) for x in rng.integers(0, 1 << 16, 60)]:
        for fc in (0, 4):
            for ban in (Banner.BN_NONE, Banner.BN_CONTROLLER_READY):
                v = CALIBRATION.replace(sw=sw, frame_ctr=fc, banner=ban)
                out.append((v, hud2.settle(v, 20)))
    v = PERFECT_STOP.replace(mode=Mode.M_RESULT, dock=1)
    st = hud2.settle(v.replace(mode=Mode.M_SCORE), 20)
    for k in range(256):
        st = hud2.step(st, v)
        out.append((v.replace(frame_ctr=k & 7, time_late=(k >> 3) & 1, err_over=(k >> 4) & 1), st))
    from densha.fixtures import CRUISING
    from densha.view import Aspect
    for _ in range(160):
        v = CRUISING.replace(p_notch=int(rng.integers(0, 7)), b_notch=int(rng.integers(0, 9)),
                             power_cut=int(rng.integers(0, 2)), gap_mask=int(rng.integers(0, 1 << 16)),
                             ats=int(rng.integers(0, 2)), overspeed=int(rng.integers(0, 2)),
                             eb_armed=int(rng.integers(0, 2)), eb_dump=int(rng.integers(0, 2)),
                             aspect=Aspect(int(rng.integers(0, 3))), frame_ctr=int(rng.integers(0, 256)),
                             limit_bcd=(0x95, 0x45, 0x00)[int(rng.integers(0, 3))])
        out.append((v, hud2.settle(v, 20)))
    views, sts = _game()
    dep = [i for i, w in enumerate(views) if w.mode == Mode.M_DEPART]
    for wipe in range(0, 2 * 300 + 8, 3):
        out.append((views[dep[0]].replace(wipe=wipe, leg=(wipe >> 2) & 1), sts[dep[0]]))
    return out


def test_the_program_builds_the_frames_a_game_never_shows():
    for view, st in _sweeps():
        diff = _program_differs(view, st)
        assert not diff, (int(view.mode), hex(view.sw), view.wipe, st.rt, diff)


def test_every_program_entry_is_enabled_by_some_frame():
    """No dead ROM: each entry's condition holds on some frame of a game or
    of the sweeps."""
    views, sts = _game()
    shapes, texts, plates = hudprog.program()
    seen_s, seen_t = set(), set()
    cases = [(views[i], sts[i]) for i in range(0, len(views), 3)] + _sweeps()
    for v, st in cases:
        d, r = hudprog.flags(v, st)
        for n, e in enumerate(shapes):
            if hudprog._holds(e.cond, d):
                seen_s.add(n)
        for n, e in enumerate(texts):
            if hudprog._holds(e.cond, d):
                seen_t.add(n)
    assert len(seen_s) == len(shapes), sorted(set(range(len(shapes))) - seen_s)[:10]
    assert len(seen_t) == len(texts), sorted(set(range(len(texts))) - seen_t)[:10]
