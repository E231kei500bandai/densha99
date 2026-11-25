"""Stage 1 VHDL tests: marker registration and import paths.

Drafted with generative AI (Claude Opus, Stage 1 coder session)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(os.path.dirname(HERE))
for p in (HERE, os.path.join(PROJECT, "tools")):
    if p not in sys.path:
        sys.path.insert(0, p)


def pytest_configure(config):
    config.addinivalue_line("markers", "nvc: runs the nvc VHDL simulator (slow)")
