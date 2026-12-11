"""SW.connect (common.js): a silent feed is dropped and reopened, and a bad frame is skipped (node test)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent


def test_connect_watchdog_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(ROOT / "js" / "connect_test.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
