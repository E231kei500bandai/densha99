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
TextE = namedtuple("TextE", "cond item reg ky kclip")      # kclip: (ky0, ky1) of the clip rows
RunE = namedtuple("RunE", "cond run kind")                 # a run placed offline: kind "fig", "rank"
WordE = namedtuple("WordE", "cond item fill vscale")       # a stamp word: an item laid out, then its fill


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
    if b == Banner.BN_BRAKE_ZONE and not hud2.pop_on(view, st):
        shown = False
    d.update(ban=b, shown=int(shown), slam=int(v == 2), flash=int(flash),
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


SEL_FIELDS = {"aspect": 3, "leg": 2, "arrived": 2, "time_late": 2, "err_over": 2, "all_ok": 2,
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
    for asp in range(3):
        shapes += _shapes(DRV + (("aspect", asp),), lambda r, a=asp: hud2._signal(_view(aspect=Aspect(a))))
    # text: the lamp legends, then the drive items
    for label, flag, lit, bl, x0, x1 in hud2.LAMP_BOXES:
        for on in (0, 1):
            it = hud2.item("P", x0 + hud2.LAMP_PAD, hud2.LAMP_Y0 + 5, label, style=0x000 if on else lit[5])
            texts += _texts(DRV + (("lamp_" + flag, on),), lambda r, it=it: [it])
    texts += _texts(DRV, lambda r: hud2.DRIVE_ITEMS)
    for on in (0, 1):
        plates.append((DRV + (("eb_on", on),), hud2.eb_legend(bool(on))))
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
    return shapes, texts, plates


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
        want = 0 if b >= 10 else 1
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


def _width(face, codes):
    f = A.VF[face]
    w = 0
    for c in codes:
        w += f.adv[c]
    if codes and codes[-1] != A.CODES[" "]:
        w -= f.gap
    return w + f.slant_px


def lay_out(items, d):
    """hud2.vlay_out as the sequencer runs it: pass 1, each item's codes and
    width (a token at a time: a literal from the token ROM, or a BCD nibble
    with the leading-zero rule); pass 2, each item's x by its alignment,
    then its cells."""
    val = d.__getitem__
    codes_w = []
    for it in items:
        codes = hud2._codes(it, val)
        codes_w.append((codes, _width(it.size, codes)))
    runs = []
    end = 0
    for i, it in enumerate(items):
        f = A.VF[it.size]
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
            while j < len(items) and items[j].align == "a":
                tot += items[j].x + codes_w[j][1]
                j += 1
            x = x - (tot >> 1)
        end = x + w
        cells = []
        for c in codes:
            cells.append((x, c))
            x += f.adv[c]
        runs.append(hud2.VRun(it.size, it.y, tuple(cells), hud2.fill_table(it.size, it.style), it.clip, 1))
    return runs


def run(view, st, sight=True):
    """The sequencer: hud2.FrameSetup from PROGRAM and the frame's flags."""
    d, r = flags(view, st)
    if not sight:
        d["sight"] = 0
    shapes_p, texts_p, plates_p = program()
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
    items = []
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
        items.append(it)
    plates = tuple(p for c, p in plates_p if _holds(c, d))
    return d, r, shapes, items, plates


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


def stamp_unit(view, d):
    """The banner's word, its line and the prompt, and the alarm bar
    (hud2._banner): a table by banner (its text, class, fill family) and the
    frame's bits. Returns (word item, its fill, its vscale) or None, the line
    items, and the band."""
    b = d["ban"]
    cls = hud2.CLASS.get(b, 0)
    if cls == 0:
        return None, [], None
    band = hud2.alarm_band() + (d["blink"] == 1,) if b in hud2.ALARMS else None
    nob = [hud2.item("T", 400, hud2.PROMPT_NOBRAKE_Y, hud2.PROMPT_NOBRAKE, style=0xFB0, align="c")] \
        if d["nob"] else []
    if not d["shown"]:
        return None, nob, band
    v = 1 if b in hud2.ALARMS else (2 if d["slam"] else 1)
    y = hud2.stamp_y(b, view.mode, v)
    word = (hud2.item("Z", 400, y, hud2.BANNER_TEXT[b], style=0xFFF, align="c"),
            hud2.stamp_fill(b, d["flash"] == 1), v)
    lines = []
    if d["sub_on"]:
        yl = hud2.stamp_y(b, view.mode) + hud2.SUB_DY
        if cls == hud2.RESULT and d["dock"] and b != Banner.BN_SHORT:
            toks = ERR_TOKS + (hud2.Txt("OVER" if d["err_over"] else "SHORT"),)
            lines.append(hud2.item("T", 400, yl, toks, style=0xFFF, align="c"))
        elif hud2.SUBTITLE.get(b):
            lines.append(hud2.item("T", 400, yl, hud2.SUBTITLE[b], style=0xFFF, align="c"))
    return word, lines + nob, band


def rank_unit(d):
    """The rank letter at 2x (hud2.rank_run): a table by rank."""
    if not d["rank_on"]:
        return None
    letter = hud2.RANK_LETTERS[d["rank_n"]]
    f = A.VF["Z"]
    w = 2 * (f.adv[A.CODES[letter]] - f.gap + f.slant_px)
    fill = A.FLASH_Z if d["rank_flash"] else A.RANK_Z[hud2.RANK_FILL[d["rank_n"]]]
    return hud2.VRun("Z", hud2.RANK_Y, ((hud2.RANK_CX - (w >> 1), A.CODES[letter]),), tuple(fill), None, 2, 2)


def frame(view, st, sight=True):
    """hud2.FrameSetup as the hardware builds it: the program's shapes and
    items, the dedicated units (gauge, stamp, rank), laid out by the
    sequencer."""
    d, r, shapes, items, plates = run(view, st, sight)
    word, lines, band = stamp_unit(view, d)
    runs = lay_out(items, d)
    gauge = None
    if not d["calib"]:
        gauge = gauge_regs(view, st, d)
        for k, (x0, y, cells) in hud2.FIG_RUNS:
            col = hud2.C_FIG_HOT if d["fig_hot" + str(k)] else hud2.C_WHITE
            runs.append(hud2.VRun("P", y, cells, hud2.fill_table("P", col), None, 1))
    zruns = [q for q in runs if q.face == "Z"]
    over = [q for q in runs if q.face == "H" and q.y > hud2.GY] if gauge is not None else []
    runs = [q for q in runs if q.face != "Z" and q not in over]
    rr = rank_unit(d) if gauge is not None else None
    if rr is not None:
        zruns.append(rr)
    banner = None
    if hud2.CLASS.get(d["ban"], 0) != 0:
        runs += lay_out(lines, d)
        wrun = None
        if word is not None:
            it, fill, v = word
            wrun = lay_out([it], d)[0]._replace(fill=fill, vscale=v)
            zruns.append(wrun)
        banner = ("stamp", wrun, lay_out(lines, d), band)
    gold = bool(d["all_ok"] and d["blink"])
    return hud2.FrameSetup(view, st, bool(d["calib"]), shapes, runs, zruns, gauge, banner, gold, plates, over)
