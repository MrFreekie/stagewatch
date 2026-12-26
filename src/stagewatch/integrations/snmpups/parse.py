"""Turn raw SNMP values into one ``UpsReading``. Pure functions, no network.

A value that is missing, the wrong type, or out of a sane range becomes ``None`` ("no reading"); nothing
is filled in or guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .oids import ENUMS, Oid, fields, profile

# sane limits on the shown value; outside them it is dropped rather than shown
LIMITS = {
    "battery_pct": (0, 100), "load_pct": (0, 200), "battery_temp_c": (-40, 120),
    "battery_v": (0, 600), "input_v": (0, 600), "input_v_max": (0, 600), "input_v_min": (0, 600),
    "output_v": (0, 600), "input_hz": (30, 90), "output_hz": (30, 90), "output_a": (0, 500),
    "output_w": (0, 100000),
    "runtime_s": (0, 10 * 365 * 86400), "on_battery_s": (0, 10 * 365 * 86400),
}
_MAX_TEXT = 80
#: output states that do not say whether the load is on mains or battery
UNCERTAIN_OUTPUT = ("unknown", "sleeping", "rebooting")


@dataclass
class UpsReading:
    values: dict[str, object] = field(default_factory=dict)
    #: normalised fields the card did not answer, for the admin page
    missing: list[str] = field(default_factory=list)

    def get(self, name: str):
        return self.values.get(name)

    @property
    def usable(self) -> bool:
        """True when the card gave the output state or the battery charge. Anything less is not a UPS reading."""
        return self.values.get("output_status") is not None or self.values.get("battery_pct") is not None

    @property
    def on_battery(self) -> bool | None:
        """None when the output state is missing or one that says nothing about the supply (never "on mains")."""
        s = self.values.get("output_status")
        if s is None or s in UNCERTAIN_OUTPUT or s.startswith("unknown"):
            return None
        return s in ("on battery", "battery test")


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


def convert(spec: Oid, raw):
    """One raw value to its shown form, or None."""
    if raw is None:
        return None
    if spec.kind in ("text", "date"):
        return _text(raw)
    n = _number(raw)
    if n is None:
        return None
    if spec.kind == "enum":
        return ENUMS[spec.enum].get(int(n), f"unknown ({int(n)})")
    if spec.kind == "ticks":      # hundredths of a second
        n = n / 100.0
    n = round(n * spec.scale, 2)
    lo, hi = LIMITS.get(spec.field, (None, None))
    if lo is not None and not (lo <= n <= hi):
        return None
    return n


def build(raw: dict[str, object], make: str = "apc") -> UpsReading:
    """``raw`` maps an OID name of ``make``'s profile to the value the card returned (absent = no answer).
    The first object of a field that gives a usable value wins."""
    out = UpsReading()
    for o in profile(make):
        if o.field in out.values or o.name not in raw:
            continue
        v = convert(o, raw[o.name])
        if v is not None:
            out.values[o.field] = v
    out.missing = [f for f in fields(make) if f not in out.values]
    return out
