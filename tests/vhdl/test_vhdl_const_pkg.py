"""src/densha_const_pkg.vhd is committed (R37) and must stay what the generator
makes from the live consts.py and tables.py. When this fails, regenerate:

    python3 tools/densha/gen_vhdl.py

Drafted with generative AI (Claude Opus, Stage 1 coder session)."""
import os

import nvc_util
from densha import gen_vhdl as G

COMMITTED = os.path.join(nvc_util.SRC, "densha_const_pkg.vhd")


def test_committed_const_pkg_is_fresh():
    with open(COMMITTED) as f:
        have = f.read().splitlines()
    want = G.generate().splitlines()
    same = have == want
    first = None
    if not same:
        n = next((i for i, (a, b) in enumerate(zip(have, want)) if a != b), min(len(have), len(want)))
        first = (n + 1, have[n] if n < len(have) else "<end>", want[n] if n < len(want) else "<end>")
    assert same, ("src/densha_const_pkg.vhd is stale ({} lines, fresh {}); first difference "
                  "(line, committed, fresh) = {}; run python3 tools/densha/gen_vhdl.py".format(
                      len(have), len(want), first))
