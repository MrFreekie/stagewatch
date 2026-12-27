"""The wall pages through its cards instead of running far below the screen (tests/js/wall_pager_test.js has the maths)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "stagewatch" / "web" / "static"


def test_paging_maths_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(ROOT / "tests" / "js" / "wall_pager_test.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_page_loads_the_pager_before_the_dashboard_and_starts_it():
    html = (STATIC / "dashboard.html").read_text(encoding="utf-8")
    assert html.index('src="/static/wallpager.js"') < html.index('src="/static/dashboard.js"')
    assert 'SW.wallPager.sync(layout === "wall" && !PREVIEW)' in (STATIC / "dashboard.js").read_text(encoding="utf-8")
