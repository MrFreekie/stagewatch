"""The SNMP objects read from a UPS network card, one list per make ("profile").

Profiles: ``apc`` (APC PowerNet MIB, Smart-UPS cards such as the AP9630), ``rfc1628`` (the standard UPS
MIB most makes support) and ``eaton`` (Eaton's XUPS-MIB where it adds to the standard one, then the
standard one). All profiles fill the same normalised ``field`` names, so the card, alarms and timeline do
not care which make it is. Where a profile lists a field twice, the first answered object wins.

Nothing here is ever written: the client only issues GET requests. Every object is a scalar or a
``.1`` row (single-phase) instance, so one GET reaches it.

STATUS: written from the published MIB layouts, not yet checked against a real card. A card or firmware
that lacks an object leaves that reading empty ("no reading"). This table is the one place to fix an OID.
"""

from __future__ import annotations

from dataclasses import dataclass

GROUPS = ("identity", "status", "battery", "input", "output", "diagnostics")


@dataclass(frozen=True)
class Oid:
    name: str          # unique within a profile (the key of the raw reading)
    oid: str           # full dotted OID, instance included
    kind: str          # text, int, ticks, enum, date
    group: str
    scale: float = 1.0  # raw value * scale = the shown unit
    enum: str = ""     # key into ENUMS when kind is "enum"
    field: str = ""    # normalised name; defaults to ``name``

    def __post_init__(self):
        if not self.field:
            object.__setattr__(self, "field", self.name)


# --- enums, all mapped to the same normalised words; an unlisted number is "unknown (N)", never guessed
ENUMS: dict[str, dict[int, str]] = {
    "apc_output": {
        1: "unknown", 2: "on mains", 3: "on battery", 4: "boosting", 5: "sleeping", 6: "bypass",
        7: "off", 8: "rebooting", 9: "bypass", 10: "bypass", 11: "sleeping", 12: "trimming",
        13: "on mains", 14: "on mains", 15: "battery test", 16: "bypass", 17: "bypass", 18: "on mains",
    },
    "rfc_output": {1: "unknown", 2: "off", 3: "on mains", 4: "bypass", 5: "on battery", 6: "boosting",
                   7: "trimming"},
    "apc_battery": {1: "unknown", 2: "normal", 3: "low", 4: "fault"},
    "rfc_battery": {1: "unknown", 2: "normal", 3: "low", 4: "depleted"},
    "apc_replace": {1: "no", 2: "replace"},
    "apc_cause": {1: "none", 2: "high voltage", 3: "brownout", 4: "blackout", 5: "small sag", 6: "deep sag",
                  7: "small spike", 8: "large spike", 9: "self-test", 10: "rapid voltage change"},
    "apc_test": {1: "passed", 2: "failed", 3: "invalid test", 4: "in progress"},
    "rfc_test": {1: "passed", 2: "warning", 3: "failed", 4: "aborted", 5: "in progress", 6: "none run"},
}

_A = "1.3.6.1.4.1.318.1.1.1."
_R = "1.3.6.1.2.1.33.1."
_E = "1.3.6.1.4.1.534.1."

APC: tuple[Oid, ...] = (
    Oid("model", _A + "1.1.1.0", "text", "identity"),
    Oid("name", _A + "1.1.2.0", "text", "identity"),
    Oid("firmware", _A + "1.2.1.0", "text", "identity"),
    Oid("manufactured", _A + "1.2.2.0", "date", "identity"),
    Oid("serial", _A + "1.2.3.0", "text", "identity"),
    Oid("output_status", _A + "4.1.1.0", "enum", "status", enum="apc_output"),
    Oid("battery_status", _A + "2.1.1.0", "enum", "battery", enum="apc_battery"),
    Oid("on_battery_s", _A + "2.1.2.0", "ticks", "battery"),
    Oid("battery_replaced", _A + "2.1.3.0", "date", "battery"),
    Oid("battery_pct", _A + "2.2.1.0", "int", "battery"),
    Oid("battery_temp_c", _A + "2.2.2.0", "int", "battery"),
    Oid("runtime_s", _A + "2.2.3.0", "ticks", "battery"),
    Oid("replace_battery", _A + "2.2.4.0", "enum", "battery", enum="apc_replace"),
    Oid("battery_v", _A + "2.2.8.0", "int", "battery"),
    Oid("input_v", _A + "3.2.1.0", "int", "input"),
    Oid("input_v_max", _A + "3.2.2.0", "int", "input"),
    Oid("input_v_min", _A + "3.2.3.0", "int", "input"),
    Oid("input_hz", _A + "3.2.4.0", "int", "input"),
    Oid("transfer_cause", _A + "3.2.5.0", "enum", "input", enum="apc_cause"),
    Oid("output_v", _A + "4.2.1.0", "int", "output"),
    Oid("output_hz", _A + "4.2.2.0", "int", "output"),
    Oid("load_pct", _A + "4.2.3.0", "int", "output"),
    Oid("output_a", _A + "4.2.4.0", "int", "output"),
    Oid("test_result", _A + "7.2.3.0", "enum", "diagnostics", enum="apc_test"),
    Oid("test_date", _A + "7.2.4.0", "date", "diagnostics"),
)

RFC1628: tuple[Oid, ...] = (
    Oid("manufacturer", _R + "1.1.0", "text", "identity"),
    Oid("model", _R + "1.2.0", "text", "identity"),
    Oid("firmware", _R + "1.3.0", "text", "identity"),
    Oid("name", _R + "1.5.0", "text", "identity"),
    Oid("output_status", _R + "4.1.0", "enum", "status", enum="rfc_output"),
    Oid("battery_status", _R + "2.1.0", "enum", "battery", enum="rfc_battery"),
    Oid("on_battery_s", _R + "2.2.0", "int", "battery"),
    Oid("runtime_s", _R + "2.3.0", "int", "battery", scale=60.0),       # minutes
    Oid("battery_pct", _R + "2.4.0", "int", "battery"),
    Oid("battery_v", _R + "2.5.0", "int", "battery", scale=0.1),
    Oid("battery_temp_c", _R + "2.7.0", "int", "battery"),
    Oid("input_hz", _R + "3.3.1.2.1", "int", "input", scale=0.1),
    Oid("input_v", _R + "3.3.1.3.1", "int", "input"),
    Oid("output_hz", _R + "4.2.0", "int", "output", scale=0.1),
    Oid("output_v", _R + "4.4.1.2.1", "int", "output"),
    Oid("output_a", _R + "4.4.1.3.1", "int", "output", scale=0.1),
    Oid("output_w", _R + "4.4.1.4.1", "int", "output"),
    Oid("load_pct", _R + "4.4.1.5.1", "int", "output"),
    Oid("test_result", _R + "7.3.0", "enum", "diagnostics", enum="rfc_test"),
)

# Eaton: its own objects first (more accurate runtime, capacity and load on its cards), then the standard.
EATON: tuple[Oid, ...] = (
    Oid("runtime_x", _E + "2.1.0", "int", "battery", field="runtime_s"),          # seconds
    Oid("battery_pct_x", _E + "2.4.0", "int", "battery", field="battery_pct"),
    Oid("load_pct_x", _E + "4.1.0", "int", "output", field="load_pct"),
) + RFC1628

PROFILES: dict[str, tuple[Oid, ...]] = {"apc": APC, "rfc1628": RFC1628, "eaton": EATON}
PROFILE_LABELS = {"apc": "APC (PowerNet)", "rfc1628": "Standard UPS MIB (most makes)", "eaton": "Eaton"}


def profile(name: str) -> tuple[Oid, ...]:
    try:
        return PROFILES[name]
    except KeyError:
        raise ValueError("Unknown UPS make") from None


def fields(name: str) -> list[str]:
    seen: list[str] = []
    for o in profile(name):
        if o.field not in seen:
            seen.append(o.field)
    return seen
