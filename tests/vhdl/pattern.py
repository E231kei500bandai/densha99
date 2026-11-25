"""Python twin of the M3 test pattern drawn by src/densha_render.vhd (see its
header). Exists only to prove the harness: view file, setup handling, the
two line-register banks, latency alignment and the dump compare.

Drafted with generative AI (Claude Opus, Stage 1 coder session)."""
import numpy as np

from densha import view as V

W, H = 800, 600
CELLS = 50


def fields(view):
    return [int(getattr(view, name)) for name, _ in V.FIELDS]


def render(view):
    f = fields(view)
    chk1 = (sum(f) & 0xFFF) + 1
    x = np.arange(W, dtype=np.int64)
    out = np.zeros((H, W), dtype=np.uint16)
    for y in range(H):
        base = (y * chk1) & 0xFFF
        cells = np.array([(5 * i + y) & 0x3F for i in range(CELLS)], dtype=np.int64)
        row = (x ^ base ^ (cells[x >> 4] << 6)) & 0xFFF
        k = y >> 4
        if k < len(f):
            j = x >> 5
            bit = (f[k] >> np.minimum(j, 23)) & 1
            row = np.where(j < 24, np.where(bit == 1, 0xEEE, 0x222), row)
        out[y] = row
    return out
