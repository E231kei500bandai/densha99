"""Width-checked integer arithmetic for the twin's hardware path.

Every intermediate value the VHDL would hold in a register or a wire goes
through one of these, with the width that register will be declared with.
An out-of-range value raises WidthError: Python must never quietly grow a
number that the hardware would wrap (architecture §1 rule 6, §9).
"""


class WidthError(OverflowError):
    pass


def u(v, bits, name=""):
    """unsigned(bits-1 downto 0)"""
    if v < 0 or v >= (1 << bits):
        raise WidthError("{} = {} does not fit unsigned({})".format(name or "value", v, bits))
    return v


def s(v, bits, name=""):
    """signed(bits-1 downto 0)"""
    lim = 1 << (bits - 1)
    if v < -lim or v >= lim:
        raise WidthError("{} = {} does not fit signed({})".format(name or "value", v, bits))
    return v


def chk(v, bits, signed=False, name=""):
    return s(v, bits, name) if signed else u(v, bits, name)


def add(a, b, bits, signed=False, name=""):
    chk(a, bits, signed, name + ".a")
    chk(b, bits, signed, name + ".b")
    return chk(a + b, bits, signed, name)


def sub(a, b, bits, signed=False, name=""):
    chk(a, bits, signed, name + ".a")
    chk(b, bits, signed, name + ".b")
    return chk(a - b, bits, signed, name)


def mul(a, b, bits, signed=False, name=""):
    """Product register of `bits`; operands must fit it as well."""
    chk(a, bits, signed, name + ".a")
    chk(b, bits, signed, name + ".b")
    return chk(a * b, bits, signed, name)


def rom(table, idx, name="rom"):
    """A ROM read. A Python negative index would silently wrap; a ROM cannot."""
    if idx < 0 or idx >= len(table):
        raise WidthError("{}[{}] outside 0..{}".format(name, idx, len(table) - 1))
    return table[idx]


def check_array(arr, bits, signed=False, name="array"):
    """Width check for a vectorised (per-column) value: the register it stands
    for must hold every element."""
    if arr.dtype.kind not in ("i", "u"):
        raise WidthError("{} has dtype {}; the hardware path is integers only".format(
            name, arr.dtype))
    if arr.size == 0:
        return arr
    lo = int(arr.min())
    hi = int(arr.max())
    chk(lo, bits, signed, name + ".min")
    chk(hi, bits, signed, name + ".max")
    return arr
