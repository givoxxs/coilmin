import os
import subprocess
import sys
from pathlib import Path


def test_warming_up_leaves_nothing_to_compile(tmp_path: Path) -> None:
    env = {**os.environ, "NUMBA_CACHE_DIR": str(tmp_path)}
    run = lambda *a: subprocess.run([sys.executable, *a], env=env, check=True, capture_output=True)  # noqa: E731
    run("-m", "coilmin.warm")
    before = {p for p in tmp_path.rglob("*.nbc")}
    assert len(before) >= 6
    code = (
        "import sys; sys.path.insert(0, 'tests')\n"
        "from test_pricing import shop; import random; from coilmin.search import solve\n"
        "solve(shop(random.Random(1)), 2, workers=2)"
    )
    run("-W", "ignore", "-c", code)
    assert {p for p in tmp_path.rglob("*.nbc")} == before
