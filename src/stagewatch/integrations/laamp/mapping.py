"""What the amplifier card shows, as plain data (no hub, no clock): the alarm conditions, the status word of
an amplifier and the public message. Only readings and the name the admin gave (or the amplifier's own
name): never an address, a serial number or a password.

Clip and limit are normal on a loud show: they are shown live and are never an alarm or a marker.
Standby and power-off are normal too, and are not faults.
"""

from __future__ import annotations

from .parse import AmpReading

LEVEL_NONE, LEVEL_ADVISORY, LEVEL_ALERT = 0, 1, 2

STATUS_WORDS = {
    "ok": ("OK", "tick"),
    "standby": ("STANDBY", "circle"),
    "check": ("CHECK", "triangle"),
    "fault": ("FAULT", "triangle"),
    "offline": ("OFFLINE", "dash"),
    "starting": ("Starting", "circle"),
}

# channel error flag -> (level, words)
FLAG_CONDITIONS = {
    "short_circuit": (LEVEL_ALERT, "short circuit"),
    "dc_error": (LEVEL_ALERT, "DC fault"),
    "over_temperature": (LEVEL_ALERT, "over temperature"),
    "rail_overvoltage": (LEVEL_ALERT, "rail overvoltage"),
    "rail_undervoltage": (LEVEL_ALERT, "rail undervoltage"),
    "15v_overvoltage": (LEVEL_ALERT, "15 V overvoltage"),
    "15v_undervoltage": (LEVEL_ALERT, "15 V undervoltage"),
    "cross_conduct": (LEVEL_ALERT, "cross conduction"),
    "init": (LEVEL_ADVISORY, "initialisation error"),
    "hf": (LEVEL_ADVISORY, "HF error"),
    "dc_warning": (LEVEL_ADVISORY, "DC warning"),
    "high_temperature": (LEVEL_ADVISORY, "high temperature"),
    "under_impedance": (LEVEL_ADVISORY, "under impedance"),
}


def conditions(r: AmpReading) -> dict[str, tuple[int, str]]:
    """What is wrong right now, by key: (level, words). Also the alarm conditions. Nothing while in standby."""
    out: dict[str, tuple[int, str]] = {}
    if r.monitor_state == "error":
        out["monitor"] = (LEVEL_ALERT, "monitor error")
    elif r.startup_error not in (None, "ok"):
        out["startup"] = (LEVEL_ALERT, f"startup error ({r.startup_error})")
    if r.standby:
        return out
    if r.fuse_protect == "limiting":
        out["fuse"] = (LEVEL_ALERT, "fuse protect limiting")
    for ch in r.channels:
        n = ch.index
        if ch.state in ("protected", "retry", "disabled"):
            out[f"ch{n}_state"] = (LEVEL_ALERT, f"channel {n} {ch.state}")
        if ch.temperature_state == "over":
            out[f"ch{n}_temp"] = (LEVEL_ALERT, f"channel {n} over temperature")
        elif ch.temperature_state == "high":
            out[f"ch{n}_temp"] = (LEVEL_ADVISORY, f"channel {n} high temperature")
        for flag in ch.errors:
            level, words = FLAG_CONDITIONS.get(flag, (LEVEL_ADVISORY, flag.replace("_", " ")))
            key = f"ch{n}_{flag}"
            if flag in ("over_temperature", "high_temperature") and f"ch{n}_temp" in out:
                continue            # already said by the channel's temperature state
            out[key] = (level, f"channel {n} {words}")
    for fan in r.fans:
        if fan.error:
            out[f"fan{fan.index}"] = (LEVEL_ADVISORY, f"fan {fan.index} fault")
    if r.clock_locked is False or r.clock_status in ("fault", "freewheel"):
        out["clock"] = (LEVEL_ADVISORY, f"clock {r.clock_status or 'not locked'}")
    return out


def status_key(phase: str, r: AmpReading | None) -> str:
    if phase == "down":
        return "offline"
    if phase != "up" or r is None:
        return "starting"
    worst = max((lvl for lvl, _ in conditions(r).values()), default=LEVEL_NONE)
    if worst == LEVEL_ALERT:
        return "fault"
    if worst == LEVEL_ADVISORY:
        return "check"
    return "standby" if r.standby else "ok"


def amp_message(aid: str, name: str, r: AmpReading | None, phase: str, age_s: float | None) -> dict:
    key = status_key(phase, r)
    word, symbol = STATUS_WORDS[key]
    up = r is not None and phase == "up"
    return {
        "id": aid, "name": name, "status": key, "status_word": word, "status_symbol": symbol,
        "link_up": phase == "up", "last_age_s": None if age_s is None else round(age_s, 1),
        "state": r.monitor_state if r else None,
        "temperature": r.temperature if r else None, "humidity": r.humidity if r else None,
        "channels": [{"index": c.index, "state": c.state, "clip": c.clip, "limit": c.limit,
                      "fault": any(k.startswith(f"ch{c.index}_") for k in conditions(r))}
                     for c in r.channels] if up else [],
        "fans": [{"index": f.index, "error": f.error, "ratio": f.ratio} for f in r.fans] if up else [],
        "notes": [{"level": lvl, "text": text} for lvl, text in conditions(r).values()] if up else [],
    }
