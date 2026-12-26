"""Dark is the default screen look; each dashboard has its own Screen look setting.

Regression for the dark-venue review (A1): the pages used to go near-white whenever the device
reported "light" or no preference, because the light palette was applied by the device's setting.
Now only an explicit choice (a dashboard's Screen look, or a Day tap on that browser) gives light.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from stagewatch.core.config import DASHBOARD_THEMES, Dashboard
from stagewatch.core.hub import Hub
from stagewatch.web.server import create_app

STATIC = Path(__file__).resolve().parents[1] / "src" / "stagewatch" / "web" / "static"


def test_default_is_dark_and_loading_is_lenient():
    assert DASHBOARD_THEMES == ("dark", "light", "device")
    assert Dashboard(slug="x").theme == "dark"
    for v in ("light", "device", "dark"):
        assert Dashboard.model_validate({"slug": "x", "theme": v}).theme == v
    for bad in ("sepia", "", None, 3, "Light"):
        assert Dashboard.model_validate({"slug": "x", "theme": bad}).theme == "dark"


@pytest.fixture
def client(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    with TestClient(create_app(hub)) as c:
        c.hub = hub
        assert c.post("/api/admin/setup", json={"pin": "1234"}).status_code == 200
        yield c


def test_api_round_trip_is_strict_and_kept_when_not_sent(client):
    rows = client.get("/api/info").json()["dashboards"]
    assert all(r["theme"] == "dark" for r in rows)
    rows[0]["theme"] = "light"
    rows[1]["theme"] = "device"
    assert client.put("/api/admin/dashboards", json=rows).status_code == 200
    assert [d.theme for d in client.hub.config.dashboards] == ["light", "device", "dark"]
    assert client.get(f"/api/dashboard/{rows[0]['slug']}").json()["theme"] == "light"
    for bad in ("sepia", "", None, 5, "Dark"):
        r = client.put("/api/admin/dashboards", json=[{**rows[0], "theme": bad}] + rows[1:])
        assert r.status_code == 422, bad
    assert client.hub.config.dashboards[0].theme == "light"
    without = [{k: v for k, v in row.items() if k != "theme"} for row in rows]   # an older admin page
    assert client.put("/api/admin/dashboards", json=without).status_code == 200
    assert [d.theme for d in client.hub.config.dashboards] == ["light", "device", "dark"]
    new = client.put("/api/admin/dashboards", json=without + [{"slug": "extra"}])
    assert new.status_code == 200 and client.hub.config.dashboard("extra").theme == "dark"


def test_an_old_config_without_the_setting_loads_dark():
    assert Dashboard.model_validate({"slug": "wall", "layout": "wall"}).theme == "dark"


def test_css_light_palette_needs_an_explicit_choice_never_just_the_device():
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    assert ':root:not([data-theme="dark"])' not in css          # the old "device says light" rule
    for m in re.finditer(r"@media \(prefers-color-scheme: light\)\s*\{([^{}]*)\{", css):
        assert 'data-theme="device"' in m.group(1), m.group(0)  # light by media query only for "device"
    assert ':root[data-theme="light"]' in css and "color-scheme: dark;\n}" in css


def test_pages_do_not_follow_the_device_by_default():
    for name in ("admin.js", "index.html"):
        src = (STATIC / name).read_text(encoding="utf-8")
        assert "prefers-color-scheme" not in src, name
    dash = (STATIC / "dashboard.js").read_text(encoding="utf-8")
    assert 'return t === "light" || t === "device" ? t : "dark"' in dash     # unknown/missing -> dark
    assert "syncTheme()" in dash
    assert "theme: theme.value" in (STATIC / "cards-editor.js").read_text(encoding="utf-8")
    assert '"theme"' in (STATIC / "admin.js").read_text(encoding="utf-8")
