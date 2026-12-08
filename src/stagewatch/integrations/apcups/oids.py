"""The APC PowerNet MIB objects read from a Smart-UPS network card (AP9630 and similar).

Every object is a scalar under ``1.3.6.1.4.1.318.1.1.1`` (``.0`` instance). The table is the only place
OIDs live, so a wrong or missing one is fixed here. Nothing here is ever written: the client only issues
GET requests.

STATUS: written from the published PowerNet MIB layout, not yet checked against a real card. A card or
firmware that lacks an object just leaves that reading empty ("no reading").
"""

from __future__ import annotations

from dataclasses import dataclass

BASE = "1.3.6.1.4.1.318.1.1.1"


@dataclass(frozen=True)
class Oid:
    name: str          # key used in the reading
    suffix: str        # after BASE, without the trailing .0
    kind: str          # text, int, ticks, enum, date
    group: str         # identity, status, battery, input, output, diagnostics
    scale: float = 1.0  # raw value * scale = the shown unit

    @property
    def oid(self) -> str:
        return f"{BASE}.{self.suffix}.0"


OIDS: tuple[Oid, ...] = (
    Oid("model", "1.1.1", "text", "identity"),
    Oid("name", "1.1.2", "text", "identity"),
    Oid("firmware", "1.2.1", "text", "identity"),
    Oid("manufactured", "1.2.2", "date", "identity"),
    Oid("serial", "1.2.3", "text", "identity"),
    Oid("output_status", "4.1.1", "enum", "status"),
    Oid("battery_status", "2.1.1", "enum", "battery"),
    Oid("on_battery_s", "2.1.2", "ticks", "battery"),
    Oid("battery_replaced", "2.1.3", "date", "battery"),
    Oid("battery_pct", "2.2.1", "int", "battery"),
    Oid("battery_temp_c", "2.2.2", "int", "battery"),
    Oid("runtime_s", "2.2.3", "ticks", "battery"),
    Oid("replace_battery", "2.2.4", "enum", "battery"),
    Oid("battery_v", "2.2.8", "int", "battery"),
    Oid("input_v", "3.2.1", "int", "input"),
    Oid("input_v_max", "3.2.2", "int", "input"),
    Oid("input_v_min", "3.2.3", "int", "input"),
    Oid("input_hz", "3.2.4", "int", "input"),
    Oid("transfer_cause", "3.2.5", "enum", "input"),
    Oid("output_v", "4.2.1", "int", "output"),
    Oid("output_hz", "4.2.2", "int", "output"),
    Oid("load_pct", "4.2.3", "int", "output"),
    Oid("output_a", "4.2.4", "int", "output"),
    Oid("test_result", "7.2.3", "enum", "diagnostics"),
    Oid("test_date", "7.2.4", "date", "diagnostics"),
)

BY_NAME = {o.name: o for o in OIDS}
GROUPS = ("identity", "status", "battery", "input", "output", "diagnostics")

# enum meanings; an unlisted number is reported as "unknown (N)" and never guessed
OUTPUT_STATUS = {
    1: "unknown", 2: "on mains", 3: "on battery", 4: "boosting", 5: "sleeping", 6: "software bypass",
    7: "off", 8: "rebooting", 9: "switched bypass", 10: "hardware failure bypass",
    11: "sleeping until power returns", 12: "trimming", 13: "eco mode", 14: "hot standby",
    15: "battery test", 16: "emergency static bypass", 17: "static bypass standby",
    18: "power saving mode",
}
BATTERY_STATUS = {1: "unknown", 2: "normal", 3: "low", 4: "fault"}
REPLACE_BATTERY = {1: "no", 2: "replace"}
TRANSFER_CAUSE = {
    1: "none", 2: "high voltage", 3: "brownout", 4: "blackout", 5: "small sag", 6: "deep sag",
    7: "small spike", 8: "large spike", 9: "self-test", 10: "rapid voltage change",
}
TEST_RESULT = {1: "passed", 2: "failed", 3: "invalid test", 4: "in progress"}
ENUMS = {
    "output_status": OUTPUT_STATUS, "battery_status": BATTERY_STATUS,
    "replace_battery": REPLACE_BATTERY, "transfer_cause": TRANSFER_CAUSE, "test_result": TEST_RESULT,
}
