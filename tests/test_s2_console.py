"""Stage 2 twin: console input (architecture §6 console_input, ruling R47).

Drafted with generative AI (Claude Opus, Stage 2 coder session).
"""
import pytest

from densha import consts as C
from densha import console as K

SW = lambda *bits: sum(1 << b for b in bits)          # noqa: E731


# --------------------------------------------------------- notches and gaps
def test_popcount_notches():
    assert K.p_notch(SW(10, 11, 12)) == 3 and K.b_notch(SW(10, 11, 12)) == 0
    assert K.p_notch(0xFC00) == 6 and K.b_notch(0x03FC) == 8
    assert K.b_notch(SW(1, 0)) == 0 and K.p_notch(SW(9, 1, 0)) == 0


def test_gap_example_from_direction():
    # SW9, SW7, SW6 up: B3, and SW8 is the missed switch
    sw = SW(9, 7, 6)
    assert K.b_notch(sw) == 3 and K.gap_mask(sw) == SW(8)


def test_gap_base_switch_down():
    # throttle base SW10 down with SW11 up: SW10 is the missed one (R138)
    assert K.gap_mask(SW(11)) == SW(10)
    assert K.gap_mask(SW(12)) == SW(10, 11)
    assert K.gap_mask(SW(2)) == SW(9, 8, 7, 6, 5, 4, 3)


def gap_reference(sw):
    """Independent statement of the rule: bit i set when switch i is down and
    some switch later in its bank's sweep (towards SW15 / SW2) is up."""
    out = 0
    for bank in (range(10, 16), range(9, 1, -1)):
        order = list(bank)
        for n, i in enumerate(order):
            later_up = any((sw >> j) & 1 for j in order[n + 1:])
            if not (sw >> i) & 1 and later_up:
                out |= 1 << i
    return out


def test_gap_exhaustive():
    bad = [sw for sw in range(1 << 16) if K.gap_mask(sw) != gap_reference(sw)]
    assert not bad, (len(bad), bad[:3])
    # a contiguous bar from the base never flags
    for p in range(7):
        for b in range(9):
            sw = (((1 << p) - 1) << 10) | ((((1 << b) - 1) << (10 - b)) & 0x3FC)
            assert K.gap_mask(sw) == 0 and K.p_notch(sw) == p and K.b_notch(sw) == b


def test_emergency_decode():
    # R138: rest SW1 up, SW0 down; fired by both flipped; one switch alone does nothing
    assert (K.eb_armed(SW(1)), K.eb_dump(SW(1))) == (1, 0)
    assert (K.eb_armed(SW(0)), K.eb_dump(SW(0))) == (0, 1)
    assert (K.eb_armed(SW(1, 0)), K.eb_dump(SW(1, 0))) == (0, 0)
    assert (K.eb_armed(0), K.eb_dump(0)) == (0, 0)


# ------------------------------------------------------------------- LEDs
def test_leds_mirror_without_strobe():
    for sw in (0, 0xFFFF, SW(9, 7, 6), SW(1, 0) | 0x03FC):
        s = K.snapshot(sw)
        assert K.leds(s, 0, 1) == sw and K.leds(s, 0, 0) == sw and K.rgb_gate(s, 0, 1) == 0


def test_gap_led_blinks():
    s = K.snapshot(SW(9, 7, 6))
    assert K.leds(s, 1, 1) == SW(9, 8, 7, 6)
    assert K.leds(s, 1, 0) == SW(9, 7, 6)


def test_dump_strobes_ten_leds_and_rgb():
    s = K.snapshot(SW(10, 11, 9, 8, 0))
    assert K.leds(s, 1, 1) == SW(10, 11) | 0x03FF
    assert K.leds(s, 1, 0) == SW(10, 11)
    assert K.rgb_gate(s, 1, 1) == 1 and K.rgb_gate(s, 1, 0) == 0
    assert K.rgb_gate(K.snapshot(SW(1)), 1, 1) == 0


def test_snapshot_buttons():
    s = K.snapshot(SW(K.BTNC_BIT, K.BTNU_BIT, 3))
    assert (s.sw, s.btnc, s.btnu) == (SW(3), 1, 1)


# --------------------------------------------------------------- debounce
N = 16


def deb(events, edge, n=N):
    return K.debounced(K.deb_tracks(events, n), edge)


@pytest.mark.parametrize("bit", [0, 9, 15, K.BTNC_BIT, K.BTNU_BIT])
def test_pulse_of_n_minus_1_never_appears(bit):
    ev = [(100, 1 << bit), (100 + N - 1, 0)]
    assert all(deb(ev, e) == 0 for e in range(0, 200))


@pytest.mark.parametrize("bit", [0, 9, 15, K.BTNC_BIT, K.BTNU_BIT])
def test_pulse_of_n_appears_after_n_plus_2(bit):
    ev = [(100, 1 << bit), (100 + N, 0)]
    assert deb(ev, 100 + N + 1) == 0 and deb(ev, 100 + N + 2) == 1 << bit
    # and goes again N + 2 after the pin falls
    assert deb(ev, 100 + 2 * N + 1) == 1 << bit and deb(ev, 100 + 2 * N + 2) == 0


def test_bounce_train_then_settle():
    ev, c, v = [], 50, 0
    for gap in (3, 7, 1, 15, 2, 9, 4, 11):          # every run shorter than N
        v ^= 1 << 5
        ev.append((c, v))
        c += gap
    ev.append((c, 1 << 5))                            # settles high at cycle c
    tr = K.deb_tracks(ev, N)
    assert all(K.debounced(tr, e) == 0 for e in range(c + N + 2))
    assert K.debounced(tr, c + N + 2) == 1 << 5


def test_debounce_full_length():
    n = C.DEBOUNCE_CYCLES
    assert n == 400000
    ev = [(10, 1)]
    assert deb(ev, 10 + n + 1, n) == 0 and deb(ev, 10 + n + 2, n) == 1


def test_inputs_are_independent():
    ev = [(10, SW(3)), (12, SW(3, 12)), (10 + N - 1, SW(12))]
    tr = K.deb_tracks(ev, N)
    assert K.debounced(tr, 12 + N + 2) == SW(12)
