"""Stage 1b M4: gpu_scene, the scene build and the drop rule, against scene.build:
at 40 route positions the list entries the engine draws (in order, every field),
the camera heading, and the scene and drop cycles (COST.candidate per candidate +
COST.scene_latency; COST.drop per entry scanned) equal the twin's; and with the
triangle limit lowered so the drop rule fires many times.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: tests/vhdl/test_vhdl_gpu_draw.py.

    pytest tests/vhdl/test_vhdl_gpu_scene.py      (~30 s)
"""
import pytest

import gpu1b_vec as V
from densha.gpu import consts as G


def check(name, positions, limit=None, flat=True, empty=False):
    line, got, secs = V.replay_scene(name, positions, limit, flat, empty)
    assert " PASS" in line, line
    assert len(got) == len(positions)
    bad = []
    drops = 0
    for p, g in zip(positions, got):
        entries, cnt, heading = V.record_scene(p, limit=limit, empty=empty)
        drops += cnt["drops"]
        want_scene = G.COST.candidate * cnt["candidates"] + G.COST.scene_latency
        want_drop = G.COST.drop * cnt["drop_scan"]
        if g["heading"] != heading or g["scene"] != want_scene or g["drop"] != want_drop:
            bad.append((p, "heading/scene/drop", (g["heading"], g["scene"], g["drop"]),
                        (heading, want_scene, want_drop)))
        if g["entries"] != entries:
            k = next((i for i, (a, b) in enumerate(zip(g["entries"], entries)) if a != b),
                     min(len(g["entries"]), len(entries)))
            bad.append((p, "entries", len(g["entries"]), len(entries), k,
                        g["entries"][k] if k < len(g["entries"]) else None,
                        entries[k] if k < len(entries) else None))
    print("{}: {}  positions {}  drops {}  differing {}  nvc {:.1f} s".format(
        name, line, len(positions), drops, len(bad), secs))
    assert not bad, "{} positions differ, first {}".format(len(bad), bad[0])
    return drops


@pytest.mark.nvc
def test_lists_at_40_positions_equal_the_twin():
    check("gs_route", V.scene_positions(40))


@pytest.mark.nvc
def test_drop_rule_at_a_lowered_limit_equals_the_twin():
    """A limit of 600 triangles: the rule drops tens of entries a frame."""
    drops = check("gs_drop", V.scene_positions(8), limit=600)
    assert drops > 100


@pytest.mark.nvc
def test_block_memories_give_the_same_lists():
    check("gs_blocks", V.scene_positions(6), flat=False)


@pytest.mark.nvc
def test_empty_lists_end_the_scene_with_fin():
    """Every candidate invisible (test-only G_EMPTY): no entries, the twin's scene
    cycles, and at the scene's done `empty` is fin one cycle later (the testbench
    checks that at every position, empty or not)."""
    check("gs_empty", V.scene_positions(4), empty=True)
