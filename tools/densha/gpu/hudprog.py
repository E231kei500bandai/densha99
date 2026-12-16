"""The Stage 5c screen program (design section 22.2, ruling R133):
hud2.frame_setup compiled into tables that a sequencer runs once a frame in
vertical blanking.

  flags(view, st)   the frame's derived bits and registers: fixed logic in
                    the VHDL, a function here (every term an add, a shift,
                    a compare or a small table)
  PROGRAM           the entries, built from hud2's own builders once per
                    variant (so the geometry and colours are hud2's): each
                    entry has a condition (an AND of field == value terms)
                    and its geometry as a constant plus a coefficient times
                    at most one register
  run(view, st)     the sequencer: walk PROGRAM, keep the entries whose
                    condition holds, lay the text out (pass 1 widths, pass 2
                    places), and return hud2.FrameSetup

tests/test_s5c_hw.py holds run() equal to hud2.frame_setup over a whole
game. The generator serialises PROGRAM into the VHDL's ROMs.
"""
from collections import namedtuple

import numpy as np

from .. import consts as C
from ..view import Aspect, Banner, Mode
from . import consts as G
from . import hud2
from . import hudart2 as A

# ---------------------------------------------------------------- entries
# cond: ((field, value), ...), all must hold. reg: a register name or None;
# k*: its coefficient in each field (an affine function of the register,
# checked by the builder at three values).
ShapeE = namedtuple("ShapeE", "cond shape reg k")          # k: (ky0, ky1, kxl, kxr) (16ths for x)
DiscE = namedtuple("DiscE", "cond disc")
TextE = namedtuple("TextE", "cond item reg ky kclip dest fill vscale hscale",
                   defaults=("under", None, 1, 1))
# kclip: (ky0, ky1) of the clip rows. dest: the list the run goes to:
# "plate" (face E, the EB legend), "under" (the type under the needle),
# "over" (the dial readout over it), "z" (the stamp face: card titles, the
# rank letter, the banner's word). fill: None (the item's style) or a
# per-ROM-row tuple (the stamp's and the rank's bands). vscale, hscale: the
# punch-in and the rank letter.
DESTS = ("plate", "under", "over", "z")


# ---------------------------------------------------------------- the frame's bits and registers
def regs(view, st):
    """The registers the geometry follows (frame setup: adds, shifts and
    one table read each)."""
    half = view.wipe >> 1
    full = (hud2.PANEL[3] - hud2.PANEL[2]) >> 1
    hh = hud2._at(A.PANEL_OPEN, st.rt)
    return {"lo": C.WIPE_CENTRE - half, "hi": C.WIPE_CENTRE + half,
            "hh": hh if hh < full else full,
            "w": (st.rt * hud2.START_FILL_K) >> 8}


def flags(view, st):
    """Every field a condition or a token reads: view_t's, hud2._derived's,
    and the frame's own bits."""
    blink = (view.frame_ctr >> hud2.BLINK_BIT) & 1
    d = dict(hud2._derived(view, st))
    for name in view.__slots__:
        if name not in d:
            d[name] = int(getattr(view, name))
    r = regs(view, st)
    lim = d["lim"]
    d.update(blink=blink, calib=int(view.mode == Mode.M_CALIB),
             sight=int(view.mode in (Mode.M_APPROACH, Mode.M_SCORE)),
             card=int(view.mode == Mode.M_DEPART and view.wipe < 2 * C.WIPE_CENTRE),
             result=int(view.mode == Mode.M_RESULT),
             fig120=int(0 < lim < A.FULL_KMH), b_hot=int(view.b_notch >= 7),
             eb_on=int(view.eb_dump == 1 and blink == 1))
    d["calib_msg"] = int(not (d["all_ok"] and st.ban == Banner.BN_CONTROLLER_READY and st.lt == 0))
    for k in range(20, A.FULL_KMH, 20):
        d["fig_hot" + str(k)] = int(0 < lim < k)
    for i in range(6):
        d["p_gt" + str(i)] = int(view.p_notch > i)
    for i in range(8):
        d["b_gt" + str(i)] = int(view.b_notch > i)
    for label, flag, lit, bl, x0, x1 in hud2.LAMP_BOXES:
        d["lamp_" + flag] = int(d[flag] == 1 and (blink == 1 or not bl))
    # the result panel and the start bar
    full = (hud2.PANEL[3] - hud2.PANEL[2]) >> 1
    d["panel_open"] = int(r["hh"] >= 4)
    d["panel_full"] = int(r["hh"] >= full)
    d["bar_fill"] = int(st.rt < C.RESULT_HOLD and r["w"] > 0)
    # the departure card's rules (a row compare each)
    lo, hi = r["lo"], r["hi"]
    for name, y in (("rule_top", lo - hud2.DOOR_SEAM + 4), ("rule_bot", hi + hud2.DOOR_SEAM - 6)):
        d[name] = int(hud2.DOOR_TOP <= y < hud2.DOOR_BOT and (y < lo - 4 or y >= hi + 4))
    # the banner: shown, its size, its flash, its line (hud2.stamp_phase, _banner)
    b = st.ban
    shown, v, flash = hud2.stamp_phase(st, blink)
    if b in hud2.POP_BANNERS and not hud2.pop_on(view, st):
        shown = False
    d.update(ban=b, shown=int(shown), slam=int(v == 2), flash=int(flash),
             band_on=int(b in hud2.ALARMS),
             sub_on=int(st.bt > A.STAMP_FLASH),
             nob=int(b == Banner.BN_BRAKE_ZONE and d["stand_nobrake"] == 1 and blink == 1))
    # the rank letter
    d["rank_on"] = int(view.mode == Mode.M_RESULT and hud2._at(A.RANK_SCALE, st.rt) != 0)
    d["rank_flash"] = int(st.rt == A.RANK_FLASH)
    d["rank_n"] = view.rank if view.rank < 5 else 4
    return d, r


# ---------------------------------------------------------------- building
def _shapes(cond, fn, reg=None, at=(40, 41, 47)):
    """Entries for the shapes fn(r) builds; with a register, each field's
    coefficient from fn at two values, checked at a third."""
    if reg is None:
        out = []
        for s in fn(0):
            if isinstance(s, hud2.Disc):
                out.append(DiscE(cond, s))
            else:
                out.append(ShapeE(cond, s, None, (0, 0, 0, 0)))
        return out
    a, b, c = (fn(r) for r in at)
    assert len(a) == len(b) == len(c), "the shape count follows the register"
    out = []
    for s0, s1, s2 in zip(a, b, c):
        assert not isinstance(s0, hud2.Disc)
        k = (s1.y0 - s0.y0, s1.y1 - s0.y1, s1.xl - s0.xl, s1.xr - s0.xr)
        assert s0.sl == s1.sl == s2.sl and s0.sr == s1.sr == s2.sr and s0.fill == s1.fill == s2.fill
        n = at[2] - at[0]
        assert (s2.y0, s2.y1, s2.xl, s2.xr) == (s0.y0 + n * k[0], s0.y1 + n * k[1], s0.xl + n * k[2],
                                                 s0.xr + n * k[3]), "not affine in " + reg
        base = s0._replace(y0=s0.y0 - at[0] * k[0], y1=s0.y1 - at[0] * k[1],
                           xl=s0.xl - at[0] * k[2], xr=s0.xr - at[0] * k[3])
        out.append(ShapeE(cond, base, reg, k))
    return out


SEL_FIELDS = {"aspect": 4, "leg": 2, "arrived": 2, "nextw": 3, "stn": 4, "time_late": 2, "err_over": 2, "all_ok": 2,
              "b_hot": 2, "overspeed": 2, "fig120": 2}


def _expand(cond, it):
    """An item with its Sel tokens, sel style, en and blink turned into
    conditions: one entry per variant, each with literal tokens and one
    style."""
    if it.en is not None:
        assert it.en[1] == 1, it.en
        cond = cond + ((it.en[0], 1),)
    if it.blink == 1:
        cond = cond + (("blink", 1),)
    elif it.blink == 2:
        cond = cond + (("blink", 0),)
    fields = []
    for t in it.toks:
        if isinstance(t, hud2.Sel) and t.field not in fields:
            fields.append(t.field)
    st = it.style
    if isinstance(st, tuple) and len(st) == 3 and st[0] == "sel" and st[1] not in fields:
        fields.append(st[1])
    assert len(fields) <= 2, fields
    combos = [()]
    for f in fields:
        combos = [c + ((f, v),) for c in combos for v in range(SEL_FIELDS[f])]
    out = []
    for combo in combos:
        val = dict(combo)
        toks = []
        for t in it.toks:
            if isinstance(t, hud2.Sel):
                if t.texts[val[t.field]]:
                    toks.append(hud2.Txt(t.texts[val[t.field]]))
            else:
                toks.append(t)
        style = st[2][val[st[1]]] if isinstance(st, tuple) and len(st) == 3 and st[0] == "sel" else st
        out.append((cond + combo, it._replace(toks=tuple(toks), style=style, en=None, blink=0)))
    return out


def _texts(cond, items, reg=None, at=(40, 41, 47)):
    """Entries for text items, the register (if any) moving each item's row
    and clip rows; fn(r) -> items."""
    if reg is None:
        out = []
        for it in items(0):
            for c, e in _expand(cond, it):
                out.append(TextE(c, e, None, 0, (0, 0)))
        return out
    a, b, c = (items(r) for r in at)
    out = []
    for i0, i1, i2 in zip(a, b, c):
        ky = i1.y - i0.y
        kc = (0, 0) if i0.clip is None else (i1.clip[2] - i0.clip[2], i1.clip[3] - i0.clip[3])
        n = at[2] - at[0]
        assert i2.y == i0.y + n * ky
        base = i0._replace(y=i0.y - at[0] * ky)
        if i0.clip is not None:
            assert i2.clip[2] == i0.clip[2] + n * kc[0] and i2.clip[3] == i0.clip[3] + n * kc[1]
            base = base._replace(clip=(i0.clip[0], i0.clip[1], i0.clip[2] - at[0] * kc[0],
                                       i0.clip[3] - at[0] * kc[1]))
        for cc, e in _expand(cond, base):
            out.append(TextE(cc, e, reg, ky, kc))
    return out


class _Val(object):
    """A val() that answers fixed values (to call hud2's builders for one
    variant)."""

    def __init__(self, **kw):
        self.kw = kw

    def __call__(self, name):
        return self.kw.get(name, 0)


def _view(**kw):
    from ..fixtures import CRUISING
    return CRUISING.replace(**kw)


def build():
    """The program: (shape entries, text entries, plate entries, stamp
    entries), each list in hud2.frame_setup's order."""
    shapes, texts, plates, words = [], [], [], []
    DRV = (("calib", 0),)
    # -------- calibration (hud2._calib, one variant per switch state)
    cal = _calib_program()
    shapes += cal[0]
    texts += cal[1]
    # -------- the drive screen
    sight = hud2.sight_shapes(_sight_geom())
    shapes += [ShapeE(DRV + (("sight", 1),), s, None, (0, 0, 0, 0)) for s in sight]
    # the departure card (its rules and its runs ride the doors)
    CARD = DRV + (("card", 1),)
    for name, reg, k in (("rule_top", "lo", 0), ("rule_bot", "hi", 1)):
        def fn(r, k=k, reg=reg):
            lo, hi = (r, 10000) if reg == "lo" else (-10000, r)
            y = (lo - hud2.DOOR_SEAM + 4) if k == 0 else (hi + hud2.DOOR_SEAM - 6)
            return hud2.box(150, y, 650, y + 2, 0, ("solid", 0x0DF), lean=2)
        shapes += _shapes(CARD + ((name, 1),), fn, reg, at=(200, 201, 207))
    card_top = lambda r: _card_items(r, 900)[:3]
    card_bot = lambda r: _card_items(0, r)[3:]
    texts += _texts(CARD, card_top, "lo", at=(200, 201, 207))
    texts += _texts(CARD, card_bot, "hi", at=(400, 401, 407))
    shapes += _shapes(DRV, lambda r: hud2.DRIVE_STATIC)
    # meters: each bar on and off; the EB plate lit and unlit
    for (x0, pitch, w, hts), name, brake in ((hud2.P_SEG, "p_gt", 0), (hud2.B_SEG, "b_gt", 1)):
        for i, h in enumerate(hts):
            for on in (0, 1):
                n = i + 1 if on else 0
                v = _view(p_notch=0 if brake else n, b_notch=n if brake else 0, eb_dump=0)
                s = hud2._meters(v, _Val(), 0)
                per = 2                             # a bar: its rim box, its body box
                k = per * (i + (len(hud2.P_SEG[3]) if brake else 0))
                shapes += _shapes(DRV + ((name + str(i), on),), lambda r, s=s, k=k: s[k:k + per])
    for on in (0, 1):
        plate = hud2.eb_plate(bool(on))
        shapes += _shapes(DRV + (("eb_on", on),), lambda r, p=plate: p)
    # pilot lamps
    for label, flag, lit, bl, x0, x1 in hud2.LAMP_BOXES:
        for on in (0, 1):
            shapes += _shapes(DRV + (("lamp_" + flag, on),),
                              lambda r, o=on: hud2.lamp(x0, hud2.LAMP_Y0, x1, hud2.LAMP_Y1, bool(o), lit))
    # the signal head, by aspect
    for asp in range(4):
        shapes += _shapes(DRV + (("aspect", asp),), lambda r, a=asp: hud2._signal(_view(aspect=Aspect(a))))
    # text: the lamp legends, then the drive items
    for label, flag, lit, bl, x0, x1 in hud2.LAMP_BOXES:
        for on in (0, 1):
            it = hud2.item("P", x0 + hud2.LAMP_PAD, hud2.LAMP_Y0 + 5, label, style=0x000 if on else lit[5])
            texts += _texts(DRV + (("lamp_" + flag, on),), lambda r, it=it: [it])
    texts += _texts(DRV, lambda r: hud2.DRIVE_ITEMS)
    # the result panel
    RES = DRV + (("result", 1),)
    shapes += _shapes(RES + (("panel_open", 1),), lambda r: _panel_box(r), "hh", at=(40, 41, 47))
    FULL = RES + (("panel_open", 1), ("panel_full", 1))
    bx0, by0, bx1, by1 = hud2.START_BAR
    lit = A.LAMP_AMBER
    shapes += _shapes(FULL + (("start_wait", 1),), lambda r: hud2.lamp(bx0, by0, bx1, by1, False, lit))
    shapes += _shapes(FULL + (("start_wait", 1), ("bar_fill", 1)),
                      lambda r: hud2.rect(bx0 + 2, by0 + 2, bx0 + 2 + r, by1 - 2, ("solid", lit[0])),
                      "w", at=(40, 41, 47))
    for b in (0, 1):
        shapes += _shapes(FULL + (("start_wait", 0), ("blink", b)),
                          lambda r, b=b: hud2.lamp(bx0, by0, bx1, by1, bool(b), lit))
    res_items = _result_items()
    texts += _texts(FULL, lambda r: res_items)
    # the dial's inner figures (white, or red past the limit)
    for k, (x0, y, cells) in hud2.FIG_RUNS:
        for hot in (0, 1):
            txt = "".join(A.NAMES[c] for _, c in cells)
            it = hud2.item("P", x0, y, txt, style=hud2.C_FIG_HOT if hot else hud2.C_WHITE)
            texts += _texts(DRV + (("fig_hot" + str(k), hot),), lambda r, it=it: [it])
    texts += _banner_program()
    # the EB legend (face E)
    for on in (0, 1):
        run = hud2.eb_legend(bool(on))
        w = sum(A.ARCADE["E"].adv[c] for _, c in run.cells)
        txt = "".join(A.NAMES[c] for _, c in run.cells)
        it = hud2.item("E", run.cells[0][0] + (w >> 1), run.y, txt, align="c")
        plates.append(TextE(DRV + (("eb_on", on),), it, None, 0, (0, 0), "plate", tuple(run.fill),
                            run.vscale, 1))
    texts = [e if e.dest != "under" else e._replace(dest=_dest(e)) for e in texts]
    return shapes, plates + texts


def _dest(e):
    """The run list a text entry's run joins (hud2.frame_setup's split)."""
    if e.item.size == "Z":
        return "z"
    if e.item.size == "H" and e.item.y > hud2.GY:
        assert ("calib", 0) in e.cond, e                # the readout is the dial's: no dial on the page
        return "over"
    return "under"


def _banner_program():
    """hud2._banner and hud2.rank_run as entries: the line under the word
    and the prompt (runs, under the needle), the rank letter, then the word
    (the stamp face), each variant by the frame's banner bits."""
    lines, nob, rank, words = [], [], [], []
    for b in sorted(hud2.CLASS):
        cls = hud2.CLASS[b]
        if cls == 0:
            continue
        alarm = b in hud2.ALARMS
        modes = (0, 1) if cls == hud2.RESULT else (None,)
        for res in modes:
            mode = Mode.M_RESULT if res == 1 else Mode.M_RUN
            mc = (("result", res),) if res is not None else ()
            c0 = (("ban", int(b)), ("shown", 1)) + mc
            for slam in ((None,) if alarm else (0, 1)):
                v = 2 if slam == 1 else 1
                y = hud2.stamp_y(b, mode, v)
                sc = (("slam", slam),) if slam is not None else ()
                for fl in ((0,) if slam == 1 else (0, 1)):     # the flash frame follows the punch-in
                    it = hud2.item("Z", 400, y, hud2.BANNER_TEXT[b], style=0xFFF, align="c")
                    fill = tuple(int(x) for x in hud2.stamp_fill(b, fl == 1))
                    words.append(TextE(c0 + sc + (("flash", fl),), it, None, 0, (0, 0), "z", fill, v, 1))
            yl = hud2.stamp_y(b, mode) + hud2.SUB_DY
            lc = c0 + (("sub_on", 1),)
            if cls == hud2.RESULT and b not in (Banner.BN_SHORT, Banner.BN_PERFECT):
                toks = ERR_TOKS + (hud2.Sel("err_over", ("SHORT", "OVER")),)
                it = hud2.item("T", 400, yl, toks, style=0xFFF, align="c")
                lines += _texts(lc + (("dock", 1),), lambda r, it=it: [it])
                if hud2.SUBTITLE.get(b):
                    it = hud2.item("T", 400, yl, hud2.SUBTITLE[b], style=0xFFF, align="c")
                    lines += _texts(lc + (("dock", 0),), lambda r, it=it: [it])
            elif hud2.SUBTITLE.get(b):
                it = hud2.item("T", 400, yl, hud2.SUBTITLE[b], style=0xFFF, align="c")
                lines += _texts(lc, lambda r, it=it: [it])
    it = hud2.item("T", 400, hud2.PROMPT_NOBRAKE_Y, hud2.PROMPT_NOBRAKE, style=0xFB0, align="c")
    nob += _texts((("nob", 1),), lambda r: [it])
    for n, letter in enumerate(hud2.RANK_LETTERS):
        for fl in (0, 1):
            fill = A.FLASH_Z if fl else A.RANK_Z[hud2.RANK_FILL[n]]
            it = hud2.item("Z", hud2.RANK_CX, hud2.RANK_Y, letter, style=0xFFF, align="c")
            rank.append(TextE((("rank_on", 1), ("rank_n", n), ("rank_flash", fl)), it, None, 0, (0, 0), "z",
                              tuple(int(x) for x in fill), 2, 2))
    return lines + nob + rank + words


def _sight_geom():
    from . import scene
    far, near, xl, xr = scene.sight(G.LOOK_DEFAULT.eye_h)
    return (G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1, 2 * xl, 2 * xr + 2)


def _card_items(lo, hi):
    """hud2._departure_card's items for door rows lo, hi."""
    v = _view(mode=Mode.M_DEPART, wipe=0)
    import unittest.mock as mock
    with mock.patch.object(hud2, "doors", lambda view: (lo, hi)):
        return hud2._departure_card(v)[1]


def _panel_box(hh):
    x0, x1, y0, y1 = hud2.PANEL
    yc = (y0 + y1) >> 1
    return hud2.box(x0, yc - hh, x1, yc + hh, 3, ("solid", hud2.PLAQUE_FILL))


def _result_items():
    """hud2._result_panel's items (the panel open in full)."""
    from .hud2 import State
    v = _view(mode=Mode.M_RESULT)
    st = State(0, 0, 0, 0, 0, 255)
    return hud2._result_panel(v, st)[1]


def _calib_program():
    """hud2._calib, one variant per state its parts read: the banks' lamps
    and legends by their flag, each switch by its bit and the blink, the
    start lamp by all_ok. Built by calling _calib with a view and val that
    set one thing at a time and keeping the parts that thing changes."""
    CAL = (("calib", 1),)
    shapes, texts = [], []
    base_v = _view(mode=Mode.M_CALIB, sw=0)

    def parts(sw, thr, brk, blink):
        val = _Val(thr_ok=thr, brk_ok=brk, all_ok=thr & brk, calib_msg=1, not_ok=1 - (thr & brk))
        return hud2._calib(base_v.replace(sw=sw), val, blink)

    s00, i00 = parts(0, 0, 0, 0)
    # shapes, in _calib's order: bank 0 lamp (2), bank 1 lamp (2), 16 switches (4 each: two rects and a
    # lamp of two), brackets (3 x 3), the start lamp (2)
    n_bank = 2
    n_sw = 4
    idx = 0
    for row, ok in enumerate(("thr_ok", "brk_ok")):
        for v in (0, 1):
            s, _ = parts(0, v if ok == "thr_ok" else 0, v if ok == "brk_ok" else 0, 0)
            shapes += _shapes(CAL + ((ok, v),), lambda r, s=s, a=idx: s[a:a + n_bank])
        idx += n_bank
    for b in range(15, -1, -1):
        want = 0 if (b >= 10 or b == 0) else 1      # R138: SW0 rests down
        for up in (0, 1):
            for bl in ((0, 1) if up != want else (None,)):
                s, _ = parts(up << b, 0, 0, bl or 0)
                c = CAL + (("sw" + str(b), up),) + ((("blink", bl),) if bl is not None else ())
                shapes += _shapes(c, lambda r, s=s, a=idx: s[a:a + n_sw])
        idx += n_sw
    n_br = 9
    shapes += _shapes(CAL, lambda r, a=idx: s00[a:a + n_br])
    idx += n_br
    for v in (0, 1):
        s, _ = parts(0, v, v, 0)
        shapes += _shapes(CAL + (("all_ok", v),), lambda r, s=s, a=idx: s[a:a + 2])
    idx += 2
    assert idx == len(s00), (idx, len(s00))
    # items: the bank legends' text by their flag; the rest as _calib lists them
    items0 = i00
    items1 = parts(0, 1, 1, 0)[1]
    for a, b in zip(items0, items1):
        if a == b:
            texts += _texts(CAL, lambda r, a=a: [a])
        else:
            # a bank's OK / NG legend: which bank is the item's row
            ok = "thr_ok" if a.y < 190 else "brk_ok"
            texts += _texts(CAL + ((ok, 0),), lambda r, a=a: [a])
            texts += _texts(CAL + ((ok, 1),), lambda r, b=b: [b])
    return shapes, texts


PROGRAM = None


def program():
    global PROGRAM
    if PROGRAM is None:
        PROGRAM = build()
    return PROGRAM


# ---------------------------------------------------------------- the sequencer
def _holds(cond, d):
    for f, v in cond:
        if d[f] != v:
            return False
    return True


def _face(name):
    """(adv, gap, slant) of a face: the vector faces', or face E's (no gap
    or slant: hud2._arun)."""
    if name in A.ARCADE:
        return A.ARCADE[name].adv, 0, 0
    f = A.VF[name]
    return f.adv, f.gap, f.slant_px


def _width(face, codes, hscale=1):
    adv, gap, slant = _face(face)
    w = 0
    for c in codes:
        w += adv[c]
    if codes and codes[-1] != A.CODES[" "]:
        w -= gap
    return (w + slant) << (hscale - 1)


def lay_out(entries, d):
    """hud2.vlay_out as the sequencer runs it, over every enabled text entry
    in program order (one chain: "a" follows the entry before it, "g"
    centres itself and the "a" entries after it): pass 1, each entry's
    codes and width (a token at a time: a literal from the token ROM, or a
    BCD nibble with the leading-zero rule); pass 2, each entry's x by its
    alignment, then its cells. Returns (entry, run) pairs."""
    val = d.__getitem__
    codes_w = []
    for e in entries:
        codes = hud2._codes(e.item, val)
        codes_w.append((codes, _width(e.item.size, codes, e.hscale)))
    out = []
    end = 0
    for i, e in enumerate(entries):
        it = e.item
        adv = _face(it.size)[0]
        codes, w = codes_w[i]
        x = it.x
        if it.align == "c":
            x = x - (w >> 1)
        elif it.align == "r":
            x = x - w
        elif it.align == "a":
            x = end + it.x
        elif it.align == "g":
            tot = w
            j = i + 1
            while j < len(entries) and entries[j].item.align == "a":
                tot += entries[j].item.x + codes_w[j][1]
                j += 1
            x = x - (tot >> 1)
        end = x + w
        cells = []
        for c in codes:
            cells.append((x, c))
            x += adv[c]
        if e.dest == "plate":
            run = hud2.ARun(it.size, it.y, tuple(cells), e.vscale, e.fill)
        else:
            fill = hud2.fill_table(it.size, it.style) if e.fill is None else np.asarray(e.fill, dtype=np.int64)
            run = hud2.VRun(it.size, it.y, tuple(cells), fill, it.clip, e.vscale, e.hscale)
        out.append((e, run))
    return out


def run(view, st, sight=True):
    """The sequencer: the frame's shapes and its enabled text entries (each
    moved by its register) from PROGRAM and the frame's flags."""
    d, r = flags(view, st)
    if not sight:
        d["sight"] = 0
    shapes_p, texts_p = program()
    shapes = []
    for e in shapes_p:
        if not _holds(e.cond, d):
            continue
        if isinstance(e, DiscE):
            shapes.append(e.disc)
            continue
        s = e.shape
        if e.reg is not None:
            v = r[e.reg]
            k = e.k
            s = s._replace(y0=s.y0 + k[0] * v, y1=s.y1 + k[1] * v, xl=s.xl + k[2] * v, xr=s.xr + k[3] * v)
        shapes.append(s)
    texts = []
    for e in texts_p:
        if not _holds(e.cond, d):
            continue
        it = e.item
        if e.reg is not None:
            v = r[e.reg]
            it = it._replace(y=it.y + e.ky * v)
            if it.clip is not None:
                c = it.clip
                it = it._replace(clip=(c[0], c[1], c[2] + e.kclip[0] * v, c[3] + e.kclip[1] * v))
        texts.append(e._replace(item=it))
    return d, r, shapes, texts


# ---------------------------------------------------------------- the dedicated units
def gauge_regs(view, st, d):
    """The needle's and the limit's direction (the sine ROM, twice) and the
    zone's flags: hud2.frame_setup's Gauge."""
    a = st.nd >> hud2.FINE
    nth = A.ANG_ZERO - a
    ns, nc = hud2.sincos(nth if nth >= 0 else nth + A.ANG_TURN)
    lim = d["lim"]
    lth = A.ANG_ZERO - lim * A.ANG_PER_KMH
    ls, lc = hud2.sincos(lth if lth >= 0 else lth + A.ANG_TURN)
    return hud2.Gauge(nc, ns, lc, ls, 0 < lim < A.FULL_KMH, lim < 40)


ERR_TOKS = (hud2.Dig("err_bcd", 2, 2), hud2.Dig("err_bcd", 1, 2), hud2.Dig("err_bcd", 0, -1), hud2.Txt(" CM "))


def frame(view, st, sight=True):
    """hud2.FrameSetup as the hardware builds it: the program's shapes and
    runs (each to its list), the gauge's registers, the alarm bar."""
    d, r, shapes, texts = run(view, st, sight)
    lists = {k: [] for k in DESTS}
    for e, q in lay_out(texts, d):
        lists[e.dest].append(q)
    gauge = None if d["calib"] else gauge_regs(view, st, d)
    band = hud2.alarm_band() + (d["blink"] == 1,) if d["band_on"] else None
    banner = ("stamp", None, None, band) if hud2.CLASS.get(d["ban"], 0) != 0 else None
    gold = bool(d["all_ok"] and d["blink"])
    return hud2.FrameSetup(view, st, bool(d["calib"]), shapes, lists["under"], lists["z"], gauge, banner, gold,
                           tuple(lists["plate"]), lists["over"])
