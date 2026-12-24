# Developer notes

## Browser layout tests (optional)

These open the dashboards and Admin in a real browser at phone (375x812), tablet (768x1024) and wall (1920x1080) sizes, in Day and Night. They check for sideways page scrolling, over-tall cards, a header that is too big on a phone, touch targets under 44 px, text contrast under 4.5:1, console errors, and that every Admin tab draws after login.

They are not part of the normal test run. They need Playwright and its Chromium, and only run when you ask with `-m ui`:

```bash
uv pip install playwright==1.64.1
uv run python -m playwright install chromium
uv run pytest -m ui tests/ui
```

Without `-m ui`, or without Playwright, the tests skip and the normal suite is unchanged. A full run takes about 1.5 minutes. Each run starts its own emulate-mode server on a free port with a temporary data folder and sets the first-run Admin PIN itself.

The Nightly workflow runs them on a manual trigger (Actions, Nightly, "Run workflow") and on the nightly schedule, in a separate `ui` job that does not hold up promotion.

Known finding: on the wall layout the Power card (about 3,700 px) and the Power tree card (about 1,800 px) are far taller than the 1,500 px cap, because the wall cannot fold them. `KNOWN_TALL_ON_WALL` in `tests/ui/test_layout.py` lists them so the test stays green; remove them from it once they are fixed.

## How readings are stored

`Recorder.record_state` thins what it writes (constants beside `HEARTBEAT_S` in `core/recorder.py`): a changed value is written at once, an unchanged one only as a heartbeat row every `UNCHANGED_HEARTBEAT_S` (60 s), and a changed calculated `site.*` value at most every `SITE_MIN_INTERVAL_S` (10 s). The schema is unchanged and dense rows from older versions read as before.

Rules for readers: never assume one row per second; a reading holds until the next row (as the show report does, up to its 120 s `HOLD_S`), and a longer silence is a gap, never filled in. Keep the heartbeat inside that hold and the main chart gap (90 s, or more on a long span or for a slow sensor: `SW.chart.gapSeconds`). Averages per time bucket are of the stored rows, so with steady values they are not weighted by time; extremes are unaffected, as every change is stored.

## Add-ons

An add-on is a folder, `<data folder>/addons/<name>/`, with an `__init__.py` that defines `register(api)`. The name is lower case
(`a-z`, `0-9`, `_`, up to 32 characters; up to 16 add-ons). It is loaded once at start-up, after the built-in integrations, by
`core/addons.py`. Optional module values: `VERSION` and `TITLE`. Add-ons run as Stagewatch itself, so keep the data folder writable by the Stagewatch account only. To load none, start with `--no-addons`, or set `addons_enabled: false` in `config.yaml` and restart; symbolic links in the add-ons folder are ignored.

`api` (an `AddonApi`) gives the add-on:

- `api.hub`, `api.folder`, `api.data_dir`, `api.emulate`.
- `api.add_integration(integration)`: an ordinary `core.plugin.Integration`.
- `api.router`: an `APIRouter` served at `/api/addons/<name>`, admin only.
- `api.settings` and `api.save_settings()`: this add-on's section of the config file (`addons.<name>`). Keep secrets out of it; use your own locked file under the data folder.
- `api.add_card(card_id)` and `api.set_snapshot(fn)`: a dashboard card, and the data it receives (also in `/api/snapshot` under `addons`).
- `api.publish(payload)`: a live message to the dashboards (bus topic `addon:<name>`).

The page scripts: every `static/*.js` (name order) and `static/*.css` of an add-on is served joined at `/addons/bundle.js` and
`/addons/bundle.css`, after `common.js`. A script calls `SW.addons.registerCard({...})` and `SW.addons.registerAdmin({...})`
(see `web/static/addons.js`). Text goes in with `textContent` / `SW.h` only.

An add-on that raises on load gets a fixed error in Admin and the rest carry on. Add-ons run with Stagewatch's own permissions: only install add-ons you trust.
