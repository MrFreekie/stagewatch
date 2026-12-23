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


def test_admin_clock_button_step_is_applied_once_even_if_a_tick_runs_in_between(tmp_path):
    """The button changes the OS clock in a worker thread and queues hub.clock_stepped afterwards.  If the
    once-a-second check ran in between it used to apply the same step first, so times moved twice."""
    from stagewatch.core.model import Entity
    hub = Hub(tmp_path, emulate=True)
    try:
        ent = Entity(id="n.temp", device_id="n", name="t", kind="temperature", unit="C")
        hub.entities["n.temp"] = ent
        ent.updated = 1000.0
        hub.check_clock(wall=5000.0, mono=100.0)
        hub.expect_clock_step()                              # the button is about to move the clock
        hub.check_clock(wall=5000.0 + 3600 + 1, mono=101.0)  # a tick runs after the OS clock moved: left alone
        assert ent.updated == 1000.0
        hub.clock_stepped(3600.0)                            # the button's own bookkeeping
        assert ent.updated == 1000.0 + 3600.0                # moved once
        assert sum("clock changed" in m.label for m in hub.recorder.markers()) == 0
    finally:
        hub.recorder.close()
