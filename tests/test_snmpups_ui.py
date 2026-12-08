"""The UPS Admin page logic (node) and its wiring into the admin page."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent
STATIC = ROOT.parent / "src" / "stagewatch" / "web" / "static"


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_admin_logic_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(ROOT / "js" / "ups_admin_test.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_script_loads_before_admin_js_and_secrets_are_never_filled_in():
    html = read("admin.html")
    assert html.index("/static/ups-admin.js") < html.index("/static/admin.js")
    js = re.sub(r"//.*", "", read("admin.js"))
    # secret boxes are password inputs that start empty: nothing saved is ever put back into them
    for box in ("community", "authKey", "privKey"):
        assert re.search(rf"const {box} = h\(\"input\", \{{[^}}]*type: \"password\"", js), box
        assert not re.search(rf"const {box} = h\(\"input\", \{{[^}}]*value:", js), box
    words = read("ups-admin.js")
    assert "cannot switch an outlet" in words and "Not yet tested on a real card" in words
