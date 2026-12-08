"""Stage 5c round 11 (rulings R117 - R119): candidate G built in the twin.

Behaviours: G's type as ROM art (sizes as G's, coverage depth a per-face
constant, the budget, at most two cells under a pixel, confusion pairs held
apart at 1:1), the stamp's 1-bit ink and its derived outline (no lone pixel,
no hole), and the frame (written as the milestones land).

Drafted with generative AI (Claude Opus, Stage 5c coder session)."""
import numpy as np
import pytest

from densha.gpu import hud2, hudart2 as A, resources

LOOK_SPECS = {      # tools/s5c_r10.py at 63945229 (candidate G): cap stem bar sx slant outline shadow gap
    "H": (54, 10.5, 8.5, 5.2, 0.26, 2, 3, 2.8), "W": (28, 5.6, 4.7, 2.8, 0.26, 2, 2, 2.4),
    "T": (15, 3.4, 3.0, 2.1, 0.22, 2, 2, 2.5), "Z": (42, 8.6, 7.0, 4.4, 0.26, 3, 3, 3.5),
    "Q": (13, 3.0, 2.6, 1.9, 0.0, 2, 0, 2.0), "P": (12, 2.0, 1.8, 1.6, 0.0, 0, 0, 2.0),
}


def test_faces_are_gs_sizes():
    assert {n: tuple(s) for n, s in A.VFACES.items()} == LOOK_SPECS


def test_depth_is_one_constant_per_face():
    """R118 / R119: 2 bits for the numbers and labels, 1 bit for the stamp's
    ink and the lamp face; every texel fits its face's depth."""
    assert A.VDEPTH == {"H": 2, "W": 2, "T": 2, "Z": 1, "Q": 2, "P": 1}
    assert A.VDERIVED == ("Z",)
    for n, f in A.VF.items():
        assert f.depth == A.VDEPTH[n] and int(f.rom.max()) < (1 << f.depth) and int(f.rom.min()) >= 0
        if f.depth == 2:
            assert A.VEDGE[n] in ("ink", "outer")


def test_rom_budget():
    """126 RAMB36 with no headroom: the face's Block RAM (LUT-sized tables
    excluded) at most 15 halves against round 9's freed 3; fonts 12."""
    halves = {n: resources.lanes(d, w, p)[0] for n, d, w, p, _ in A.roms() if not resources.in_luts(d, w)}
    old = sum(r[4] for r in resources.table()[0] if r[0] in ("HUD numerals", "banner font"))
    assert old == 3
    assert sum(halves.values()) - old <= 12, halves
    fonts = sum(v for n, v in halves.items() if n.startswith("HUD face"))
    assert fonts == 12, halves


@pytest.mark.parametrize("name", sorted(A.VFACES))
def test_at_most_two_cells_under_a_pixel(name):
    """Two ROM reads a pixel: no glyph's ink, outline or shadow reaches past
    the cell after next, whatever follows it."""
    f = A.VF[name]
    adv_min = min(f.adv[A.CODES[c]] for c in A.VCHARS[name])
    for c in A.VCHARS[name]:
        slot = f.slots[A.CODES[c]]
        right = max(e[1] for e in f.ext[slot])
        assert right <= f.adv[A.CODES[c]] + adv_min, (c, right)


PAIRS = (("B", "8"), ("0", "O"), ("0", "D"), ("O", "D"), ("5", "S"), ("1", "I"), ("G", "6"))
MIN_DIFF = {"W": 150, "T": 50, "Z": 150, "P": 10}       # texels; measured 202, 69, 227, 12


@pytest.mark.parametrize("name", sorted(MIN_DIFF))
def test_confusion_pairs_differ_at_1_to_1(name):
    f = A.VF[name]
    n = 0
    for a, b in PAIRS:
        sa, sb = f.slots[A.CODES[a]], f.slots[A.CODES[b]]
        if sa < 0 or sb < 0:
            continue
        n += 1
        assert int((f.rom[sa] != f.rom[sb]).sum()) >= MIN_DIFF[name], (a, b)
    assert n >= 1


def _stamp(text, bg=0x000):
    it = hud2.item("Z", 40, 30, text, style=A.Z_FILL["gold"])
    run = hud2.vlay_out([it], lambda n: 0, 1)[0]
    img = np.full((110, 800), bg, dtype=np.int64)
    for y in range(110):
        img[y] = hud2.stamp_row(y, run, img[y])
    return img


@pytest.mark.parametrize("text", sorted(set(hud2.BANNER_TEXT.values()) - {""}))
def test_stamp_ink_and_derived_outline_have_no_lone_pixels_or_holes(text):
    """R118 condition 2: the 1-bit edge drawn as well as 1 bit allows: no
    ink or outline pixel alone (none of its four neighbours in the same
    class), no clear pixel walled in on four sides."""
    img = _stamp(text, bg=0x6AE)
    ink = (img != 0x6AE) & (img != 0x000)
    blk = img == 0x000
    for m in (ink, blk):
        p = np.pad(m, 1)
        n = p[:-2, 1:-1].astype(int) + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]
        assert not (m & (n == 0)).any(), text
    clear = ~(ink | blk)
    p = np.pad(~clear, 1)
    n = p[:-2, 1:-1].astype(int) + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]
    assert not (clear & (n == 4)).any(), text
    for m in (blk,):
        assert m.any()


def test_the_derived_outline_is_the_stated_dilation():
    """outline = OR of the ink under the radius-3 element; shadow = the
    outline swept 1 .. 3 px down and right: every ink pixel's element is
    filled, and so is the element moved (3, 3)."""
    assert hud2.Z_ELEMENT == ((-3, 1), (-2, 2), (-1, 3), (0, 3), (1, 3), (2, 2), (3, 1))
    img = _stamp("BRAKE ZONE!", bg=0x6AE)
    ink = (img != 0x6AE) & (img != 0x000)
    ys, xs = np.nonzero(ink)
    for y, x in zip(ys[::37], xs[::37]):
        for dy, dx in hud2.Z_ELEMENT:
            assert (img[y + dy, x - dx:x + dx + 1] != 0x6AE).all()
            assert (img[y + dy + 3, x - dx + 3:x + dx + 4] != 0x6AE).all()
