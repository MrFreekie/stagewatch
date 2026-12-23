"""The amplifier card logic (node) and its wiring into the dashboard."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent
STATIC = ROOT.parent / "src" / "stagewatch" / "web" / "static"


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_card_logic_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(ROOT / "js" / "amps_test.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_card_is_known_off_by_default_and_not_half_capable():
    from stagewatch.core import cards
    assert "la_amps" in cards.KNOWN_CARDS
    for layout in ("tablet", "phone", "wall"):
        assert "la_amps" not in cards.default_cards(layout)
    assert "la_amps" not in cards.HALF_CAPABLE
    assert cards.strict_cards_error(["la_amps"]) is None


def test_dashboard_has_one_hidden_section_and_loads_the_script_before_the_dashboard():
    html = read("dashboard.html")
    assert html.count('data-card="la_amps"') == 1 and 'id="la-amps-card"' in html
    assert html.index("/static/amps.js") < html.index("/static/dashboard.js")
    code = re.sub(r"//.*", "", read("dashboard.js"))
    assert 'case "la_amps"' in code and "la_amps: { el: cardEl" in code and "msg.la_amps" in code
    assert "la_amps" in read("cards-editor.js")


def test_card_never_sends_anything_and_uses_text_only():
    code = re.sub(r"//.*", "", read("amps.js"))
    assert "innerHTML" not in code and "fetch(" not in code and "XMLHttpRequest" not in code and "WebSocket" not in code


def test_admin_logic_in_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(ROOT / "js" / "amps_admin_test.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_admin_script_loads_before_admin_js_and_the_login_is_never_filled_in():
    html = read("admin.html")
    assert html.index("/static/amps-admin.js") < html.index("/static/admin.js")
    js = re.sub(r"//.*", "", read("admin.js"))
    # the password box is a password input that starts empty: nothing saved is ever put back into it
    assert re.search(r"const password = h\(\"input\", \{[^}]*type: \"password\"", js)
    assert not re.search(r"const password = h\(\"input\", \{[^}]*value:", js)
    assert 'key: "laamp"' in js and "/api/admin/la-amps" in js
