"""Stage 1b M4: gpu_frameseq against engine.swap_sequence: jobs shorter and
longer than a frame, exactly a frame, a frame plus one cycle, runs of late jobs;
the view in front at every tick equals the twin's.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: none.

    pytest tests/vhdl/test_vhdl_gpu_frameseq.py      (~2 s)
"""
import random

import pytest

import gpu1b_vec as V
from densha.gpu import engine as E

FRAME = 50


@pytest.mark.nvc
def test_swaps_equal_swap_sequence():
    rnd = random.Random(487)
    cyc = [30, 50, 51, 49, 100, 101, 2, 150, 20, 99, 50, 49, 200, 51, 3]
    cyc += [rnd.choice([rnd.randint(2, 49), rnd.randint(50, 160)]) for _ in range(80)]
    line, shown = V.replay_frameseq("gfs", cyc, FRAME)
    want = E.swap_sequence(cyc, FRAME)
    print(line[:120], "...", "repeats", len(E.repeats(want)))
    assert " PASS" in line, line
    assert shown == want, next((k, a, b) for k, (a, b) in enumerate(zip(shown, want)) if a != b)
    assert len(E.repeats(want)) > 20


@pytest.mark.nvc
def test_no_job_starts_while_the_engine_is_busy():
    """Ruling R71: the sequencer alone reset in mid-job (cycle 120; job 1 runs
    100 .. 169): the tick at 150 finds the engine busy and starts nothing; the
    tick at 200 starts the next job. The testbench fails on a start while busy."""
    line, shown = V.replay_frameseq("gfs_busy", [70] * 6, FRAME, rst_at=120)
    print(line)
    assert " PASS" in line, line
