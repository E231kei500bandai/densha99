"""Put tools/ on the import path so tests can `import densha`."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))


def pytest_configure(config):
    # R40 condition 10: `pytest -m "not slow"` runs in about a minute
    config.addinivalue_line("markers", "slow: renders whole frames; deselect with -m 'not slow'")
