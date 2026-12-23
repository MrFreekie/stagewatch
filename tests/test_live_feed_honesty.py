"""The live feed tells the screens the truth about silence and about what they missed."""
import asyncio
import time

from fastapi.testclient import TestClient

from stagewatch.core.hub import Hub
from stagewatch.core.model import Device, Entity, Kind, Status
from stagewatch.web import server as srv
from stagewatch.web.server import ClientQueue, LiveFeed, create_app


def _hub(tmp_path):
    hub = Hub(tmp_path)
    hub.register_device(Device("a", "a", "test", status=Status.OK))
    hub.register_entity(Entity("a.temperature", "a", "Temperature", Kind.TEMPERATURE))
    hub.update_state("a.temperature", 20.0)
    return hub


def test_a_sensor_that_goes_silent_is_sent_to_the_screens_as_stale(tmp_path, monkeypatch):
    """A silent sensor sends nothing, so nothing used to tell an open screen: it kept showing an ok value."""
    monkeypatch.setattr(srv, "STATE_FLUSH_S", 0.05)
    hub = _hub(tmp_path)
    with TestClient(create_app(hub)) as client:
        with client.websocket_connect("/ws?dashboard=foh") as ws:
            assert ws.receive_json()["type"] == "snapshot"
            hub.entities["a.temperature"].updated = time.time() - hub.config.site.stale_after_s - 5   # went quiet
            stale = None
            for _ in range(40):
                msg = ws.receive_json()
                if msg["type"] == "states":
                    ours = [e for e in msg["entities"] if e["id"] == "a.temperature"]
                    if ours and ours[0]["stale"]:
                        stale = ours[0]
                        break
            assert stale is not None, "the screen was never told the sensor had gone quiet"
    hub.recorder.close()


def test_a_screen_that_missed_a_message_is_closed_so_it_resyncs(tmp_path):
    hub = _hub(tmp_path)
    feed = LiveFeed(hub)
    q = ClientQueue()
    feed.clients.add(q)
    for _ in range(srv.CLIENT_QUEUE_MAX_MESSAGES + 2):
        q.put_nowait({"type": "states"})
    assert not q.overflowed
    feed._send_all({"type": "alarms", "alarms": []})           # no room: this message is dropped ...
    assert q.overflowed                                        # ... and the client is marked to be reconnected
    hub.recorder.close()


def test_a_healthy_client_is_not_marked_overflowed(tmp_path):
    hub = _hub(tmp_path)
    feed = LiveFeed(hub)
    q = ClientQueue()
    feed.clients.add(q)
    feed._send_all({"type": "alarms", "alarms": []})
    assert not q.overflowed and q.qsize() == 1
    hub.recorder.close()


def test_an_error_in_one_batch_does_not_stop_the_feed(tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "STATE_FLUSH_S", 0.02)
    hub = _hub(tmp_path)
    feed = LiveFeed(hub)
    q = ClientQueue()
    feed.clients.add(q)
    calls = {"n": 0}
    real = hub.entity_dict

    def flaky(e, now, stale_after):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("one bad entity")
        return real(e, now, stale_after)
    monkeypatch.setattr(hub, "entity_dict", flaky)

    async def run():
        task = asyncio.create_task(feed._flush_loop())
        await asyncio.sleep(0.05)
        feed._dirty["a.temperature"] = hub.entities["a.temperature"]
        await asyncio.sleep(0.1)
        feed._dirty["a.temperature"] = hub.entities["a.temperature"]
        await asyncio.sleep(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return not task.done() or task.cancelled()
    asyncio.run(run())
    assert q.qsize() >= 1, "the feed stopped after the first error"
    hub.recorder.close()


def test_admin_refuses_a_limit_with_nothing_to_compare_or_an_impossible_band(tmp_path):
    hub = _hub(tmp_path)
    with TestClient(create_app(hub)) as client:
        assert client.post("/api/admin/setup", json={"pin": "1234"}).status_code == 200
        base = {"id": "t1", "entity": "a.temperature", "level": 2, "hysteresis": 0.0, "hold_s": 0.0, "enabled": True}
        r = client.put("/api/admin/thresholds", json=[{**base}])
        assert r.status_code == 422 and "Above or a Below" in r.json()["detail"]
        r = client.put("/api/admin/thresholds", json=[{**base, "above": 20, "below": 25}])
        assert r.status_code == 422 and "lower than the Above" in r.json()["detail"]
        assert client.put("/api/admin/thresholds", json=[{**base, "above": 25, "below": 20}]).status_code == 200
        assert client.put("/api/admin/thresholds", json=[{**base, "enabled": False}]).status_code == 200   # a switched-off draft is fine
    hub.recorder.close()
