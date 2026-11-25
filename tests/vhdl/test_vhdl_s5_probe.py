"""Stage 5a: the Vivado assert probe (scripts/probe/probe_asserts.vhd) really fails where
it says, in nvc, so a Vivado run that synthesises modes 1..3 shows Vivado ignored them.

Drafted with generative AI (Claude Opus, Stage 5 coder session).
"""
import os

import pytest

import nvc_util

PROBE = os.path.join(nvc_util.PROJECT, "scripts", "probe", "probe_asserts.vhd")
WANT = {1: "PROBE_CONCURRENT_ASSERT", 2: "PROBE_FUNCTION_ASSERT", 3: "PROBE_WHILE_ASSERT"}


@pytest.mark.nvc
@pytest.mark.parametrize("mode", [0, 1, 2, 3])
def test_probe_mode(mode):
    if mode == 0:
        nvc_util.simulate([PROBE], "probe_asserts", "s5_probe0", generics=dict(MODE=0))
        return
    with pytest.raises(nvc_util.NvcError) as e:
        nvc_util.simulate([PROBE], "probe_asserts", "s5_probe%d" % mode, generics=dict(MODE=mode))
    assert WANT[mode] in str(e.value)
