"""L-Acoustics amplifiers (Drive System HTTP API, e.g. LA12X): health of each amplifier the admin added.

Read-only. Stagewatch only reads (HTTP GET) and sends no setting or command: it cannot mute an output,
change a gain, put an amp into standby, reboot it or load a configuration. Readings are Equipment readings and
never count towards the site averages. Faults raise silent alarms; changes (an amp going offline or coming
back, a monitor error, a channel fault, standby) are marked on the timeline as they happen, and nothing is
filled in for a time the amp was away. Clip and limit are shown live only: they are never an alarm, a marker or
a stored reading. An amp that stops answering keeps its last values and shows as missing. The login is kept in
its own locked file, never in the config.

STATUS: written from the guide's LA12X endpoint list and never tried on a real amplifier. Use ``--emulate`` to
see two simulated amps, one of which has a channel go into protect and recover. Temperature is assumed to be in
degrees Celsius (the guide does not say).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Callable

from ...core.cards import KNOWN_CARDS
from ...core.config import LA_AMP_MAX_UNITS, LaAmpConfig, _plain_text
from ...core.model import Device, Entity, Kind, Status, slugify
from ...core.plugin import Integration, Manifest
from ..rme.mapping import MarkerPolicy
from . import emulate, mapping, parse
from .client import AmpError, firmware_ok, is_private, poll
from .creds import CredentialStore
from .parse import AmpReading

log = logging.getLogger(__name__)

CARD_ID = "la_amps"
TOPIC = "la_amps"
RETRY_MAX_S = 60.0
SLOW_EVERY = 6                     # the slow subtrees (info, clock) are read on every 6th poll
OVERFLOW_TEXT = "further amplifier changes not marked"
OLD_FIRMWARE = "Firmware 2.13.0 or later is needed"

MANIFEST = Manifest(
    domain="laamp",
    name="L-Acoustics amplifiers",
    version="0.1.0",
    description="Shows the health of each L-Acoustics amplifier the admin added (LA12X so far): monitor state, "
                "temperature, per-channel state and faults, fans and clock. It only reads (HTTP GET) and sends no "
                "setting or command, so it cannot mute, change or reboot an amplifier. Faults raise silent "
                "alarms and changes are marked on the timeline live; nothing is back-filled. Clip and limit are "
                "shown live only. Equipment: never part of the site averages. Not yet tested on real kit.",
    tier="experimental",
    direction="in",
    iot_class="local_poll",
    protocols=("HTTP (Digest)",),
    entity_kinds=("temperature", "humidity", "generic"),
    vendors=("L-Acoustics",),
)


@dataclass
class _Amp:
    cfg: LaAmpConfig
    key: tuple
    task: asyncio.Task | None = None
    reading: AmpReading | None = None
    parts: dict = field(default_factory=dict)      # the last good JSON of each subtree
    phase: str = "starting"                        # starting, up, down
    detail: str = ""
    failures: int = 0
    polls: int = 0
    last_ok: float | None = None
    registered: tuple | None = None
    entities: set = field(default_factory=set)
    alarms: dict = field(default_factory=dict)
    last_notes: dict = field(default_factory=dict)
    policy: MarkerPolicy | None = None

    @property
    def device_id(self) -> str:
        return f"laamp_{self.cfg.id}"

    def name(self) -> str:
        r = self.reading
        return self.cfg.name or (r.unit_name or r.name if r else "") or "Amplifier"


class InUse(Exception):
    """The address, the name or the room for another amplifier is not available. The message is fixed text."""


EDITABLE = ("name", "area", "host", "port", "poll_s")


def seed_emulate_amps(config) -> bool:
    """Emulate mode only: a fresh emulate config gets two simulated amps and the amplifier card on the stock wall
    dashboard. Does nothing once amps have been saved or any dashboard has the card. Returns True if it changed
    the config."""
    if "la_amp_devices" in config.model_fields_set or config.la_amp_devices \
            or any(CARD_ID in d.cards for d in config.dashboards):
        return False
    config.la_amp_devices = [
        LaAmpConfig(id=slugify("Amp 1"), host="192.0.2.21", name="Amp 1", area="FOH"),
        LaAmpConfig(id=slugify("Amp 2"), host="192.0.2.22", name="Amp 2", area="FOH"),
    ]
    if CARD_ID in KNOWN_CARDS:
        for d in config.dashboards:
            if d.slug == "wall":
                d.cards = [*d.cards[:1], CARD_ID, *d.cards[1:]]
    return True


class LaAmpIntegration(Integration):
    manifest = MANIFEST

    def __init__(self, hub, emulate: bool = False, poll_fn=None,
                 clock: Callable[[], float] = time.monotonic, sleep=asyncio.sleep) -> None:
        super().__init__(hub, emulate)
        self._poll_fn = poll_fn
        self._clock, self._sleep = clock, sleep
        self.creds = CredentialStore(hub.data_dir)
        self._amps: dict[str, _Amp] = {}
        self._lock = asyncio.Lock()
        self._stopped = True
        self._dirty = False
        self._apply_task: asyncio.Task | None = None
        self._t0 = clock()
        self._last_sent = None
        hub.bus.subscribe("config", self._on_config)

    # ------------------------------------------------------------- lifecycle
    async def start(self) -> None:
        self._stopped = False
        await self.apply()

    async def stop(self) -> None:
        self._stopped = True
        tasks = [self._apply_task] + [a.task for a in self._amps.values()]
        for t in tasks:
            if t:
                t.cancel()
        await asyncio.gather(*[t for t in tasks if t], return_exceptions=True)
        self._apply_task = None
        for a in self._amps.values():
            a.task = None

    def _on_config(self, _topic: str, _payload) -> None:
        if self._stopped:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._dirty = True
        if self._apply_task is None or self._apply_task.done():
            self._apply_task = loop.create_task(self._apply_loop(), name="laamp-apply")

    async def _apply_loop(self) -> None:
        while self._dirty and not self._stopped:
            self._dirty = False
            await self.apply()

    async def apply(self) -> None:
        """Make the running pollers match the saved list. Safe to call any time; never raises."""
        async with self._lock:
            try:
                await self._reconcile()
            except Exception:  # noqa: BLE001 - the amplifier card must never stop the hub
                log.exception("Could not start or stop the amplifier pollers")
        self.publish_once()

    async def _reconcile(self) -> None:
        wanted = {c.id: c for c in self.hub.config.la_amp_devices}
        for aid in [a for a in self._amps if a not in wanted]:
            amp = self._amps.pop(aid)
            await self._cancel(amp)
            self._clear_alarms(amp)
            self.hub.remove_device(amp.device_id)       # its history stays
        for aid, cfg in wanted.items():
            key = (self.emulate, cfg.model_dump_json(), self.creds.has(aid))
            amp = self._amps.get(aid)
            if amp is None:
                amp = self._amps[aid] = _Amp(cfg, key)
                amp.policy = MarkerPolicy(lambda text, hidden: self._marker(text, hidden), self._clock,
                                          lambda a=amp: f"Amp {a.name()}: {OVERFLOW_TEXT}")
            elif amp.key != key:
                await self._cancel(amp)
                amp.cfg, amp.key = cfg, key
                amp.failures, amp.phase, amp.polls = 0, "starting", 0
            else:
                continue
            self._register_device(amp)
            amp.task = asyncio.create_task(self._run(amp, list(wanted).index(aid)), name=f"laamp-{aid}")

    async def _cancel(self, amp: _Amp) -> None:
        t, amp.task = amp.task, None
        if t:
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)

    # ---------------------------------------------------------------- polling
    async def _fetch(self, amp: _Amp, n: int) -> dict:
        slow = amp.polls % SLOW_EVERY == 0 or "info" not in amp.parts
        if self.emulate:
            return emulate.parts_at(self._clock() - self._t0, n)
        fn = self._poll_fn or poll
        return await fn(amp.cfg.host, self.creds.get(amp.cfg.id), amp.cfg.port, slow)

    async def _run(self, amp: _Amp, n: int) -> None:
        try:
            while not self._stopped:
                try:
                    parts = await self._fetch(amp, n)
                    amp.polls += 1
                    amp.parts.update(parts)
                    reading = parse.build(amp.parts)
                    if reading.firmware and firmware_ok(reading.firmware) is False:
                        raise AmpError(OLD_FIRMWARE)
                except AmpError as e:
                    self._on_failure(amp, str(e))
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - one amp must not stop the others
                    log.exception("Amplifier poll failed")
                    self._on_failure(amp, "Could not read the amplifier")
                else:
                    self._on_reading(amp, reading)
                p = amp.cfg.poll_s
                wait = p if amp.failures == 0 else min(RETRY_MAX_S, p * 2 ** min(amp.failures, 4))
                await self._sleep(wait + (n % 5) * 0.2)         # a small stagger: the amps are not all asked at once
        except asyncio.CancelledError:
            pass

    # --------------------------------------------------------------- hub side
    def _marker(self, text: str, hidden: bool) -> None:
        try:
            marker = self.hub.add_marker(text, "amp")
            if hidden:
                self.hub.update_marker(marker.id, hidden=True, current_show_only=False)
        except Exception:  # noqa: BLE001 - a marker must never stop the readings
            log.exception("Could not add an amplifier marker")

    def _emit(self, amp: _Amp, key: str, text: str, restore: bool = False) -> None:
        if amp.policy is not None:
            amp.policy.emit(key, f"Amp {amp.name()}: {text}", False, restore)

    def _register_device(self, amp: _Amp) -> None:
        r = amp.reading
        model = (r.name if r else "") or ("Simulated LA12X" if self.emulate else "")
        shown = (amp.name(), model, amp.cfg.area)
        if amp.registered == shown and amp.device_id in self.hub.devices:
            return
        self.hub.register_device(Device(
            amp.device_id, shown[0], "laamp", "Stagewatch" if self.emulate else "L-Acoustics", model,
            area=amp.cfg.area, status=Status.INITIALIZING, status_detail="Connecting",
            category="service", role="equipment"), area_authoritative=True)
        amp.registered = shown

    def _on_failure(self, amp: _Amp, detail: str) -> None:
        amp.failures += 1
        was_up = amp.phase == "up"
        amp.phase, amp.detail = "down", detail
        self._clear_alarms(amp)
        if was_up:
            self._emit(amp, "link", "went offline")
        self.hub.set_device_status(amp.device_id, Status.MISSING, detail, silent_alarm=True)
        self.publish_once()

    def _entity(self, amp: _Amp, suffix: str, name: str, kind: Kind, unit: str, decimals: int, value) -> None:
        if value is None:
            return
        eid = f"{amp.device_id}.{suffix}"
        if suffix not in amp.entities:
            self.hub.register_entity(Entity(eid, amp.device_id, name, kind, unit, decimals, locked_equipment=True))
            amp.entities.add(suffix)
        self.hub.update_state(eid, value)

    def _on_reading(self, amp: _Amp, r: AmpReading) -> None:
        was_down = amp.phase == "down" and amp.last_ok is not None
        amp.reading, amp.failures = r, 0
        amp.phase, amp.detail, amp.last_ok = "up", "", self._clock()
        self._register_device(amp)
        if was_down:
            self._emit(amp, "link", "back online", restore=True)
        self._entity(amp, "temperature", "Temperature", Kind.TEMPERATURE, "°C", 0, r.temperature)
        self._entity(amp, "humidity", "Humidity", Kind.HUMIDITY, "%", 0, r.humidity)
        for f in r.fans:
            self._entity(amp, f"fan{f.index}", f"Fan {f.index}", Kind.GENERIC, "%", 0, f.ratio)
        self._notes(amp, r)
        wanted = mapping.conditions(r)
        self._set_alarms(amp, wanted)
        bad = [t for _, t in wanted.values()]
        if bad:
            self.hub.set_device_status(amp.device_id, Status.COMPROMISED, bad[0], silent_alarm=True)
        else:
            self.hub.set_device_status(amp.device_id, Status.OK, "Receiving readings", silent_alarm=True)
        self.publish_once()

    def _notes(self, amp: _Amp, r: AmpReading) -> None:
        """Timeline markers for what changed since the last reading (never for the first one). Clip and limit
        are never marked."""
        prev = amp.last_notes
        faults = {k for k, (lvl, _) in mapping.conditions(r).items() if lvl == mapping.LEVEL_ALERT}
        now = {"standby": r.standby, "monitor": r.monitor_state, "faults": faults}
        if prev:
            if now["standby"] and not prev["standby"]:
                self._emit(amp, "standby", "in standby")
            elif prev["standby"] and not now["standby"]:
                self._emit(amp, "standby", "out of standby", restore=True)
            if now["monitor"] == "error" and prev["monitor"] != "error":
                self._emit(amp, "monitor", "monitor error")
            for k in sorted(faults - prev["faults"]):
                self._emit(amp, f"fault:{k}", mapping.conditions(r)[k][1])
            for k in sorted(prev["faults"] - faults):
                self._emit(amp, f"fault:{k}", f"{prev['texts'][k]} cleared", restore=True)
        now["texts"] = {k: mapping.conditions(r)[k][1] for k in faults}
        amp.last_notes = now

    def _clear_alarms(self, amp: _Amp) -> None:
        self._set_alarms(amp, {})

    def _set_alarms(self, amp: _Amp, wanted: dict) -> None:
        """Make the amp's alarm conditions match ``wanted``. Every notice is silent."""
        changes, name, now = [], amp.name(), time.time()
        for key in set(wanted) | set(amp.alarms):
            want = (wanted[key][0], f"{name}: {wanted[key][1]}") if key in wanted else None
            if amp.alarms.get(key) == want:
                continue
            aid = f"laamp:{amp.cfg.id}:{key}"
            if want is None:
                change = self.hub.alarms.set_condition(aid, False, 0, "", now)
                amp.alarms.pop(key, None)
            else:
                change = self.hub.alarms.set_condition(aid, True, want[0], want[1], now, silent=True)
                amp.alarms[key] = want
            if change:
                changes.append(change)
        if changes:
            self.hub._alarm_changed(changes)

    # ------------------------------------------------------------- publishing
    def _message(self) -> dict:
        now = self._clock()
        amps = []
        for cfg in self.hub.config.la_amp_devices:
            amp = self._amps.get(cfg.id)
            if amp is None:
                continue
            age = None if amp.last_ok is None else now - amp.last_ok
            amps.append(mapping.amp_message(cfg.id, amp.name(), amp.reading, amp.phase, age))
        return {"amps": amps}

    def snapshot(self) -> dict | None:
        """The public message now, or None while no amplifier is set up."""
        if not self._amps:
            return None
        try:
            return self._message()
        except Exception:  # noqa: BLE001 - never break the snapshot over a card
            log.exception("Amplifier snapshot failed")
            return None

    def publish_once(self) -> None:
        msg = self.snapshot()
        if msg is None:
            if self._last_sent is not None:
                self._last_sent = None
                self.hub.bus.publish(TOPIC, {"amps": []})
            return
        # "last heard N s ago" moves every second: send again only when something else changed
        key = [{k: v for k, v in a.items() if k != "last_age_s"} for a in msg["amps"]]
        if key != self._last_sent:
            self._last_sent = key
            self.hub.bus.publish(TOPIC, msg)

    # ---------------------------------------------------------------- admin
    def _build(self, aid: str, data: dict, base: LaAmpConfig | None = None) -> LaAmpConfig:
        """A validated config from what the admin typed. Raises ``AmpError`` with fixed text: no value is
        ever repeated. The login in ``data`` is not part of the config."""
        merged = base.model_dump() if base is not None else {"id": aid}
        for key, value in data.items():
            if key in EDITABLE and value is not None:
                merged[key] = value
        merged["name"] = _plain_text(merged.get("name", ""), 40)
        merged["area"] = _plain_text(merged.get("area", ""), 40)
        try:
            cfg = LaAmpConfig.model_validate(merged)
            if not is_private(cfg.host):
                raise AmpError("Use a private network address")
        except AmpError:
            raise
        except ValueError:
            raise AmpError("Check the address and the settings") from None
        return cfg

    def _login(self, data: dict, aid: str = "") -> tuple[str, str] | None:
        """The login typed on the page, or the saved one for any part left empty."""
        saved = self.creds.get(aid) if aid else None
        user = data.get("user") or (saved[0] if saved else "")
        password = data.get("password") or (saved[1] if saved else "")
        return (user, password) if user else None

    async def test(self, data: dict, aid: str = "") -> dict:
        """Look at an amp without saving it: one read. Fixed-text failures; no address, login or serial number
        is returned."""
        base = next((c for c in self.hub.config.la_amp_devices if c.id == aid), None) if aid else None
        cfg = self._build(aid or "test", data, base)
        if self.emulate:
            parts = emulate.parts_at(0)
        else:
            fn = self._poll_fn or poll
            parts = await fn(cfg.host, self._login(data, aid), cfg.port, True)
        r = parse.build(parts)
        if r.monitor_state is None and not r.channels:
            raise AmpError("The amplifier answered but gave no readings")
        if r.firmware and firmware_ok(r.firmware) is False:
            raise AmpError(OLD_FIRMWARE)
        return {"model": r.name, "unit_name": r.unit_name, "firmware": r.firmware, "channels": len(r.channels)}

    def _store_login(self, aid: str, data: dict, clear: bool = False) -> None:
        if clear:
            self.creds.remove(aid)
            return
        user, password = data.get("user") or "", data.get("password") or ""
        if user or password:
            saved = self.creds.get(aid)
            try:
                self.creds.set(aid, user or (saved[0] if saved else ""), password or (saved[1] if saved else ""))
            except ValueError:
                raise AmpError("Check the user name and password") from None
            except OSError:
                raise AmpError("The login could not be saved") from None

    async def add(self, data: dict) -> LaAmpConfig:
        async with self._lock:
            cfgs = self.hub.config.la_amp_devices
            if len(cfgs) >= LA_AMP_MAX_UNITS:
                raise InUse(f"There is room for {LA_AMP_MAX_UNITS} amplifiers. Remove one first")
            display = _plain_text(data.get("name") or "", 40) or "Amp"
            base = slugify(display)[:36]
            aid, n = base, 2
            taken = {c.id for c in cfgs}
            while aid in taken or f"laamp_{aid}" in self.hub.devices:
                aid, n = f"{base}_{n}", n + 1
            cfg = self._build(aid, data)
            if any((c.host, c.port) == (cfg.host, cfg.port) for c in cfgs):
                raise InUse("That amplifier has already been added")
            self._store_login(aid, data)
            cfgs.append(cfg)
            self.hub.save_config()
        await self.apply()
        return cfg

    async def update(self, aid: str, data: dict, clear_login: bool = False) -> LaAmpConfig:
        async with self._lock:
            cfgs = self.hub.config.la_amp_devices
            idx = next((i for i, c in enumerate(cfgs) if c.id == aid), None)
            if idx is None:
                raise LookupError
            cfg = self._build(aid, data, cfgs[idx])
            if any(c.id != aid and (c.host, c.port) == (cfg.host, cfg.port) for c in cfgs):
                raise InUse("That amplifier has already been added")
            self._store_login(aid, data, clear_login)
            cfgs[idx] = cfg
            self.hub.save_config()
        await self.apply()
        return cfg

    async def remove(self, aid: str) -> None:
        async with self._lock:
            cfg = next((c for c in self.hub.config.la_amp_devices if c.id == aid), None)
            if cfg is None:
                raise LookupError
            self.hub.config.la_amp_devices.remove(cfg)
            self.creds.remove(aid)
            self.hub.save_config()
        await self.apply()

    def admin_status(self) -> dict:
        """For the admin page only (addresses are shown there and nowhere public). The login is only 'set'."""
        amps = []
        for c in self.hub.config.la_amp_devices:
            a = self._amps.get(c.id)
            amps.append({
                "id": c.id, "name": c.name or (a.name() if a else "Amplifier"), "area": c.area, "host": c.host,
                "port": c.port, "poll_s": c.poll_s, "login_set": self.creds.has(c.id),
                "status": (self.hub.devices[f"laamp_{c.id}"].status.value if f"laamp_{c.id}" in self.hub.devices else "initializing"),
                "detail": (a.detail if a else ""), "phase": (a.phase if a else "starting"),
                "model": (a.reading.name if a and a.reading else ""),
                "firmware": (a.reading.firmware if a and a.reading else ""),
                "missing": (list(a.reading.missing) if a and a.reading else []),
            })
        return {"amps": amps, "max_units": LA_AMP_MAX_UNITS, "emulate": self.emulate}

    def info(self) -> dict:
        d = super().info()
        d["amps"] = [{"id": a.cfg.id, "name": a.name(), "phase": a.phase, "detail": a.detail,
                      "missing": list(a.reading.missing) if a.reading else []} for a in self._amps.values()]
        return d
