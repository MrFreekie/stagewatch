"""A nearly full disk is announced before saving stops."""
from stagewatch.core.hub import LOW_DISK_BYTES, Hub

import time

MB = 1024 * 1024
T = time.time() + 1000


def test_low_disk_space_raises_a_quiet_notice_and_clears_again(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    try:
        assert "hub:low_disk" not in hub.alarms.active
        hub._disk_free = lambda path: 120 * MB
        hub.check_disk(now=T)
        alarm = hub.alarms.active["hub:low_disk"]
        assert alarm.silent and "nearly full" in alarm.message and "120" not in alarm.message
        hub._disk_free = lambda path: LOW_DISK_BYTES * 4
        hub.check_disk(now=T + 1)                 # inside the interval: not looked at again
        assert "hub:low_disk" in hub.alarms.active
        hub.check_disk(now=T + 400)
        assert "hub:low_disk" not in hub.alarms.active
    finally:
        hub.recorder.close()


def test_low_disk_at_start_is_announced_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr("stagewatch.core.hub.shutil.disk_usage",
                        lambda p: type("U", (), {"free": 50 * MB})())
    hub = Hub(tmp_path, emulate=True)
    try:
        assert "hub:low_disk" in hub.alarms.active
    finally:
        hub.recorder.close()


def _break_writes(hub):
    hub.recorder._db.execute("PRAGMA query_only = ON")      # a card that went read-only: free space looks fine


def test_history_that_cannot_be_saved_raises_a_quiet_notice_and_clears_when_it_works_again(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    try:
        now = time.time()
        hub.recorder.record_state("x.y", 1.0, now)
        _break_writes(hub)
        hub.recorder.flush()
        hub.check_history_saving(now=now)                     # only just started failing: no notice yet
        assert "hub:history_not_saving" not in hub.alarms.active
        hub.check_history_saving(now=now + 120)
        alarm = hub.alarms.active["hub:history_not_saving"]
        assert alarm.silent and "cannot save" in alarm.message
        hub.recorder._db.execute("PRAGMA query_only = OFF")
        hub.recorder.flush()
        hub.check_history_saving(now=now + 130)
        assert "hub:history_not_saving" not in hub.alarms.active
    finally:
        hub.recorder.close()


def test_acknowledge_still_silences_and_tells_the_screens_when_history_cannot_be_written(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    try:
        change = hub.alarms.set_condition("test:loud", True, 2, "Something loud", T)
        hub._alarm_changed([change])
        assert hub.alarms.sounding
        seen = []
        hub.bus.subscribe("alarms", lambda topic, payload: seen.append(payload))
        _break_writes(hub)
        assert hub.ack_alarms("test") == 1                    # no exception
        assert seen and seen[-1][0]["acked"] is True          # the other screens were told
        assert not hub.alarms.sounding
        assert hub.alarm_notices()[0]["acked"] is True
    finally:
        hub.recorder.close()
