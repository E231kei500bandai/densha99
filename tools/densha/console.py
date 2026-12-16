"""Densha 99 twin: console_input (architecture §6, ruling R47).

Drafted with generative AI (Claude Opus, Stage 2 coder session).

Inputs are an 18-bit word: bits 15..0 the switches, BTNC_BIT and BTNU_BIT the
buttons. Cycle convention shared with the testbenches: a pin event (c, word)
holds from cycle c on (driven just after rising edge c, first sampled at edge
c+1). Each input goes through two synchroniser flip-flops and a counter, so the
debouncer sees the pin value of cycle c at edge c+3. The debounced level q flips
at the N-th consecutive edge on which that value differs from q (N + 2 cycles
from pin to q). The frame snapshot taken for a frame_tick in cycle T is the q
held after edge T; outputs are valid with `done` in cycle T+1.
"""
from collections import namedtuple

from . import consts as C
from . import hw

N_INPUTS = 18
BTNC_BIT = 16
BTNU_BIT = 17
SYNC_STAGES = 2
DEB_BITS = 19                   # counter 0 .. DEBOUNCE_CYCLES - 1 = 399 999

THROTTLE = (10, 11, 12, 13, 14, 15)    # sweep order: base first (R138: P1 is SW10)
BRAKES = (9, 8, 7, 6, 5, 4, 3, 2)

Snap = namedtuple("Snap", "sw btnc btnu p b armed dump gap")


def bit(x, i):
    return (x >> i) & 1


def popcount(x, bits):
    n = 0
    for i in bits:
        n += bit(x, i)
    return n


def p_notch(sw):
    return hw.u(popcount(sw, THROTTLE), 3, "p_notch")


def b_notch(sw):
    return hw.u(popcount(sw, BRAKES), 4, "b_notch")


def gap_mask(sw):
    """Bit i set when switch i is down and a switch later in its bank's sweep
    (further from the base SW10 / SW9) is up: switch i was skipped."""
    g = 0
    for bank in (THROTTLE, BRAKES):
        later_up = 0
        for i in reversed(bank):            # walk from the far end towards the base
            if not bit(sw, i) and later_up:
                g |= 1 << i
            later_up |= bit(sw, i)
    return g


def eb_armed(sw):
    """R138: the rest position, SW1 up and SW0 down."""
    return bit(sw, 1) & (1 - bit(sw, 0))


def eb_dump(sw):
    """R138: both flipped from rest, SW1 down and SW0 up; one alone does nothing."""
    return (1 - bit(sw, 1)) & bit(sw, 0)


def snapshot(word):
    hw.u(word, N_INPUTS, "console word")
    sw = word & 0xFFFF
    return Snap(sw, bit(word, BTNC_BIT), bit(word, BTNU_BIT), p_notch(sw), b_notch(sw),
                eb_armed(sw), eb_dump(sw), gap_mask(sw))


def leds(s, strobe_en, blink):
    led = s.sw
    if strobe_en:
        if blink:
            led |= s.gap
        else:
            led &= ~s.gap & 0xFFFF
        if s.dump:
            led = (led & 0xFC00) | (0x03FF if blink else 0)
    return led


def rgb_gate(s, strobe_en, blink):
    """1 while LD16/LD17 red strobe; the VHDL lights them 1 cycle in 2^RGB_DIM_LOG2."""
    return 1 if (strobe_en and s.dump and blink) else 0


# ---------------------------------------------------------------- debounce
def deb_tracks(events, n):
    """Per input, the edges at which q flips: a list of (edge, level).
    `events` is a cycle-sorted list of (cycle, word); the pins are 0 before the first."""
    hw.u(n - 1, DEB_BITS, "DEBOUNCE_CYCLES - 1")
    tracks = []
    for i in range(N_INPUTS):
        changes, last = [], 0
        for c, w in events:
            v = bit(w, i)
            if v != last:
                changes.append((c + SYNC_STAGES + 1, v))   # first edge that sees it
                last = v
        flips, q = [], 0
        for k, (edge, v) in enumerate(changes):
            end = changes[k + 1][0] if k + 1 < len(changes) else None
            if v != q:
                flip = edge + n - 1                          # N-th differing edge
                if end is None or flip < end:
                    flips.append((flip, v))
                    q = v
        tracks.append(flips)
    return tracks


def debounced(tracks, edge):
    """The debounced 18-bit word held after `edge`."""
    word = 0
    for i, flips in enumerate(tracks):
        q = 0
        for e, v in flips:
            if e <= edge:
                q = v
            else:
                break
        word |= q << i
    return word
