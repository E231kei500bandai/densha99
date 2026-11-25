"""The constants generator (tools/densha/gen_vhdl.py).

Drafted with generative AI (Claude Opus, Stage 1 coder session).
The package is generated into tests/vhdl/build/ and not committed until
densha99-stage0b is tagged (ruling R33)."""
import os

import pytest

import nvc_util
import readback
from densha import consts as C
from densha import gen_vhdl as G
from densha import tables as T
from densha import view as V


@pytest.fixture(scope="module")
def built():
    return G.build()


def _by_name(entries):
    return dict((e.name, e) for e in entries)


def differ(want, got):
    """(count of differing positions incl. length mismatch, first as (index, want, got))."""
    want, got = list(want), list(got)
    n = abs(len(want) - len(got))
    first = None
    for i, (a, b) in enumerate(zip(want, got)):
        if a != b:
            n += 1
            if first is None:
                first = (i, a, b)
    if first is None and len(want) != len(got):
        i = min(len(want), len(got))
        first = (i, want[i] if i < len(want) else "<end>", got[i] if i < len(got) else "<end>")
    return n, first


def assert_same_list(want, got, what):
    n, first = differ(want, got)
    assert n == 0, "{}: {} entries differ (len {} vs {}), first (index, want, got) = {}".format(
        what, n, len(want), len(got), first)


def test_differ_reports_count_and_first():
    assert differ([1, 2, 3], [1, 9, 3]) == (1, (1, 2, 9))
    assert differ([1, 2], [1, 2, 3]) == (1, (2, "<end>", 3))
    assert differ("ab", "ab") == (0, None)


def test_deterministic():
    assert_same_list(G.generate().splitlines(), G.generate().splitlines(), "two generations")


def test_every_public_const_is_emitted(built):
    entries, _ = built
    names = set(e.name for e in entries)
    missing = []
    for k, v in vars(C).items():
        if k.startswith("_") or not k[0].isupper() or isinstance(v, type) or callable(v):
            continue
        if k in G.LAYOUT_SPECS:
            continue
        emitted = k in names or "C_" + k in names or any(n.startswith(k + "_") for n in names)
        if not emitted:
            missing.append(k)
    assert not missing, missing


def test_tables_match_source(built):
    e = _by_name(built[0])
    p = T.CAMERAS[G.default_camera()]
    assert_same_list(p.zlut, e["ZLUT"].value, "ZLUT")
    assert_same_list(p.hill, e["HILL"].value, "HILL")
    assert e["CAM_Z_MIN"].value == p.z_min and e["CAM_SIGHT_KV"].value == p.sight_kv
    n = len(T.FONT)
    assert_same_list(T.FONT, [tuple(r) for r in e["FONT"].value[:n]], "FONT")
    assert_same_list(T.FONT_OUT, [tuple(r) for r in e["FONT_OUT"].value[:n]], "FONT_OUT")
    pad = e["FONT"].value[n:]
    assert_same_list([[0] * 8] * len(pad), pad, "FONT padding")
    assert len(e["FONT"].value) == 1 << C.GLYPH_CODE_BITS
    assert_same_list(C.HUD_PALETTE, e["HUD_PALETTE"].value, "HUD_PALETTE")
    assert_same_list([pf.stop_line for pf in C.ROUTE], e["ROUTE_STOP_LINE"].value, "ROUTE_STOP_LINE")
    assert_same_list([list(b) for b in C.SKY_BANDS], e["SKY_BANDS"].value, "SKY_BANDS")
    assert e["C_A_GREEN"].value == C.A_GREEN          # renamed: aspect_t has A_GREEN
    for w in G.WIDTH_NAMES:
        assert w in e
    assert e["FLD_POS_MM"].value == 2 and e["FIELD_COUNT"].value == len(V.FIELDS) == 28


def test_camera_selection():
    a = _by_name(G.build("B")[0])
    assert a["CAMERA_NAME"].value == "B"
    assert_same_list(T.CAMERAS["B"].zlut, a["ZLUT"].value, "camera B ZLUT")
    assert differ(T.CAMERAS["C"].zlut, a["ZLUT"].value)[0] > 0, "camera B ZLUT equals camera C's"
    with pytest.raises(G.GenError):
        G.build("Q")


def _decode(entries):
    """Rebuild every compiled line from the text program, in tables' own form."""
    e = _by_name(entries)
    cols = [e["TXT_" + c].value for c in "KIND A B C D E F".split()]
    ops = list(zip(*cols))
    inv = dict((i, n) for n, i in G.field_ids().items())

    def unpack(v, bits, n):
        return tuple((v >> (bits * i)) & ((1 << bits) - 1) for i in range(n))

    lines = []
    for y0, scale, start, ln, ncells in zip(*[e["TLINE_" + c].value for c in
                                              ("Y0", "SCALE", "START", "LEN", "NCELLS")]):
        fields = []
        for op in ops[start:start + ln]:
            k = op[0]
            if k == G.TK_FIELD:
                attr = op[2] if op[3] < 0 else ("sel", inv[op[3]], op[4])
                en = None if op[5] < 0 else (inv[op[5]], op[6] & 0xFFFF)
                fields.append([op[1], [], attr, en, (op[6] >> 16) & 1, (op[6] >> 17) & 1])
            elif k == G.TK_CODE:
                fields[-1][1].append(("c", op[1]))
            elif k == G.TK_SEL:
                fields[-1][1].append(("sel", inv[op[1]], op[2]))
            elif k == G.TK_DIG:
                fields[-1][1].append(("dig", inv[op[1]], op[2], op[3]))
            elif k == G.TK_NOTCH:
                fields[-1][1].append(("notch", inv[op[1]], op[2]))
            elif k == G.TK_RCP:
                fields[-1][1].append(("rcp", op[1], op[2]))
        lines.append((y0, scale, ncells, fields))
    return lines, unpack


def _canon(line):
    fields = []
    for f in line.fields:
        if isinstance(f.attr, C.AttrSel):
            attr = ("sel", f.attr.field, G._pack(f.attr.attrs, 4))
        else:
            attr = f.attr
        en = None if f.enable is None else (f.enable.field, f.enable.mask)
        cells = [("sel", c[1], G._pack(c[2], C.GLYPH_CODE_BITS)) if c[0] == "sel" else tuple(c)
                 for c in f.cells]
        fields.append([f.col, cells, attr, en, int(bool(f.blink)), int(bool(f.shadow))])
    return (line.y0, line.scale, line.ncells, fields)


def test_text_program_round_trips(built):
    lines, _ = _decode(built[0])
    want = [_canon(ln) for ln in T.SCREEN_DRIVE] + [_canon(ln) for ln in T.SCREEN_CALIB] + \
        [_canon(b) for b in T.BANNER_LINES if b is not None]
    assert len(lines) == len(want)
    bad = [i for i, (a, b) in enumerate(zip(lines, want)) if a != b]
    assert not bad, "lines differ: {}".format(bad[:5])
    e = _by_name(built[0])
    bl = e["BANNER_LINE"].value
    assert bl[0] == -1 and len(bl) == len(T.BANNER_LINES)
    assert all(lines[i][0] == C.BANNER_Y0 for i in bl[1:])


def test_lateral_widths():
    bad, pending = G.lateral_report()
    assert not bad
    if C.LATERAL_BITS == 12:
        # R34: LATERAL_BITS becomes 13 in Stage 0b; until then exactly this one is pending
        assert [p[0] for p in pending] == ["PLATFORM_BACK"]
    else:
        assert not pending


def test_rejects_unknown_shape(monkeypatch):
    monkeypatch.setattr(C, "NEW_THING", {"a": 1}, raising=False)
    with pytest.raises(G.GenError):
        G.build()


def test_rejects_too_wide_lateral(monkeypatch):
    monkeypatch.setattr(C, "BALLAST_HALF", 1 << C.LATERAL_BITS)
    with pytest.raises(G.GenError):
        G.build()


def test_rejects_integer_overflow(monkeypatch):
    monkeypatch.setattr(C, "FRAME_CYCLES", 1 << 31)
    with pytest.raises(G.GenError):
        G.build()


@pytest.mark.nvc
def test_vhdl_reads_back_every_constant(built):
    entries, notes = built
    d = nvc_util.build_dir("readback")
    pkg = os.path.join(d, "densha_const_pkg.vhd")
    with open(pkg, "w") as f:
        f.write(G.emit(entries, notes, G.inputs_hash()))
    tb = os.path.join(d, "tb_readback.vhd")
    with open(tb, "w") as f:
        f.write(readback.tb_source(entries))
    out, secs, d = nvc_util.simulate([os.path.join(nvc_util.SRC, "densha_pkg.vhd"), pkg, tb],
                                     "tb_readback", "readback")
    assert "TB_READBACK DONE" in out, out[-2000:]
    with open(os.path.join(d, "readback.txt")) as f:
        got = readback.parse(f.read())
    want = readback.expected(entries)
    diff = sorted(k for k in set(want) | set(got) if want.get(k) != got.get(k))
    assert not diff, "constants differ in VHDL: {}".format(diff[:10])


def test_generated_package_passes_src_lint():
    import test_vhdl_lint
    v = test_vhdl_lint.violations(G.generate())
    assert not v, v[:5]
