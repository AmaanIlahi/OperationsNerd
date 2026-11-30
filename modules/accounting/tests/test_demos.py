"""End-to-end demo scripts stay runnable under cash and mapping rules."""

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import accounting as a


def _run_demo(name: str):
    path = ROOT / f"demo_{name}.py"
    runpy.run_path(str(path), run_name="__main__")


def test_demo_cafe_walkthrough():
    conn = a.connect(":memory:")
    sys.path.insert(0, str(ROOT))
    from demo_cafe import walkthrough
    walkthrough(conn, say=lambda *a, **k: None)


def test_demo_nonprofit_walkthrough():
    conn = a.connect(":memory:")
    sys.path.insert(0, str(ROOT))
    from demo_nonprofit import walkthrough
    walkthrough(conn, say=lambda *a, **k: None)