"""Stage 4 twin files obey the hardware-path lint of tests/test_lint.py
(ruling R57; the same arrangement as test_s4_lint.py so test_lint.py stays with its owner).

Drafted with generative AI (Claude Opus, Stage 4 coder session).

The rules are taken from test_lint.py itself, not copied. Its module imports
ROOT from tests/conftest.py, which is shadowed by tests/vhdl/conftest.py when
both folders are collected in one run, so its source is executed here with
ROOT supplied directly.
"""
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
S4_HARDWARE_PATH = ["sevenseg.py", "audio.py"]


def _lint():
    with open(os.path.join(HERE, "test_lint.py")) as f:
        src = f.read()
    assert "from conftest import ROOT" in src
    ns = {"__name__": "s4_lint_rules"}
    exec(compile(src.replace("from conftest import ROOT", "ROOT = {!r}".format(ROOT)),
                 "test_lint.py", "exec"), ns)
    return ns["violations"]


violations = _lint()


def test_s4_lint_rules_bite():
    assert violations("a = b // 2") and violations("x = 1.5") and violations("import math")


@pytest.mark.parametrize("name", S4_HARDWARE_PATH)
def test_s4_twin_is_integer_only(name):
    path = os.path.join(ROOT, "tools", "densha", name)
    assert os.path.exists(path), name + " missing"
    with open(path) as f:
        bad = violations(f.read())
    assert bad == [], "%s: %s" % (name, bad)
