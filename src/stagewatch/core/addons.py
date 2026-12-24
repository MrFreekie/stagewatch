"""Add-ons: optional extra integrations that live outside the Stagewatch source, in the data folder.

An add-on is a Python package in ``<data folder>/addons/<name>/``. Stagewatch imports it when it starts and
calls ``register(api)`` once. Whatever the add-on does, a fault in it is logged and never stops Stagewatch.

What an add-on can do, through the ``AddonApi`` it is given:

* ``api.add_integration(integration)``: a normal ``Integration`` (devices, entities, alarms, markers).
* ``api.router``: a FastAPI router, served at ``/api/addons/<name>/`` and open to admins only.
* ``api.set_snapshot(fn)`` and ``api.publish(payload)``: the data its dashboard card shows. It is sent to every
  dashboard (so it must hold nothing private), once with the snapshot and again whenever it is published.
* ``api.add_card(card_id)``: a card dashboards can show. The card is drawn by the add-on's own script.
* ``api.settings`` / ``api.save_settings()``: the add-on's own section of the saved settings (no secrets).
* the add-on's ``static/*.js`` and ``static/*.css`` files (in name order) are loaded by the dashboard, the card
  editor and the admin page.

The add-on folder is trusted code with the same rights as Stagewatch itself: only install one you trust, and
keep the data folder writable by the Stagewatch user alone. Symbolic links in the add-ons folder are ignored.
This module knows nothing about any particular add-on.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter

from . import cards

log = logging.getLogger(__name__)

FOLDER = "addons"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
MAX_ADDONS = 16
MAX_ASSET_BYTES = 1024 * 1024


class AddonApi:
    """What one add-on gets to work with."""

    def __init__(self, name: str, hub, folder: Path, emulate: bool) -> None:
        self.name, self.hub, self.folder, self.emulate = name, hub, folder, emulate
        self.router = APIRouter()
        self.card_ids: list[str] = []
        self.integrations: list = []
        self._snapshot: Callable[[], Any] | None = None

    @property
    def data_dir(self) -> Path:
        """The Stagewatch data folder (for the add-on's own files, e.g. a locked login file)."""
        return self.hub.data_dir

    @property
    def settings(self) -> dict:
        """This add-on's section of the saved settings: a plain dict, saved with ``save_settings()``."""
        return self.hub.config.addons.setdefault(self.name, {})

    def save_settings(self) -> None:
        self.hub.save_config()

    def add_integration(self, integration) -> None:
        self.hub.add_integration(integration)
        self.integrations.append(integration)

    def add_card(self, card_id: str) -> None:
        if not cards.valid_card_id(card_id) or "#" in card_id:
            raise ValueError("card id not usable")
        cards.register_addon_card(card_id)
        self.card_ids.append(card_id)

    def set_snapshot(self, fn: Callable[[], Any]) -> None:
        self._snapshot = fn

    def snapshot(self) -> Any:
        if self._snapshot is None:
            return None
        try:
            return self._snapshot()
        except Exception:  # noqa: BLE001 - an add-on must never break the snapshot
            log.exception("Add-on %s: snapshot failed", self.name)
            return None

    def publish(self, payload: dict) -> None:
        """Send ``payload`` (a dict, JSON-safe, nothing private) to every open dashboard."""
        self.hub.bus.publish(f"addon:{self.name}", payload)


@dataclass
class LoadedAddon:
    name: str
    folder: Path
    api: AddonApi
    version: str = ""
    title: str = ""
    error: str = ""
    assets: dict = field(default_factory=dict)

    def info(self) -> dict:
        return {"name": self.name, "title": self.title or self.name, "version": self.version, "error": self.error,
                "cards": list(self.api.card_ids)}


def _asset(folder: Path, ext: str) -> str:
    """All ``static/*.<ext>`` files of an add-on, in name order, joined (``addon.js`` and ``addon.css`` are the
    usual names; a script that registers things should sort last)."""
    out, total = [], 0
    try:
        for p in sorted((folder / "static").glob(f"*.{ext}")):
            if p.is_file() and not p.is_symlink():   # a link could point anywhere on the computer
                total += p.stat().st_size
                if total > MAX_ASSET_BYTES:
                    log.warning("Add-on %s: its .%s files are too large and were not all loaded", folder.name, ext)
                    break
                out.append(p.read_text("utf-8"))
    except (OSError, UnicodeDecodeError):
        log.warning("Add-on %s: a .%s file could not be read", folder.name, ext)
    return "\n".join(out)


def load_all(hub, emulate: bool = False, root: Path | None = None) -> list[LoadedAddon]:
    """Import every add-on in the add-ons folder. Never raises; an add-on that fails is listed with its error."""
    root = Path(root) if root is not None else hub.data_dir / FOLDER
    loaded: list[LoadedAddon] = []
    try:
        folders = sorted(p for p in root.iterdir()
                         if p.is_dir() and not p.is_symlink() and not p.name.startswith((".", "_"))) if root.is_dir() else []
    except OSError:
        log.exception("Could not list the add-ons folder")
        return loaded
    if folders and os.name == "posix":
        for guarded in (root, root.parent):   # anyone who can write here can run code as Stagewatch
            try:
                if guarded.stat().st_mode & 0o022:
                    log.warning("The folder %s can be changed by other accounts; add-ons run as Stagewatch, "
                                "so restrict it to the Stagewatch user (chmod go-w)", guarded)
            except OSError:
                pass
    for folder in folders[:MAX_ADDONS]:
        name = folder.name
        if not NAME_RE.match(name) or not (folder / "__init__.py").is_file():
            log.warning("Add-on folder %r skipped: it needs a lower-case name and an __init__.py", name)
            continue
        api = AddonApi(name, hub, folder, emulate)
        entry = LoadedAddon(name, folder, api)
        mod_name = f"stagewatch_addon_{name}"
        try:
            spec = importlib.util.spec_from_file_location(mod_name, folder / "__init__.py",
                                                          submodule_search_locations=[str(folder)])
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
            entry.version = str(getattr(module, "VERSION", ""))[:20]
            entry.title = str(getattr(module, "TITLE", ""))[:60]
            module.register(api)
            entry.assets = {"js": _asset(folder, "js"), "css": _asset(folder, "css")}
        except Exception as exc:  # noqa: BLE001 - one broken add-on must not stop Stagewatch or the other add-ons
            log.exception("Add-on %s failed to load", name)
            entry.error = f"Did not load ({type(exc).__name__})"
            sys.modules.pop(mod_name, None)
        loaded.append(entry)
        if not entry.error:
            log.info("Add-on %s loaded from %s", name, folder)
    hub.addons = loaded
    return loaded
