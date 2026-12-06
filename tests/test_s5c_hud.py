"""Stage 5c (ruling R79): the new HUD face in the twin (gpu/hud2.py,
gpu/hudart2.py), composed by hud2.compose beside the unchanged scanout.compose.

Behaviours: the typeface's metrics (a pixel belongs to one cell, ink inside
its advance), the colour arithmetic (exact ends, no carries), the needle's
follower (settles exactly, never overshoots a step, the start sweep), the
banner clock (entry, exit, same-class swap), the layout (no two cells of a
size overlap on any row), the ROM budget, and the rule that no 8 x 8 glyph is
drawn by the 3D build's face 2. Frames are compared by counts, never by ==
on a whole frame.

Drafted with generative AI (Claude Opus, Stage 5c coder session)."""
import numpy as np
import pytest

from densha import consts as C
from densha import render
from densha.fixtures import CALIBRATION, CRUISING, PERFECT_STOP, STATION_STOP
from densha.gpu import consts as G
from densha.gpu import engine, hud2, hudart2 as A, resources, scanout
from densha.view import Banner, Mode

LOOK = G.LOOK_DEFAULT


# ------------------------------------------------------------------ type
@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_glyph_ink_lies_inside_its_advance(size):
    """A pixel belongs to exactly one cell: every stored column at or past a
    glyph's advance is empty on every row."""
    f = A.FONTS[size]
    for code in range(len(A.NAMES)):
        slot = f.slots[code]
        if slot < 0:
            continue
        g = f.rom[slot]
        a = f.adv[code]
        assert a > 0, A.NAMES[code]
        if a < f.size.cell:
            assert int(np.count_nonzero(g[:, a:])) == 0, (size, A.NAMES[code])


@pytest.mark.parametrize("size", ["L", "M", "D"])
def test_glyph_rows_and_codes(size):
    f = A.FONTS[size]
    assert f.rom.min() >= 0 and f.rom.max() <= 3
    h = f.rom[f.slots[A.CODES["H"]]]
    rows = np.nonzero(h.any(axis=1))[0]
    assert rows[0] <= 1 and abs(int(rows[-1]) - (f.size.cap - 1)) <= 1, (size, rows[0], rows[-1])
    # the italic offset falls by at most one column a row, top to bottom
    d = np.diff(np.asarray(f.off))
    assert ((d == 0) | (d == -1)).all()
    # more than one bit of coverage at the edges (R79: no 1-bit glyph)
    assert set(np.unique(f.rom)) == {0, 1, 2, 3}


def test_code_space_and_tabular_digits():
    assert len(A.NAMES) <= 64
    for size in ("L", "M", "D"):
        f = A.FONTS[size]
        assert len({f.adv[A.CODES[d]] for d in "0123456789"}) == 1


def test_rom_budget():
    """At most 6 RAMB36 (12 halves) added to the 120 in use, counted like
    gpu/resources.py (by block shape); the old face's two ROMs go."""
    new = sum(resources.lanes(d, w, p)[0] for _, d, w, p, _ in A.roms())
    old = sum(r[4] for r in resources.table()[0] if r[0] in ("HUD numerals", "banner font"))
    assert old == 3
    assert new - old <= 12, (new, old)


# ------------------------------------------------------------------ colour
def test_lerp_ends_are_exact():
    v = np.arange(4096, dtype=np.int64)
    assert np.array_equal(hud2.lerp8(v, 0x5A3, 0), v)
    assert int((hud2.lerp8(v, 0x5A3, 8) != 0x5A3).sum()) == 0
    m = hud2.lerp8(np.int64(0x000), np.int64(0xFFF), np.int64(4))
    assert int(m) == 0x888


@pytest.mark.parametrize("level,tint", [(1, 0x013), (2, 0x001), (2, 0x012), (3, 0x013), (3, 0x012),
                                        (3, 0x400), (3, 0x800), (3, 0x101)])
def test_glass_never_carries(level, tint):
    v = np.arange(4096, dtype=np.int64)
    g = hud2.glass(v, level, tint)
    for sh in (8, 4, 0):
        keep = (v >> sh) & 15
        got = (g >> sh) & 15
        assert int((got > keep + ((tint >> sh) & 15)).sum()) == 0
    assert int(g.max()) <= 0xFFF


# ------------------------------------------------------------------ needle
def _deg(st):
    return st.nd >> hud2.FINE


def test_needle_settles_exactly_on_every_speed():
    for kmh in (0, 1, 9, 45, 85, 95, 100, 120):
        bcd = int(str(kmh), 16)
        st = hud2.settle(CRUISING.replace(speed_bcd=bcd), frames=200)
        assert st.nd == (kmh * A.ANG_PER_KMH) << hud2.FINE, kmh
    st = hud2.settle(CRUISING.replace(speed_bcd=0x999), frames=300)
    assert _deg(st) == hud2.PEG_KMH * A.ANG_PER_KMH


def test_needle_never_overshoots_a_step_and_stops_on_zero():
    st = hud2.settle(CRUISING, frames=200)                   # 85 km/h
    v0 = CRUISING.replace(speed_bcd=0)
    prev = st.nd
    for k in range(120):
        st = hud2.step(st, v0)
        assert 0 <= st.nd <= prev
        prev = st.nd
    assert st.nd == 0 and st.m == 0


def test_needle_moves_smoothly_on_a_ramp():
    """speed_bcd climbing 1 km/h every 12 frames: the needle moves every
    frame by less than half a km/h, never backwards."""
    st = hud2.RESET
    prev = 0
    for k in range(12 * 40):
        kmh = k // 12
        st = hud2.step(st, CRUISING.replace(speed_bcd=int(str(kmh), 16)))
        step = st.nd - prev
        assert 0 <= step < (A.ANG_PER_KMH << hud2.FINE) >> 1, (k, step)
        prev = st.nd


def test_start_sweep_runs_while_the_shutter_is_open():
    v = CRUISING.replace(mode=Mode.M_DEPART, speed_bcd=0, banner=Banner.BN_READY_GO, wipe=600)
    st = hud2.RESET
    peak = 0
    for k in range(120):
        st = hud2.step(st, v)
        peak = max(peak, st.nd)
    assert peak >= (90 * A.ANG_PER_KMH) << hud2.FINE
    # and it is back near zero when the run starts
    assert st.nd < (2 * A.ANG_PER_KMH) << hud2.FINE


# ------------------------------------------------------------------ banners
def test_banner_entry_and_exit_take_their_frames():
    none = STATION_STOP.replace(banner=Banner.BN_NONE)
    st = hud2.settle(none, 4)
    seen = []
    for k in range(len(A.BAND_OPEN) + 2):
        st = hud2.step(st, STATION_STOP)
        fs = hud2.frame_setup(STATION_STOP, st)
        y0, y1 = fs.banner[1][0], fs.banner[1][1]
        seen.append(y1 - y0)
    assert seen[0] == 0 and seen[len(A.BAND_OPEN) - 1] == hud2.WARN_H
    assert seen == sorted(seen)
    # leaving: EXIT_FRAMES frames closing, then nothing
    hs = []
    for k in range(A.EXIT_FRAMES + 2):
        st = hud2.step(st, none)
        fs = hud2.frame_setup(none, st)
        hs.append(0 if fs.banner is None else fs.banner[1][1] - fs.banner[1][0])
    assert hs[0] < hud2.WARN_H and hs[-1] == 0 and hs == sorted(hs, reverse=True)
    assert st == hud2.State(st.m, st.nd, 0, 0, 0)


def test_same_class_change_keeps_the_band_open():
    st = hud2.settle(STATION_STOP, 30)
    em = STATION_STOP.replace(banner=Banner.BN_EMERGENCY)
    st = hud2.step(st, em)
    assert st.ban == Banner.BN_EMERGENCY and st.lt == 0 and st.bt == hud2.SWAP_BT
    fs = hud2.frame_setup(em, st)
    assert fs.banner[1][1] - fs.banner[1][0] == hud2.WARN_H


def test_class_change_exits_then_enters():
    st = hud2.settle(STATION_STOP, 30)
    st = hud2.step(st, PERFECT_STOP)
    assert st.ban == Banner.BN_BRAKE_ZONE and st.lt == 1
    for _ in range(A.EXIT_FRAMES):
        st = hud2.step(st, PERFECT_STOP)
    assert st.ban == Banner.BN_PERFECT and st.bt == 0 and st.lt == 0


@pytest.mark.parametrize("b", list(Banner))
def test_every_banner_sets_up(b):
    v = CRUISING.replace(banner=b)
    st = hud2.RESET
    for _ in range(40):
        st = hud2.step(st, v)
        hud2.frame_setup(v, st)


# ------------------------------------------------------------------ layout
WORST = (
    CRUISING.replace(power_cut=1, gap_mask=0xFFFF, ats=1, overspeed=1, eb_armed=1, time_late=1,
                     time_bcd=0x9599, speed_bcd=0x124, dist_bcd=0x9999, frame_ctr=0x04,
                     score_bcd=0x999999, banner=Banner.BN_EMERGENCY, eb_dump=1),
    STATION_STOP.replace(leg=1, frame_ctr=0x04, speed_bcd=0, b_notch=0, sw=0),
    PERFECT_STOP.replace(mode=Mode.M_RESULT, rank=4, err_bcd=0x999, err_over=1),
    PERFECT_STOP.replace(banner=Banner.BN_GREAT, err_over=1, err_bcd=0x100),
    CALIBRATION,
    CALIBRATION.replace(sw=0x03FF, banner=Banner.BN_CONTROLLER_READY, frame_ctr=0x04),
)


@pytest.mark.parametrize("k", range(len(WORST)))
def test_no_two_cells_of_a_size_overlap_on_a_row(k):
    v = WORST[k]
    fs = hud2.frame_setup(v, hud2.settle(v, 60))
    for size in ("L", "M", "D"):
        f = A.FONTS[size]
        span = f.size.rows + f.size.shadow
        for y in range(C.V_ACTIVE):
            iv = []
            for run in fs.runs:
                r = y - run.y
                if run.size != size or not (0 <= r < span):
                    continue
                for x, code in run.cells:
                    if f.adv[code] and code:
                        iv.append((x, x + f.adv[code], run.y))
            iv.sort()
            for a, b in zip(iv, iv[1:]):
                assert a[1] <= b[0], (size, y, a, b)


def test_text_stays_on_screen():
    for v in WORST:
        fs = hud2.frame_setup(v, hud2.settle(v, 60))
        for run in fs.runs:
            f = A.FONTS[run.size]
            for x, code in run.cells:
                assert 0 <= x + min(f.off) and x + f.adv[code] + max(f.off) <= C.H_ACTIVE, run
            assert 0 <= run.y and run.y + f.size.rows + f.size.shadow <= C.V_ACTIVE


# ------------------------------------------------------------------ gauge
def test_sincos_quadrants():
    for a in range(0, A.ANG_TURN, 7):
        s, c = hud2.sincos(a)
        r2 = s * s + c * c
        assert abs(r2 - (1 << 28)) < (1 << 16), a
    assert hud2.sincos(0) == (0, 1 << 14)
    assert hud2.sincos(A.ANG_QUARTER) == (1 << 14, 0)


def test_tick_rom_is_one_octant():
    """Folded by |X|, |Y| and their swap, the ticks are mirror-symmetric about
    the gauge's vertical axis on every row above the gap."""
    g = hud2.Gauge(1 << 14, 0, 1 << 14, 0, False, False)
    for y in range(A.GAUGE_CY - 85, A.GAUGE_CY, 3):
        row = hud2.gauge_row(y, g, np.zeros(C.H_ACTIVE, dtype=np.int64))
        lo, hi = A.GAUGE_CX - 95, A.GAUGE_CX + 95
        left = row[lo:A.GAUGE_CX]
        right = row[A.GAUGE_CX:hi][::-1]
        # the chrome is lit from the top left, so compare where ticks are drawn only
        t = (left == right) | (left < 0x400) | (right < 0x400)
        assert t.all() or int((~t).sum()) < 40


# ------------------------------------------------------------------ no 8 x 8
@pytest.mark.slow
@pytest.mark.parametrize("view", [CRUISING, PERFECT_STOP, CALIBRATION,
                                  STATION_STOP.replace(mode=Mode.M_DEPART, wipe=300,
                                                       banner=Banner.BN_READY_GO)])
def test_face_two_draws_no_8x8_glyph(monkeypatch, view):
    """With face 2 the flat renderer's text engine is never reached."""
    buf = engine.render_view(view)[1]

    def boom(*a, **k):
        raise AssertionError("8 x 8 text drawn")
    monkeypatch.setattr(render, "_text", boom)
    f = hud2.compose(buf, view, LOOK)
    assert f.shape == (C.V_ACTIVE, C.H_ACTIVE) and int(f.max()) <= 0xFFF


@pytest.mark.slow
def test_old_face_untouched_beside_the_new():
    """scanout.compose still draws the Stage 0b face (the VHDL equals it); the
    new face differs from it in the HUD rows and nowhere in the view's middle."""
    buf = engine.render_view(CRUISING)[1]
    old = scanout.compose(buf, CRUISING, LOOK)
    new = hud2.compose(buf, CRUISING, LOOK)
    assert int((old[:80] != new[:80]).sum()) > 1000
    mid = (slice(110, 380), slice(0, 600))
    assert int((old[mid] != new[mid]).sum()) == 0
