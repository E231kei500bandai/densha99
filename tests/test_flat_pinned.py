"""R40 condition 9: the flat path is untouched. The four committed Stage 0
dumps keep their sha256, and a fresh render still produces those bytes.
Re-pinned for Stage 5d (R138 to R146: posture, curve aspect, three-digit limit, tiers)."""
import hashlib
import os

import pytest

from conftest import ROOT
from densha import render
from densha.fixtures import SHOTS
import densha_sim

PINNED = {
    "sim_calibration": "0056d110291d126dc439103a83fbeaf270f95e11c33907887e41e33d23f6e437",
    "sim_cruising": "a22779eb0671b41115b50eea72a98e8789f46b0c27f9fd214149b34a6f11cc6f",
    "sim_perfect_stop": "79210036b089ed5046a86a87bdfb66913b9c60494d2268b3fe51982d7bb2ba03",
    "sim_station_stop": "8da736192ea64c70b657d4806615bbf946c1ccb838bee98afc389a802a887fa2",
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
