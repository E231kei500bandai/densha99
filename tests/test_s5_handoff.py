"""Stage 5a/5b: the hand-off zip (tools/s5_handoff.py, rulings R63, R73).

Drafted with generative AI (Claude Opus, Stage 5 coder session; Stage 5b by Coder99).
"""
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import s5_handoff as H  # noqa: E402


def test_zip_holds_what_the_build_reads(tmp_path):
    path = H.write("2099-01-01", str(tmp_path))
    assert os.path.basename(path) == "densha99_3d_build_2099-01-01.zip"
    names = zipfile.ZipFile(path).namelist()
    assert all(n.startswith("densha99/") for n in names)
    rel = set(n[len("densha99/"):] for n in names)
    for want in ("src/densha_top.vhd", "src/xilinx/clk_wiz_0.vhd", "src/xilinx/clk_wiz_0_clk_wiz.vhd",
                 "constraints/densha_top.xdc", "scripts/build.tcl", "scripts/program.tcl",
                 "scripts/build_probe.tcl", "scripts/probe/probe_asserts.vhd", "docs/BUILD.md"):
        assert want in rel, want
    assert "src/gpu_m_video.vhd" in rel and "src/gpu_d_mems.vhd" in rel
    with open(os.path.join(H.ROOT, "scripts", "build.tcl")) as f:
        text = f.read()
    import re
    srcs = re.search(r"set sources \{(.*?)\}", text, re.S).group(1).split()
    assert set(srcs) <= rel


def test_3d_zip_holds_the_engine_and_its_synthesis_check():
    """R73 b: the 3D zip carries every src/gpu_*.vhd and Stage 1b's synthesis check."""
    rel = set(a[len("densha99/"):] for _, a in H.members())
    gpu = set("src/" + f for f in os.listdir(os.path.join(H.ROOT, "src")) if f.startswith("gpu_"))
    assert gpu and gpu <= rel
    assert {"scripts/synth_gpu.tcl", "scripts/synth_gpu_expect.tcl", "scripts/build_expect.tcl",
            "scripts/probe/probe_bool.vhd"} <= rel


def test_the_stage_5a_zip_is_never_written(tmp_path):
    """R73 b: the flat zip Master was handed keeps its bytes; the writer refuses its names
    and writes nothing into dist/ but its own zip."""
    import pytest
    path = H.write("2026-11-25", str(tmp_path))
    assert os.path.basename(path) not in H.PROTECTED
    assert os.listdir(str(tmp_path)) == [os.path.basename(path)]
    old = H.NAME
    try:
        H.NAME = "densha99_build_{}.zip"
        with pytest.raises(ValueError):
            H.write("2026-11-25", str(tmp_path))
    finally:
        H.NAME = old
    assert os.listdir(str(tmp_path)) == [os.path.basename(path)]
    assert "densha99_3d_synth_check_2026-11-25.zip" in H.PROTECTED
    try:
        H.NAME = "densha99_3d_synth_check_{}.zip"
        with pytest.raises(ValueError):
            H.write("2026-11-25", str(tmp_path))
    finally:
        H.NAME = old
    assert os.listdir(str(tmp_path)) == [os.path.basename(path)]


def test_zip_layout_is_what_build_md_says(tmp_path):
    """R66 item 3: one top folder densha99 holding src, constraints, scripts, docs; BUILD.md
    tells him to extract to C:\\ and names that folder and those four."""
    names = zipfile.ZipFile(H.write("2099-01-01", str(tmp_path))).namelist()
    tops = set(n.split("/")[0] for n in names)
    inside = set(n.split("/")[1] for n in names)
    assert tops == {"densha99"} and inside == {"src", "constraints", "scripts", "docs"}
    with open(os.path.join(H.ROOT, "docs", "BUILD.md")) as f:
        doc = f.read()
    assert "C:\\densha99" in doc and "extract" in doc.lower()
    assert "`src`, `constraints`, `scripts` and `docs`" in doc
    assert "couldn't read file \"scripts/build.tcl\"" in doc
    assert "Ene makes" not in doc and "python3 tools/s5_handoff.py" in doc
