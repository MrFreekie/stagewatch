"""The add-on hook (core/addons.py): loading from the data folder, a broken add-on never stops Stagewatch, routes are
admin-only, data reaches the snapshot and the live feed, cards are accepted once registered, and the scripts are
served. Uses a made-up "demo" add-on written into a temporary data folder."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from stagewatch.core import addons, cards
from stagewatch.core.hub import Hub
from stagewatch.web.server import create_app

DEMO = '''
from stagewatch.core.plugin import Integration, Manifest
VERSION = "1.2"
TITLE = "Demo add-on"

class Demo(Integration):
    manifest = Manifest(domain="demo", name="Demo", version="1", description="demo")
    async def start(self): pass
    async def stop(self): pass

def register(api):
    api.add_integration(Demo(api.hub, api.emulate))
    api.add_card("demo_card")
    api.set_snapshot(lambda: {"count": 3})
    api.settings["seen"] = True

    @api.router.get("/hello")
    async def hello():
        return {"hello": api.name}
'''


def make_addon(data_dir, name, body, js="", css=""):
    folder = data_dir / "addons" / name
    (folder / "static").mkdir(parents=True)
    (folder / "__init__.py").write_text(body)
    if js:
        (folder / "static" / "addon.js").write_text(js)
    if css:
        (folder / "static" / "addon.css").write_text(css)
    return folder


@pytest.fixture(autouse=True)
def _clean_cards():
    before = list(cards.ADDON_CARDS)
    yield
    cards.ADDON_CARDS[:] = before


@pytest.fixture
def hub(tmp_path):
    h = Hub(tmp_path, emulate=True)
    yield h
    h.recorder.close()


def test_no_addons_folder_means_nothing_happens(hub):
    assert addons.load_all(hub) == [] and hub.addons == [] and hub.snapshot()["addons"] == {}


def test_an_addon_loads_and_its_pieces_are_wired(hub):
    make_addon(hub.data_dir, "demo", DEMO, js="/*js*/", css="/*css*/")
    loaded = addons.load_all(hub, emulate=True)
    assert [a.name for a in loaded] == ["demo"] and loaded[0].error == "" and loaded[0].version == "1.2"
    assert "demo" in hub.integrations and "demo_card" in cards.ADDON_CARDS
    assert hub.snapshot()["addons"] == {"demo": {"count": 3}}
    assert hub.config.addons == {"demo": {"seen": True}}
    assert cards.unknown_cards(["demo_card", "nope"]) == ["nope"] and cards.strict_cards_error(["demo_card"]) is None


def test_a_broken_addon_is_listed_with_a_fixed_error_and_the_others_still_load(hub):
    make_addon(hub.data_dir, "aaa_broken", "raise RuntimeError('secret detail')")
    make_addon(hub.data_dir, "demo", DEMO)
    make_addon(hub.data_dir, "Bad-Name", DEMO)               # not a usable name: skipped
    loaded = {a.name: a for a in addons.load_all(hub)}
    assert set(loaded) == {"aaa_broken", "demo"}
    assert loaded["aaa_broken"].error == "Did not load (RuntimeError)" and "secret" not in loaded["aaa_broken"].error
    assert loaded["demo"].error == "" and "demo" in hub.integrations


def test_a_failing_snapshot_never_breaks_the_hub_snapshot(hub):
    make_addon(hub.data_dir, "demo", DEMO.replace('lambda: {"count": 3}', "lambda: 1/0"))
    addons.load_all(hub)
    assert hub.snapshot()["addons"] == {}


def _client(tmp_path):
    h = Hub(tmp_path, emulate=True)
    make_addon(tmp_path, "demo", DEMO, js="window.__demo = 1;", css=".demo{}")
    addons.load_all(h, emulate=True)
    return h, TestClient(create_app(h))


def test_routes_are_admin_only_and_scripts_are_served(tmp_path):
    h, c = _client(tmp_path)
    with c:
        assert c.get("/api/addons/demo/hello").status_code in (401, 403)
        assert c.post("/api/admin/setup", json={"pin": "4711"}).status_code == 200
        assert c.get("/api/addons/demo/hello").json() == {"hello": "demo"}
        st = c.get("/api/admin/state").json()
        assert st["addons"] == [{"name": "demo", "title": "Demo add-on", "version": "1.2", "error": "", "cards": ["demo_card"]}]
        assert "demo_card" in st["cards"]["known"]
        js = c.get("/addons/bundle.js")
        assert js.status_code == 200 and "window.__demo = 1;" in js.text and "javascript" in js.headers["content-type"]
        assert ".demo{}" in c.get("/addons/bundle.css").text
        assert c.get("/addons/bundle.js").headers["cache-control"] == "no-cache"
    h.recorder.close()


def test_published_data_reaches_the_live_feed(tmp_path):
    h, c = _client(tmp_path)
    with c:
        with c.websocket_connect("/ws") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot" and snap["addons"] == {"demo": {"count": 3}}
            h.addons[0].api.publish({"count": 4})
            seen = None
            for _ in range(20):
                m = ws.receive_json()
                if m.get("type") == "addon":
                    seen = m
                    break
            assert seen == {"type": "addon", "name": "demo", "count": 4}
    h.recorder.close()


def test_without_addons_the_bundles_are_empty(tmp_path):
    h = Hub(tmp_path, emulate=True)
    with TestClient(create_app(h)) as c:
        assert c.get("/addons/bundle.js").text == "" and c.get("/addons/bundle.css").text == ""
    h.recorder.close()


def test_addon_settings_load_leniently(tmp_path):
    from stagewatch.core.config import Config
    cfg = Config.model_validate({"addons": {"ok": {"a": 1}, "list": [1], "bad": "text", 5: {}, "x" * 40: {}}})
    assert set(cfg.addons) == {"ok", "list"}
    assert Config.model_validate({"addons": "junk"}).addons == {}


def test_addon_settings_are_redacted_in_diagnostics():
    from stagewatch.diagnostics import redact_config
    out = redact_config({"addons": {"demo": {"devices": [{"id": "a", "host": "10.1.2.3", "name": "FOH", "password": "pw"}]}}})
    text = str(out)
    assert "10.1.2.3" not in text and "pw" not in text.replace("password", "") and "FOH" in text


def test_registry_in_node():
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(Path(__file__).parent / "js" / "addons_test.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_pages_load_the_registry_before_the_bundle_and_the_bundle_before_the_page_script():
    from pathlib import Path
    static = Path(__file__).parent.parent / "src" / "stagewatch" / "web" / "static"
    for page, script in (("dashboard.html", "/static/dashboard.js"), ("admin.html", "/static/admin.js"),
                         ("dashboard-editor.html", "/static/dashboard-editor.js")):
        html = (static / page).read_text(encoding="utf-8")
        assert html.index("/static/addons.js") < html.index("/addons/bundle.js") < html.index(script), page
        assert "/addons/bundle.css" in html


def test_symbolic_links_are_not_loaded(tmp_path, hub):
    real = tmp_path / "elsewhere" / "linked"
    real.mkdir(parents=True)
    (real / "__init__.py").write_text(DEMO)
    (tmp_path / "addons").mkdir(exist_ok=True)
    try:
        (tmp_path / "addons" / "linked").symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("no symbolic links here")
    assert addons.load_all(hub) == []
    folder = make_addon(tmp_path, "plain", DEMO)
    (tmp_path / "outside.js").write_text("alert(1)")
    (folder / "static" / "zz.js").symlink_to(tmp_path / "outside.js")
    (loaded,) = addons.load_all(hub)
    assert "alert(1)" not in loaded.assets["js"]
