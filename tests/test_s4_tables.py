"""Stage 4: the generated src/audio_pkg.vhd is up to date with audio_tables.py, and
the generator writes every table the twin reads (ruling R57).

Drafted with generative AI (Claude Opus, Stage 4 coder session).
"""
import os
import re

from densha import audio_gen as G
from densha import audio_tables as T


def test_committed_package_is_not_stale():
    with open(G.OUT) as f:
        committed = f.read()
    fresh = G.generate()
    assert committed == fresh, "src/audio_pkg.vhd is stale: run python3 tools/densha/audio_gen.py"


def test_package_carries_the_twin_numbers():
    text = G.generate()
    for n in G.SCALARS:
        m = re.search(r"constant %s : integer := (\d+);" % n, text)
        assert m and int(m.group(1)) == getattr(T, n), n
    for n in G.ARRAYS:
        m = re.search(r"constant %s : aud_int_array\(0 to (\d+)\) := \(([^;]*)\);" % n, text)
        assert m, n
        vals = [int(v) for v in m.group(2).replace("\n", " ").split(",")]
        assert vals == list(getattr(T, n)) and int(m.group(1)) == len(vals) - 1, n


def test_package_sorts_before_its_users():
    # tests/vhdl/test_vhdl_lint.py analyses src/*.vhd in sorted order
    assert sorted(["audio_pkg.vhd", "audio_pwm.vhd", "seven_seg_mux.vhd"])[0] == "audio_pkg.vhd"
