"""The amplifier admin endpoints: admin only, strict bodies, fixed error text, rate limit, and no address or
login on the admin state or the public feeds. Emulate mode, so Test makes no network call."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from stagewatch.core.hub import Hub
from stagewatch.integrations.laamp import LaAmpIntegration
from stagewatch.web.server import create_app

HOST = "192.168.1.61"


@pytest.fixture
def client(tmp_path):
    h = Hub(tmp_path, emulate=True)
    h.add_integration(LaAmpIntegration(h, emulate=True))
    with TestClient(create_app(h)) as c:
        c.hub = h
        assert c.post("/api/admin/setup", json={"pin": "4711"}).status_code == 200
        now = [1000.0]
        c.app.state.amp_clock = lambda: now[0]
        c.now = now
        yield c


def post(client, path="/api/admin/la-amps", **kw):
    client.now[0] += 3.0
    return client.post(path, json={"host": HOST, "name": "FOH 1", "user": "admin", "password": "s3cretpw", **kw})


def test_add_update_delete_and_the_login_stays_write_only(client):
    r = post(client)
    assert r.status_code == 200, r.text
    aid = r.json()["id"]
    amp = client.get("/api/admin/la-amps").json()["amps"][0]
    assert amp["id"] == aid and amp["host"] == HOST and amp["login_set"] is True
    state = json.dumps(client.get("/api/admin/state").json())
    assert "s3cretpw" not in state and "s3cretpw" not in json.dumps(amp)
    assert client.hub.integrations["laamp"].creds.get(aid) == ("admin", "s3cretpw")
    assert client.put(f"/api/admin/la-amps/{aid}", json={"name": "Renamed", "password": ""}).status_code == 200
    assert client.hub.integrations["laamp"].creds.get(aid) == ("admin", "s3cretpw")
    assert client.put(f"/api/admin/la-amps/{aid}", json={"clear_login": True}).status_code == 200
    assert client.get("/api/admin/la-amps").json()["amps"][0]["login_set"] is False
    assert client.delete(f"/api/admin/la-amps/{aid}").status_code == 200
    assert client.delete(f"/api/admin/la-amps/{aid}").status_code == 404


def test_bad_input_fixed_text_and_rate_limit(client):
    assert post(client, host="8.8.8.8").status_code == 422
    assert "8.8.8.8" not in post(client, host="8.8.8.8").text
    assert post(client, extra=1).status_code == 422
    assert post(client, host="").status_code == 422
    assert post(client).status_code == 200
    assert post(client).status_code == 409                                     # same address again
    client.now[0] += 3.0
    r = client.post("/api/admin/la-amps/test", json={"host": HOST, "port": 8080})
    assert r.json()["ok"] is False and "port 80" in r.json()["message"]
    client.now[0] += 3.0
    ok = client.post("/api/admin/la-amps/test", json={"host": HOST}).json()
    assert ok["ok"] is True and ok["channels"] == 4 and "EMULATED" not in json.dumps(ok)
    assert client.post("/api/admin/la-amps/test", json={"host": HOST}).status_code == 429   # same instant: too soon


def test_admin_only(tmp_path):
    h = Hub(tmp_path, emulate=True)
    h.add_integration(LaAmpIntegration(h, emulate=True))
    with TestClient(create_app(h)) as c:
        assert c.get("/api/admin/la-amps").status_code in (401, 403)
        assert c.post("/api/admin/la-amps", json={"host": HOST}).status_code in (401, 403)
