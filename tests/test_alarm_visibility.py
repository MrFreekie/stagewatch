"""Alarms that are easy to miss: loud levels are never silent, a self-cleared alert stays until acknowledged,
and the alarm bar stays on screen while the page scrolls."""

from __future__ import annotations

import re
from pathlib import Path

from stagewatch.core.alarms import AlarmEngine
from stagewatch.core.config import Threshold

STATIC = Path(__file__).resolve().parent.parent / "src" / "stagewatch" / "web" / "static"


def read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def thr(level: int = 3, hold_s: float = 0.0) -> Threshold:
    return Threshold(id="t1", entity="x", above=30.0, level=level, hold_s=hold_s, hysteresis=0.0)


def run(eng: AlarmEngine, value: float, now: float):
    return eng.evaluate([thr()], lambda e: (value, False), now)


# ---- an alert or stop is never a silent notice ------------------------------------------------

def test_alert_asked_for_silent_still_sounds_and_can_be_acknowledged():
    eng = AlarmEngine()
    eng.set_condition("snmpups:u:battery", True, 2, "UPS: on battery", 1.0, silent=True)
    a = eng.active["snmpups:u:battery"]
    assert a.silent is False and eng.sounding and eng.max_level == 2
    assert [x.id for x in eng.ack_all(2.0)] == ["snmpups:u:battery"]


def test_advisory_asked_for_silent_stays_a_notice():
    eng = AlarmEngine()
    eng.set_condition("pihost:uv", True, 1, "Pi under-voltage", 1.0, silent=True)
    assert eng.active["pihost:uv"].silent is True and not eng.sounding and eng.max_level == 0


def test_a_rising_level_turns_a_notice_loud_and_a_falling_one_turns_it_quiet_again():
    eng = AlarmEngine()
    eng.set_condition("power:v", True, 1, "voltage", 1.0, silent=True)
    assert eng.active["power:v"].silent is True
    eng.set_condition("power:v", True, 2, "voltage high", 2.0, silent=True)
    assert eng.active["power:v"].silent is False and eng.sounding
    eng.set_condition("power:v", True, 1, "voltage", 3.0, silent=True)
    assert eng.active["power:v"].silent is True


# ---- a self-cleared alert stays until acknowledged ----------------------------------------------

def test_threshold_that_clears_itself_stays_listed_as_cleared_until_acknowledged():
    eng = AlarmEngine()
    assert [c.event for c in run(eng, 35.0, 10.0)] == ["raise"]
    assert [c.event for c in run(eng, 20.0, 11.0)] == ["clear"]
    a = eng.active["threshold:t1"]
    assert a.cleared_at == 11.0 and a.acked is False
    assert eng.to_list()[0]["cleared_at"] == 11.0
    assert not eng.sounding and eng.max_level == 0 and eng.unacked   # quiet, but still waiting for someone
    assert [x.id for x in eng.ack_all(12.0)] == ["threshold:t1"]
    assert eng.active == {}


def test_a_cleared_alarm_that_returns_raises_again():
    eng = AlarmEngine()
    run(eng, 35.0, 10.0)
    run(eng, 20.0, 11.0)
    assert run(eng, 20.0, 12.0) == []             # nothing new while it stays clear
    assert [c.event for c in run(eng, 36.0, 13.0)] == ["raise"]
    a = eng.active["threshold:t1"]
    assert a.cleared_at == 0 and a.since == 13.0 and eng.sounding


def test_an_acknowledged_alarm_that_clears_leaves_at_once():
    eng = AlarmEngine()
    run(eng, 35.0, 10.0)
    eng.ack_all(10.5)
    assert [c.event for c in run(eng, 20.0, 11.0)] == ["clear"]
    assert eng.active == {}


def test_advisory_that_clears_is_not_kept():
    eng = AlarmEngine()
    eng.evaluate([thr(level=1)], lambda e: (35.0, False), 10.0)
    eng.evaluate([thr(level=1)], lambda e: (20.0, False), 11.0)
    assert eng.active == {}


def test_condition_alarm_clears_and_returns_like_a_threshold_one():
    eng = AlarmEngine()
    eng.set_condition("snmpups:u:battery", True, 2, "UPS: on battery", 1.0, silent=True)
    change = eng.set_condition("snmpups:u:battery", False, 0, "", 5.0)
    assert change is not None and change.event == "clear"
    assert eng.active["snmpups:u:battery"].cleared_at == 5.0
    assert eng.set_condition("snmpups:u:battery", False, 0, "", 6.0) is None       # clearing twice is nothing
    back = eng.set_condition("snmpups:u:battery", True, 2, "UPS: on battery", 7.0, silent=True)
    assert back is not None and back.event == "raise" and eng.sounding
    assert eng.active["snmpups:u:battery"].cleared_at == 0


def test_lost_contact_is_reported_as_lost_not_cleared():
    eng = AlarmEngine()
    eng.set_condition("snmpups:u:battery", True, 2, "UPS: on battery", 1.0)
    eng.set_condition("snmpups:u:battery", False, 0, "", 5.0, lost=True)
    d = eng.to_list()[0]
    assert d["cleared_at"] == 5.0 and d["lost"] is True
    eng.set_condition("snmpups:u:battery", True, 2, "UPS: on battery", 6.0)
    assert eng.to_list()[0]["lost"] is False
    eng.set_condition("snmpups:u:battery", False, 0, "", 7.0)
    assert eng.to_list()[0]["lost"] is False


def test_deleting_the_threshold_drops_a_cleared_alarm():
    eng = AlarmEngine()
    run(eng, 35.0, 10.0)
    run(eng, 20.0, 11.0)
    eng.evaluate([], lambda e: (None, True), 12.0)
    assert eng.active == {}


# ---- the screens -----------------------------------------------------------------------------

def test_alarm_bar_is_sticky_under_the_header():
    css = read("style.css")
    rule = re.search(r"\n\.alarm-bar \{ position: -webkit-sticky; position: sticky; top: var\(--hdr-h, 0px\);[^}]*\}", css)
    assert rule and "z-index: 25" in rule.group(0) and "max-height" in rule.group(0)
    assert "z-index: 30" in re.search(r"header\.top \{[^}]*position: sticky[^}]*\}", css).group(0)   # the header stays above it
    js = read("dashboard.js")
    assert "--hdr-h" in js and "fitAlarmBar()" in js


def test_dashboard_marks_cleared_alarms_and_still_offers_acknowledge():
    js = read("dashboard.js")
    assert "cleared_at" in js and "SW.clearedNote" in js and "contact lost" in read("common.js")
    assert re.search(r'\$\("ack"\)\.hidden = !\(canAck && \(state\.sounding \|\| waiting\)\)', js)
