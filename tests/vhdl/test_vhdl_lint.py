"""src/ lint (architecture §1): no `/`, mod, rem; numeric_std only; no vendor
primitives. Plus a clean nvc analysis of every file in src/.

Drafted with generative AI (Claude Opus, Stage 1 coder session)."""
import glob
import os
import re

import pytest

import nvc_util

BANNED = [
    (re.compile(r"/(?!=)"), "division operator '/'"),
    (re.compile(r"\bmod\b", re.I), "mod"),
    (re.compile(r"\brem\b", re.I), "rem"),
    (re.compile(r"\bstd_logic_(unsigned|signed|arith)\b", re.I), "non-numeric_std package"),
    (re.compile(r"\b(unisim|unimacro|vcomponents)\b", re.I), "vendor primitive library"),
]


def strip(text):
    """Code only: comments, string literals and character literals removed."""
    out = []
    for line in text.splitlines():
        line = re.sub(r'"[^"\n]*"', '""', line)          # strings first: "--" inside one
        line = re.sub(r"'.'", "''", line)                 # character literals like '/'
        out.append(line.split("--", 1)[0])
    return out


def violations(text):
    found = []
    for n, line in enumerate(strip(text), 1):
        for rx, what in BANNED:
            if rx.search(line):
                found.append((n, what, line.strip()))
    return found


def src_files():
    return sorted(glob.glob(os.path.join(nvc_util.SRC, "*.vhd")))


def test_lint_catches_what_it_should():
    bad = "x <= a / b;\ny <= a mod 4;\nz <= a REM 3;\nuse ieee.std_logic_unsigned.all;\nlibrary unisim;\n"
    assert len(violations(bad)) == 5
    ok = ("if a /= b then -- a / b in a comment\n  s <= \"a/b\";\n  c <= '/';\n"
          "  n := mode_t'pos(m); remain <= modulo;\nend if;\n")
    assert violations(ok) == []


def test_src_has_files():
    names = [os.path.basename(f) for f in src_files()]
    assert "vga_timing.vhd" in names and "densha_pkg.vhd" in names


@pytest.mark.parametrize("path", src_files(), ids=os.path.basename)
def test_src_lint(path):
    with open(path) as f:
        v = violations(f.read())
    assert not v, "{}: {}".format(os.path.basename(path), v[:5])


@pytest.mark.nvc
def test_src_analyses_clean():
    # densha_pkg first; everything else depends on it
    files = sorted(src_files(), key=lambda p: (not p.endswith("densha_pkg.vhd"), p))
    _, out = nvc_util.analyse(files, "lint")
    assert "Warning" not in out and "Error" not in out, out[-2000:]
