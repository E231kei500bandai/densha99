"""Stage 0b M1: the vertex stage (R40 condition 2: translation, mirror, yaw from
day one; the pose comes from the centreline table by pos_mm)."""
from fractions import Fraction

import numpy as np

from densha.gpu import consts as G
from densha.gpu import geom
from densha.gpu import tables as T
from densha.gpu import units as U


def test_trig_rom_is_exact_at_quarter_turns_and_fits_its_width():
    q = G.YAW_STEPS >> 2
    assert (T.SIN[0], T.SIN[q], T.SIN[2 * q], T.SIN[3 * q]) == (0, 1 << 14, 0, -(1 << 14))
    assert all(-(1 << (G.TRIG_BITS - 1)) <= v < (1 << (G.TRIG_BITS - 1)) for v in T.SIN + T.COS)


def test_yaw_is_the_exact_rotation_by_the_rom_values_floored():
    rng = np.random.default_rng(21)
    x = rng.integers(-(1 << 17), 1 << 17, 2000)
    z = rng.integers(-(1 << 17), 1 << 17, 2000)
    a = rng.integers(0, G.YAW_STEPS, 2000)
    for i in range(2000):
        xi, zi = int(x[i]), int(z[i])
        xr, zr = U.rot(xi, zi, int(a[i]))
        s, c = Fraction(T.SIN[int(a[i])], 1 << 14), Fraction(T.COS[int(a[i])], 1 << 14)
        assert xr == (xi * c + zi * s).__floor__()
        assert zr == (zi * c - xi * s).__floor__()


def test_an_instance_yawed_with_the_camera_lies_straight_ahead():
    for h in (0, 300, 1024, 2900):
        cam = (5000, 70000, h)
        d = 20000
        wx = 5000 + (d * T.SIN[h] >> 14)
        wz = 70000 + (d * T.COS[h] >> 14)
        inst = G.Instance(0, wx, 0, wz, h, 0)
        tx, ty, tz, rel = geom.instance_offset(inst, cam, G.EYE_H_DEFAULT)
        assert rel == 0 and abs(tx) <= 2 and abs(tz - d) <= 2 and ty == -G.EYE_H_DEFAULT


def test_mirror_reflects_model_x_before_yaw():
    class M(object):
        verts = np.asarray([[300, 10, 1000]], dtype=np.int64)
    off = (0, 0, 5000, 0)
    x0, _, z0 = geom.vertices(M, off, 0)
    x1, _, z1 = geom.vertices(M, off, 1)
    assert int(x0[0]) == 300 and int(x1[0]) == -300 and int(z0[0]) == int(z1[0]) == 6000


def test_straight_route_pose_is_the_identity_along_z():
    """Up to the first curve the line runs straight along z."""
    first = min(k for k, c in enumerate(T.CURVED) if c) << G.SECTION_LOG2
    for pos in (0, 12345, 300000, first):
        assert geom.pose(pos) == (0, pos, 0)


def test_projection_of_the_horizon_and_centre():
    r = U.rz_of(100000)
    assert geom.project(0, 0, r) == (G.CXB << 4, G.HZB << 4)
    # 1 m right at 10 m is F/10 = 51.2 px right of centre
    sx, _ = geom.project(1000, 0, U.rz_of(10000))
    assert abs(sx - ((G.CXB << 4) + 819)) <= 1
