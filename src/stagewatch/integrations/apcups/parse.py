"""Turn raw SNMP values into one ``UpsReading``. Pure functions, no network.

A value that is missing, the wrong type, or out of a sane range becomes ``None`` ("no reading"); nothing
is filled in or guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .oids import BY_NAME, ENUMS, OIDS

# sane limits; a value outside them is dropped rather than shown
LIMITS = {
    "battery_pct": (0, 100), "load_pct": (0, 200), "battery_temp_c": (-40, 120),
    "battery_v": (0, 600), "input_v": (0, 600), "input_v_max": (0, 600), "input_v_min": (0, 600),
    "output_v": (0, 600), "input_hz": (30, 90), "output_hz": (30, 90), "output_a": (0, 500),
    "runtime_s": (0, 10 * 365 * 86400), "on_battery_s": (0, 10 * 365 * 86400),
}
_MAX_TEXT = 80


@dataclass
class UpsReading:
    values: dict[str, object] = field(default_factory=dict)
    #: names the card did not answer (absent object), for the admin page
    missing: list[str] = field(default_factory=list)

    def get(self, name: str):
        return self.values.get(name)

    @property
    def on_battery(self) -> bool | None:
        s = self.values.get("output_status")
        return None if s is None else s in ("on battery", "battery test")


def _text(raw) -> str | None:
    if raw is None:
        return None
    s = raw.decode("latin-1", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    s = "".join(ch for ch in s if ch.isprintable()).strip()
    return s[:_MAX_TEXT] or None


def _number(raw) -> float | None:
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


def convert(name: str, raw):
    """One raw value to its shown form, or None."""
    spec = BY_NAME[name]
    if raw is None:
        return None
    if spec.kind in ("text", "date"):
        return _text(raw)
    n = _number(raw)
    if n is None:
        return None
    if spec.kind == "ticks":      # hundredths of a second
        n = n / 100.0
    elif spec.kind == "enum":
        table = ENUMS[name]
        return table.get(int(n), f"unknown ({int(n)})")
    lo, hi = LIMITS.get(name, (None, None))
    if lo is not None and not (lo <= n <= hi):
        return None
    return round(n * spec.scale, 2)


def build(raw: dict[str, object]) -> UpsReading:
    """``raw`` maps an OID name to the value the card returned (absent = not answered)."""
    out = UpsReading()
    for o in OIDS:
        if o.name not in raw:
            out.missing.append(o.name)
            continue
        v = convert(o.name, raw[o.name])
        if v is not None:
            out.values[o.name] = v
    return out
