"""Stage 5b M1: densha_top holds gpu_video, the 3D picture, in place of densha_render
(architecture §7b "The engine in VHDL", ruling R73). Static checks of the text; the
elaboration and the pins are in tests/vhdl/test_vhdl_s5b_top.py.

Drafted with generative AI (Claude Opus, Coder99 session).
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "src")
TOP = os.path.join(SRC, "densha_top.vhd")
VIDEO = os.path.join(SRC, "gpu_m_video.vhd")


def _text_of(source):
    return re.sub(r"--[^\n]*", "", source)


def _text(path):
    with open(path) as f:
        return _text_of(f.read())


def _block(text, start, end_re):
    m = re.search(start, text, re.S | re.I)
    assert m, start
    rest = text[m.end():]
    e = re.search(end_re, rest, re.S | re.I)
    return rest[:e.start()]


def _decls(section):
    """[(name, mode or None, type, default or None)] of a generic or port clause body."""
    body = section.strip()
    body = body[body.index("(") + 1:body.rindex(")")]
    out = []
    for item in body.split(";"):
        if ":" not in item:
            continue
        names, rest = item.split(":", 1)
        rest = rest.strip()
        default = None
        if ":=" in rest:
            rest, default = [x.strip() for x in rest.split(":=", 1)]
        mode = None
        m = re.match(r"(in|out|inout|buffer)\s+(.*)", rest, re.I | re.S)
        if m:
            mode, rest = m.group(1).lower(), m.group(2)
        typ = re.sub(r"\s+", " ", rest).strip().lower()
        for n in names.split(","):
            out.append((n.strip().lower(), mode, typ, default and default.lower()))
    return out


def _entity(text, name):
    body = _block(text, r"\bentity\s+{}\s+is".format(name), r"\bend\s+entity")
    gen = re.search(r"generic\s*(\(.*?\))\s*;\s*port", body, re.S | re.I)
    port = re.search(r"port\s*(\(.*\))\s*;", body, re.S | re.I)
    return (_decls(gen.group(1)) if gen else []), _decls(port.group(1))


def _component(text, name):
    body = _block(text, r"\bcomponent\s+{}\b".format(name), r"\bend\s+component")
    gen = re.search(r"generic\s*(\(.*?\))\s*;\s*port", body, re.S | re.I)
    port = re.search(r"port\s*(\(.*\))\s*;", body, re.S | re.I)
    return (_decls(gen.group(1)) if gen else []), _decls(port.group(1))


def _instance(text, label):
    m = re.search(r"\b{}\s*:\s*(\w+)(.*?);".format(label), text, re.S | re.I)
    assert m, label
    return m.group(1).lower(), re.sub(r"\s+", " ", m.group(2))


def check_top_generics(text):
    gens, _ = _entity(text, "densha_top")
    assert [(n, d) for n, _, _, d in gens] == [("g_3d", "true"), ("g_flat", "false")]
    assert all(t == "boolean" for _, _, t, _ in gens)


def test_top_generics_default_to_the_3d_build_with_block_memories():
    check_top_generics(_text(TOP))


def test_top_ports_are_the_board_pins_unchanged():
    _, ports = _entity(_text(TOP), "densha_top")
    names = [n for n, _, _, _ in ports]
    assert names[:2] == ["clk100mhz", "cpu_resetn"] and names[-2:] == ["aud_pwm", "aud_sd"]
    assert len(names) == 24


def test_gpu_video_component_matches_its_entity():
    """Every port of the component is the entity's, same mode and type, in order; the
    component offers only G_3D and G_FLAT, so the test-only generics keep their
    defaults in every build."""
    egens, eports = _entity(_text(VIDEO), "gpu_video")
    cgens, cports = _component(_text(TOP), "gpu_video")
    assert [(n, m, t) for n, m, t, _ in cports] == [(n, m, t) for n, m, t, _ in eports]
    assert [n for n, _, _, _ in cgens] == ["g_3d", "g_flat"]
    edict = dict((n, (t, d)) for n, _, t, d in egens)
    for n, _, t, d in cgens:
        assert edict[n] == (t, d), n


def test_the_picture_is_gpu_video_with_the_tick_and_the_top_generics():
    text = _text(TOP)
    kind, body = _instance(text, "u_render")
    assert kind == "gpu_video"
    assert "generic map (G_3D => G_3D, G_FLAT => G_FLAT)" in body
    for assoc in ("frame_tick => frame_tick", "setup => game_done", "vw => vw", "rgb => rgb",
                  "hsync => VGA_HS", "vsync => VGA_VS", "hsync_in => hsync_raw",
                  "vsync_in => vsync_raw", "line_tick => line_tick", "rst => rst",
                  "clk => clk_pix"):
        assert assoc in body, assoc
    assert not re.search(r"\bcomponent\s+densha_render\b", text, re.I)


def test_frame_tick_is_vga_timings():
    text = _text(TOP)
    _, body = _instance(text, "u_vga")
    assert "frame_tick => frame_tick" in body
    # one driver: vga_timing's output, nothing else assigns it
    assert not re.search(r"\bframe_tick\s*<=", text)
