"""R40 condition 9: the flat path is untouched. The four committed Stage 0
dumps keep their sha256, and a fresh render still produces those bytes."""
import hashlib
import os

import pytest

from conftest import ROOT
from densha import render
from densha.fixtures import SHOTS
import densha_sim

PINNED = {
    "sim_calibration": "5fcc788fbc750ec92cf4208990c4f57902b8ea0168be6cbbca8c7f897106f770",
    "sim_cruising": "02baf851aa46ffbb99e51db57c3e5afa2c828c7c60fe035fe829585c2ce2ba44",
    "sim_perfect_stop": "d78886895ae2ebc3e7142d27d38fa245578d12e3eb63b778c403ffabd1fd5b9d",
    "sim_station_stop": "7ebc431619ded621a14750269cbdada1b39b69430c81d4032d31fc532774b7b8",
}


def _sha(text):
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def test_the_pins_cover_every_flat_shot():
    assert sorted(PINNED) == sorted(SHOTS)


@pytest.mark.parametrize("name", sorted(PINNED))
def test_committed_dump_keeps_its_hash(name):
    with open(os.path.join(ROOT, "docs", "shots", name + ".rgb12")) as f:
        assert _sha(f.read()) == PINNED[name]


@pytest.mark.slow
@pytest.mark.parametrize("name", sorted(PINNED))
def test_fresh_flat_render_has_the_pinned_hash(name):
    assert _sha(densha_sim.rgb12_text(render.render(SHOTS[name]))) == PINNED[name]
