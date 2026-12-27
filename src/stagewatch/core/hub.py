"""The hub: registry of devices/entities, state flow, derived site values,
alarms, markers, and the event bus everything else listens to."""

from __future__ import annotations

import asyncio
import logging
import math
import shutil
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from .. import __version__, acoustics
from ..boottime import system_boot_time
from . import loopguard, sitetime
from .loopguard import LoopWatchdog
from .alarms import AlarmChange, AlarmEngine
from .statustext import alarm_detail, safe_status_detail
from .barometer import BarometerService
from .bus import EventBus
from .calibration import calibration_for as _calibration_for
from .config import (ACCURACY_MAX, ACCURACY_MIN, ROLE_ENVIRONMENT, ROLE_EQUIPMENT, ROLES, Calibration, ConfigStore,
                     EntitySettings)
from .derived import OUTLIER_LIMITS, AvgInput, AvgResult, Ema, average
from .sunwatch import SunWatch, is_daytime
from .model import ENV_KINDS, UNITS, Device, Entity, Kind, Marker, Status
from .plugin import Integration
from .recorder import REASON_POWER_OR_RESTART, open_recorder
from .spl_limits import SplLimit, SplLimitService, SplLimitSet
from .spl_limits import dump_set as dump_spl_set
from .spl_limits import set_errors as spl_set_errors
from .actions import ActionService
from .advice import AdviceService
from .schedule import DemoDoesNotFit, ScheduleMarkers, ScheduleService
from .ontimerundown import OntimeRundownService
from .ontimetimer import OntimeTimerService
from .wallclock import WallClockService
from .netcheck import NetCheck

log = logging.getLogger(__name__)

SITE_DEVICE_ID = "site"
SITE_ENTITIES = {
    "site.temperature": ("Temperature", Kind.TEMPERATURE, 1),
    "site.humidity": ("Humidity", Kind.HUMIDITY, 0),
    "site.pressure": ("Pressure", Kind.PRESSURE, 0),
    "site.speed_of_sound": ("Speed of sound", Kind.SPEED_OF_SOUND, 2),
    "site.dew_point": ("Dew point", Kind.DEW_POINT, 1),
}
DEVICE_OFFLINE_LEVEL = 1
LOW_DISK_BYTES = 500 * 1024 * 1024   # below this much free space the history is about to stop being saved
DISK_CHECK_S = 300.0
HISTORY_FAIL_NOTICE_S = 60.0   # saving has failed this long: say so, whatever the free disk space shows
CLOCK_STEP_MIN_S = 5.0   # wall clock versus monotonic timer: more than this apart in one second is a step
EXIT_APPLY = 75  # updater_common.EXIT_APPLY: the launcher applies a pending update/rollback


def time_doc(site, now: float | None = None) -> dict:
    """The site's time settings at ``now``, stored with each hub run (reports for past days
    must show the zone that was in use on the day)."""
    now = time.time() if now is None else now
    try:
        utc_offset_s = sitetime.utc_offset_s(now, site)
    except Exception:  # noqa: BLE001 - never stop the hub over a time zone
        utc_offset_s = 0
    return {"tz": site.timezone, "utc_offset_s": utc_offset_s, "day_rollover": site.day_rollover}


def duration_text(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "less than a minute"
    if minutes < 120:
        return f"about {minutes} min"
    hours = round(seconds / 3600)
    return f"about {hours} h" if hours < 48 else f"about {round(seconds / 86400)} days"


def down_text(seconds: float) -> str:
    return f"down {duration_text(seconds)}"


class Hub:
    def __init__(self, data_dir: Path, emulate: bool = False,
                 boot_time_fn: Callable[[], float | None] = system_boot_time) -> None:
        self.data_dir = data_dir
        self.emulate = emulate
        self._disk_free = lambda path: shutil.disk_usage(path).free   # a test replaces this
        self._disk_checked = 0.0
        self._clock_ref: tuple[float, float] | None = None
        self._clock_step_expected_until = 0.0
        self.addons: list = []          # installed add-ons (core/addons.py), set by load_all at start-up
        self.bus = EventBus()
        self.store = ConfigStore(data_dir / "config.yaml")
        self.config = self.store.load()
        self.recorder = open_recorder(data_dir / "stagewatch.sqlite3")
        unclean = self.recorder.begin_run(__version__, time_doc(self.config.site))
        self.alarms = AlarmEngine()
        self.schedule = ScheduleService(self)
        self.schedule_markers = ScheduleMarkers(self)
        self.actions = ActionService(self)  # OSC actions: off (not armed) after every start
        self.spl_limits = SplLimitService(self)  # sound level limits beside Smaart's values (0.4.0)
        self.baro = BarometerService(self)  # 3-hour tendency from one averaged sample a minute
        self.advice = AdviceService(self)  # alignment drift and HF air loss (advisory, read only)
        self.netcheck = NetCheck(self)  # occasional "is there internet?" for the header icon (info only)
        self.wall_clock = WallClockService(self)  # runs a clock source only while a dashboard has the card
        self.ontime_timer = OntimeTimerService(self)  # holds the shared Ontime source while a dashboard has its card
        self.ontime_rundown = OntimeRundownService(self)  # likewise for the rundown card (same shared source)
        # Active alarm id -> the marker it added, hidden again if the alarm is acknowledged.
        self._alarm_markers: dict[str, int] = {}
        self._site_before = None  # the site settings just replaced (set_site), for the rebase
        self.devices: dict[str, Device] = {}
        self.entities: dict[str, Entity] = {}
        self.integrations: dict[str, Integration] = {}
        self.site_meta: dict = {"sensors": {}, "pressure_source": "altitude",
                                "c_out_of_range": False, "c_out_of_range_bounds": []}
        self._baro_block: dict = {"state": "stale"}
        self._emas: dict[str, Ema] = {}
        self.sun = SunWatch()
        self._sun_flagged: list[str] = []
        self._sun_out: set[str] = set()   # flagged sensors kept out of the temperature average now
        self._tick_logged: dict[str, float] = {}   # when each failing tick step was last logged (once a minute)
        self._ema_sigs: dict[str, tuple] = {}
        self.average_info: dict[str, dict] = {}   # admin only (see _average_info)
        self._tasks: list[asyncio.Task] = []
        self._watchdog: LoopWatchdog | None = None
        # Set by the updater: process exit code (75 = launcher applies a pending update) and the
        # callback __main__ installs to stop uvicorn gracefully.
        self.exit_code = 0
        self.stop_reason = "update"  # what exit code 75 means this time: "update" or "rollback"
        self.request_shutdown = None
        self.bus.subscribe("device", lambda _topic, device: self._device_meta(device))
        self._register_site_device()
        self.check_disk(force=True)
        if self.recorder.check_skipped:
            change = self.alarms.set_condition(
                "hub:history_not_checked", True, DEVICE_OFFLINE_LEVEL,
                "The history file was not checked at start-up because it is very large and the last run did "
                "not stop cleanly. If charts or reports look wrong, back up the data folder and ask for help",
                time.time(), silent=True)
            if change:
                self._alarm_changed([change])
        if self.recorder.quarantined_as:
            # Say so where the crew will see it: the log, the timeline, the show report and a notice.
            text = ("The history database was damaged, so it was set aside as "
                    f"{self.recorder.quarantined_as} and a new one was started. Earlier history is not shown")
            self.add_marker(text, "hub")   # the alarm below is what writes the log entry
            change = self.alarms.set_condition("hub:database_set_aside", True, DEVICE_OFFLINE_LEVEL, text,
                                               time.time(), silent=True)
            if change:
                self._alarm_changed([change])
        if unclean is not None:
            try:
                boot = boot_time_fn()
            except Exception:  # noqa: BLE001 - an unreadable boot time just means "unknown"
                boot = None
            if boot is not None and boot > unclean["last_seen"]:
                # The computer started after Stagewatch was last seen: a restart or power loss,
                # not a Stagewatch fault. A quiet marker only; no alarm-log entry.
                text = (f"Stagewatch was off for {duration_text(unclean['down_s'])} "
                        "(the computer restarted or lost power)")
                log.info("%s", text)
                self.recorder.set_run_stop_reason(unclean["id"], REASON_POWER_OR_RESTART)
                self.add_marker(text, "hub")
            else:
                text = f"Stagewatch restarted after an unexpected stop ({down_text(unclean['down_s'])})"
                log.warning("%s; the previous run did not stop cleanly", text)
                self.recorder.log_alarm("hub", "unclean_stop", 0, text)
                self.add_marker(text, "hub")
        elif getattr(self.recorder, "previous_clean_stop", None):
            # Stopped cleanly, then the computer started again after that: a planned restart or
            # shutdown (Linux stops the service properly on the way down; Windows usually doesn't,
            # which is the unclean path above). Same quiet marker, so history gaps are explained
            # the same way on both.
            prev = self.recorder.previous_clean_stop
            try:
                boot = boot_time_fn()
            except Exception:  # noqa: BLE001 - an unreadable boot time just means "unknown"
                boot = None
            if prev["reason"] == "stop" and boot is not None and boot > prev["stopped"]:
                text = (f"Stagewatch was off for {duration_text(prev['down_s'])} "
                        "(the computer was restarted or shut down)")
                log.info("%s", text)
                self.add_marker(text, "hub")

    # ------------------------------------------------------------ lifecycle
    def _addon_snapshots(self) -> dict:
        out = {}
        for a in self.addons:
            data = a.api.snapshot() if not a.error else None
            if data is not None:
                out[a.name] = data
        return out

    def add_integration(self, integration: Integration) -> None:
        self.integrations[integration.manifest.domain] = integration

    def _remove_half_loaded_days(self) -> None:
        """A history-file load that was cut off (power loss, kill) leaves a half-written day under a
        temporary name. It is hidden from the lists; this removes it in the background, in small steps."""
        import sqlite3
        import threading
        from . import history_files
        try:
            db = sqlite3.connect(str(self.recorder.path), timeout=5.0)
            try:
                ids = history_files.leftover_show_ids(db)
            finally:
                db.close()
        except sqlite3.Error:
            return
        if not ids:
            return
        log.warning("Removing %d half-loaded history day(s) left by an interrupted load", len(ids))

        def work() -> None:
            try:
                history_files.discard_leftovers(self.recorder.path, ids)
            except Exception:  # noqa: BLE001 - tried again at the next start, or by the next load
                log.exception("Could not remove a half-loaded history day")
        threading.Thread(target=work, name="history-leftovers", daemon=True).start()

    async def start(self) -> None:
        if self.emulate:
            self._emulate_demo_day()
            self.baro.start_demo("front", time.time())
            self.advice.start_demo()
        else:
            try:
                self.baro.seed(time.time())
            except Exception:  # noqa: BLE001 - no history just means the barometer collects afresh
                log.exception("Could not read the pressure history for the barometer")
        self._remove_half_loaded_days()
        self.check_schedule_markers()  # moments that passed while Stagewatch was off are recorded as missed (no marker)
        self.check_actions()  # actions already due are logged as missed: never sent late
        for integration in self.integrations.values():
            try:
                await integration.start()
            except Exception:
                log.exception("Integration %s failed to start", integration.manifest.domain)
        await self.wall_clock.start()
        await self.netcheck.start()
        await self.ontime_timer.start()
        await self.ontime_rundown.start()
        self._watchdog = LoopWatchdog()
        self._watchdog.start()
        self._tasks = [
            asyncio.create_task(self._periodic(1.0, self.tick), name="hub-tick"),
            asyncio.create_task(self._periodic(2.0, self.recorder.flush), name="hub-flush"),
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._watchdog is not None:
            await self._watchdog.stop()
        await self.advice.stop()
        await self.ontime_rundown.stop()
        await self.ontime_timer.stop()
        await self.netcheck.stop()
        await self.wall_clock.stop()
        for integration in self.integrations.values():
            try:
                await integration.stop()
            except Exception:
                log.exception("Integration %s failed to stop", integration.manifest.domain)
        self.recorder.close(self.stop_reason if self.exit_code == EXIT_APPLY else "stop")

    @staticmethod
    async def _periodic(interval: float, fn) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                with loopguard.timed(f"hub task {getattr(fn, '__name__', 'periodic')}"):
                    fn()
            except Exception:
                log.exception("Periodic task %s failed", getattr(fn, "__name__", fn))

    # ------------------------------------------------------------ site time
    def site_time(self, now: float | None = None) -> dict:
        """The public ``time`` block: {timezone, utc_offset_s, day_rollover}."""
        now = time.time() if now is None else now
        try:
            return sitetime.time_block(self.config.site, now)
        except Exception:  # noqa: BLE001 - never break the snapshot over a time zone
            log.exception("Site time block failed")
            return {"timezone": "", "utc_offset_s": 0, "day_rollover": "06:00"}

    def schedule_warn(self) -> dict:
        """The public schedule warning steps: {minutes, flash}. Visual settings only."""
        site = self.config.site
        return {"minutes": list(site.schedule_warn_minutes), "flash_minutes": list(site.schedule_warn_flash_minutes)}

    def set_site(self, site) -> None:
        """Replace the site settings (the caller saves). A time-zone change re-bases the current
        show's schedule (``site_time_changed``); a day-rollover change that moves the current
        show to another day re-bases it too (``show_day_changed``)."""
        old = self.config.site
        old_day = self.show_info()["day"]
        self.config.site = site
        self._site_before = old
        try:
            if site.timezone != old.timezone:
                self.site_time_changed(old.timezone, site.timezone)
            else:
                new_day = self.show_info()["day"]
                if new_day != old_day:
                    self.show_day_changed(old_day, new_day)
        finally:
            self._site_before = None

    def site_time_changed(self, old_timezone: str, new_timezone: str) -> None:
        """Hook: the site's time zone changed (``config.site`` already holds the new one). The
        current show's schedule is re-based to keep its local HH:MM and its place relative to the
        show day (plan §2.1). Never raises: a failed re-base is logged and the items stay put."""
        new_site = self.config.site
        old_site = self._site_before
        if old_site is None or old_site.timezone != old_timezone:
            old_site = new_site.model_copy(update={"timezone": old_timezone})
        try:
            show = self.recorder.current_show()
            old_day = sitetime.show_day(show["started"], old_site, show.get("day")).isoformat()
            self.schedule.rebase(old_site, old_day, new_site, self.show_info()["day"])
        except Exception:  # noqa: BLE001 - never fail a settings save over the schedule
            log.exception("Could not re-base the schedule after a time zone change")
        return None

    def save_config(self) -> None:
        self.store.config = self.config
        self.store.save()
        self.bus.publish("config", None)

    # ------------------------------------------------------------- registry
    def _register_site_device(self) -> None:
        self.register_device(Device(
            SITE_DEVICE_ID, "Site average", "stagewatch", "Stagewatch", "Derived",
            status=Status.OK))
        for entity_id, (name, kind, decimals) in SITE_ENTITIES.items():
            self.register_entity(Entity(entity_id, SITE_DEVICE_ID, name, kind,
                                        UNITS.get(kind, ""), decimals, derived=True))

    def _entity_meta(self, entity: Entity) -> None:
        """Describe the entity in the history (written only when something changed)."""
        device = self.devices.get(entity.device_id)
        try:
            self.recorder.upsert_entity_meta(
                entity.id, entity.device_id, entity.kind.value, entity.unit, entity.name,
                device.name if device else "", device.area if device else "",
                {"decimals": entity.decimals, "category": getattr(device, "category", "sensor"),
                 **({"labels": entity.labels} if entity.labels else {})})
        except Exception:  # noqa: BLE001 - descriptive data must never break registration
            log.exception("Could not record the description of %s", entity.id)

    def _device_meta(self, device: Device) -> None:
        for entity in list(self.entities.values()):
            if entity.device_id == device.id:
                self._entity_meta(entity)

    def register_device(self, device: Device, area_authoritative: bool = False) -> Device:
        """Add a device or update the one with this id. A blank area keeps the one already set, unless the
        caller owns the area (``area_authoritative``: the admin's own setting, where blank means none)."""
        existing = self.devices.get(device.id)
        if existing:
            existing.name, existing.manufacturer, existing.model = (
                device.name or existing.name, device.manufacturer, device.model)
            if device.area or area_authoritative:
                existing.area = device.area
            existing.role = device.role
            existing.sleep_minutes = device.sleep_minutes
            existing.stale_limit_s = device.stale_limit_s
            existing.hw_id = device.hw_id  # as reported now; "" when the board gave no MAC
            device = existing
        else:
            self.devices[device.id] = device
        self.bus.publish("device", device)
        return device

    def remove_device(self, device_id: str) -> None:
        self.devices.pop(device_id, None)
        for entity_id in [e.id for e in self.entities.values() if e.device_id == device_id]:
            del self.entities[entity_id]
        change = self.alarms.set_condition(f"device:{device_id}", False, 0, "", time.time())
        if change:
            self._alarm_changed([change])
        self.bus.publish("device_removed", device_id)

    def set_device_status(self, device_id: str, status: Status, detail: str = "",
                          silent_alarm: bool = False) -> None:
        device = self.devices.get(device_id)
        detail = safe_status_detail(detail)   # public text: never a raw exception, address or host
        if device is None or (device.status == status and device.status_detail == detail):
            return
        device.status, device.status_detail = status, detail
        device.sleep_shown = device.is_sleeping(time.time())
        self.bus.publish("device", device)
        self._sync_offline_alarm(device, silent_alarm)
        if device.sleep_minutes > 0:
            self._republish_device_entities(device_id)   # "sleeping" appears or goes with the status

    def _sync_offline_alarm(self, device: Device, silent: bool = False) -> None:
        """Raise or clear the node-offline alarm. A node set to sleep between readings is not
        offline while it is sleeping (inside its limit); once the limit passes it is, as for any node."""
        now = time.time()
        offline = device.status in (Status.MISSING, Status.FAULT) and not device.is_sleeping(now)
        detail = device.status_detail
        change = self.alarms.set_condition(
            f"device:{device.id}", offline, DEVICE_OFFLINE_LEVEL,
            f"{device.name}: {device.status.value}{' (' + alarm_detail(detail) + ')' if detail else ''}", now,
            silent=silent, status=device.status.value)
        if change:
            self._alarm_changed([change])

    def set_node_sleep(self, device_id: str, minutes: int) -> None:
        """Set a node's "sleeps between readings" interval in minutes (0 = off) and tell every open
        screen at once. Changes only how long its readings count as current."""
        device = self.devices.get(device_id)
        if device is None or minutes < 0:
            return
        device.sleep_minutes = minutes
        device.sleep_shown = device.is_sleeping(time.time())
        self.bus.publish("device", device)
        self._republish_device_entities(device_id)
        self._sync_offline_alarm(device)

    def _check_sleepers(self, now: float) -> None:
        """Once a second: a sleeping node that has outlasted its limit turns stale and offline
        without any event arriving, so look for the moment it changes."""
        for device in list(self.devices.values()):
            if device.sleep_minutes <= 0:
                continue
            sleeping = device.is_sleeping(now)
            if sleeping != device.sleep_shown:
                device.sleep_shown = sleeping
                self.bus.publish("device", device)
                self._republish_device_entities(device.id)
            self._sync_offline_alarm(device)

    def set_device_input_name(self, device_id: str, name: str) -> None:
        """Set the (already cleaned) input name a measurement source reports; tells clients on change."""
        device = self.devices.get(device_id)
        if device is None or device.input_name == name:
            return
        device.input_name = name
        self.bus.publish("device", device)

    def set_device_public(self, device_id: str, fields: dict) -> None:
        """Set a device's extra public fields (already cleaned); tells clients on change."""
        device = self.devices.get(device_id)
        if device is None or device.public == fields:
            return
        device.public = dict(fields)
        self.bus.publish("device", device)

    def remove_entity(self, entity_id: str) -> None:
        """Forget an entity (emulate scenarios that take a sensor away). Its history stays."""
        self.entities.pop(entity_id, None)

    def register_entity(self, entity: Entity) -> Entity:
        existing = self.entities.get(entity.id)
        if existing:
            existing.name, existing.kind, existing.unit, existing.decimals = (
                entity.name, entity.kind, entity.unit, entity.decimals)
            existing.hw_key = entity.hw_key
            existing.labels = dict(entity.labels)
            existing.location = entity.location
            existing.locked_equipment = entity.locked_equipment
            existing.average_default = entity.average_default
            entity = existing
        else:
            self.entities[entity.id] = entity
        self._entity_meta(entity)
        self.bus.publish("entity", entity)
        return entity

    # ---------------------------------------------------------------- state
    def update_state(self, entity_id: str, raw_value: float | None,
                     ts: float | None = None) -> None:
        entity = self.entities.get(entity_id)
        if entity is None:
            return
        ts = ts if ts is not None else time.time()
        # Anything that is not a finite number is "not available", never a number: a failed sensor read can
        # arrive as NaN or infinity, and one such value must not reach the screens, the history or an alarm.
        ok = isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool) and math.isfinite(raw_value)
        raw_value = float(raw_value) if ok else None
        if entity.kind == Kind.SOUND_LEVEL or entity.locked_equipment:
            # Recorded exactly as the measurement software or meter sent it: no calibration offset, no maths.
            offset = 0.0
        else:
            offset = self.calibration_for(entity).offset
        entity.raw_value = raw_value
        entity.value = None if raw_value is None else raw_value + offset
        entity.updated = ts
        device = self.devices.get(entity.device_id)
        if device is not None and raw_value is not None and not entity.derived:
            device.last_reading = ts if device.last_reading is None else max(device.last_reading, ts)
        self.recorder.record_state(entity_id, entity.value, ts)
        self.bus.publish("state", entity)

    def stale_after_for(self, entity: Entity) -> float:
        """Seconds after which this sensor's reading is stale: the site limit, or for a node set to
        sleep between readings its longer sleep limit (2.5 wake intervals)."""
        device = self.devices.get(entity.device_id)
        limit = device.sleep_limit_s if device is not None and not entity.derived else 0.0
        limit = max(limit, device.stale_limit_s) if device is not None and not entity.derived else limit
        return max(self.config.site.stale_after_s, limit) if limit > 0 else self.config.site.stale_after_s

    def entity_text(self, entity_id: str) -> tuple[str, str]:
        """(a name the crew know, the unit) for an alarm message: the device and what it measures, never the raw id."""
        entity = self.entities.get(entity_id)
        if entity is None:
            return "", ""
        device = self.devices.get(entity.device_id)
        name = entity.name
        if device is not None and device.name and not entity.derived:
            name = f"{device.name} {entity.name.lower()}" if entity.name else device.name
        return name, entity.unit

    def lookup(self, entity_id: str) -> tuple[float | None, bool]:
        entity = self.entities.get(entity_id)
        if entity is None:
            return None, True
        return entity.value, entity.is_stale(time.time(), self.stale_after_for(entity))

    # -------------------------------------------------------------- derived
    def role_of(self, entity: Entity) -> str:
        """``"environment"`` or ``"equipment"``: the sensor's own override when it has one, else
        its node's role, else environment (unknown or missing). Derived (site) values are always
        environment. Read-only."""
        if entity.derived:
            return ROLE_ENVIRONMENT
        if entity.locked_equipment:
            return ROLE_EQUIPMENT   # a power meter's readings: nothing can make them an air reading
        own = getattr(self.calibration_for(entity), "role", "")
        if own in ROLES:
            return own
        device = self.devices.get(entity.device_id)
        node = getattr(device, "role", ROLE_ENVIRONMENT)
        return node if node in ROLES else ROLE_ENVIRONMENT

    def _env_inputs(self, kind: Kind, now: float) -> list[Entity]:
        """The sensors that may go into a site average: environment only. Filtering happens here,
        before averaging, so accuracy shares are worked out over environment sensors alone."""
        return [e for e in self.entities.values()
                if e.kind == kind and not e.derived and e.value is not None
                and not e.is_stale(now, self.stale_after_for(e))
                and self.role_of(e) == ROLE_ENVIRONMENT
                and self.calibration_for(e).include_in_average]

    def entity_dict(self, entity: Entity, now: float, stale_after: float) -> dict:
        """Public form of an entity: includes ``offset`` only when a calibration offset is set,
        and ``role`` only for equipment."""
        offset = 0.0 if (entity.derived or entity.kind == Kind.SOUND_LEVEL or entity.locked_equipment) else float(self.calibration_for(entity).offset or 0.0)
        device = self.devices.get(entity.device_id)
        sleeping = device is not None and device.is_sleeping(now)
        return entity.to_dict(now, self.stale_after_for(entity),
                              offset, self.role_of(entity), sleeping)

    def set_node_role(self, device_id: str, role: str) -> None:
        """Change a node's role and tell every open screen about its sensors at once (no reload).
        The site average follows on the next tick."""
        device = self.devices.get(device_id)
        if device is None or role not in ROLES:
            return
        device.role = role
        self.bus.publish("device", device)
        self._republish_device_entities(device_id)

    def _republish_device_entities(self, device_id: str) -> None:
        for e in list(self.entities.values()):
            if e.device_id == device_id:
                self.bus.publish("entity", e)

    def calibration_for(self, entity: Entity) -> Calibration | EntitySettings:
        """The hardware record (by ``entity.hw_key``), else the legacy entry by entity id, else
        the defaults. Read-only. A sensor that starts out of the site average (``average_default`` False)
        stays out until a record of its own says otherwise."""
        cal = _calibration_for(self.config, entity.id, entity.hw_key)
        has_record = bool(entity.hw_key and entity.hw_key in self.config.calibrations) or entity.id in self.config.entities
        if not entity.average_default and cal.include_in_average and not has_record:
            return Calibration(include_in_average=False)
        return cal

    def accuracy_of(self, entity: Entity) -> tuple[float | None, str]:
        """(accuracy in canonical units or None, basis) of a sensor. A figure that is missing, not
        positive or above the sane limit for its kind counts as missing. Read-only."""
        cal = self.calibration_for(entity)
        acc = getattr(cal, "accuracy", None)
        basis = getattr(cal, "accuracy_basis", "typical")
        limit = ACCURACY_MAX.get(entity.kind.value)
        floor = ACCURACY_MIN.get(entity.kind.value)
        if (acc is None or isinstance(acc, bool) or limit is None or floor is None
                or not isinstance(acc, (int, float)) or not math.isfinite(acc) or not floor <= acc <= limit):
            return None, basis
        return float(acc), basis

    def _ema_settings(self, kind: Kind) -> tuple:
        site = self.config.site
        sensors = []
        for e in self.entities.values():
            if e.kind == kind and not e.derived:
                cal = self.calibration_for(e)
                acc, basis = self.accuracy_of(e)
                if self.role_of(e) != ROLE_ENVIRONMENT:
                    continue   # equipment is not in any average; its settings must not restart one
                sensors.append((e.id, float(cal.offset), bool(cal.include_in_average), acc, basis))
        return (float(site.smoothing_tau_s), bool(site.outlier_reject), bool(site.weight_by_accuracy),
                tuple(sorted(sensors)))

    def _average_info(self, kind: Kind, now: float, result: AvgResult, sun_out: frozenset = frozenset()) -> dict:
        """Admin-only description of one kind's average: what each sensor is doing (``in``,
        ``outlier``, ``stale``, ``off`` = left out by its tick box, ``none`` = no reading yet), its
        share of the average, and fixed text saying why weighting is not in use. Never public."""
        site = self.config.site
        sensors: dict[str, dict] = {}
        for e in self.entities.values():
            if e.kind != kind or e.derived:
                continue
            if self.role_of(e) != ROLE_ENVIRONMENT:
                state = "equipment"   # never averaged
            elif not self.calibration_for(e).include_in_average:
                state = "off"
            elif e.value is None:
                state = "none"
            elif e.is_stale(now, self.stale_after_for(e)):
                state = "stale"
            elif e.id in sun_out:
                state = "sun"   # kept out: it looks heated by direct sun
            elif e.id in result.rejected:
                state = "outlier"
            else:
                state = "in"
            share = result.shares.get(e.id) if state == "in" else None
            sensors[e.id] = {"state": state, "share": share}
            if share is not None and result.capped == e.id:
                sensors[e.id]["capped"] = True
        note = ""
        if site.weight_by_accuracy and result.used >= 2:
            if result.weighted:
                note = "Weighted by accuracy" + (". Capped at 80 %" if result.capped else "")
            elif result.reason == "missing":
                n = result.missing
                note = f"Equal weights: {n} sensor{'s have' if n != 1 else ' has'} no accuracy figure"
            elif result.reason == "mixed":
                note = "Equal weights: the figures mix typical and maximum"
        return {"weighted": result.weighted, "note": note, "sensors": sensors}

    def compute_site(self, now: float | None = None) -> None:
        now = now if now is not None else time.time()
        site = self.config.site
        averages: dict[Kind, float | None] = {}
        counts: dict[str, int] = {}
        info: dict[str, dict] = {}
        for kind in ENV_KINDS:
            inputs = self._env_inputs(kind, now)
            sun_out: frozenset = frozenset()
            if kind == Kind.TEMPERATURE:
                try:
                    lt = sitetime.local(now, site)
                    flagged = self.sun.update({e.id: e.value for e in inputs}, now,
                                              is_daytime(lt.hour, lt.minute))
                except Exception:  # noqa: BLE001 - an advisory must never stop the tick
                    log.exception("Sensor-in-the-sun check failed")
                    flagged = set()
                # Kept out of the average only while at least one other sensor remains.
                if flagged and any(e.id not in flagged for e in inputs):
                    sun_out = frozenset(flagged)
                    inputs = [e for e in inputs if e.id not in flagged]
                self._sun_flagged = sorted(flagged)
                self._sun_out = set(sun_out)
            limit = OUTLIER_LIMITS.get(kind.value) if site.outlier_reject else None
            result = average([AvgInput(e.id, e.value, *self.accuracy_of(e)) for e in inputs],
                             limit, site.weight_by_accuracy)
            mean, used = result.mean, result.used
            counts[kind.value] = used
            info[kind.value] = self._average_info(kind, now, result, sun_out)
            if mean is not None:
                # Start the smoothing afresh when the settings behind it change (smoothing time,
                # outlier rejection, which sensors count, their offsets), so a deliberate change
                # shows at once instead of easing in over ~3x the smoothing time. Sensors going
                # stale or coming back are readings, not settings, and stay smoothed.
                sig = self._ema_settings(kind)
                if self._ema_sigs.get(kind.value) != sig:
                    self._emas.pop(kind.value, None)
                    self._ema_sigs[kind.value] = sig
                ema = self._emas.setdefault(kind.value, Ema(site.smoothing_tau_s))
                ema.tau_s = site.smoothing_tau_s
                mean = ema.update(mean, now)
            averages[kind] = mean

        self.average_info = info   # admin only: never in site_meta or the public snapshot
        temp = averages[Kind.TEMPERATURE]
        rh = averages[Kind.HUMIDITY]
        pressure = averages[Kind.PRESSURE]
        self.site_meta = {
            "sensors": counts,
            "pressure_source": "measured" if pressure is not None else "altitude",
            "humidity_source": "measured" if rh is not None else "assumed 50%",
        }
        if self._sun_flagged:
            # Entity ids only (names are public already); "kept_out" false = the only sensor, still averaged.
            self.site_meta["sun"] = [{"id": i, "kept_out": i in self._sun_out} for i in self._sun_flagged]
        values: dict[str, float | None] = {
            "site.temperature": temp,
            "site.humidity": rh,
            "site.pressure": pressure,
            "site.speed_of_sound": None,
            "site.dew_point": None,
        }
        range_issues: list[str] = []
        if temp is not None:
            p = pressure if pressure is not None else acoustics.pressure_at_altitude_pa(site.altitude_m)
            try:
                values["site.speed_of_sound"] = acoustics.speed_of_sound(
                    temp, rh if rh is not None else 50.0, p)
                # Outside the formula's tested range the value is still shown and used; dashboards
                # add a quiet "approximate" note. No alarm.
                range_issues = acoustics.speed_of_sound_range_issues(temp, p)
                if rh is not None:
                    values["site.dew_point"] = acoustics.dew_point_c(temp, rh)
            except (ValueError, ZeroDivisionError, OverflowError):
                # A reading the formulas cannot take (a pressure of 0 Pa, an absurd temperature) leaves these
                # derived values "not available"; the readings themselves and the alarms carry on.
                values["site.speed_of_sound"] = values["site.dew_point"] = None
                log.warning("Speed of sound and dew point not available for %.1f C and %.0f Pa", temp, p)
        try:
            self._baro_block = self.baro.update(now, pressure, temp)
        except Exception:  # noqa: BLE001 - never stop the tick over the barometer
            log.exception("Barometer update failed")
            if self._baro_block.get("state") == "ok":
                self._baro_block = {**self._baro_block, "state": "stale"}   # the block stays; it just is not live
        self.site_meta["baro"] = self._baro_block
        self.site_meta["c_out_of_range"] = bool(range_issues)
        self.site_meta["c_out_of_range_bounds"] = range_issues
        for entity_id, value in values.items():
            entity = self.entities[entity_id]
            entity.value = entity.raw_value = value
            if value is not None:
                entity.updated = now
                self.recorder.record_state(entity_id, value, now)
            self.bus.publish("state", entity)

    def check_disk(self, now: float | None = None, force: bool = False) -> None:
        """Every few minutes: a quiet notice while the disk holding the history is nearly full.  The
        history is never pruned by Stagewatch, so this is the warning to make room (or to ask for a
        retention setting) before saving stops."""
        now = time.time() if now is None else now
        if not force and now - self._disk_checked < DISK_CHECK_S:
            return
        self._disk_checked = now
        try:
            free = self._disk_free(self.data_dir)
        except OSError:
            return
        low = free < LOW_DISK_BYTES
        # The text never changes while the disk is low (a figure in it would be a new alarm-log row every
        # five minutes); the figure goes in the log line.
        text = ("The disk that holds the history is nearly full. Stagewatch cannot save readings when it "
                "is full: free some space.")
        if low and "hub:low_disk" not in self.alarms.active:
            log.error("Only %d MB is free on the disk that holds the history", free // (1024 * 1024))
        change = self.alarms.set_condition("hub:low_disk", low, DEVICE_OFFLINE_LEVEL, text, now, silent=True)
        if change:
            self._alarm_changed([change])

    def check_history_saving(self, now: float | None = None) -> None:
        """Every tick: a quiet notice while the history cannot be written (a card that went read-only, a locked
        or failing disk), which the free-space check cannot see. Readings are kept in memory meanwhile, so
        the notice goes once saving works again."""
        now = time.time() if now is None else now
        failing = self.recorder.save_failing_for(now) >= HISTORY_FAIL_NOTICE_S
        text = ("Stagewatch cannot save readings to the history, so nothing new is being recorded. "
                "Check the disk or memory card.")
        if failing and "hub:history_not_saving" not in self.alarms.active:
            log.error("The history has not been saved for %d s", self.recorder.save_failing_for(now))
        change = self.alarms.set_condition("hub:history_not_saving", failing, DEVICE_OFFLINE_LEVEL, text, now,
                                           silent=True)
        if change:
            self._alarm_changed([change])

    def expect_clock_step(self, expected: bool = True) -> None:
        """Called (from any thread) just before the Admin clock button changes the operating system's clock,
        and with False if that failed.  Until ``clock_stepped`` reports the step, the once-a-second check
        leaves it alone: otherwise it could apply the same step before the button's own call does, and
        every reading time would be moved twice."""
        self._clock_step_expected_until = time.monotonic() + 60.0 if expected else 0.0

    def check_clock(self, wall: float | None = None, mono: float | None = None) -> float:
        """Notice a step of the computer's clock that nobody made through the Admin button (network time
        arriving on a Pi with no battery clock, a manual change, a VM resume).  The wall clock and the
        monotonic timer normally advance together; a difference is a step.  Returns the step in seconds
        (0 if none).  A late tick moves both timers, so it is not mistaken for one."""
        wall = time.time() if wall is None else wall
        mono = time.monotonic() if mono is None else mono
        last = self._clock_ref
        self._clock_ref = (wall, mono)
        if last is None:
            return 0.0
        if time.monotonic() < self._clock_step_expected_until:
            return 0.0      # the Admin clock button is changing the clock: clock_stepped() will deal with it
        step = (wall - last[0]) - (mono - last[1])
        if abs(step) < CLOCK_STEP_MIN_S:
            return 0.0
        sign = "+" if step >= 0 else "-"
        text = f"The computer's clock changed by {sign}{duration_text(abs(step))} (set automatically or by hand)"
        log.warning("%s", text)
        self.clock_stepped(step)
        self.recorder.log_alarm("hub", "clock_step", 0, text)
        self.add_marker(text, "hub")
        return step

    def _tick_step(self, name: str, fn, *args) -> None:
        """Run one step of the tick. A failing step is logged (once a minute per step) and never stops the
        steps after it: one bad reading must not stop the alarms, the schedule or the limits."""
        try:
            fn(*args)
        except Exception:  # noqa: BLE001 - never stop the tick over one step
            now = time.monotonic()
            if now - self._tick_logged.get(name, -1e9) >= 60:
                self._tick_logged[name] = now
                log.exception("Tick step %r failed; the other steps still run", name)

    def tick(self) -> None:
        now = time.time()
        self._tick_step("clock", self.check_clock)
        self._tick_step("disk", self.check_disk, now)
        self._tick_step("history saving", self.check_history_saving, now)
        self._tick_step("sleepers", self._check_sleepers, now)
        self._tick_step("site", self.compute_site, now)
        self._tick_step("alarms", self._evaluate_alarms, now)
        self._tick_step("threshold actions", self._threshold_seen)
        self.check_schedule_markers(now)
        self.check_actions(now)
        self._tick_step("sound limits", self.spl_limits.tick, now)
        self._tick_step("advice", self.advice.tick, now)

    def _evaluate_alarms(self, now: float) -> None:
        changes = self.alarms.evaluate(self.config.thresholds, self.lookup, now, self.entity_text)
        if changes:
            self._alarm_changed(changes)

    def check_schedule_markers(self, now: float | None = None) -> list[Marker]:
        """Add any schedule markers that are due (never raises: a failure is logged)."""
        try:
            return self.schedule_markers.check(now)
        except Exception:  # noqa: BLE001 - never stop the tick over the schedule
            log.exception("Could not add markers from the schedule")
            return []

    def check_actions(self, now: float | None = None) -> int:
        """Send any schedule actions that are due (never raises: a failure is logged)."""
        try:
            return self.actions.check(now)
        except Exception:  # noqa: BLE001 - never stop the tick over an action
            log.exception("Could not run the schedule actions")
            return 0

    def _threshold_seen(self) -> None:
        """Tell the actions which thresholds are live and clear (the start-up rule)."""
        for t in self.config.thresholds:
            if not t.enabled or f"threshold:{t.id}" in self.alarms.active:
                continue
            value, stale = self.lookup(t.entity)
            if value is not None and not stale:
                self.actions.threshold_seen(t.id, AlarmEngine._tripped(t, value))

    def _threshold_action(self, alarm_id: str, event: str) -> None:
        if not alarm_id.startswith("threshold:"):
            return
        tid = alarm_id.split(":", 1)[1]
        t = next((x for x in self.config.thresholds if x.id == tid), None)
        if t is None:
            return
        try:
            self.actions.alarm_event(t, event, self.lookup(t.entity)[0])
        except Exception:  # noqa: BLE001 - an alarm must never fail over an action
            log.exception("Could not run a threshold action")

    # --------------------------------------------------------------- alarms
    def _alarm_changed(self, changes: list[AlarmChange]) -> None:
        for change in changes:
            a = change.alarm
            try:   # a full disk or a locked database must not stop the alarm reaching the screens
                self.recorder.log_alarm(a.id, change.event, a.level,
                                         a.message + (" (silent)" if a.silent else ""))
            except Exception:  # noqa: BLE001
                log.exception("Could not write the alarm to the history")
            if change.event == "raise" and a.level >= 2 and not a.silent:
                try:
                    marker = self.add_marker(f"ALARM: {a.message}", "alarm")
                    self._alarm_markers[a.id] = marker.id
                except Exception:  # noqa: BLE001
                    log.exception("Could not add the alarm marker")
            elif change.event == "clear":
                # Cleared without an acknowledge: its marker stays visible.
                self._alarm_markers.pop(a.id, None)
            if change.event in ("raise", "clear"):
                self._threshold_action(a.id, "raised" if change.event == "raise" else "cleared")
        self.bus.publish("alarms", self.alarm_notices())

    def alarm_notices(self) -> list[dict]:
        """The alarm list as dashboards get it: the notice timers applied by the server's clock."""
        cfg = self.config.alarms
        return self.alarms.notice_list(time.time(), cfg.hide_acked_min * 60, cfg.fold_old_min * 60)

    def ack_alarms(self, source: str, only: list[tuple[str, float]] | None = None) -> int:
        """Acknowledge the sounding alarms (``only``: just the ones the screen showed, as (id, since)
        pairs; an alarm raised after it last drew stays sounding). The marker each one added when it raised is hidden
        (it stays in the history and reports); silent alarms are never acknowledged here and
        add no markers."""
        acked = self.alarms.ack_all(time.time(), only)
        try:
            for a in acked:
                try:   # a full disk or a locked database must not leave the screens sounding
                    self.recorder.log_alarm(a.id, f"ack ({source})", a.level, a.message)
                except Exception:  # noqa: BLE001
                    log.exception("Could not write the acknowledge to the history")
                self._threshold_action(a.id, "acked")
                marker_id = self._alarm_markers.pop(a.id, None)
                if marker_id is not None:
                    try:
                        self.update_marker(marker_id, hidden=True, current_show_only=False)
                    except Exception:  # noqa: BLE001 - an acknowledge must never fail over a marker
                        log.exception("Could not hide the marker of an acknowledged alarm")
        finally:
            if acked:
                self.bus.publish("alarms", self.alarm_notices())
        return len(acked)

    # ------------------------------------------------------------ clock step
    def clock_stepped(self, step_s: float) -> None:
        """The computer's clock was deliberately moved by ``step_s`` seconds (the Admin clock button).

        Wall-clock comparisons held in memory are moved with it, so a step is not mistaken for a node that
        went quiet (a step forward) or for readings from the future that never go stale (a step back), and
        the run heartbeat carries on. Nothing already recorded is changed: the history keeps its old times
        and the charts show a gap or an overlap. The event-loop watchdog and the launcher use the monotonic
        timer, which a clock step does not move.
        """
        self._clock_ref = (time.time(), time.monotonic())   # this step is dealt with: do not detect it again
        self._clock_step_expected_until = 0.0
        for entity in self.entities.values():
            if entity.updated is not None:
                entity.updated += step_s
        for device in self.devices.values():
            if device.last_reading is not None:
                device.last_reading += step_s
        self.recorder.clock_stepped(step_s)

    # -------------------------------------------------------------- markers
    def add_marker(self, label: str, source: str, ts: float | None = None, note: str = "") -> Marker:
        """``note`` must already be clean (recorder.clean_note)."""
        label = label.strip()[:120] or "Marker"
        marker = self.recorder.add_marker(label, source[:60], ts, note)
        self.bus.publish("marker", marker)
        return marker

    def update_marker(self, marker_id: int, *, note: str | None = None, hidden: bool | None = None,
                      current_show_only: bool = True, source: str = "") -> Marker | None:
        """Change a marker's note (already clean) and/or hide or un-hide it, and tell every open
        screen (bus ``marker_updated``). None if there is no such marker in the current show
        (any show with ``current_show_only=False``)."""
        marker = self.recorder.update_marker(marker_id, note=note, hidden=hidden,
                                             show_id=self.recorder.show_id if current_show_only else None)
        if marker is not None:
            if source:  # who changed what, never the text itself
                fields = [n for n, v in (("note", note), ("hidden", hidden)) if v is not None]
                log.info("Marker %d changed (%s) by %s", marker_id, ", ".join(fields), source)
            self.bus.publish("marker_updated", marker)
        return marker

    def marker_alarm_active(self, marker_id: int) -> bool:
        """True while the alarm that raised this marker is still active."""
        return marker_id in self._alarm_markers.values()

    def delete_marker(self, marker_id: int) -> bool:
        ok = self.recorder.delete_marker(marker_id)
        if ok:
            self.bus.publish("marker_deleted", marker_id)
        return ok

    def marker_delta(self, marker_id: int) -> dict | None:
        """Site values at the marker vs now, plus the change in travel time
        over the reference distance -- the number that matters for
        sub/tops/delay alignment drift."""
        marker = self.recorder.marker(marker_id)
        if marker is None:
            return None
        rows = {}
        for entity_id in SITE_ENTITIES:
            then = self.recorder.value_at(entity_id, marker.ts)
            now_v = self.entities[entity_id].value
            rows[entity_id] = {
                "then": then, "now": now_v,
                "delta": None if then is None or now_v is None else now_v - then,
            }
        distance = self.config.site.reference_distance_m
        c_then = rows["site.speed_of_sound"]["then"]
        c_now = rows["site.speed_of_sound"]["now"]
        delta_ms = None
        if c_then and c_now:
            delta_ms = (acoustics.travel_time_ms(distance, c_now)
                        - acoustics.travel_time_ms(distance, c_then))
        return {"marker": marker.to_dict(), "values": rows,
                "reference_distance_m": distance, "delta_travel_ms": delta_ms}

    # ------------------------------------------------------- events & shows
    def show_day(self, started: float, override: str | None) -> str:
        """A show's day ('YYYY-MM-DD', site time): the admin's pick, or derived from its start
        and the day rollover."""
        try:
            return sitetime.show_day(started, self.config.site, override).isoformat()
        except Exception:  # noqa: BLE001 - never break the snapshot over a time zone
            log.exception("Show day failed")
            return override or ""

    def show_info(self) -> dict:
        """The current show for dashboards and the admin page: the Recorder's fields, with `day`
        resolved in site time and `day_set` true when the admin picked the date."""
        show = self.recorder.current_show()
        override = show.get("day")
        return {**show, "day": self.show_day(show["started"], override), "day_set": override is not None}

    def show_days(self, now: float | None = None) -> dict:
        """Suggested dates for the admin's buttons: `today` (the show day starting a show now
        gets) and `next` (for Next day: never the current show's own day, so starting Day 2
        after midnight but before the rollover still suggests the next date)."""
        now = time.time() if now is None else now
        today = self.show_day(now, None)
        current = self.show_info()["day"]
        try:
            following = (date.fromisoformat(current) + timedelta(days=1)).isoformat()
            nxt = max(today, following)
        except ValueError:
            nxt = today
        return {"today": today, "next": nxt}

    def start_show(self, name: str, *, new_event_name: str | None = None, day: str | None = None) -> dict:
        """Next day of the current event, or (new_event_name) day one of a new event. Dashboards
        reload; markers, alarms and history follow the new show."""
        self.recorder.start_show(name, new_event_name=new_event_name, day=day)
        self._carry_alarms_over()
        self.spl_limits.changed()
        show = self.show_info()
        self.bus.publish("show", show)
        return show

    def _carry_alarms_over(self) -> None:
        """An alarm or outage still on when a new show day starts is written into the new day's alarm log as
        already active at its start (and acknowledged, if it was). Otherwise the day's report and Device errors
        page say all was well while the live screens still show the problem. Never raises."""
        try:
            started = self.recorder.show_started - 0.001      # just before the day: the report says "already active"
            for a in list(self.alarms.active.values()):
                if a.cleared_at:
                    continue
                msg = a.message + (" (silent)" if a.silent else "")
                self.recorder.log_alarm(a.id, "raise", a.level, msg, ts=started)
                if a.acked:
                    self.recorder.log_alarm(a.id, "ack (earlier day)", a.level, msg, ts=started)
        except Exception:  # noqa: BLE001 - a show change must never fail over the log
            log.exception("Could not carry the active alarms into the new show day")

    def update_show(self, *, name: str | None = None, day: str | None = None, set_day: bool = False) -> dict:
        """Rename the current show and/or change its day (None = derive from its start)."""
        old_day = self.show_info()["day"]
        if name is not None:
            self.recorder.rename_show(name)
        if set_day:
            self.recorder.set_show_day(day)
        show = self.show_info()
        if show["day"] != old_day:
            self.show_day_changed(old_day, show["day"])
        self.bus.publish("show", show)
        return show

    def show_day_changed(self, old_day: str, new_day: str) -> None:
        """Hook: the current show's day changed. Its schedule moves to the new day keeping local
        HH:MM (plan §2.1). Never raises: a failed re-base is logged and the items stay put."""
        site = self.config.site
        try:
            self.schedule.rebase(site, old_day, site, new_day)
        except Exception:  # noqa: BLE001 - never fail a show change over the schedule
            log.exception("Could not re-base the schedule after a show day change")
        return None

    def _emulate_demo_day(self) -> None:
        """Emulate mode: a fresh database becomes "Demo Festival", "Day 1", and a show with no
        schedule gets the demo day (relative to now), so the schedule card works offline."""
        try:
            rec = self.recorder
            if [e["name"] for e in rec.events()] == ["Event 1"] and                     [s["name"] for s in rec.shows()] == ["First show"]:
                rec.rename_event("Demo Festival")
                rec.rename_show("Day 1")
            if not self.schedule.items():
                self.schedule.load_demo()
            self._emulate_demo_limits()
        except DemoDoesNotFit:
            log.info("No demo schedule this time: it would cross the day rollover")
        except Exception:  # noqa: BLE001 - a demo must never stop the hub
            log.exception("Could not set up the emulate demo day")

    def _emulate_demo_limits(self) -> None:
        """Emulate mode: demo sound level limits on the simulated "LAeq 10" (95 dB, dropping to 92 in
        about 25 minutes), a guidance figure on "SPL A Slow", and one limit on "LAeq 15", which the
        simulated Smaart does not list (shows "not recorded"). Only when the event has no limits yet."""
        rec = self.recorder
        if rec.spl_limits_revisions(rec.event_id, 1):
            return
        site = self.config.site
        now = time.time()
        t = now + 25 * 60
        t -= t % 300
        hhmm = sitetime.local_hhmm(t, site)
        demo = SplLimitSet(set_by="Demo noise consultant", reference="Demo licence, condition 12",
                           public_notes="Demo limits for the simulated Smaart.", limits=[
                               SplLimit(id="d1", metric="LAeq 10", value_db=95, end=hhmm, label="LAeq 10"),
                               SplLimit(id="d2", metric="LAeq 10", value_db=92, start=hhmm, label="LAeq 10"),
                               SplLimit(id="d3", metric="SPL A Slow", kind="guidance", value_db=100),
                               SplLimit(id="d4", metric="LAeq 15", value_db=98),
                           ])
        if spl_set_errors(demo, site) or sitetime.show_day(t, site) != sitetime.show_day(now, site):
            log.info("No demo sound level limits this time: they would cross the day rollover")
            return
        rec.spl_limits_save(rec.event_id, None, dump_spl_set(demo), "Demo", "Demo limits")
        self.spl_limits.reload()

    def rename_event(self, name: str) -> dict:
        event = self.recorder.rename_event(name)
        self.bus.publish("show", self.show_info())
        return event

    # ------------------------------------------------------------- snapshot
    def schedule_snapshot(self) -> dict:
        """{show_id, day, revision}: no items (dashboards fetch GET /api/schedule)."""
        try:
            return self.schedule.summary()
        except Exception:  # noqa: BLE001 - never break the snapshot over the schedule
            log.exception("Schedule snapshot failed")
            return {"show_id": self.recorder.show_id, "day": "", "revision": 0}

    def _globcon_snapshot(self) -> dict | None:
        integ = self.integrations.get("globcon")
        return integ.snapshot() if integ is not None else None   # None while no dashboard has the card

    def _rme_snapshot(self) -> dict | None:
        integ = self.integrations.get("rme")
        return integ.snapshot() if integ is not None else None   # None while no RME unit is set up

    def _ups_snapshot(self) -> dict | None:
        integ = self.integrations.get("snmpups")
        return integ.snapshot() if integ is not None else None   # None while no UPS is set up

    def snapshot(self) -> dict:
        now = time.time()
        stale_after = self.config.site.stale_after_s
        return {
            "now": now,
            "site": {"name": self.config.site.name,
                     "reference_distance_m": self.config.site.reference_distance_m,
                     "stale_after_s": stale_after, **self.site_meta,
                     "time": self.site_time(now), "schedule_warn": self.schedule_warn()},
            "show": self.show_info(),
            "schedule": self.schedule_snapshot(),
            "wall_clock": self.wall_clock.snapshot(),  # None while no dashboard has the card
            "ontime_timer": self.ontime_timer.snapshot(),  # likewise
            "ontime_rundown": self.ontime_rundown.snapshot(),  # likewise
            "globcon_meters": self._globcon_snapshot(),  # likewise
            "rme_units": self._rme_snapshot(),  # likewise: None while no RME unit is set up
            "ups_units": self._ups_snapshot(),  # likewise: None while no UPS is set up
            "addons": self._addon_snapshots(),  # what each installed add-on's cards show (empty with no add-ons)
            "internet": self.netcheck.snapshot(),  # three words and an age bucket; no host, no address
            "advice": self.advice.snapshot(),  # drift paths and air-loss positions (names, distances, numbers)
            "devices": [d.to_dict(now) for d in self.devices.values()],
            "entities": [self.entity_dict(e, now, stale_after) for e in self.entities.values()],
            "markers": [m.to_dict() for m in self.recorder.markers()],
            "alarms": self.alarm_notices(),
            "sounding": self.alarms.sounding,
        }
