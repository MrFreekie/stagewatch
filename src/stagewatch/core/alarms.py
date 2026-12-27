"""Threshold alarms with hysteresis, hold time and acknowledge.

Levels: 1 = advisory, 2 = alert, 3 = stop. An alarm raises once its
condition has held for hold_s, clears only after the value moves back past
the threshold by the hysteresis margin, and stays latched as "sounding"
until acknowledged. Ack silences; it never clears an active condition.
An alert or stop that clears by itself before anyone acknowledged it stays listed, marked
"cleared", until it is acknowledged, so nobody who looked away misses that it happened.
A stale input neither raises nor clears -- device loss is reported by its
own status alarm instead.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from .config import Threshold

LEVEL_NAMES = {1: "advisory", 2: "alert", 3: "stop"}
LOUD_LEVEL = 2  # an alert or a stop always sounds and can be acknowledged, whatever the source asked for


@dataclass
class ActiveAlarm:
    id: str
    level: int
    message: str
    since: float
    acked: bool = False
    silent: bool = False  # on-screen notice only: never sounds, never counts toward max_level. Level 2 and 3 are never silent.
    quiet: bool = False   # what the source asked for; the level decides whether it is honoured
    lost: bool = False       # it ended because contact with its source was lost, not because the condition was seen to end
    cleared_at: float = 0.0  # a loud alarm whose condition went away before it was acknowledged (0 = still on)
    changed: float = 0.0   # when the alarm was raised or its condition last changed (the notice timers)
    acked_at: float = 0.0  # when it was acknowledged (0 = not)
    status: str = ""       # the device status behind it (missing, fault ...); only a change of it restarts the timers
    side: str = ""         # a threshold alarm: "above" or "below", the limit it is beyond now

    def __post_init__(self) -> None:
        self.quiet = self.quiet or self.silent
        self.silent = self.quiet and self.level < LOUD_LEVEL
        if not self.changed:
            self.changed = self.since

    @property
    def latched(self) -> bool:
        """Cleared by itself, still listed because nobody acknowledged it."""
        return self.cleared_at > 0

    def to_dict(self) -> dict:
        return {"id": self.id, "level": self.level, "level_name": LEVEL_NAMES.get(self.level, ""),
                "message": self.message, "since": self.since, "acked": self.acked, "silent": self.silent,
                "cleared_at": self.cleared_at or None, "lost": self.lost and bool(self.cleared_at)}


@dataclass
class AlarmChange:
    alarm: ActiveAlarm
    event: str  # "raise" | "clear"


ValueLookup = Callable[[str], "tuple[float | None, bool]"]
"""entity_id -> (value, is_stale)"""


EntityText = Callable[[str], "tuple[str, str]"]
"""entity_id -> (a name the crew know, the unit): what the entity is called and measured in"""


def _num(x: float, unit: str) -> str:
    return f"{x:g} {unit}" if unit else f"{x:g}"


def _describe(t: Threshold, value: float, text: EntityText | None = None) -> str:
    """"Stage L Temperature: 25.0 °C, above the 20 °C limit". The label is the one set on the threshold, else the
    name of the sensor, and only the raw entity id when nothing else is known."""
    name, unit = text(t.entity) if text is not None else ("", "")
    label = t.label or name or t.entity
    shown = f"{value:.1f} {unit}" if unit else f"{value:.1f}"
    if t.above is not None and value > t.above:
        return f"{label}: {shown}, above the {_num(t.above, unit)} limit"
    if t.below is not None and value < t.below:
        return f"{label}: {shown}, below the {_num(t.below, unit)} limit"
    return f"{label}: {shown}"


class AlarmEngine:
    def __init__(self) -> None:
        self.active: dict[str, ActiveAlarm] = {}
        self._pending_since: dict[str, float] = {}

    @staticmethod
    def _tripped(t: Threshold, v: float) -> bool:
        return ((t.above is not None and v > t.above)
                or (t.below is not None and v < t.below))

    @staticmethod
    def _side(t: Threshold, v: float) -> str:
        """Which limit the value is beyond ("" = neither)."""
        if t.above is not None and v > t.above:
            return "above"
        if t.below is not None and v < t.below:
            return "below"
        return ""

    @staticmethod
    def _cleared(t: Threshold, v: float, side: str = "") -> bool:
        """Back inside the limits by the hysteresis, measured from the limit that was crossed. With both limits
        set, only the side that tripped needs the margin: a narrow band must still be able to clear."""
        if AlarmEngine._side(t, v):
            return False
        if side == "above" and t.above is not None:
            return v <= t.above - t.hysteresis
        if side == "below" and t.below is not None:
            return v >= t.below + t.hysteresis
        ok_above = t.above is None or v <= t.above - t.hysteresis
        ok_below = t.below is None or v >= t.below + t.hysteresis
        return ok_above and ok_below

    def evaluate(self, thresholds: list[Threshold], lookup: ValueLookup,
                 now: float, text: EntityText | None = None) -> list[AlarmChange]:
        changes: list[AlarmChange] = []
        live_ids = set()
        for t in thresholds:
            if not t.enabled or (t.above is None and t.below is None):
                continue
            alarm_id = f"threshold:{t.id}"
            live_ids.add(alarm_id)
            value, stale = lookup(t.entity)
            if value is None or stale:
                self._pending_since.pop(alarm_id, None)
                continue
            active = self.active.get(alarm_id)
            if active is None:
                if self._tripped(t, value):
                    started = self._pending_since.setdefault(alarm_id, now)
                    if now - started >= t.hold_s:
                        self._pending_since.pop(alarm_id, None)
                        alarm = ActiveAlarm(alarm_id, t.level, _describe(t, value, text), now, side=self._side(t, value))
                        self.active[alarm_id] = alarm
                        changes.append(AlarmChange(alarm, "raise"))
                else:
                    self._pending_since.pop(alarm_id, None)
            else:
                if active.latched:
                    if self._tripped(t, value):   # it came back before anyone acknowledged it: raise it again
                        self._reraise(active, _describe(t, value, text), t.level, now)
                        active.side = self._side(t, value)
                        changes.append(AlarmChange(active, "raise"))
                elif self._cleared(t, value, active.side):
                    changes.append(self._clear(alarm_id, active, now))
                else:
                    active.message = _describe(t, value, text)
                    active.side = self._side(t, value) or active.side
        # Thresholds deleted or disabled in config: drop their alarms.
        for alarm_id in [a for a in self.active if a.startswith("threshold:") and a not in live_ids]:
            changes.append(AlarmChange(self.active.pop(alarm_id), "clear"))
            self._pending_since.pop(alarm_id, None)
        return changes

    def _clear(self, alarm_id: str, alarm: ActiveAlarm, now: float) -> AlarmChange:
        """The condition has gone. A loud alarm nobody acknowledged stays listed as cleared until it is."""
        if not alarm.silent and not alarm.acked and alarm.level >= LOUD_LEVEL:
            alarm.cleared_at = now
        else:
            del self.active[alarm_id]
        return AlarmChange(alarm, "clear")

    @staticmethod
    def _reraise(alarm: ActiveAlarm, message: str, level: int, now: float) -> None:
        alarm.cleared_at, alarm.acked, alarm.acked_at, alarm.lost = 0.0, False, 0.0, False
        alarm.message, alarm.level, alarm.since, alarm.changed = message, level, now, now
        alarm.silent = alarm.quiet and level < LOUD_LEVEL

    def set_condition(self, alarm_id: str, active: bool, level: int, message: str,
                      now: float, silent: bool = False, status: str = "", latch: bool = True,
                      lost: bool = False) -> AlarmChange | None:
        """Raise/clear a non-threshold alarm (e.g. device missing). A live alarm whose text or
        level changes returns a "change" so open screens and the log hear about it. ``latch=False`` on a clear
        drops the alarm outright (its source is being removed), even if it was never acknowledged.
        ``lost=True`` on a clear says contact with the source was lost, so the condition is not known to have ended."""
        current = self.active.get(alarm_id)
        if active and current is None:
            alarm = ActiveAlarm(alarm_id, level, message, now, silent=silent, status=status)
            self.active[alarm_id] = alarm
            return AlarmChange(alarm, "raise")
        if not active and current is not None:
            if current.latched and latch:
                return None
            if not latch:
                del self.active[alarm_id]
                return AlarmChange(current, "clear")
            current.lost = lost
            return self._clear(alarm_id, current, now)
        if active and current is not None and current.latched:
            self._reraise(current, message, level, now)
            current.status = status
            return AlarmChange(current, "raise")
        if active and current is not None and (current.message != message or current.level != level):
            # The line always follows the new text. The notice timers restart only when the status
            # (missing -> fault) or the level changes, so a flapping reason ("Timed out" / "Can't
            # reach the node") cannot keep an old notice alive. A level that rises sounds again.
            rose = level > current.level
            restart = rose or level != current.level or status != current.status
            current.message, current.level, current.status = message, level, status
            current.silent = current.quiet and level < LOUD_LEVEL
            if rose:
                current.acked, current.acked_at = False, 0.0
            if restart:
                current.changed = now
                if current.acked:
                    current.acked_at = now
            return AlarmChange(current, "change")
        return None

    def ack_all(self, now: float | None = None,
                only: list[tuple[str, float]] | None = None) -> list[ActiveAlarm]:
        """Acknowledge the loud alarms nobody has acknowledged.  ``only`` limits it to the alarms a
        screen was showing, as (id, raised-at) pairs: one that raised after that screen last drew
        stays sounding.  ``None`` means every one (the command line, older pages)."""
        acked = [a for a in self.active.values() if not a.acked and not a.silent
                 and (only is None or any(a.id == i and abs(a.since - since) < 0.001 for i, since in only))]
        for a in acked:
            a.acked = True
            a.acked_at = time.time() if now is None else now
            if a.latched:   # its condition is already gone: acknowledging is what lets it leave the list
                del self.active[a.id]
        return acked

    @property
    def sounding(self) -> bool:
        return any(not a.acked and not a.silent and not a.latched for a in self.active.values())

    @property
    def unacked(self) -> bool:
        """Something loud is waiting to be acknowledged, sounding or already cleared."""
        return any(not a.acked and not a.silent for a in self.active.values())

    @property
    def max_level(self) -> int:
        return max((a.level for a in self.active.values() if not a.silent and not a.latched), default=0)

    def to_list(self) -> list[dict]:
        return [a.to_dict() for a in sorted(self.active.values(),
                                             key=lambda a: (-a.level, a.since))]

    def notice_list(self, now: float, hide_acked_s: float = 0, fold_old_s: float = 0) -> list[dict]:
        """The list a dashboard shows, with the notice timers applied by the server's clock
        (0 = never). Only advisory (level 1) alarms ever time out; alert and stop never do.
        An acknowledged advisory leaves the list ``hide_acked_s`` after it was acknowledged.
        A silent, unacknowledged advisory not changed for ``fold_old_s`` is flagged ``old`` (the browser
        puts it in an "older notices" fold-out; nothing is dropped). ``hide_in`` / ``fold_in`` are
        the seconds left until each happens (None = it will not), so a screen can act on them
        without asking again; the server's clock is the only one used."""
        out: list[dict] = []
        for a in sorted(self.active.values(), key=lambda a: (-a.level, a.since)):
            d = a.to_dict()
            d.update(old=False, hide_in=None, fold_in=None)
            if a.level == 1:
                if a.acked and hide_acked_s > 0:
                    left = a.acked_at + hide_acked_s - now
                    if left <= 0:
                        continue
                    d["hide_in"] = round(left, 1)
                elif not a.acked and a.silent and fold_old_s > 0:   # a sounding notice is never folded
                    left = a.changed + fold_old_s - now
                    if left <= 0:
                        d["old"] = True
                    else:
                        d["fold_in"] = round(left, 1)
            out.append(d)
        return out
