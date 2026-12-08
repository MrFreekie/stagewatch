"""A simulated Smart-UPS for ``--emulate`` and tests: mains, a power cut, battery drain, recovery.

Deterministic from the time passed in, so tests need no clock. Returns the same raw dict the real
client returns for the ``apc`` profile (numbers are the card's own units: ticks are hundredths of a second).
"""

from __future__ import annotations

CYCLE_S = 600.0
CUT_START, CUT_END = 240.0, 360.0


def raw_at(t: float) -> dict[str, object]:
    ph = t % CYCLE_S
    cut = CUT_START <= ph < CUT_END
    drained = (ph - CUT_START) if cut else 0.0
    if not cut and ph >= CUT_END:
        pct = min(100, 70 + int((ph - CUT_END) / 8))
    elif cut:
        pct = max(0, 100 - int(drained / 3))
    else:
        pct = 100
    return {
        "model": b"Smart-UPS 1000 (emulated)", "name": b"Rack UPS", "firmware": b"UPS 15.5 (emulated)",
        "manufactured": b"01/01/2026", "serial": b"EMULATED0001",
        "output_status": 3 if cut else 2, "battery_status": 2, "on_battery_s": int(drained * 100),
        "battery_replaced": b"01/01/2026", "battery_pct": pct, "battery_temp_c": 24,
        "runtime_s": int((pct / 100) * 1800 * 100), "replace_battery": 1, "battery_v": 27,
        "input_v": 0 if cut else 230, "input_v_max": 232, "input_v_min": 0 if cut else 228,
        "input_hz": 0 if cut else 50, "transfer_cause": 4 if cut else 1,
        "output_v": 230, "output_hz": 50, "load_pct": 18, "output_a": 1,
        "test_result": 1, "test_date": b"01/02/2026",
    }
