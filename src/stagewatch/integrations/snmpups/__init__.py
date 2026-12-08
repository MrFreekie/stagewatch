"""UPS network cards (APC, Eaton, or any make with the standard UPS MIB): mains or battery, charge, runtime,
load and the input and output readings of each UPS the admin added.

Read-only. Stagewatch asks each card for readings (SNMP v1, v2c or v3, GET only) and sends it no setting or
command: it cannot switch an outlet, start a test, shut the UPS down or change any setting. Readings are
Equipment readings and never count towards the site averages. Changes (on battery, back on mains, battery
low, replace battery, a self-test, the card going away and coming back) are marked on the timeline as they
happen; nothing is filled in for a time the card was away. A card that stops answering keeps its last values,
and the device shows as missing.

STATUS: written from the published MIB layouts and never tried on a real card. Use ``--emulate`` to see a
simulated UPS go onto battery and recover.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Callable

from ...core.config import UpsDeviceConfig
from ...core.model import Device, Entity, Kind, Status, UNITS, slugify
from ...core.plugin import Integration, Manifest
from ..rme.mapping import LEVEL_ALERT, LEVEL_ADVISORY, MarkerPolicy
from . import emulate, parse
from .client import SnmpAuth, UpsError, poll, poll_auto
from .parse import UpsReading

log = logging.getLogger(__name__)

CARD_ID = "ups_units"
RETRY_MAX_S = 60.0
OVERFLOW_TEXT = "further UPS changes not marked"

MANIFEST = Manifest(
    domain="snmpups",
    name="UPS (SNMP)",
    version="0.1.0",
    description="Shows each UPS network card the admin added: mains or battery, battery charge and runtime, "
                "load, input and output volts and hertz, and the last self-test. APC, Eaton and any make with "
                "the standard UPS MIB; SNMP v1, v2c and v3. It only asks for readings and sends no setting or "
                "command, so it cannot switch an outlet, start a test or shut the UPS down. Changes are marked "
                "on the timeline live; nothing is back-filled. Equipment: never part of the site averages. "
                "Not yet tested on real kit.",
    tier="experimental",
    direction="in",
    iot_class="local_poll",
    protocols=("SNMP v1/v2c/v3",),
    entity_kinds=("voltage", "frequency", "current", "power", "temperature", "generic"),
    vendors=("APC", "Eaton"),
)

# field -> (entity suffix, name, kind, unit, decimals, scale to the shown unit)
ENTITY_SPECS = (
    ("battery_pct", "Battery charge", Kind.GENERIC, "%", 0, 1.0),
    ("runtime_s", "Runtime remaining", Kind.GENERIC, "min", 0, 1 / 60),
    ("load_pct", "Load", Kind.GENERIC, "%", 0, 1.0),
    ("input_v", "Input voltage", Kind.VOLTAGE, UNITS[Kind.VOLTAGE], 0, 1.0),
    ("input_hz", "Input frequency", Kind.FREQUENCY, UNITS[Kind.FREQUENCY], 1, 1.0),
    ("output_v", "Output voltage", Kind.VOLTAGE, UNITS[Kind.VOLTAGE], 0, 1.0),
    ("output_hz", "Output frequency", Kind.FREQUENCY, UNITS[Kind.FREQUENCY], 1, 1.0),
    ("output_a", "Output current", Kind.CURRENT, UNITS[Kind.CURRENT], 1, 1.0),
    ("output_w", "Output power", Kind.POWER, UNITS[Kind.POWER], 0, 1.0),
    ("battery_v", "Battery voltage", Kind.VOLTAGE, UNITS[Kind.VOLTAGE], 1, 1.0),
    ("battery_temp_c", "Battery temperature", Kind.TEMPERATURE, UNITS[Kind.TEMPERATURE], 0, 1.0),
)
LOW_BATTERY_PCT = 30


@dataclass
class _Unit:
    cfg: UpsDeviceConfig
    key: tuple
    task: asyncio.Task | None = None
    reading: UpsReading | None = None
    make: str = ""                       # the profile in use (auto resolves to one)
    phase: str = "starting"              # starting, up, down
    detail: str = ""
    failures: int = 0
    last_ok: float | None = None
    registered: tuple | None = None
    entities: set = field(default_factory=set)
    alarms: dict = field(default_factory=dict)
    last_notes: dict = field(default_factory=dict)
    policy: MarkerPolicy | None = None

    @property
    def device_id(self) -> str:
        return f"ups_{self.cfg.id}"

    def name(self) -> str:
        return self.cfg.name or (self.reading.get("name") if self.reading else "") or "UPS"


def auth_of(cfg: UpsDeviceConfig) -> SnmpAuth:
    return SnmpAuth(version=cfg.version, community=cfg.community, user=cfg.user,
                    auth_protocol=cfg.auth_protocol, auth_key=cfg.auth_key,
                    priv_protocol=cfg.priv_protocol, priv_key=cfg.priv_key)


def seed_emulate_ups(config) -> bool:
    """Emulate mode only (called from __main__): a fresh emulate config gets one simulated UPS. Does nothing
    once UPS units have been saved. Returns True if it changed the config."""
    if "ups_devices" in config.model_fields_set or config.ups_devices:
        return False
    config.ups_devices = [UpsDeviceConfig(id=slugify("Rack UPS"), host="192.0.2.10", name="Rack UPS",
                                          area="Rack", make="apc")]
    return True


# a poll function returns (make, raw): injectable so tests need no network
PollFn = Callable[..., "asyncio.Future"]


async def real_poll(unit_cfg: UpsDeviceConfig) -> tuple[str, dict]:
    auth = auth_of(unit_cfg)
    if unit_cfg.make == "auto":
        return await poll_auto(unit_cfg.host, auth, port=unit_cfg.port)
    return unit_cfg.make, await poll(unit_cfg.host, auth, make=unit_cfg.make, port=unit_cfg.port)


class SnmpUpsIntegration(Integration):
    manifest = MANIFEST

    def __init__(self, hub, emulate: bool = False, poll_fn=None,
                 clock: Callable[[], float] = time.monotonic, sleep=asyncio.sleep) -> None:
        super().__init__(hub, emulate)
        self._poll_fn = poll_fn
        self._clock, self._sleep = clock, sleep
        self._units: dict[str, _Unit] = {}
        self._lock = asyncio.Lock()
        self._stopped = True
        self._dirty = False
        self._apply_task: asyncio.Task | None = None
        self._t0 = clock()
        hub.bus.subscribe("config", self._on_config)

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._stopped = False
        await self.apply()

    async def stop(self) -> None:
        self._stopped = True
        tasks = [self._apply_task] + [u.task for u in self._units.values()]
        for t in tasks:
            if t:
                t.cancel()
        await asyncio.gather(*[t for t in tasks if t], return_exceptions=True)
        self._apply_task = None
        for u in self._units.values():
            u.task = None

    def _on_config(self, _topic: str, _payload) -> None:
        if self._stopped:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._dirty = True
        if self._apply_task is None or self._apply_task.done():
            self._apply_task = loop.create_task(self._apply_loop(), name="snmpups-apply")

    async def _apply_loop(self) -> None:
        while self._dirty and not self._stopped:
            self._dirty = False
            await self.apply()

    async def apply(self) -> None:
        """Make the running pollers match the saved list. Safe to call any time; never raises."""
        async with self._lock:
            try:
                await self._reconcile()
            except Exception:  # noqa: BLE001 - the UPS card must never stop the hub
                log.exception("Could not start or stop the UPS pollers")

    async def _reconcile(self) -> None:
        wanted = {c.id: c for c in self.hub.config.ups_devices}
        for uid in [u for u in self._units if u not in wanted]:
            unit = self._units.pop(uid)
            await self._cancel(unit)
            self._clear_alarms(unit)
            self.hub.remove_device(unit.device_id)       # its history stays
        for uid, cfg in wanted.items():
            key = (self.emulate, cfg.model_dump_json())
            unit = self._units.get(uid)
            if unit is None:
                unit = self._units[uid] = _Unit(cfg, key)
                unit.policy = MarkerPolicy(lambda text, hidden, u=unit: self._marker(text, hidden), self._clock,
                                           lambda u=unit: f"UPS {u.name()}: {OVERFLOW_TEXT}")
            elif unit.key != key:
                await self._cancel(unit)
                unit.cfg, unit.key = cfg, key
                unit.failures, unit.phase = 0, "starting"
            else:
                continue
            self._register_device(unit)
            unit.task = asyncio.create_task(self._run(unit), name=f"snmpups-{uid}")

    async def _cancel(self, unit: _Unit) -> None:
        t, unit.task = unit.task, None
        if t:
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)

    # ---------------------------------------------------------------- polling
    async def _fetch(self, unit: _Unit) -> tuple[str, dict]:
        if self.emulate:
            return "apc", emulate.raw_at(self._clock() - self._t0)
        fn = self._poll_fn or real_poll
        return await fn(unit.cfg)

    async def _run(self, unit: _Unit) -> None:
        try:
            while not self._stopped:
                try:
                    make, raw = await self._fetch(unit)
                except UpsError as e:
                    self._on_failure(unit, str(e))
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - one UPS must not stop the others
                    log.exception("UPS poll failed")
                    self._on_failure(unit, "Could not read the UPS card")
                else:
                    self._on_reading(unit, make, parse.build(raw, make))
                wait = unit.cfg.poll_s if unit.failures == 0 else min(RETRY_MAX_S, unit.cfg.poll_s * 2 ** min(unit.failures, 4))
                await self._sleep(wait)
        except asyncio.CancelledError:
            pass

    # --------------------------------------------------------------- hub side
    def _marker(self, text: str, hidden: bool) -> None:
        try:
            marker = self.hub.add_marker(text, "ups")
            if hidden:
                self.hub.update_marker(marker.id, hidden=True, current_show_only=False)
        except Exception:  # noqa: BLE001 - a marker must never stop the readings
            log.exception("Could not add a UPS marker")

    def _emit(self, unit: _Unit, key: str, text: str, restore: bool = False) -> None:
        if unit.policy is not None:
            unit.policy.emit(key, f"UPS {unit.name()}: {text}", False, restore)

    def _register_device(self, unit: _Unit) -> None:
        r = unit.reading
        model = (r.get("model") if r else "") or ("Simulated UPS" if self.emulate else "")
        shown = (unit.name(), model, unit.cfg.area)
        if unit.registered == shown and unit.device_id in self.hub.devices:
            return
        self.hub.register_device(Device(
            unit.device_id, shown[0], "snmpups", "Stagewatch" if self.emulate else "UPS", model,
            area=unit.cfg.area, status=Status.INITIALIZING, status_detail="Connecting",
            category="service", role="equipment"), area_authoritative=True)
        unit.registered = shown

    def _on_failure(self, unit: _Unit, detail: str) -> None:
        unit.failures += 1
        was_up = unit.phase == "up"
        unit.phase, unit.detail = "down", detail
        self._clear_alarms(unit)
        if was_up:
            self._emit(unit, "link", "went offline")
        self.hub.set_device_status(unit.device_id, Status.MISSING, detail, silent_alarm=True)

    def _on_reading(self, unit: _Unit, make: str, reading: UpsReading) -> None:
        was_down = unit.phase == "down" and unit.last_ok is not None
        unit.make, unit.reading, unit.failures = make, reading, 0
        unit.phase, unit.detail, unit.last_ok = "up", "", self._clock()
        self._register_device(unit)
        if was_down:
            self._emit(unit, "link", "back online", restore=True)
        for suffix, name, kind, unit_text, decimals, scale in ENTITY_SPECS:
            value = reading.get(suffix)
            if value is None:
                continue
            eid = f"{unit.device_id}.{suffix}"
            if suffix not in unit.entities:
                self.hub.register_entity(Entity(eid, unit.device_id, name, kind, unit_text, decimals,
                                                locked_equipment=True))
                unit.entities.add(suffix)
            self.hub.update_state(eid, value * scale)
        self._notes(unit, reading)
        wanted = self._conditions(reading)
        self._set_alarms(unit, wanted)
        bad = [t for _, t in wanted.values()]
        if bad:
            self.hub.set_device_status(unit.device_id, Status.COMPROMISED, bad[0], silent_alarm=True)
        else:
            self.hub.set_device_status(unit.device_id, Status.OK, "Receiving readings", silent_alarm=True)

    def _notes(self, unit: _Unit, r: UpsReading) -> None:
        """Timeline markers for what changed since the last reading (never for the first one)."""
        prev = unit.last_notes
        now = {"on_battery": r.on_battery, "battery": r.get("battery_status"),
               "replace": r.get("replace_battery"), "test": r.get("test_result")}
        if prev:
            if now["on_battery"] is True and prev.get("on_battery") is False:
                self._emit(unit, "power", "on battery" + (f" ({r.get('transfer_cause')})" if r.get("transfer_cause") not in (None, "none") else ""))
            elif now["on_battery"] is False and prev.get("on_battery") is True:
                self._emit(unit, "power", "back on mains", restore=True)
            if now["battery"] != prev.get("battery") and now["battery"] in ("low", "fault", "depleted"):
                self._emit(unit, "battery", f"battery {now['battery']}")
            if now["replace"] != prev.get("replace") and now["replace"] == "replace":
                self._emit(unit, "replace", "battery needs replacing")
            if now["test"] != prev.get("test") and now["test"] in ("passed", "failed", "warning"):
                self._emit(unit, "test", f"self-test {now['test']}")
        unit.last_notes = now

    @staticmethod
    def _conditions(r: UpsReading) -> dict:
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
        if r.get("output_status") in ("bypass", "off"):
            out["output"] = (LEVEL_ADVISORY, f"output {r.get('output_status')}")
        return out

    def _clear_alarms(self, unit: _Unit) -> None:
        self._set_alarms(unit, {})

    def _set_alarms(self, unit: _Unit, wanted: dict) -> None:
        """Make the unit's alarm conditions match ``wanted``. Every notice is silent."""
        changes, name, now = [], unit.name(), time.time()
        for key in set(wanted) | set(unit.alarms):
            want = (wanted[key][0], f"{name}: {wanted[key][1]}") if key in wanted else None
            if unit.alarms.get(key) == want:
                continue
            aid = f"snmpups:{unit.cfg.id}:{key}"
            if want is None:
                change = self.hub.alarms.set_condition(aid, False, 0, "", now)
                unit.alarms.pop(key, None)
            else:
                change = self.hub.alarms.set_condition(aid, True, want[0], want[1], now, silent=True)
                unit.alarms[key] = want
            if change:
                changes.append(change)
        if changes:
            self.hub._alarm_changed(changes)

    # ---------------------------------------------------------------- admin
    def info(self) -> dict:
        d = super().info()
        d["units"] = [{"id": u.cfg.id, "name": u.name(), "make": u.make or u.cfg.make, "phase": u.phase,
                       "detail": u.detail, "missing": list(u.reading.missing) if u.reading else []}
                      for u in self._units.values()]
        return d
