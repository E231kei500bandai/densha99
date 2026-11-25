"""Stage 3 twin files obey the hardware-path lint of tests/test_lint.py (as
tests/test_s2_lint.py does for Stage 2).

Drafted with generative AI (Claude Opus, Stage 3 coder session).
"""
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
S3_HARDWARE_PATH = ["game.py", "game_cases.py", "game_drive.py"]


def _lint():
    with open(os.path.join(HERE, "test_lint.py")) as f:
        src = f.read()
    assert "from conftest import ROOT" in src
    ns = {"__name__": "s3_lint_rules"}
    exec(compile(src.replace("from conftest import ROOT", "ROOT = {!r}".format(ROOT)),
                 "test_lint.py", "exec"), ns)
    return ns["violations"]


violations = _lint()


def test_s3_lint_rules_bite():
    assert violations("a = b // 2") and violations("x = 1.5") and violations("import math")


@pytest.mark.parametrize("name", S3_HARDWARE_PATH)
def test_s3_twin_is_integer_only(name):
    path = os.path.join(ROOT, "tools", "densha", name)
    assert os.path.exists(path), name + " missing"
    with open(path) as f:
        bad = violations(f.read())
    assert bad == [], "%s: %s" % (name, bad)
