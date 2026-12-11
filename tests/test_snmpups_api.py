"""The UPS admin endpoints: admin and same-origin only, strict bodies, fixed error text, rate limit, and no
address or secret on the public feeds. Emulate mode, so Test makes no network call. Addresses are placeholders."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from stagewatch.core.hub import Hub
from stagewatch.integrations.snmpups import SnmpUpsIntegration
from stagewatch.web.server import create_app

HOST = "192.168.1.60"
EVIL = {"Origin": "http://evil.example"}


@pytest.fixture
def client(tmp_path):
    h = Hub(tmp_path, emulate=True)
    h.add_integration(SnmpUpsIntegration(h, emulate=True))
    with TestClient(create_app(h)) as c:
        c.hub = h
        assert c.post("/api/admin/setup", json={"pin": "4711"}).status_code == 200
        now = [1000.0]
        c.app.state.ups_clock = lambda: now[0]
        c.now = now
        yield c


def later(client, secs=3.0):
    client.now[0] += secs


def add(client, **kw):
    body = {"host": HOST, "name": "Rack UPS", "make": "apc", "community": "s3cretcommunity", **kw}
    later(client)
    return client.post("/api/admin/ups", json=body)


def test_add_list_update_delete_and_secrets_stay_write_only(client):
    r = add(client, version="3", user="op", auth_key="authsecret1", priv_key="privsecret1")
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    units = client.get("/api/admin/ups").json()["units"]
    u = units[0]
    assert u["id"] == uid and u["host"] == HOST and u["community_set"] and u["auth_key_set"] and u["priv_key_set"]
    state = json.dumps(client.get("/api/admin/state").json())
    for secret in ("s3cretcommunity", "authsecret1", "privsecret1"):
        assert secret not in state and secret not in json.dumps(units)
    # an empty secret keeps the saved one; clear_secrets removes them
    assert client.put(f"/api/admin/ups/{uid}", json={"name": "Renamed", "auth_key": ""}).status_code == 200
    assert client.hub.config.ups_devices[0].auth_key == "authsecret1" and client.hub.config.ups_devices[0].name == "Renamed"
    assert client.put(f"/api/admin/ups/{uid}", json={"clear_secrets": True, "version": "2c"}).status_code == 200
    assert client.hub.config.ups_devices[0].auth_key == "" and client.hub.config.ups_devices[0].priv_key == ""
    assert client.delete(f"/api/admin/ups/{uid}").status_code == 200
    assert client.get("/api/admin/ups").json()["units"] == []
    assert client.delete(f"/api/admin/ups/{uid}").status_code == 404


def test_validation_is_fixed_text_and_repeats_nothing(client):
    for body, code in (({"host": "ups.example.com"}, 422), ({"host": HOST, "version": "9"}, 422),
                       ({"host": HOST, "version": "3", "user": ""}, 422),
                       ({"host": HOST, "version": "3", "user": "u", "auth_key": "short"}, 422),
                       ({"host": HOST, "make": "tesla"}, 422), ({"host": HOST, "bogus": 1}, 422),
                       ({"host": HOST, "poll_s": 1}, 422), ({"name": "no host"}, 422)):
        later(client)
        r = client.post("/api/admin/ups", json={"community": "s3cretcommunity", **body})
        assert r.status_code == code, (body, r.text)
        assert "s3cretcommunity" not in r.text and "ups.example.com" not in r.text
    assert client.get("/api/admin/ups").json()["units"] == []


def test_duplicates_and_room(client):
    assert add(client).status_code == 200
    assert add(client, name="Again").status_code == 409                       # same address and port
    for i in range(3):
        assert add(client, host=f"192.168.1.{70 + i}", name=f"U{i}").status_code == 200
    r = add(client, host="192.168.1.99", name="Fifth")
    assert r.status_code == 409 and "room for 4" in r.text


def test_test_button_reads_but_saves_nothing_and_borrows_saved_secrets(client):
    later(client)
    r = client.post("/api/admin/ups/test", json={"host": HOST, "make": "apc", "community": "s3cretcommunity"})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["model"] and "serial" not in r.text
    assert "s3cretcommunity" not in r.text and HOST not in r.text
    assert client.hub.config.ups_devices == []
    later(client)
    bad = client.post("/api/admin/ups/test", json={"host": "8.8.8.8"})
    assert bad.json()["ok"] is False and "8.8.8.8" not in bad.text
    later(client)
    assert client.post("/api/admin/ups/test", json={"host": HOST, "port": 8080}).json()["ok"] is False   # port limited


def test_rate_limit_and_origin_and_auth(client):
    later(client)
    assert client.post("/api/admin/ups/test", json={"host": HOST}).status_code == 200
    assert client.post("/api/admin/ups/test", json={"host": HOST}).status_code == 429       # inside 2 s
    later(client)
    assert client.post("/api/admin/ups/test", json={"host": HOST}, headers=EVIL).status_code in (401, 403)
    assert client.delete("/api/admin/ups/x", headers=EVIL).status_code in (401, 403)


def test_unauthenticated_is_refused(client):
    client.cookies.clear()
    assert client.get("/api/admin/ups").status_code in (401, 403)
    assert client.post("/api/admin/ups", json={"host": HOST}).status_code in (401, 403)


def test_nothing_public_carries_the_address_or_secrets(client):
    assert add(client).status_code == 200
    public = json.dumps(client.get("/api/snapshot").json()) if client.get("/api/snapshot").status_code == 200 else ""
    assert HOST not in public and "s3cretcommunity" not in public
