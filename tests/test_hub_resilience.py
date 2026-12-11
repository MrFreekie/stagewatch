"""One bad reading or one failed write must not blank the screens or stop the alarms."""
import json
import math

import pytest

from stagewatch.core.config import Threshold
from stagewatch.core.hub import Hub
from stagewatch.core.model import Device, Entity, Kind, Status


@pytest.fixture
def hub(tmp_path):
    h = Hub(tmp_path)
    h.register_device(Device("a", "a", "test", status=Status.OK))
    for kind, val in ((Kind.TEMPERATURE, 20.0), (Kind.HUMIDITY, 50.0), (Kind.PRESSURE, 101000.0)):
        h.register_entity(Entity(f"a.{kind.value}", "a", kind.value, kind))
        h.update_state(f"a.{kind.value}", val)
    h.config.site.smoothing_tau_s = 0
    yield h
    h.recorder.close()


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_a_non_finite_reading_is_not_available_for_every_kind(hub, bad):
    for eid in ("a.temperature", "a.humidity", "a.pressure"):
        hub.update_state(eid, bad)
        e = hub.entities[eid]
        assert e.value is None and e.raw_value is None
    # the whole snapshot still serialises the way the web server sends it (no NaN anywhere)
    json.dumps(hub.snapshot(), allow_nan=False, default=str)


def test_a_nan_reading_does_not_reach_an_alarm_message(hub):
    hub.config.thresholds = [Threshold(id="hot", entity="a.temperature", above=25.0)]
    hub.update_state("a.temperature", math.nan)
    hub.tick()
    assert hub.alarms.active == {}


def test_a_good_reading_still_works_after_a_bad_one(hub):
    hub.update_state("a.temperature", math.nan)
    hub.update_state("a.temperature", 21.5)
    assert hub.entities["a.temperature"].value == pytest.approx(21.5)


def test_a_zero_pressure_does_not_stop_the_alarms(hub):
    """A pressure node reading 0 Pa made the speed of sound raise on every tick, so no threshold ever ran."""
    hub.config.thresholds = [Threshold(id="rack", entity="a.humidity", above=40.0)]
    hub.update_state("a.pressure", 0.0)
    hub.tick()                                      # must not raise
    assert "threshold:rack" in hub.alarms.active
    assert hub.entities["site.speed_of_sound"].value is None


def test_a_failing_tick_step_does_not_stop_the_steps_after_it(hub, monkeypatch):
    hub.config.thresholds = [Threshold(id="rack", entity="a.humidity", above=40.0)]

    def boom(now):
        raise RuntimeError("site maths failed")
    monkeypatch.setattr(hub, "compute_site", boom)
    hub.tick()
    assert "threshold:rack" in hub.alarms.active


def test_a_failing_tick_step_is_logged_once_a_minute_not_every_second(hub, monkeypatch, caplog):
    def boom(now):
        raise RuntimeError("site maths failed")
    monkeypatch.setattr(hub, "compute_site", boom)
    for _ in range(5):
        hub.tick()
    assert sum("Tick step" in r.message for r in caplog.records) == 1


def test_a_raised_alarm_still_reaches_the_screens_when_the_history_write_fails(hub, monkeypatch):
    seen = []
    hub.bus.subscribe("alarms", lambda topic, payload: seen.append(topic))

    def disk_full(*a, **k):
        raise OSError("database or disk is full")
    monkeypatch.setattr(hub.recorder, "log_alarm", disk_full)
    monkeypatch.setattr(hub, "add_marker", disk_full)
    hub.config.thresholds = [Threshold(id="rack", entity="a.humidity", above=40.0, level=3)]
    hub.tick()
    assert "threshold:rack" in hub.alarms.active
    assert "alarms" in seen
