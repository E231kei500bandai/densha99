"""Stage 5a: the hand-off zip (tools/s5_handoff.py, ruling R63).

Drafted with generative AI (Claude Opus, Stage 5 coder session).
"""
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import s5_handoff as H  # noqa: E402


def test_zip_holds_what_the_build_reads(tmp_path):
    path = H.write("2099-01-01", str(tmp_path))
    assert os.path.basename(path) == "densha99_build_2099-01-01.zip"
    names = zipfile.ZipFile(path).namelist()
    assert all(n.startswith("densha99/") for n in names)
    rel = set(n[len("densha99/"):] for n in names)
    for want in ("src/densha_top.vhd", "src/xilinx/clk_wiz_0.vhd", "src/xilinx/clk_wiz_0_clk_wiz.vhd",
                 "constraints/densha_top.xdc", "scripts/build.tcl", "scripts/program.tcl",
                 "scripts/build_probe.tcl", "scripts/probe/probe_asserts.vhd", "docs/BUILD.md"):
        assert want in rel, want
    assert not [n for n in rel if os.path.basename(n).startswith("gpu_") and n.startswith("src/")]
    with open(os.path.join(H.ROOT, "scripts", "build.tcl")) as f:
        text = f.read()
    import re
    srcs = re.search(r"set sources \{(.*?)\}", text, re.S).group(1).split()
    assert set(srcs) <= rel


def test_no_stage_1b_files_until_5b(tmp_path):
    """R66 item 7: neither src/gpu_*.vhd nor scripts/synth_gpu*.tcl go to the owner yet."""
    open_names = [a for _, a in H.members()]
    assert not [n for n in open_names if os.path.basename(n).startswith(("gpu_", "synth_gpu"))], open_names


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
