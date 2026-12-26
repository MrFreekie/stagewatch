"""A settings save that fails (full or read-only disk) must not leave the change running."""

import copy

import pytest
from fastapi.testclient import TestClient

from stagewatch.core.hub import Hub
from stagewatch.web.server import create_app

THRESHOLD = {"id": "t1", "entity": "site.temperature", "above": 30.0, "enabled": True}


@pytest.fixture
def client(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    with TestClient(create_app(hub), raise_server_exceptions=False) as c:
        c.hub = hub
        assert c.post("/api/admin/setup", json={"pin": "1234"}).status_code == 200
        yield c


def _disk_full(monkeypatch, hub):
    def boom():
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(hub.store, "save", boom)


def test_failed_save_is_not_left_running(client, monkeypatch):
    hub = client.hub
    before = copy.deepcopy(hub.config.thresholds)
    events = []
    hub.bus.subscribe("config", lambda *_: events.append(1))
    _disk_full(monkeypatch, hub)
    r = client.put("/api/admin/thresholds", json=[THRESHOLD])
    assert r.status_code == 507
    assert "not saved" in r.json()["detail"].lower()
    assert hub.config.thresholds == before          # the running hub still has the old limits
    assert events == []                              # and nobody was told the settings changed


def test_failed_save_does_not_come_back_with_the_next_save(client, monkeypatch):
    hub = client.hub
    with monkeypatch.context() as m:
        _disk_full(m, hub)
        assert client.put("/api/admin/thresholds", json=[THRESHOLD]).status_code == 507
    # disk recovers; an unrelated save must not write the refused change
    assert client.put("/api/admin/internet-check", json={"enabled": False}).status_code == 200
    from stagewatch.core.config import ConfigStore
    on_disk = ConfigStore(hub.store.path).load()
    assert not any(t.id == "t1" for t in hub.config.thresholds)
    assert not any(t.id == "t1" for t in on_disk.thresholds)


def test_good_save_still_works(client):
    assert client.put("/api/admin/thresholds", json=[THRESHOLD]).status_code == 200
    assert [t.id for t in client.hub.config.thresholds] == ["t1"]


def test_failed_first_pin_save_leaves_admin_unclaimed(tmp_path, monkeypatch):
    hub = Hub(tmp_path, emulate=True)
    with TestClient(create_app(hub), raise_server_exceptions=False) as c:
        _disk_full(monkeypatch, hub)
        r = c.post("/api/admin/setup", json={"pin": "1234"})
        assert r.status_code == 507
        assert hub.config.admin.pin_hash == ""   # not left set in memory only, to vanish at restart


def test_failed_save_does_not_apply_sound_level_settings(client, monkeypatch):
    applied = []

    class Fake:
        def admin_status(self):
            return {}

        async def apply(self, restart=False):
            applied.append(restart)

        async def stop(self):
            pass

    client.hub.integrations["smaart"] = Fake()
    _disk_full(monkeypatch, client.hub)
    r = client.put("/api/admin/spl", json={"enabled": False})
    assert r.status_code == 507
    client.hub.integrations.pop("smaart")
    assert applied == []   # the running source must not move to settings that were refused
