"""The threshold alarm engine: raise, hold, hysteresis and clear for limits above, below and both.

These pin down the behaviour a sound engineer relies on at 2 a.m. Each case here was a mutant that the
older tests let survive (an inverted "below", a flipped hysteresis sign, a hold timer that was not reset)."""
import pytest

from stagewatch.core.alarms import AlarmEngine
from stagewatch.core.config import Threshold


def _lookup(values):
    return lambda eid: (values.get(eid), False)


def _events(eng, t, value, now):
    return [c.event for c in eng.evaluate([t], _lookup({"x": value}), now)]


@pytest.mark.parametrize("value, raises", [(4.9, True), (5.0, False), (5.1, False), (-3.0, True)])
def test_below_limit_raises_only_when_strictly_below(value, raises):
    t = Threshold(id="cold", entity="x", below=5.0)
    assert (_events(AlarmEngine(), t, value, 0.0) == ["raise"]) is raises


@pytest.mark.parametrize("value, raises", [(30.1, True), (30.0, False), (29.9, False)])
def test_above_limit_raises_only_when_strictly_above(value, raises):
    t = Threshold(id="hot", entity="x", above=30.0)
    assert (_events(AlarmEngine(), t, value, 0.0) == ["raise"]) is raises


def test_below_alarm_clears_only_above_limit_plus_hysteresis():
    t = Threshold(id="cold", entity="x", below=5.0, hysteresis=1.0)
    eng = AlarmEngine()
    assert _events(eng, t, 4.0, 0.0) == ["raise"]
    assert _events(eng, t, 5.5, 1.0) == []          # back over the limit, not by the margin yet
    assert _events(eng, t, 5.99, 2.0) == []
    assert _events(eng, t, 6.0, 3.0) == ["clear"]   # exactly limit + hysteresis clears


def test_above_alarm_clears_only_below_limit_minus_hysteresis():
    t = Threshold(id="hot", entity="x", above=30.0, hysteresis=1.0)
    eng = AlarmEngine()
    assert _events(eng, t, 31.0, 0.0) == ["raise"]
    assert _events(eng, t, 29.01, 1.0) == []
    assert _events(eng, t, 29.0, 2.0) == ["clear"]


def test_hold_timer_restarts_after_a_dip():
    t = Threshold(id="hot", entity="x", above=30.0, hold_s=5.0)
    eng = AlarmEngine()
    assert _events(eng, t, 31.0, 0.0) == []
    assert _events(eng, t, 29.0, 3.0) == []         # dips back under: the hold starts again
    assert _events(eng, t, 31.0, 4.0) == []
    assert _events(eng, t, 31.0, 8.0) == []         # only 4 s since the new start, not 8
    assert _events(eng, t, 31.0, 9.0) == ["raise"]


def test_stale_input_during_the_hold_cancels_it():
    t = Threshold(id="hot", entity="x", above=30.0, hold_s=5.0)
    eng = AlarmEngine()
    assert _events(eng, t, 31.0, 0.0) == []
    assert eng.evaluate([t], lambda eid: (31.0, True), 3.0) == []   # stale: the hold is forgotten
    assert _events(eng, t, 31.0, 4.0) == []
    assert _events(eng, t, 31.0, 8.0) == []
    assert _events(eng, t, 31.0, 9.0) == ["raise"]


def test_a_stale_reading_never_clears_a_raised_alarm():
    t = Threshold(id="hot", entity="x", above=30.0)
    eng = AlarmEngine()
    assert _events(eng, t, 40.0, 0.0) == ["raise"]
    assert eng.evaluate([t], lambda eid: (10.0, True), 1.0) == []
    assert "threshold:hot" in eng.active


def test_two_sided_limit_clears_after_a_high_trip():
    """Above 25 and below 20 with 3 of hysteresis: no value is both under 22 and over 23, so the old rule never
    cleared it. It now clears on the side that tripped."""
    t = Threshold(id="band", entity="x", above=25.0, below=20.0, hysteresis=3.0)
    eng = AlarmEngine()
    assert _events(eng, t, 26.0, 0.0) == ["raise"]
    assert _events(eng, t, 24.0, 1.0) == []         # inside the limits but not by the margin
    assert _events(eng, t, 22.0, 2.0) == ["clear"]


def test_two_sided_limit_clears_after_a_low_trip():
    t = Threshold(id="band", entity="x", above=25.0, below=20.0, hysteresis=3.0)
    eng = AlarmEngine()
    assert _events(eng, t, 19.0, 0.0) == ["raise"]
    assert _events(eng, t, 22.0, 1.0) == []
    assert _events(eng, t, 23.0, 2.0) == ["clear"]


def test_mains_frequency_band_with_half_a_hertz_of_hysteresis_can_clear():
    t = Threshold(id="hz", entity="x", above=50.5, below=49.5, hysteresis=0.5)
    eng = AlarmEngine()
    assert _events(eng, t, 50.7, 0.0) == ["raise"]
    assert _events(eng, t, 50.3, 1.0) == []
    assert _events(eng, t, 50.0, 2.0) == ["clear"]


def test_a_value_that_crosses_straight_to_the_other_limit_stays_raised():
    t = Threshold(id="band", entity="x", above=25.0, below=20.0, hysteresis=1.0)
    eng = AlarmEngine()
    assert _events(eng, t, 26.0, 0.0) == ["raise"]
    assert _events(eng, t, 19.0, 1.0) == []         # now below the low limit: still an alarm, not a clear
    assert "threshold:band" in eng.active
    assert _events(eng, t, 21.0, 2.0) == ["clear"]  # and it clears from the side it is on now


def test_zero_hysteresis_clears_the_moment_the_value_is_back_inside():
    t = Threshold(id="hot", entity="x", above=30.0)
    eng = AlarmEngine()
    assert _events(eng, t, 31.0, 0.0) == ["raise"]
    assert _events(eng, t, 30.0, 1.0) == ["clear"]


def _text(names):
    return lambda eid: names.get(eid, ("", ""))


def test_message_names_the_sensor_and_gives_the_unit_when_the_label_is_blank():
    """A blank label used to show the raw entity id and a bare number: `sim_stage_l.temperature: 25.0 above 20`."""
    t = Threshold(id="hot", entity="sim_stage_l.temperature", above=20.0)
    eng = AlarmEngine()
    eng.evaluate([t], _lookup({"sim_stage_l.temperature": 25.0}), 0.0, _text({"sim_stage_l.temperature": ("Stage L temperature", "°C")}))
    assert eng.active["threshold:hot"].message == "Stage L temperature: 25.0 °C, above the 20 °C limit"


def test_message_prefers_the_label_set_on_the_threshold_and_says_below():
    t = Threshold(id="cold", entity="x", label="FOH", below=5.0)
    eng = AlarmEngine()
    eng.evaluate([t], _lookup({"x": 3.0}), 0.0, _text({"x": ("Other name", "%")}))
    assert eng.active["threshold:cold"].message == "FOH: 3.0 %, below the 5 % limit"


def test_message_without_a_unit_or_name_still_reads():
    t = Threshold(id="hot", entity="x", above=30.0)
    eng = AlarmEngine()
    eng.evaluate([t], _lookup({"x": 31.0}), 0.0)
    assert eng.active["threshold:hot"].message == "x: 31.0, above the 30 limit"
