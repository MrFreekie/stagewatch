"""Simulated LA12X amplifiers for ``--emulate`` and tests. Deterministic from the time passed in.

Returns the same ``parts`` dict the real client returns. Amp 0 is healthy and warms a little under load, with
clip and limit flickering (as on a loud show). Amp 1 has one channel go into protect for two minutes
(a short circuit), then recover.
"""

from __future__ import annotations

CYCLE_S = 600.0
FAULT_START, FAULT_END = 240.0, 360.0


def parts_at(t: float, n: int = 0) -> dict:
    ph = t % CYCLE_S
    fault = n == 1 and FAULT_START <= ph < FAULT_END
    outs = []
    for i in range(1, 5):
        bad = fault and i == 3
        outs.append({
            "index": i, "state": "protected" if bad else "ok",
            "temperature_state": "ok",
            "clip": {"state": int(t) % 7 == i, "count": int(t // 7)},
            "limit": {"state": int(t) % 5 == i, "count": int(t // 5)},
            "errors": {"short_circuit": bad},
        })
    return {
        "info": {"name": "LA12X (emulated)", "unit_name": f"Emulated amp {n + 1}", "firmware_version": "2.17.0.1",
                 "serial": f"EMULATED{n:04d}"},
        "monitor": {"state": "READY", "error": "ok", "temperature": 38 + (ph / CYCLE_S) * 6, "humidity": 31,
                    "fuse_protect": "ok", "output": outs},
        "fan": {"id": [{"index": 1, "error": False, "ratio": 35 + n * 5}, {"index": 2, "error": False, "ratio": 36 + n * 5}]},
        "power": {"standby": False, "status": {"smps": True}},
        "clock": {"source": {"status": "locked", "locked": True, "type": "avb"}},
    }
