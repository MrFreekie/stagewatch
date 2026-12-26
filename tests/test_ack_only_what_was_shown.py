"""Acknowledge covers the alarms the screen was showing, not one that raised after it last drew."""

import pytest
from fastapi.testclient import TestClient

from stagewatch.core.alarms import AlarmEngine
from stagewatch.core.hub import Hub
from stagewatch.web.server import create_app


def test_engine_acks_only_the_listed_alarms():
    eng = AlarmEngine()
    eng.set_condition("device:n1", True, 2, "N1: missing", 1000.0)
    eng.set_condition("threshold:hot", True, 3, "Hot", 1005.0)
    acked = eng.ack_all(1006.0, only=[("device:n1", 1000.0)])
    assert [a.id for a in acked] == ["device:n1"]
    assert eng.sounding                         # the stop alarm the screen never showed still sounds
    assert len(eng.ack_all(1007.0)) == 1        # no list: everything left


def test_an_ack_for_an_earlier_raise_does_not_cover_a_re_raise():
    eng = AlarmEngine()
    eng.set_condition("threshold:hot", True, 3, "Hot", 1000.0)
    eng.set_condition("threshold:hot", False, 3, "Hot", 1010.0)
    eng.set_condition("threshold:hot", True, 3, "Hot", 1020.0)
    seen = [(a.id, a.since) for a in eng.active.values()]
    eng.active["threshold:hot"].since = 1030.0   # raised again after the screen drew
    assert eng.ack_all(1031.0, only=seen) == []


@pytest.fixture
def client(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    with TestClient(create_app(hub)) as c:
        c.hub = hub
        assert c.post("/api/admin/setup", json={"pin": "1234"}).status_code == 200
        yield c


def test_http_ack_with_a_list_leaves_unseen_alarms_sounding(client):
    hub = client.hub
    hub.alarms.set_condition("device:n1", True, 2, "N1: missing", 1000.0)
    shown = [{"id": a["id"], "since": a["since"]} for a in hub.alarms.to_list()]
    hub.alarms.set_condition("threshold:hot", True, 3, "Hot", 1005.0)   # raised after the screen drew
    r = client.post("/api/alarms/ack", json={"dashboard": "", "alarms": shown})
    assert r.status_code == 200 and r.json() == {"acked": 1}
    assert hub.alarms.sounding
    assert client.post("/api/alarms/ack", json={"dashboard": ""}).json() == {"acked": 1}   # older page: everything
    assert not hub.alarms.sounding
