"""A clock step nobody asked for (network time on a Pi with no battery clock) is noticed."""
import time

from stagewatch.core.hub import Hub

DAY = 86400.0


def test_automatic_step_is_marked_and_the_show_start_follows(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    try:
        rec = hub.recorder
        # the computer woke at an old date: the show and the run began then
        old_start = time.time() - 400 * DAY
        rec._db.execute("UPDATE shows SET started = ? WHERE id = ?", (old_start, rec.show_id))
        rec._db.commit()
        rec.show_started = old_start
        now_wall, now_mono = time.time() - 400 * DAY + 30, 5000.0
        assert hub.check_clock(wall=now_wall, mono=now_mono) == 0.0           # first look: nothing to compare
        assert hub.check_clock(wall=now_wall + 1, mono=now_mono + 1) == 0.0   # ordinary second
        assert hub.check_clock(wall=now_wall + 61, mono=now_mono + 61) == 0.0  # a late tick is not a step
        step = hub.check_clock(wall=now_wall + 62 + 400 * DAY, mono=now_mono + 62)
        assert round(step) == round(400 * DAY)
        assert any("clock changed" in m.label for m in rec.markers())
        assert abs(rec.show_started - old_start - step) < 1e-6
    finally:
        hub.recorder.close()


def test_a_step_back_is_noticed_too_and_does_not_touch_the_show_start(tmp_path):
    hub = Hub(tmp_path, emulate=True)
    try:
        started = hub.recorder.show_started
        hub.check_clock(wall=1000.0, mono=10.0)
        step = hub.check_clock(wall=1000.0 - 3600 + 1, mono=11.0)
        assert round(step) == -3600
        assert hub.recorder.show_started == started
    finally:
        hub.recorder.close()
