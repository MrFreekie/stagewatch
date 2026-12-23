"""Turn the JSON an L-Acoustics amplifier returns into one ``AmpReading``. Pure functions, no network.

Written from the Drive System HTTP API endpoint list (LA12X) and never tried on a real amplifier. A value
that is missing or of the wrong type becomes ``None`` ("no reading"); nothing is filled in or guessed. An
enum word this build does not know is kept as it came (lower case), never dropped.
"""

from __future__ import annotations

from dataclasses import dataclass, field

MAX_CHANNELS = 16
MAX_FANS = 8
_MAX_TEXT = 60

# /monitor/output/<i>/errors/*: the fault flags of one output channel
ERROR_FLAGS = (
    "cross_conduct", "dc_warning", "dc_error", "init", "rail_overvoltage", "rail_undervoltage",
    "15v_overvoltage", "15v_undervoltage", "high_temperature", "over_temperature", "short_circuit", "hf",
    "under_impedance",
)


@dataclass
class Channel:
    index: int
    state: str | None = None             # ok, protected, disabled, retry
    temperature_state: str | None = None  # ok, high, over
    clip: bool | None = None              # live only: never recorded or alarmed
    limit: bool | None = None
    errors: tuple = ()                    # the flags that are set, in ERROR_FLAGS order


@dataclass
class Fan:
    index: int
    error: bool | None = None
    ratio: float | None = None


@dataclass
class AmpReading:
    name: str = ""
    unit_name: str = ""
    firmware: str = ""
    monitor_state: str | None = None     # idle, ready, shutdown, standby, error, startup, poweroff
    startup_error: str | None = None     # ok, dsp, power, reserved, init, hardware
    temperature: float | None = None     # the unit is not stated by the guide: shown as received
    humidity: float | None = None
    fuse_protect: str | None = None      # ok, limiting
    smps: bool | None = None
    clock_status: str | None = None
    clock_locked: bool | None = None
    channels: list = field(default_factory=list)
    fans: list = field(default_factory=list)
    #: what the amplifier did not answer, for the admin page
    missing: list = field(default_factory=list)

    @property
    def standby(self) -> bool:
        return self.monitor_state in ("standby", "poweroff")


def _bool(v):
    return v if isinstance(v, bool) else None


def _word(v) -> str | None:
    return v.strip().lower()[:_MAX_TEXT] if isinstance(v, str) and v.strip() else None


def _number(v, lo: float, hi: float):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        return None
    return float(v)


def _text(v) -> str:
    if not isinstance(v, str):
        return ""
    return "".join(ch for ch in v if ch.isprintable()).strip()[:_MAX_TEXT]


def _items(v, limit: int):
    """A JSON array of objects with an ``index``, or an object keyed by index: (index, object) pairs."""
    pairs = []
    if isinstance(v, list):
        for n, item in enumerate(v, 1):
            if isinstance(item, dict):
                idx = item.get("index")
                pairs.append((idx if isinstance(idx, int) and not isinstance(idx, bool) else n, item))
    elif isinstance(v, dict):
        for k, item in v.items():
            if isinstance(item, dict) and str(k).isdigit():
                pairs.append((int(k), item))
    return sorted(pairs, key=lambda p: p[0])[:limit]


def _channel(idx: int, o: dict) -> Channel:
    errs = o.get("errors") if isinstance(o.get("errors"), dict) else {}
    clip = o.get("clip") if isinstance(o.get("clip"), dict) else {}
    limit = o.get("limit") if isinstance(o.get("limit"), dict) else {}
    return Channel(idx, _word(o.get("state")), _word(o.get("temperature_state")),
                   _bool(clip.get("state")), _bool(limit.get("state")),
                   tuple(f for f in ERROR_FLAGS if errs.get(f) is True))


def build(parts: dict) -> AmpReading:
    """``parts`` maps a subtree name ("info", "monitor", "fan", "power", "clock") to the JSON it returned, or
    leaves it out when that read failed."""
    r = AmpReading()
    info, mon, fan, power, clock = (parts.get(k) if isinstance(parts.get(k), dict) else None
                                    for k in ("info", "monitor", "fan", "power", "clock"))
    if info is not None:
        r.name, r.unit_name = _text(info.get("name")), _text(info.get("unit_name"))
        r.firmware = _text(info.get("firmware_version"))
    if mon is None:
        r.missing.append("monitor")
    else:
        r.monitor_state = _word(mon.get("state"))
        r.startup_error = _word(mon.get("error"))
        r.temperature = _number(mon.get("temperature"), -60, 250)
        r.humidity = _number(mon.get("humidity"), 0, 100)
        r.fuse_protect = _word(mon.get("fuse_protect"))
        r.channels = [_channel(i, o) for i, o in _items(mon.get("output"), MAX_CHANNELS)]
        if not r.channels:
            r.missing.append("output channels")
    if fan is not None:
        r.fans = [Fan(i, _bool(o.get("error")), _number(o.get("ratio"), 0, 100))
                  for i, o in _items(fan.get("id"), MAX_FANS)]
    if power is not None:
        st = power.get("status") if isinstance(power.get("status"), dict) else {}
        r.smps = _bool(st.get("smps"))
    if clock is not None:
        src = clock.get("source") if isinstance(clock.get("source"), dict) else {}
        r.clock_status, r.clock_locked = _word(src.get("status")), _bool(src.get("locked"))
    return r
