"""View: the twin's mirror of view_t (architecture §5), field for field.

Same names, same order, same enum orders, each field with its bit width.
Construction validates every field; a value one past its width raises.
std_logic fields are 1-bit integers; std_logic_vector(15 downto 0) fields are
16-bit integers with bit i = switch i.
"""
from enum import IntEnum

from . import hw


class Mode(IntEnum):
    M_CALIB = 0
    M_DEPART = 1
    M_RUN = 2
    M_APPROACH = 3
    M_SCORE = 4
    M_RESULT = 5


class Aspect(IntEnum):
    A_GREEN = 0
    A_YELLOW = 1
    A_RED = 2
    A_CURVE = 3             # R140: green, a curve within 300 m or under the train


class Banner(IntEnum):
    BN_NONE = 0
    BN_CONTROLLER_READY = 1
    BN_READY_GO = 2
    BN_BRAKE_ZONE = 3
    BN_PERFECT = 4
    BN_GREAT = 5
    BN_LATE = 6
    BN_SHORT = 7
    BN_OVERRUN = 8
    BN_PASS_OK = 9              # R152 (was BN_BUFFER_COLLISION; R145 removed the buffer)
    BN_EMERGENCY = 10
    BN_ATS = 11
    BN_TIME_OVER = 12
    BN_STATION_AHEAD = 13
    BN_PASS_MISS = 14           # R152


class Jingle(IntEnum):
    J_NONE = 0
    J_DEPART = 1
    J_VICTORY = 2
    J_FAIL = 3


# (name, width in bits | enum class), in view_t order
FIELDS = (
    ("mode", Mode),
    ("frame_ctr", 8),
    ("pos_mm", 24),
    ("leg", 1),
    ("speed_bcd", 12),
    ("dist_bcd", 16),
    ("err_bcd", 12),
    ("err_over", 1),
    ("dock", 1),
    ("sw", 16),
    ("gap_mask", 16),
    ("p_notch", 3),
    ("b_notch", 4),
    ("eb_armed", 1),
    ("eb_dump", 1),
    ("power_cut", 1),
    ("overspeed", 1),
    ("ats", 1),
    ("aspect", Aspect),
    ("limit_bcd", 12),
    ("time_bcd", 16),
    ("time_late", 1),
    ("score_bcd", 24),
    ("banner", Banner),
    ("wipe", 10),
    ("rank", 3),
    ("fx_flash", 1),
    ("fx_shake", 1),
)
_NAMES = tuple(f[0] for f in FIELDS)


def _default(kind):
    return kind(0) if not isinstance(kind, int) else 0


class View(object):
    """Immutable, validated snapshot of everything one frame is drawn from."""

    __slots__ = _NAMES

    def __init__(self, **kw):
        unknown = set(kw) - set(_NAMES)
        if unknown:
            raise TypeError("View has no field(s) {}".format(sorted(unknown)))
        for name, kind in FIELDS:
            v = kw.get(name, _default(kind))
            if isinstance(kind, int):
                if isinstance(v, bool) or not isinstance(v, int) or isinstance(v, IntEnum):
                    raise hw.WidthError("{} must be a plain int, got {!r}".format(name, v))
                hw.u(v, kind, name)
            elif not isinstance(v, kind):
                raise hw.WidthError("{} must be a {} member, got {!r}".format(name, kind.__name__, v))
            object.__setattr__(self, name, v)

    def __setattr__(self, name, value):
        raise AttributeError("View is immutable; use replace()")

    def replace(self, **kw):
        d = self.as_dict()
        d.update(kw)
        return View(**d)

    def as_dict(self):
        return dict((n, getattr(self, n)) for n in _NAMES)

    def _key(self):
        return tuple(int(getattr(self, n)) for n in _NAMES)

    def __eq__(self, other):
        return isinstance(other, View) and self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    def __repr__(self):
        return "View({})".format(", ".join("{}={!r}".format(n, getattr(self, n))
                                           for n in _NAMES if int(getattr(self, n))))
