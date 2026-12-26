"""What the UPS card shows, as plain data (no hub, no clock): the status word of a unit and the public
message. Only readings and the name the admin gave (or the card's own name): never an address, a serial
number, a community string or a key.
"""

from __future__ import annotations

from .parse import UNCERTAIN_OUTPUT, UpsReading

LEVEL_NONE, LEVEL_ADVISORY, LEVEL_ALERT = 0, 1, 2
LOW_BATTERY_PCT = 30

# status key -> (word, symbol name); the symbol and the word always go with colour
STATUS_WORDS = {
    "ok": ("OK", "tick"),
    "check": ("CHECK", "triangle"),
    "battery": ("ON BATTERY", "triangle"),
    "offline": ("OFFLINE", "dash"),
    "starting": ("Starting", "circle"),
}


def conditions(r: UpsReading) -> dict[str, tuple[int, str]]:
    """What is wrong right now, by key: (level, words). Also the alarm conditions."""
    out: dict[str, tuple[int, str]] = {}
    if r.on_battery:
        out["battery"] = (LEVEL_ALERT, "on battery")
    pct = r.get("battery_pct")
    if pct is not None and pct <= LOW_BATTERY_PCT and r.on_battery:
        out["charge"] = (LEVEL_ALERT, f"battery at {int(pct)}%")
    if r.get("battery_status") in ("low", "fault", "depleted"):
        out["battery_status"] = (LEVEL_ALERT, f"battery {r.get('battery_status')}")
    if r.get("replace_battery") == "replace":
        out["replace"] = (LEVEL_ADVISORY, "battery needs replacing")
    out_status = r.get("output_status")
    if out_status is None:
        out["output"] = (LEVEL_ADVISORY, "output state not reported")
    elif out_status in ("bypass", "off") or out_status in UNCERTAIN_OUTPUT or out_status.startswith("unknown"):
        out["output"] = (LEVEL_ADVISORY, f"output {out_status}")
    if r.get("test_result") in ("failed", "warning"):
        out["test"] = (LEVEL_ADVISORY, f"last self-test {r.get('test_result')}")
    return out


def status_key(phase: str, r: UpsReading | None) -> str:
    if phase == "down":
        return "offline"
    if phase != "up" or r is None:
        return "starting"
    if r.on_battery:
        return "battery"
    return "check" if conditions(r) else "ok"


def unit_message(uid: str, name: str, r: UpsReading | None, phase: str, age_s: float | None) -> dict:
    key = status_key(phase, r)
    word, symbol = STATUS_WORDS[key]
    g = (lambda k: r.get(k)) if r is not None else (lambda k: None)
    runtime = g("runtime_s")
    return {
        "id": uid, "name": name, "model": g("model") or "",
        "status": key, "status_word": word, "status_symbol": symbol,
        "link_up": phase == "up", "last_age_s": None if age_s is None else round(age_s, 1),
        "on_battery": None if r is None else r.on_battery,
        "output": g("output_status"), "cause": g("transfer_cause"),
        "battery_pct": g("battery_pct"), "battery_status": g("battery_status"),
        "runtime_min": None if runtime is None else round(runtime / 60.0, 1),
        "load_pct": g("load_pct"), "battery_temp_c": g("battery_temp_c"),
        "input_v": g("input_v"), "input_hz": g("input_hz"),
        "output_v": g("output_v"), "output_hz": g("output_hz"), "output_a": g("output_a"), "output_w": g("output_w"),
        "replace": g("replace_battery") == "replace", "test": g("test_result"),
        "notes": [{"level": lvl, "text": text} for lvl, text in conditions(r).values()] if r is not None and phase == "up" else [],
    }
