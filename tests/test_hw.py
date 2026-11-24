"""Width-checked integer helpers: Python must not hide a wrap the VHDL would suffer."""
import numpy as np
import pytest

from densha import hw


def test_unsigned_bounds():
    assert hw.u(0, 4) == 0
    assert hw.u(15, 4) == 15
    with pytest.raises(hw.WidthError):
        hw.u(16, 4)
    with pytest.raises(hw.WidthError):
        hw.u(-1, 4)


def test_signed_bounds():
    assert hw.s(-8, 4) == -8 and hw.s(7, 4) == 7
    with pytest.raises(hw.WidthError):
        hw.s(8, 4)
    with pytest.raises(hw.WidthError):
        hw.s(-9, 4)


def test_arithmetic_raises_instead_of_growing():
    assert hw.add(10, 5, 4) == 15
    with pytest.raises(hw.WidthError):
        hw.add(10, 6, 4)
    with pytest.raises(hw.WidthError):
        hw.sub(3, 4, 4)            # unsigned underflow
    assert hw.sub(3, 4, 4, signed=True) == -1
    with pytest.raises(hw.WidthError):
        hw.mul(255, 255, 15)
    assert hw.mul(255, 255, 16) == 65025


def test_operands_are_checked_too():
    with pytest.raises(hw.WidthError):
        hw.add(-1, 1, 4)           # unsigned operand is negative


def test_rom_read_never_wraps_negative_index():
    rom = (1, 2, 3)
    assert hw.rom(rom, 2) == 3
    with pytest.raises(hw.WidthError):
        hw.rom(rom, -1)
    with pytest.raises(hw.WidthError):
        hw.rom(rom, 3)


def test_array_check():
    hw.check_array(np.array([0, 4095]), 12)
    with pytest.raises(hw.WidthError):
        hw.check_array(np.array([0, 4096]), 12)
    with pytest.raises(hw.WidthError):
        hw.check_array(np.array([-1]), 12)


def test_array_check_refuses_non_integer_dtypes():
    with pytest.raises(hw.WidthError):
        hw.check_array(np.array([1.0, 2.0]), 12)
    with pytest.raises(hw.WidthError):
        hw.check_array(np.array([True, False]), 12)
