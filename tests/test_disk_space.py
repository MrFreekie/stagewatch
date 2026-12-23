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
