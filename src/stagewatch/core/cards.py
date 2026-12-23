"""Dashboard card ids: which cards exist, and the default card list for each layout.

Pure data, no I/O. ``Dashboard.cards`` (core/config.py) holds an ordered list of these ids.
The alarm banner, the header and the "disconnected" banner are always shown and are not cards.
"""

from __future__ import annotations

import re

# Cards this build can render, in the order the admin card picker lists them.
KNOWN_CARDS_0_3: tuple[str, ...] = (
    "env_tiles",       # site value tiles
    "chart",           # history chart
    "markers",         # marker list, add form and delta
    "sensors",         # node table (sensor devices only)
    "schedule",        # NOW / NEXT / CURFEW and the running order; hidden while the show has no items
    "wall_clock",      # Wall Clock (Ontime); never added by default
    "ontime_timer",    # Ontime Timer: the countdown Ontime is running; never added by default
    "ontime_rundown",  # Ontime Rundown: event N of M and ahead/behind from Ontime; never added by default
    "connect_footer",  # "Open on a tablet" QR footer
    "barometer",       # sea-level pressure dial, 3-hour tendency, rough outlook; never added by default
    "condensation",    # Condensation risk: site dew point, margin to air temperature, optional kit-temperature check; shows "No reading" without data; never added by default
    "equipment",       # readings from Equipment-role sensors (amp racks, PSUs), by node; hidden while there are none; never added by default
    "spl_live",        # sound level from Smaart: up to 3 chosen values and their timeline; hidden while none are set up; never added by default
    "globcon_meters",  # DirectOut GLOBCON level meters for 4 or 8 strips of one controller; hidden until GLOBCON has answered; never added by default
    "power",           # Shelly power meters (watts, volts, amps, energy): read-only Equipment readings; hidden while there are none; never added by default
    "power_tree",      # Power tree: supplies, intake and distribution units, equipment; live kW, load bars, unmonitored load (calculated); hidden until a tree is set up; never added by default
    "spl_limits",      # Sound level limits: limit now, next change, live Smaart value beside it; never added by default
    "pi_host",         # This Raspberry Pi: temperature, power supply, load, memory, disk; hidden unless Stagewatch runs on a Pi; never added by default
    "documents",       # event policy and risk documents shared with this dashboard; hidden while none are; never added by default
    "witmotion_tilt",  # WitMotion tilt sensors: roll and/or pitch, battery, sensor settings; hidden while none are set up; never added by default
    "contacts",        # onsite contacts for the current event (job title, name, radio; phone only when allowed); never added by default
    "alignment_drift",  # FOH advice: how far delay paths have drifted since the Aligned marker; hidden while no path is set up; never added by default
    "hf_air_loss",     # FOH advice: estimated top-end air loss at FOH and Rear since the Soundcheck marker; hidden while no position is set up; never added by default
    "rme_units",       # RME interfaces: one tile per RME unit (status word, temperature, power supplies, clock, preset, AVB); hidden while none are set up; never added by default
    "ups_units",       # UPS network cards: one tile per UPS (mains or battery, charge, runtime, load, input and output); hidden while none are set up; never added by default
    "wifi",            # Wi-Fi: crew internet name, password and a join QR code; only on dashboards that have it; never added by default
    "about",           # About Stagewatch: a title, one line and a QR code to the project page; needs no data and works offline; never added by default
)
KNOWN_CARDS = KNOWN_CARDS_0_3

# What a 0.2.0 dashboard showed, plus the schedule card (invisible until a schedule exists).
# Used only when migrating dashboards from config v1; wall dashboards also get connect_footer.
LEGACY_CARDS: tuple[str, ...] = ("env_tiles", "schedule", "chart", "markers", "sensors")

# Defaults for newly created dashboards (and a fresh install's default dashboards).
LAYOUT_DEFAULTS: dict[str, tuple[str, ...]] = {
    "tablet": ("env_tiles", "schedule", "chart", "markers", "sensors"),
    "phone": ("env_tiles", "schedule", "markers", "chart"),
    "wall": ("env_tiles", "schedule", "chart", "connect_footer"),
}

MAX_CARDS = 16
# Any well-formed id survives a load, so ids from a newer release (e.g. 0.4.0's spl_limits,
# contacts) are kept through a downgrade and re-upgrade; renderers skip ids they don't know.
CARD_ID_RE = re.compile(r"[a-z_]{1,32}")  # use fullmatch

# A few cards can appear more than once on a dashboard. The first is the bare id; further ones add
# "#2" to "#16" (globcon_meters, globcon_meters#2 ...). Everything that looks a card up by kind
# (KNOWN_CARDS, HALF_CAPABLE, the renderer) uses card_base(). An older build drops a "#n" id when it
# loads the file (it is not a well-formed id there) and shows the rest of the dashboard unchanged.
MULTI_CARDS: tuple[str, ...] = ("globcon_meters",)
INSTANCE_RE = re.compile(r"([a-z_]{1,32})#([2-9]|1[0-6])")  # use fullmatch


def card_base(card_id: str) -> str:
    """The card kind without any instance suffix: 'globcon_meters#2' -> 'globcon_meters'."""
    return card_id.split("#", 1)[0]


def valid_card_id(card_id) -> bool:
    """A well-formed id: a plain one, or a multi-instance card with a #2 to #16 suffix."""
    if not isinstance(card_id, str):
        return False
    if CARD_ID_RE.fullmatch(card_id):
        return True
    m = INSTANCE_RE.fullmatch(card_id)
    return bool(m) and m.group(1) in MULTI_CARDS


def is_instance_id(card_id) -> bool:
    """True for 'globcon_meters#2' style ids (not the bare first card)."""
    return isinstance(card_id, str) and INSTANCE_RE.fullmatch(card_id) is not None and valid_card_id(card_id)


def default_cards(layout: str) -> list[str]:
    return list(LAYOUT_DEFAULTS.get(layout, LAYOUT_DEFAULTS["tablet"]))


def legacy_cards(layout: str) -> list[str]:
    """The card list a dashboard from config v1 migrates to: today's look, unchanged."""
    return list(LEGACY_CARDS) + (["connect_footer"] if layout == "wall" else [])


def strict_cards_error(cards) -> str | None:
    """For the API (loading is lenient): a fixed-text problem with a submitted card list, or None."""
    if not isinstance(cards, list) or len(cards) > MAX_CARDS:
        return f"A dashboard can have at most {MAX_CARDS} cards"
    if any(not valid_card_id(c) for c in cards) or len(set(cards)) != len(cards):
        return "Card names must be listed once each"
    if unknown_cards(cards):
        return "Unknown card"
    return None


# Cards an installed add-on draws (see core/addons.py). Added at start-up; never part of a default dashboard.
ADDON_CARDS: list[str] = []


def register_addon_card(card_id: str) -> None:
    if card_id not in KNOWN_CARDS and card_id not in ADDON_CARDS:
        ADDON_CARDS.append(card_id)


def unknown_cards(cards: list[str]) -> list[str]:
    """Ids this build can't render (for the API, which refuses them; loading keeps them)."""
    return [c for c in cards if card_base(c) not in KNOWN_CARDS and card_base(c) not in ADDON_CARDS]


# Per-dashboard card size ("full" is the default and is never needed in the map). A card can be
# made half width only if it is listed here; add an id to allow another card later.
CARD_SIZES: tuple[str, ...] = ("full", "half")
HALF_CAPABLE: tuple[str, ...] = ("wall_clock", "ontime_timer", "ontime_rundown", "globcon_meters", "power", "pi_host", "about", "wifi")


def clean_card_sizes(v) -> tuple[dict[str, str], int]:
    """Lenient load: keep only allowed card ids with a known size. Returns (sizes, dropped count)."""
    if not isinstance(v, dict):
        return {}, 0 if v is None else 1
    out: dict[str, str] = {}
    dropped = 0
    for k, size in v.items():
        if valid_card_id(k) and card_base(k) in HALF_CAPABLE and isinstance(size, str) and size in CARD_SIZES:
            out[k] = size
        else:
            dropped += 1
    return out, dropped


def strict_card_sizes_error(v) -> str | None:
    """For the API: a fixed-text problem with a submitted size map, or None."""
    if not isinstance(v, dict):
        return "Card sizes must be a list of card and size"
    for k, size in v.items():
        if not valid_card_id(k) or card_base(k) not in HALF_CAPABLE:
            return "That card can't be made half size"
        if not isinstance(size, str) or size not in CARD_SIZES:
            return "Card size must be full or half"
    return None


# Site readings card (env_tiles): the tiles a dashboard can show, in the default order. An empty
# Dashboard.tiles means DEFAULT_TILES (today's set); "highs_lows" is only shown when chosen.
SITE_TILES: tuple[str, ...] = ("temperature", "humidity", "pressure", "speed_of_sound", "dew_point", "highs_lows")
DEFAULT_TILES: tuple[str, ...] = ("temperature", "humidity", "pressure", "speed_of_sound", "dew_point")
MAX_TILES = len(SITE_TILES) + 4   # room for ids from a newer release


def clean_tiles(v) -> list[str]:
    """Lenient load: keep well-formed ids once each, in order (ids from a newer release are kept)."""
    if not isinstance(v, list):
        return []
    out: list[str] = []
    for t in v:
        if isinstance(t, str) and CARD_ID_RE.fullmatch(t) and t not in out:
            out.append(t)
    return out[:MAX_TILES]


def strict_tiles_error(v) -> str | None:
    """For the API: a fixed-text problem with a submitted tile list, or None."""
    if not isinstance(v, list) or len(v) > len(SITE_TILES):
        return "Choose from the site readings listed"
    if any(not isinstance(t, str) or t not in SITE_TILES for t in v) or len(set(v)) != len(v):
        return "Site readings must be listed once each, from the choices given"
    return None
