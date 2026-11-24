"""Offline tables and the constants derived from them (architecture §3, §7)."""
import numpy as np

from densha import consts as C
from densha import tables


def test_reciprocal_div1000_exact_over_whole_range():
    # |dist_mm| of a signed(24 downto 0) is 0 .. 2^24
    x = np.arange(0, (1 << 24) + 1, dtype=np.int64)
    assert ((x * C.DIV1000_K) >> C.DIV1000_S == x // 1000).all()
    assert int(x[-1]) * C.DIV1000_K < (1 << C.DIV1000_PRODUCT_BITS)


def test_reciprocal_div10_exact_over_whole_range():
    x = np.arange(0, (1 << 24) + 1, dtype=np.int64)
    assert ((x * C.DIV10_K) >> C.DIV10_S == x // 10).all()
    assert int(x[-1]) * C.DIV10_K < (1 << C.DIV10_PRODUCT_BITS)


def test_kmh_display_constant():
    assert C.KMH_FROM_UV_K == (1 << C.KMH_FROM_UV_S) // C.UV_PER_KMH
    # Pins the contract formula as written (architecture §3). K = 14230 is the
    # floor of 2^32 / 301815, so an exact k km/h displays k - 1 (reported to the
    # orchestrator at M1; display-only, Stage 2 decides).
    for kmh in range(0, 101):
        shown = (kmh * C.UV_PER_KMH * C.KMH_FROM_UV_K) >> C.KMH_FROM_UV_S
        assert shown in (kmh - 1, kmh)


def test_projection_is_power_of_two_and_consts_agree_with_derivation():
    p = tables.build_params()
    assert p.fh == 1 << (C.LOG2_FOCAL + C.LOG2_CAM_H)
    assert p.z_min == C.Z_MIN and p.z_far == C.Z_FAR
    assert p.rq_bits == C.RQ_BITS
    # the quotient 2^(log2 FH + frac) / z fits RQ_BITS exactly when z >= Z_MIN
    num = 1 << (C.LOG2_FOCAL + C.LOG2_CAM_H + C.RQ_FRAC)
    assert num // C.Z_MIN < (1 << C.RQ_BITS)
    assert num // (C.Z_MIN - 1) >= (1 << C.RQ_BITS)
    assert num // C.Z_FAR == C.R_OBJ_MIN << C.RQ_FRAC


def test_zlut_is_floor_and_monotonic():
    """C2: ZLUT is floor(FH / r), so the divider's foot row and the ROM agree."""
    p = tables.build_params()
    assert len(p.zlut) == C.R_MAX + 2          # index 0 unused, 1..260
    for r in range(1, C.R_MAX + 2):
        assert p.zlut[r] == p.fh // r
        assert p.zlut[r] < (1 << C.ZLUT_BITS)
    assert all(p.zlut[r] > p.zlut[r + 1] for r in range(1, C.R_MAX + 1))


def test_alt_camera_derives_its_own_bounds():
    p = tables.build_params(log2_cam_h=10)
    assert p.fh == 1 << 19 and p.z_min == 1025 and p.z_far == 1 << 17


def test_hill_rom_fits():
    p = tables.build_params()
    assert len(p.hill) == C.H_ACTIVE >> C.HILL_COL_SHIFT
    assert all(0 <= h < (1 << C.HILL_BITS) for h in p.hill)
    assert max(p.hill) <= C.HILL_MAX


def test_gantry_slots_cover_every_visible_gantry():
    p = tables.build_params()
    pitch = 1 << C.GANTRY_PITCH_LOG2
    assert ((p.z_far - p.z_min) >> C.GANTRY_PITCH_LOG2) + 1 <= C.GANTRY_SLOTS
    assert pitch >= p.z_min


def test_route_is_ordered_and_starts_at_zero():
    pf = C.ROUTE
    assert len(pf) == 5
    assert [p.stopping for p in pf] == [1, 0, 1, 0, 1]
    assert pf[0].stop_line == 0 and pf[0].start == 0
    for a, b in zip(pf, pf[1:]):
        assert a.end < b.start
    for p in pf:
        assert p.start <= p.end < (1 << 24)
        if p.stopping:
            assert p.start <= p.stop_line <= p.end
    # one whistle sign before each passed local
    locals_ = [p for p in pf if not p.stopping]
    assert len(C.WHISTLE) == len(locals_)
    for w, p in zip(C.WHISTLE, locals_):
        assert w < p.start
