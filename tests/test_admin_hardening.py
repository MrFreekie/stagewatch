"""Login limits, session ending and private backup files (admin hardening)."""

from __future__ import annotations

import os
import stat

import pytest
from fastapi.testclient import TestClient

from stagewatch import backup
from stagewatch.core.config import reset_admin_pin
from stagewatch.core.hub import Hub
from stagewatch.web.auth import FailureLimiter, SessionSigner
from stagewatch.web.server import create_app

PIN = "123456"


@pytest.fixture
def app_hub(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    yield create_app(hub), hub
    hub.recorder.close()


def _client(app, host="10.0.0.1"):
    return TestClient(app, base_url="http://localhost", client=(host, 50000))


def test_wrong_pins_from_one_address_do_not_lock_out_another(app_hub):
    app, _ = app_hub
    with _client(app, "10.0.0.2") as admin:
        assert admin.post("/api/admin/setup", json={"pin": PIN}).status_code == 200
        guesser = _client(app, "10.0.0.66")
        codes = [guesser.post("/api/admin/login", json={"pin": "000000"}).status_code for _ in range(6)]
        assert codes[-1] == 429
        assert admin.post("/api/admin/login", json={"pin": PIN}).status_code == 200


def test_many_addresses_together_still_hit_the_ceiling():
    lim = FailureLimiter(per_key=5, overall=10)
    for i in range(10):
        lim.fail(f"10.0.0.{i}", now=100.0)
    assert lim.blocked("10.0.0.200", now=101.0)
    assert not lim.blocked("10.0.0.200", now=200.0)   # the window has passed


def test_changing_the_pin_checks_the_current_pin_with_the_limiter(app_hub):
    app, _ = app_hub
    with _client(app) as c:
        c.post("/api/admin/setup", json={"pin": PIN})
        codes = [c.put("/api/admin/pin", json={"current": "000000", "new": "654321"}).status_code for _ in range(6)]
        assert codes[:5] == [401] * 5 and codes[5] == 429


def test_logout_ends_a_copied_session(app_hub):
    app, _ = app_hub
    with _client(app) as c:
        c.post("/api/admin/setup", json={"pin": PIN})
        cookie = c.cookies.get("stagewatch_admin")
        other = _client(app, "10.0.0.9")
        assert other.get("/api/admin/state", cookies={"stagewatch_admin": cookie}).status_code == 200
        c.post("/api/admin/logout")
        assert other.get("/api/admin/state", cookies={"stagewatch_admin": cookie}).status_code == 401


def test_logout_without_a_session_does_not_end_anyone_elses(app_hub):
    app, _ = app_hub
    with _client(app) as c:
        c.post("/api/admin/setup", json={"pin": PIN})
        stranger = _client(app, "10.0.0.9")
        stranger.post("/api/admin/logout")
        assert c.get("/api/admin/state").status_code == 200


def test_reset_admin_pin_removes_the_signing_key(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    try:
        c = TestClient(create_app(hub), base_url="http://localhost")
        c.post("/api/admin/setup", json={"pin": PIN})
        assert (tmp_path / "secret.key").exists()
    finally:
        hub.recorder.close()
    reset_admin_pin(tmp_path)
    assert not (tmp_path / "secret.key").exists()


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_signing_key_is_private(tmp_path):
    key = tmp_path / "secret.key"
    SessionSigner(key).rotate()
    assert stat.S_IMODE(key.stat().st_mode) == 0o600


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_backups_and_restores_are_owner_only(tmp_path):
    data, state = tmp_path / "data", tmp_path / "state"
    data.mkdir()
    (data / "config.yaml").write_text("site: {}\n")
    (data / "secret.key").write_bytes(b"k" * 32)
    os.chmod(data / "config.yaml", 0o600)
    os.chmod(data / "secret.key", 0o600)
    m = backup.create_backup(data, state)
    root = data / "backups" / m["id"]
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    for name in ("config.yaml", "secret.key"):
        assert stat.S_IMODE((root / name).stat().st_mode) == 0o600
    os.chmod(data / "secret.key", 0o644)
    backup.restore_backup(data, state, m["id"])
    assert stat.S_IMODE((data / "secret.key").stat().st_mode) == 0o600
    displaced = next((data / "backups").glob("displaced-*"))
    assert stat.S_IMODE(displaced.stat().st_mode) == 0o700


def test_admin_pages_refuse_to_be_framed_by_other_sites(app_hub):
    app, _ = app_hub
    with _client(app) as c:
        for path in ("/admin", "/dashboard-editor"):
            r = c.get(path)
            assert r.headers["x-frame-options"] == "SAMEORIGIN", path
            assert r.headers["content-security-policy"] == "frame-ancestors 'self'", path
            assert r.headers["x-content-type-options"] == "nosniff"
        assert "x-frame-options" not in c.get("/d/foh").headers     # dashboards can still be shown in other pages
        assert c.get("/addons/bundle.js").headers["x-content-type-options"] == "nosniff"


def test_addons_switch_defaults_on_and_is_saved(tmp_path):
    from stagewatch.core.config import Config
    assert Config().addons_enabled is True
    assert Config.model_validate({"addons_enabled": False}).addons_enabled is False
