"""View mirrors view_t field for field (architecture §5); every field is
width-checked on construction."""
import pytest

from densha import hw
from densha.view import FIELDS, View, Mode, Aspect, Banner

VHDL_ORDER = ["mode", "frame_ctr", "pos_mm", "leg", "speed_bcd", "dist_bcd", "err_bcd",
              "err_over", "dock", "sw", "gap_mask", "p_notch", "b_notch", "eb_armed",
              "eb_dump", "power_cut", "overspeed", "ats", "aspect", "limit_bcd", "time_bcd",
              "time_late", "score_bcd", "banner", "wipe", "rank", "fx_flash", "fx_shake"]


def test_fields_mirror_view_t_in_order():
    assert [f[0] for f in FIELDS] == VHDL_ORDER


def test_enum_orders_are_the_encoding():
    assert [m.name for m in Mode] == ["M_CALIB", "M_DEPART", "M_RUN", "M_APPROACH",
                                       "M_SCORE", "M_RESULT"]
    assert [a.name for a in Aspect] == ["A_GREEN", "A_YELLOW", "A_RED", "A_CURVE"]
    assert [b.name for b in Banner] == [
        "BN_NONE", "BN_CONTROLLER_READY", "BN_READY_GO", "BN_BRAKE_ZONE", "BN_PERFECT",
        "BN_GREAT", "BN_LATE", "BN_SHORT", "BN_OVERRUN", "BN_PASS_OK",
        "BN_EMERGENCY", "BN_ATS", "BN_TIME_OVER", "BN_STATION_AHEAD", "BN_PASS_MISS"]
    assert int(Mode.M_CALIB) == 0 and int(Banner.BN_TIME_OVER) == 12


def test_default_view_is_all_zero_calib():
    v = View()
    assert v.mode == Mode.M_CALIB and v.pos_mm == 0 and v.banner == Banner.BN_NONE


INT_FIELDS = [(name, kind) for name, kind in FIELDS if isinstance(kind, int)]


@pytest.mark.parametrize("name,bits", INT_FIELDS)
def test_max_value_accepted(name, bits):
    v = View(**{name: (1 << bits) - 1})
    assert getattr(v, name) == (1 << bits) - 1


@pytest.mark.parametrize("name,bits", INT_FIELDS)
def test_one_past_width_raises(name, bits):
    with pytest.raises(hw.WidthError):
        View(**{name: 1 << bits})
    with pytest.raises(hw.WidthError):
        View(**{name: -1})


@pytest.mark.parametrize("name,enum", [(n, k) for n, k in FIELDS if not isinstance(k, int)])
def test_enum_fields_reject_non_members(name, enum):
    with pytest.raises(hw.WidthError):
        View(**{name: len(enum)})
    with pytest.raises(hw.WidthError):
        View(**{name: 0})       # a bare int is not a member either


def test_unknown_field_raises():
    with pytest.raises(TypeError):
        View(speed=3)


def test_view_is_immutable_and_replace_revalidates():
    v = View(pos_mm=5)
    with pytest.raises(AttributeError):
        v.pos_mm = 6
    assert v.replace(pos_mm=6).pos_mm == 6 and v.pos_mm == 5
    with pytest.raises(hw.WidthError):
        v.replace(pos_mm=1 << 24)


def test_equality_and_hash():
    assert View(pos_mm=7) == View(pos_mm=7)
    assert hash(View(pos_mm=7)) == hash(View(pos_mm=7))
    assert View(pos_mm=7) != View(pos_mm=8)
