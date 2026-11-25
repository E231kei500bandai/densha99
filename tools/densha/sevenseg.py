"""Densha 99 twin: seven_seg_mux, the eight-digit VMU (architecture §6, ruling R57).

Drafted with generative AI (Claude Opus, Stage 4 coder session).

Hardware path: integer only. Two halves, as in src/seven_seg_mux.vhd:
  format_view(v)  the eight glyph codes (index 0 = AN0) and the dp mask (bit d lit on
                  digit d) that one refresh shows
  scan(...)       the registered outputs an, seg, dp, cycle by cycle, as a change list

Scan (per slot of SLOT_CYCLES, digit d = 0..7 in order AN0..AN7, local slot count c):
  edge c = 0 of digit 0   snapshot := format_view(vw)       (one view per refresh)
  edge c = BLANK >> 1     seg, dp := the digit's glyph       (the middle of the dark gap)
  edge c = BLANK - 1      an := digit d on
  edge c = SLOT - 1       an := all dark
so a digit is lit SLOT - BLANK cycles and segments only change while every anode is dark.
"Cycle t" is the t-th rising edge after reset is released; a value "at t" is the value
after that edge.
"""
from . import hw
from .view import Mode, Banner

SLOT_CYCLES = 40_000            # 1 ms per digit at 40 MHz: 1.000 kHz slots, 125 Hz refresh
BLANK_CYCLES = 2_000            # first 50 us of each slot dark
DIGITS = 8

# glyph codes (5 bits): 0..9 digits, 10..15 a bad BCD nibble, then letters
G_BLANK, G_DASH, G_A, G_B, G_C, G_D, G_E, G_P, G_R, G_S, G_Y, G_O = range(16, 28)
# active-low seg(6..0) = CA..CG = a..g, as in the course leddec16
_DIGIT_SEG = (0b0000001, 0b1001111, 0b0010010, 0b0000110, 0b1001100,
              0b0100100, 0b0100000, 0b0001111, 0b0000000, 0b0000100)
_LETTER_SEG = (0b1111111, 0b1111110, 0b0001000, 0b1100000, 0b0110001, 0b1000010,
               0b0110000, 0b0011000, 0b1111010, 0b0100100, 0b1000100, 0b1100010)
SEG_ROM = _DIGIT_SEG + (0b1111110,) * 6 + _LETTER_SEG + (0b1111111,) * 4
CHAR = "0123456789------ -AbCdEPrSyo    "     # for pictures and test messages
RANK = (G_A, G_B, G_C, G_D, G_E, G_DASH, G_DASH, G_DASH)
DARK = (0xFF, 0x7F, 1)          # an, seg, dp after reset


def decode(g):
    return hw.rom(SEG_ROM, hw.u(g, 5, "glyph"), "SEG_ROM")


def _nib(x, k):
    return (x >> (4 * k)) & 0xF


def _suppress(x, n):
    """n BCD digits of x, most significant first blanked while zero; the last always
    shown. A nibble above 9 is non-zero (it shows as '-')."""
    out = []
    lead = True
    for k in range(n - 1, -1, -1):
        d = _nib(x, k)
        if lead and d == 0 and k > 0:
            out.append(G_BLANK)
        else:
            lead = False
            out.append(d)
    return out                  # most significant first


def format_view(v):
    """(glyphs, dp_mask): glyphs[d] for AN d."""
    hi = [G_BLANK] * 4          # AN7..AN4, most significant first
    lo = [G_BLANK] * 4          # AN3..AN0
    dp = 0
    if v.mode == Mode.M_CALIB:
        if v.banner == Banner.BN_CONTROLLER_READY:
            hi = [G_R, G_E, G_D, G_Y]
            lo = [G_P, G_A, G_S, G_S]
        else:
            hi = [G_P, G_BLANK, G_BLANK, hw.u(v.p_notch, 3, "p_notch")]
            lo = [G_B, G_BLANK, G_BLANK, hw.u(v.b_notch, 4, "b_notch")]
        if v.banner != Banner.BN_CONTROLLER_READY:
            dp = v.sw & 3                   # the two corner switches, as two dots
    elif v.mode == Mode.M_RESULT:
        hi = [hw.rom(RANK, hw.u(v.rank, 3, "rank"), "RANK"), G_BLANK]
        s = _suppress(hw.u(v.score_bcd, 24, "score_bcd"), 6)
        hi = hi + s[:2]
        lo = s[2:]
    else:
        if not (v.overspeed and (v.frame_ctr >> 3) & 1):
            hi = [G_BLANK] + _suppress(hw.u(v.speed_bcd, 12, "speed_bcd"), 3)
        if v.dock:
            e = hw.u(v.err_bcd, 12, "err_bcd")
            if e == 0:
                lo = [0, 0, 0, 0]
            else:
                # the first position is always a letter, never a nibble, so a bad
                # nibble's '-' cannot appear there
                # hundreds blanked when zero, tens and units always: "- 15", "o 08"
                h = _nib(e, 2)
                lo = [G_O if v.err_over else G_DASH, G_BLANK if h == 0 else h,
                      _nib(e, 1), _nib(e, 0)]
        elif v.err_over:
            lo = [G_O, G_DASH, G_DASH, G_DASH]
        else:
            d = hw.u(v.dist_bcd, 16, "dist_bcd")
            lo = [_nib(d, 3), _nib(d, 2), _nib(d, 1), _nib(d, 0)]
    msf = hi + lo                           # AN7 .. AN0
    glyphs = [msf[7 - d] for d in range(DIGITS)]
    return glyphs, dp


def _check(slot, blank):
    if blank < 3 or slot < blank + 2 or slot > 65536:
        raise ValueError("need 3 <= BLANK and BLANK + 2 <= SLOT <= 65536")


def _view_at(stim, t):
    v = stim[0][1]
    for c, w in stim:
        if c <= t:
            v = w
        else:
            break
    return v


def scan(stim, n, slot=SLOT_CYCLES, blank=BLANK_CYCLES, resets=()):
    """stim: [(cycle, View)] sorted, the first at cycle 0 (vw at edge t is the last
    entry with cycle <= t). resets: edges at which rst = '1'. Returns the change list
    [(t, an, seg, dp)] over edges 0..n-1; before the first change the outputs are DARK."""
    _check(slot, blank)
    changes = []
    state = DARK
    period = DIGITS * slot

    def put(t, st):
        if st != state:
            changes.append((t,) + st)
        return st

    starts = [0] + [r + 1 for r in sorted(resets)]
    ends = sorted(resets) + [n]
    for s, e in zip(starts, ends):
        if s > 0:
            state = put(s - 1, DARK)        # the reset edge
        base = s
        while base < e:
            glyphs, dpm = format_view(_view_at(stim, base))
            for d in range(DIGITS):
                b = base + d * slot
                seg = decode(glyphs[d])
                dpv = 0 if (dpm >> d) & 1 else 1
                for t, st in ((b + (blank >> 1), (0xFF, seg, dpv)),
                              (b + blank - 1, (0xFF ^ (1 << d), seg, dpv)),
                              (b + slot - 1, (0xFF, seg, dpv))):
                    if t < e:
                        state = put(t, st)
            base += period
    return changes
