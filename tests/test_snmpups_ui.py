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


@pytest.mark.parametrize("script", ["ups_admin_test.js", "ups_test.js"])
def test_card_and_admin_logic_in_node(script):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(ROOT / "js" / script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_card_is_known_off_by_default_and_not_half_capable():
    from stagewatch.core import cards
    assert "ups_units" in cards.KNOWN_CARDS
    for layout in ("tablet", "phone", "wall"):
        assert "ups_units" not in cards.default_cards(layout)
    assert "ups_units" not in cards.HALF_CAPABLE
    assert cards.strict_cards_error(["ups_units"]) is None


def test_dashboard_has_one_hidden_section_and_loads_the_script_before_the_dashboard():
    html = read("dashboard.html")
    assert html.count('data-card="ups_units"') == 1 and 'id="ups-card"' in html
    assert html.index("/static/ups.js") < html.index("/static/dashboard.js")
    code = re.sub(r"//.*", "", read("dashboard.js"))
    assert 'case "ups_units"' in code and "ups_units: { el: cardEl" in code and "msg.ups_units" in code
    assert "ups_units" in read("cards-editor.js")


def test_card_never_sends_anything_and_uses_text_only():
    code = re.sub(r"//.*", "", read("ups.js"))
    assert "innerHTML" not in code and "fetch(" not in code and "XMLHttpRequest" not in code and "WebSocket" not in code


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


def test_docs_exist_are_honest_and_their_links_resolve():
    root = ROOT.parent
    for doc in ("docs/integrations/ups.md", "docs/cards/ups.md"):
        path = root / doc
        text = path.read_text(encoding="utf-8")
        assert "not a protection system" in text.lower(), doc
        for link in re.findall(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)", text):
            assert (path.parent / link).resolve().exists(), (doc, link)
    guide = (root / "docs/integrations/ups.md").read_text(encoding="utf-8")
    assert "Not yet tested on a real card" in guide and "plain text" in guide and "never shown back" in guide
    for doc, needle in (("docs/integrations/README.md", "ups.md"), ("docs/cards/README.md", "ups.md"),
                        ("docs/admin/dashboards.md", "cards/ups.md"), ("SECURITY.md", "ups.md"), ("CHANGELOG.md", "ups.md")):
        assert needle in (root / doc).read_text(encoding="utf-8"), doc
