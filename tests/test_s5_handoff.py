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
    assert tops == {"densha99"} and inside == {"src", "constraints", "scripts", "docs", "VERSION.txt"}
    with open(os.path.join(H.ROOT, "docs", "BUILD.md")) as f:
        doc = f.read()
    assert "C:\\densha99" in doc and "extract" in doc.lower()
    assert "`src`, `constraints`, `scripts` and `docs`" in doc
    assert "couldn't read file \"scripts/build.tcl\"" in doc
    assert "Ene makes" not in doc and "python3 tools/s5_handoff.py" in doc


# ------------------------------------------------------------------ Stage 5b M6 (ruling R76, 7)
import pytest  # noqa: E402


def fake_git(status="", head="0123456789abcdef0123456789abcdef01234567 2026-11-30T10:00:00-05:00"):
    def git(*args):
        if args[0] == "status":
            return status
        if args[0] == "log":
            return head + "\n"
        if args[0] == "rev-parse":
            return "work/cpe-487/final-project/\n"
        raise AssertionError(args)
    return git


@pytest.fixture(autouse=True)
def clean_git(monkeypatch):
    """The writer asks git about the tree; these tests answer for it, so they pass in a
    working tree with changes and in an export that has no .git."""
    monkeypatch.setattr(H, "git", fake_git())


def test_zip_carries_its_commit(tmp_path):
    path = H.write("2099-01-01", str(tmp_path))
    z = zipfile.ZipFile(path)
    first = z.read("densha99/VERSION.txt").decode().splitlines()[0]
    assert "0123456789ab" in first and "2026-11-30" in first and "2099-01-01" in first


@pytest.mark.parametrize("status", [
    " M work/cpe-487/final-project/scripts/build.tcl\n",
    "?? work/cpe-487/final-project/src/new_file.vhd\n",
    " D work/cpe-487/final-project/docs/BUILD.md\n",
    "!! work/cpe-487/final-project/scripts/build.tcl\n",
])
def test_writer_refuses_a_tree_with_changes_in_what_it_ships(tmp_path, monkeypatch, status):
    monkeypatch.setattr(H, "git", fake_git(status=status))
    with pytest.raises(H.DirtyTree) as e:
        H.write("2099-01-01", str(tmp_path))
    assert status.split()[-1].split("/")[-1] in str(e.value) and "commit" in str(e.value)
    assert os.listdir(str(tmp_path)) == []


def test_writer_ignores_ignored_files_it_does_not_ship(tmp_path, monkeypatch):
    monkeypatch.setattr(H, "git", fake_git(status="!! work/cpe-487/final-project/scripts/__pycache__/\n"))
    assert os.path.exists(H.write("2099-01-01", str(tmp_path)))


def test_writer_refuses_outside_a_git_checkout(tmp_path, monkeypatch):
    def git(*args):
        raise H.NoGit("not a git repository")
    monkeypatch.setattr(H, "git", git)
    with pytest.raises(H.NoGit):
        H.write("2099-01-01", str(tmp_path))
    assert os.listdir(str(tmp_path)) == []


def test_git_is_asked_only_about_the_shipped_paths():
    seen = []

    def git(*args):
        seen.append(args)
        return fake_git()(*args)
    old, H.git = H.git, git
    try:
        H.dirty()
    finally:
        H.git = old
    st = [a for a in seen if a[0] == "status"][0]
    assert "--porcelain" in st and st[-4:] == ("src", "constraints", "scripts", "docs/BUILD.md")


def test_build_md_says_which_zip_the_order_and_the_folders():
    """R76 (2), (6), (8): the hand-off page as it now is."""
    with open(os.path.join(H.ROOT, "docs", "BUILD.md")) as f:
        doc = f.read()
    assert "This build has the whole game with the flat picture" not in doc
    for z in H.PROTECTED:
        assert z in doc, z
    assert "Never run build.tcl from it" in doc
    assert "Delete any existing `C:\\densha99` first" in doc
    order = [doc.index("-source scripts/" + c) for c in
             ("synth_gpu.tcl`", "build_probe.tcl`", "build.tcl`", "build.tcl -tclargs flat`")]
    assert order == sorted(order)
    assert "==== SYNTH_GPU SUMMARY" in doc and "build/synth_gpu/" in doc
    assert "do not run the flat build" in doc and "vivado_out_flat" in doc
    assert "unrouted nets / congestion" in doc and "fail_route_status.rpt" in doc
    assert "`vivado_out/drc.rpt`" not in doc and "LUT-RAM 3040" not in doc
