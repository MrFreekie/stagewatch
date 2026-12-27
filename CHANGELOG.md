# Changelog

All notable changes to Stagewatch are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the
project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html):

- **MAJOR**: breaking change to the OSC/API/config contract, or a config/database
  change that can't be migrated automatically.
- **MINOR**: new integrations, features, dashboard cards (backwards compatible).
- **PATCH**: fixes only.

Add entries under **[Unreleased]** as you work. `scripts/bump_version.py` turns
them into a dated release section and tags the commit.

## [Unreleased]

### Fixed

- **A settings save that fails is no longer left running.** When Stagewatch could not write its settings file (disk full or read-only), the Admin page showed an error but the hub kept using the new value, which vanished at the next restart or was saved by accident with a later change. Now the change is undone, the page says "Not saved: ... Nothing has been changed", and the screens carry on with the old settings. This includes setting the first admin PIN and the sound level settings, which no longer reach the running Smaart connection when the save is refused. Tested with a simulated full disk only, not a real one.
- **Acknowledge only covers the alarms on the screen you pressed it on.** An alarm that appeared after the screen last updated used to be silenced unseen. It now keeps sounding until someone sees and acknowledges it. A screen still running an older page keeps the old behaviour (acknowledge everything) until it reloads.
- **One failing dashboard card no longer freezes the cards after it.** Each card is now drawn on its own. A card that fails shows the header as Error until that card draws properly again, instead of flicking back to Online.
- **A very large history file no longer stops Stagewatch starting after a power cut.** The start-up check of the history file is now limited to 45 seconds. If it runs out of time, Stagewatch starts without it and shows a notice. This was suspected from timings on a fast machine and has not been tried on a real Raspberry Pi with a large history.

### Changed

- **The wall screen now pages through its cards instead of running far below the screen.** A wall cannot scroll, so with a full set of cards (over 12,000 px tall in the demo) only the first screen was ever seen. The wall now shows one screenful of whole cards at a time and moves on every 15 seconds, with a "2 / 5" marker in the bottom corner. The alarm bar stays in place on every page. A card taller than the screen (the Power card, for one) gets a page of its own and glides slowly down through itself. When something is in alert, the page that holds it comes round twice as often. If everything fits on one screen, nothing pages. Add `?page=30` to the wall address to change the seconds per page (5 to 120), or `?page=0` to turn paging off. The Edit cards preview is not paged. Checked in headless Chromium at 1920x1080 only: not on a real wall screen or a Raspberry Pi, and not at 4K or older 4:3 screens.

- **Screens are dark by default.** Dashboards, Admin and the other pages used to switch to the light look whenever the tablet, TV or PC reported "light" (or no preference), so a wall screen could glow near-white in a dark venue. They now stay dark unless someone chooses otherwise. Each dashboard has a new **Screen look** setting under Admin, User dashboards, Edit cards: **Dark** (the default), **Light**, or **Match the device** (the old behaviour). The Day / Night button on a screen still works and a tap is remembered by that browser, and it wins over the dashboard's setting. The Edit cards preview always shows the saved setting. Existing dashboards become dark; set **Match the device** to keep the old behaviour. The setting is saved as `theme` on each dashboard (additive; an older build ignores it and follows the device again). Checked in headless Chromium only, not on a real wall screen or in a real dark venue.

### Fixed

- **Light theme alarm labels: the contrast check was wrong, not the labels.** Three browser layout checks failed in the Day theme because the alarm bar's tinted backgrounds (`color-mix()`) were read with the wrong scale, making them look near-black and the dark labels unreadable (about 1.2:1). The labels on those backgrounds are readable in both themes; only the test's colour reading was fixed, and a new check shows each alarm-bar level in Day and Night so a real contrast problem there is caught. No change to what the screens show. Checked in headless Chromium only, not on a real wall screen.

### Added

- **History files card (Admin, Show day).** Lists every recorded day with a rough size, shows the free space on the disk that holds the history (and a guess of how many more days fit), and downloads the days you tick, one day or a group (up to 62), as a single `.sqlite3` file: a backup of the history you keep somewhere else. The same card loads such a file back in: it is checked first, shows what is new, and only adds days not already here (so loading twice changes nothing). A loaded file is treated as untrusted: only readings, markers, alarms, running order and device log lines are taken, text is cleaned and capped, impossible values and files with triggers or views are refused, and settings, PINs, OSC actions and add-ons are never read from it. Nothing is deleted. Downloads and loads are refused when there is not enough free space. Not yet tried on a real show PC or a Raspberry Pi, and not timed on a full day of real readings. See [History files](docs/admin/history-files.md).
- **Add-ons (for installers and developers).** Stagewatch can now load private add-ons from `<data folder>/addons/<name>/` at start-up. An add-on is a folder with an `__init__.py` that defines `register(api)`; it can add an integration, its own admin endpoints (under `/api/addons/<name>`, admin only), dashboard cards and an admin card (from its `static/*.js` and `*.css`), keep its own settings in the config file under `addons`, and publish live data to the dashboards. An add-on that fails to load is listed with a fixed error and never stops Stagewatch or the other add-ons. Host, address, serial and user-name settings of add-ons are left out of the diagnostics download. With no add-on installed nothing changes. See [Add-ons](docs/developer-notes.md#add-ons).
- **UPS network cards (experimental).** A new integration and a new **UPS** dashboard card read APC, Eaton and other UPS network cards over SNMP (v1, v2c or v3, read only): on mains or battery, battery charge and runtime, load, input and output volts and hertz, battery temperature and the last self-test. One tile per UPS, with a status word and symbol (OK, CHECK, ON BATTERY, OFFLINE, Starting; never colour alone); an offline UPS keeps its last values, dimmed and struck through, with how long ago they were true. Going onto battery, coming back, a low or faulty battery, a battery to replace, a self-test result and a card going away and back are marked on the timeline, and the same conditions are silent notices. Readings are Equipment and never count towards the site averages. Add a UPS under Admin, Integrations, Add integration, UPS network card (up to four, private addresses only; Test shows the model, firmware and name, never the serial number). The community string and SNMPv3 keys are stored as plain text in the config file, never shown back, and left out of the diagnostics download. Tick **UPS** under Admin, User dashboards, Edit cards; it is never added by default. `--emulate` adds a simulated UPS that has a power cut every ten minutes. The settings are saved as `ups_devices`; older versions ignore the list and drop it the next time they save. Adds the `pysnmp` package. Not yet tested on a real card. See [UPS network cards](docs/integrations/ups.md) and [the card](docs/cards/ups.md).

- Shelly receiver hardening (found in a security review, before any release). A device is now read only from the address it was added at; a message from another address is not read and the admin page offers "now sending from <address>, accept?" (nothing is followed automatically, and no config is saved per message). The found list pins the first address a device was seen at and warns if it is later heard from another. A connection must send something from an added device within 10 seconds, and one that opens with a bad message is closed at once; 8 of the 32 connection slots are kept for the addresses of added devices; a full found list never pushes out a recently seen entry; unknown-device log lines are capped. Huge numbers (more than 20 digits, or too large for a float) are refused or treated as missing, an error while using a message counts as a bad message (logged once a minute, no traceback) and is never kept, and impossible values (a temperature outside -40 to 85 °C, signal outside -120 to 0 dBm, battery volts, meter readings beyond what is physically possible) become gaps. Adding a device takes it off the ignore list and an added device cannot be ignored. Still **not tested on hardware**.
- Shelly devices can now send to Stagewatch, as an opt-in extra to polling (which stays the default). Admin, Integrations, "Shelly devices that send to Stagewatch" switches on a receiver at `/shelly/ws`; a Shelly with "Outbound WebSocket" set to that address shows up on a found list, and you add the ones you want. Stagewatch only listens: it sends a device nothing and never switches, restarts, updates or resets it. The receiver is limited (32 connections, 4 per address, 10 new connections a minute per address, size and rate caps, browsers refused), only adopted devices are read, and the found list keeps component names only, in memory. Readings are not encrypted or signed, so another device on the network could pretend to be a sensor; the admin page and the guide say so. New: Shelly H&T Gen3 temperature, humidity and battery (Environment, left out of the site average until ticked in Calibration, a quiet notice at 20 % battery, Missing after the wake interval plus a margin, never a back-filled gap), and a Pro 3EM or other meter can be read from what it sends. Emulate mode simulates two H&T sensors and a pushing three-phase meter, with a skipped-wake and a dropped-socket fault. The meter's own one-minute min/max records ("highest this show") are not built yet: the reply shape is not documented in what we have, so the read-only request list is unchanged. **Not tested on hardware**: see the unconfirmed list in [Add a Shelly that sends to Stagewatch](docs/integrations/shelly-push.md). Config is additive (no schema change); an older build drops the new keys on its next save.
- **Show report: power extras, sound level limit chart and past crash days.** In the report's **Power** section, each current reading shows its **limit** (the lower of the breaker or fuse and the device rating) with the highest and mean as a percentage of it, and says **high load** at 80% or more or **over** the rating; a reading with no rating set says so and gets no percentage. Where an earth leakage reading exists there is an **Earth leakage** chart and a **rising, falling or steady** note (first quarter against last quarter of the range, and only with 30 minutes or more of readings). A **Generator** table gives the highest site demand in the range, the smallest generator that keeps to your loading limit, the next standard size up and, if you set a size, how loaded it was. Rows only appear where readings exist: a gap stays a gap, never zero. The **Sound level** section gets a **Limit over time** step chart from the limit changes (a limit with no time window leaves a gap where none was set; a cleared show override falls back to the event limits). The CSV/ZIP gains `leakage_1min.csv`, `generator.csv` and `spl_limit_steps.csv` and new columns in `power.csv`. In Admin, the Show report card has **Past crash days**: the days Stagewatch stopped without a clean stop (read-only, from the run records already kept), each with a button to open that day's report. Ratings are the ones set now, not on the day. Read-only; the leakage trend and generator rows are not yet tested on real kit. The demo day (emulate mode) now includes limit changes, a leakage reading and site demand. No config or database change.
- **Several GLOBCON cards on one dashboard.** In Admin, User dashboards, Edit cards, **Add another GLOBCON card** puts a second (third, up to sixteen in all) DirectOut GLOBCON card on the same dashboard, each with its own controller, channels, Meters or Lights display, lights and card width; **Remove** takes one off again. For example a Lights card for the intercom next to a Meters card, or two controllers on one wall. Stagewatch still listens once per controller, however many cards show it, and the 16-card limit counts every card. Saved settings are additive (config and database versions unchanged): an older build drops the extra cards and shows the first one as before. In emulate mode the wall shows a Meters card and a Lights card. Not yet tested on real kit.

- **GLOBCON Lights mode.** The DirectOut GLOBCON card has a second display, chosen in Admin, User dashboards, Edit cards (**Display**): one big square per ticked channel that lights in its own colour at or above a threshold and is dull below it, with an icon and the channel name as large text, a tick and the word ON (or "off"). Each channel has its own threshold (dB as GLOBCON reports it), colour, icon and hold time (instant, or 0.5 to 10 seconds); a square that is on stays on until the level is 2 dB under its threshold. If the levels stop arriving the squares are hatched and say "no data" and how old, never dark. Display only: no alarm, no sound, nothing sent to GLOBCON. Additive saved settings (an older build ignores them and shows meters); no schema change. Not yet tested on real kit, and the metering scale per channel type is still unchecked.

- **Host name check.** Stagewatch now only answers a request whose address is an IP address, `localhost`, a single-word computer name, a `<name>.local` name or a name listed under `allowed_hosts` in `config.yaml`; anything else gets a plain "not allowed" (421). This stops a web page on the internet from steering a browser on the show network to Stagewatch by a name it controls. Opening Stagewatch by IP, `.local` or computer name works as before; a router-assigned name such as `showpc.lan` needs adding to `allowed_hosts`. No change to saved data beyond that optional list.

- **Today's lows and highs, and a choice of site readings.** The Site readings card can now show today's lowest and highest temperature, humidity and pressure, each with its time, worked out from the readings recorded since midnight at the site ("n.a." where nothing was recorded). In Admin, User dashboards, Edit cards, **Choose readings** lets you tick which tiles each dashboard shows and put them in order. The default set is unchanged and the lows and highs tile is off until you tick it. Not yet tested on real kit.
- **"Reads well above the others" note.** Between 05:00 and 21:30 site time, a temperature sensor that reads 4 °C or more above the middle value of all the sensors (three or more) for 10 minutes, or warms by 3 °C or more in 10 minutes, ending 2 °C or more above the others, while they do not follow, gets a calm note under the Site readings tiles ("direct sun or a heat source?"), with a fold that explains why. It is left out of the site temperature while flagged (never half or more of the sensors, and never the only sensor), and clears itself once it has been back within 2 °C for about 5 minutes. Advice only: no alarm, sound or marker. No change to saved data. Not yet tested on real kit.
- **Battery voltage beside the battery level.** The Battery column of the Sensors card shows a node's battery voltage next to its level, for example `87 % · 3.98 V`, and says **getting low** in amber under 20 %. Read-only; ESPHome voltage readings are now recognised as voltages. No charging state is worked out. Not yet tested on real kit.
- **Condensation risk card, checked against the physics.** "Dry" is gone because it was misleading: the bands are now Condensing (under 1 °C), Near saturation (1 to 4), Moderate (4 to 10) and Low risk (10 or more, for kit at room temperature), and each line states the number. Kit within 3 °C of the dew point now counts as close, and below 0 °C the card compares kit with the frost point when that is higher. The small print notes that infrared readings on shiny metal read low.
- **Header internet icon.** Dashboards and Admin now show "Internet", "No internet" or "Not checked" (a word and a symbol, never colour alone). Every 5 minutes Stagewatch sends one small request to github.com, the place the updater already uses, with no site name, version or other identifying detail. "No internet" needs two checks in a row, and it is information only: no alarm, no notice, no marker. It is on automatically for a managed install and can be set to On or Off under Admin, Internet check. Hidden on the wall layout. Not yet tested on real kit.
- **Wi-Fi card.** Shows the crew internet: network name, password and a QR code that joins it on a phone, drawn on the dashboard itself so it works offline. Up to six networks are allowed (Crew, Artists, Production office), each with a label and a note such as "2.4 GHz only". A network can hide its password and show the code only. Add the networks in Admin, Wi-Fi. The card is off by default, can be half width, and a dashboard only receives the passwords if it has the card. Only share guest or crew internet here, never the network your show equipment runs on. Not yet tested on real kit.
- **Condensation risk card.** Shows the site dew point and how far the air temperature is above it, in plain words (Condensing, Near saturation, Moderate, Low risk for kit at room temperature), and warns that kit colder than the dew point will fog up. Tablets and phones have an optional kit temperature box that says whether that kit is below the dew point; the figure stays in that browser. Site readings only, no alarm, sound or marker, and "No reading" when there is no data. A guide, not a guarantee. Add it under Admin, User dashboards, Edit cards. Not yet tested on real kit.
- **RME interfaces (12Mic), experimental.** A new integration and a new **RME interfaces** dashboard card, with one tile per RME unit: a status word with a symbol (OK, CHECK, WARNING, OFFLINE, Starting; never colour alone), the core temperature, PSU 1 and PSU 2 as On or Off, the clock source and whether it is locked, the active and loaded preset (flagged when they differ), how many AVB streams are active, and anything the unit itself is unhappy about. A unit that goes away keeps its last values on screen, dimmed and struck through, with how long ago they were true, and nothing is filled in. It only listens to each unit's status and never sends it anything, so it cannot change gain, 48 V, presets or the clock. Changes (a lost power supply, a clock change, a different preset, a unit going away and coming back) are marked on the timeline as they happen. Temperature and power supplies are Equipment readings and never count towards the site averages. Every notice is silent. The wall shows the name, status, temperature and power supplies, and the channel names (the first 12). Add units under Admin, Integrations, Add integration, RME interface (up to eight, private addresses only; Test shows the model, firmware and name, never the serial number). Tick **RME interfaces** under Admin, User dashboards, Edit cards; it is never added by default. `--emulate` adds two simulated units. The settings are saved as `rme_devices`; older versions ignore the list and drop it the next time they save. Tried on one 12Mic only; other RME units are not tested. RME units have no login, so keep their network separate. See [RME interfaces](docs/integrations/rme.md) and [the card](docs/cards/rme-units.md).
- **RME interfaces: channel names.** The card lists the names set on each RME unit's analogue inputs (for example `RF Mic 1`) with the channel number: open on a tablet, folded under **Channel names** on a phone, and the first 12 followed by `+N more` on the wall. The names show on every dashboard that has the RME card, so put nothing private in a channel name. Only the names are read; gain, 48 V and phase are not. A name over 40 characters is left out.
- **Set the clock from this device (Raspberry Pi).** A new **Clock** card in Admin (Setup and system tab) shows the Pi's time, this device's time, the difference, whether the Pi has network time and its time zone, and a **Set the clock from this device** button, for a Pi with no internet and no clock battery. The page measures the delay to the Pi several times and uses the quickest answer. A change of more than 5 seconds is confirmed first, naming the jump, and changes closer than a second are left alone. If the Pi has a hardware clock (RTC) the time is written to it too. A marker `Clock set from a browser (was ... s)` is added to the show. Readings already saved keep their times (no back-fill), so do this before the show. A small root-owned helper and a sudo rule that allows only that file are set up only if you ask: `install.sh --clock-button`, or the one line the card shows when it says **Not set up on this Pi** (`deploy/pi/install-clock-helper.sh`, run from your own checkout, never from `/opt/stagewatch`; it also has `--uninstall`). In Emulate mode the button is a dry run. See [SECURITY.md](SECURITY.md) for what it allows. No change to saved data. Not yet tested on a real Pi.
- **Known limitations page.** [docs/known-limitations.md](docs/known-limitations.md) lists what Stagewatch only estimates, what it cannot see, the platforms tested and what is not yet tested on real kit. It is linked from the README.

### Security

- **Admin pages cannot be framed by other sites** (`X-Frame-Options` and `frame-ancestors 'self'` on Admin and the dashboard editor; dashboards can still be embedded). **Add-ons can be switched off:** `--no-addons` for one run, or `addons_enabled: false` in `config.yaml` (restart) to load none; the add-on scripts are now served with `nosniff`.
- **Admin login and sessions.** Wrong PINs are now counted for each device, with a higher limit across all devices together, so one device's wrong guesses no longer stop everyone else logging in. The current-PIN check when changing the PIN uses the same limit. Logging out, first-time setup, changing the PIN and `stagewatch reset-admin-pin` now end every session that was open before. Logging out on one device therefore asks the others to log in again.
- **Backups and add-ons.** Backup folders and the settings and key files inside them (and files put back by a restore) are now readable by the Stagewatch account only, where the file system supports it. The session key is created private from the start. Add-on folders and files that are symbolic links are ignored, and Stagewatch logs a warning at start-up if the add-ons folder or the data folder can be changed by other accounts. Existing backups keep their old permissions; restrict `<data folder>/backups` yourself if other people use the computer.
- The Raspberry Pi clock button is now opt-in (`install.sh --clock-button`); `--no-clock-button` is still accepted and does nothing. The Clock card and the docs now tell you to run `install-clock-helper.sh` from your own Stagewatch folder (`cd ~/stagewatch && sudo bash deploy/pi/install-clock-helper.sh`), never from `/opt/stagewatch`, which the service owns; the script refuses to run from there.
- RME firmware versions are shown in Admin only, not on dashboards. The RME **Test** button only tries ports 80 and 443 or the port of a unit already added.
- Today's highs and lows are kept for 30 seconds and worked out off the main loop; a manual internet check is skipped while one runs and limited to one every 5 seconds.
- Admin settings now refuse NaN and infinity (offsets, alarm limits, chart range), site names over 100 characters or with hidden characters, empty OSC hosts and more than 16 OSC destinations.

### Changed

- **The history grows far more slowly.** A reading that has not changed is now saved again only every 60 seconds (the calculated site values at most every 10 seconds) instead of every second; a changed reading is still saved at once, and a source that goes quiet still shows as a gap. Charts, today's lows and highs, reports and exports read the same results. Old histories are read as before and nothing is converted.

- **GUI review fixes.** The Power card folds each meter's per-phase load, voltage and frequency bars behind "Per-phase detail" and shows one line above them ("All circuits OK" or what needs a look); the wall always shows the bars. The phone header is two rows with a word on every status chip and a small "Sound On/Off" button. Chart ranges, List/Diagram, Add marker and fields are 44 px tall on touch screens. Barometer scale text is larger. Wall dashboards use the full width. A lone last site tile fills the row on a phone, and a trend line only draws with enough readings. Edit cards greys out the unticked cards at 16 ("Maximum 16 cards"), cleans the error text and warns that a wall screen does not scroll.
- **Admin wording.** Plainer Site and Clock labels ("Smoothing (seconds)", "Ignore odd readings", "Distance for time difference (m)", "Computer time", "Clock matches the network"), "Hardware and offsets" for the calibration card, hints on the ESPHome adopt form, labels on the dashboards table and Change PIN fields, and a contacts empty state a viewer can act on.


- **QR codes use the lowest error correction level (L).** The Wi-Fi card and the About Stagewatch card now draw a smaller, simpler code that is quicker to scan from a screen. A scratched or glary screen is a little more likely to fail to scan.
- **Updated parts Stagewatch is built on.** FastAPI 0.162, aioesphomeapi 46.22, certifi and the GitHub setup-uv action are newer versions. Nothing to do.
- **Admin tidy-up (GUI review):** the alarm log shows one line per alarm with raised and cleared times and no "(silent)" tail; the Site and Device errors long paragraphs sit under "More detail", with a one-line Stop, Alert and Advisory key; the Add integration pop-out closes when you change tab; Load Checker and "Dropped out" wording; the Admin header link and Log out are 44 px on touch screens; the RME "Off" power supply is no longer underlined; the phone Wi-Fi QR code is smaller.

### Fixed
- **UPS no longer shows a green OK when it has told Stagewatch nothing useful.** A UPS card that answered with neither an output state nor a battery charge (a card of another make than the one chosen, a changed firmware, an SNMPv3 user whose view hides the UPS) showed OK, "Receiving readings", with every figure a dash. It now shows OFFLINE with "The card answered but gave no UPS readings". An output state of "unknown", "sleeping", "rebooting" or a code Stagewatch does not know now gives CHECK and a notice, and the tile shows a dash instead of "On mains"; a card that answers the battery but not the output state also gives CHECK. Tried with simulated card replies only: real APC and Eaton cards, and SNMPv3 views that hide objects, have not been tried.
- **A history that cannot be saved is now announced.** If the history database refuses writes for a minute (a memory card that went read-only, a locked or failing disk) a notice says nothing new is being recorded, whatever the free space shows; it clears when saving works again. Before, only a nearly full disk was announced and the record stopped with no sign. Pressing Acknowledge while saving fails now still silences the alarm and tells every screen (it used to fail with an error and leave other screens sounding). Tried with a database made read-only in a test, not on a real failing card.
- **An alarm or outage still active when the next show day starts is in that day's record.** Day 2's alarm log, report and Device errors page said "no alarms, no outages" for a Stop alarm or an offline node that began on Day 1 and was still on. They now list it as already active at the start of the day.

- **Open charts no longer freeze the live readings, and one mistyped OSC address no longer stops OSC output.** Dashboards ask for history on timers (every 15 to 60 seconds); on a long show each request scanned the history on the same thread as the live feed, alarms and the one-second check, so every screen's numbers could stall for a few seconds. History is now read on its own thread, each entity once however often it is named, and at most two requests at a time. A destination such as `192.168.1..10` was accepted by Admin and then ended OSC output to every destination until the next restart, with no error shown. Admin now refuses a host that cannot exist, any other failure is shown as the last error and skipped, and output carries on (and the error clears once sending works). Host names for OSC output and OSC actions (for example `qlab.local`) were looked up on the main thread on every send, so a laptop that was asleep could hold up alarms and screens for the length of the lookup. A name is now looked up at most once a minute with a short wait (0.3 s); one that does not answer is skipped for 30 seconds and its message reported as not sent, and its answer is used as soon as it arrives. Tested with a simulated slow lookup only: not tried with a real unanswered mDNS name, and not timed on a Raspberry Pi with a weeks-long history.
- **Wrong chart figures since readings were stored once a minute.** Chart, trend and sparkline averages counted stored rows, not time, so on long spans (12 hours, the whole show, several days) a quiet stretch (one row a minute) counted far less than a busy one (a row a second): a power chart could read 2003 W where the true mean was 1335 W. Each reading now counts for the time it held (up to 90 seconds; a longer silence stays a gap), and a quiet minute still counts in the busy bucket after it. Short spans and dense data read as before. Not tried with a real meter or on a Raspberry Pi.
- **Power figures after a restart.** The day's peak demand, average demand, load factor and "Not reading" gaps on the Power card were rebuilt from rows stored once a minute and treated every steady stretch as a gap, so the day's peak was lost. The rebuild now joins rows up to a minute and a half apart. The cost: a real silence shorter than that is no longer marked as a gap in the rebuilt figures. Not tried with a real meter.
- **Short report excerpts said "no readings recorded".** A range of under a minute, or one starting inside a steady stretch, found no stored row and dropped the temperature, humidity, pressure, power and sound rows. The reading still holding at the start of the range now counts from the start.
- **Saving Threshold alarms while a node is not connected no longer blanks that node's limits.** A limit on an entity the hub does not list at the moment (an ESPHome node that has not connected since start-up) now stays in the drop-down as "<entity> (not connected now)", so Save thresholds keeps it. Before, the save wrote an empty entity and the limit stayed listed and On but could never alarm. The server now also refuses a limit with no entity.
- **Alarms that were easy to miss.** (1) An alert or stop is never a silent grey notice any more: UPS on battery or a low or faulty battery, an RME power supply off, a Shelly voltage or frequency outside the UK limits and any other alert-level line now show in the alert or stop colours, beep when sound is armed, add an `ALARM:` marker to the timeline and can be acknowledged. Advisory lines (a Pi short of power, an SPL notice, a node offline) stay quiet notices. (2) The alarm bar now stays on screen while the page scrolls, just under the header on phones and tablets and at the top edge on the wall layout; a long list scrolls inside the bar instead of covering the page. (3) An alert or stop that clears by itself before anyone acknowledged it now stays in the list as "cleared hh:mm, not acknowledged", quietly (no beep), until someone presses Acknowledge; if it comes back first it raises again. An acknowledged alarm that clears still leaves at once, and removing a UPS, RME unit or Shelly meter drops its lines outright. If a UPS network card or RME unit goes quiet while an alert is on (a power cut can take the card down), the line says "contact lost hh:mm while this was on: it may still be" rather than "cleared". The alarm frame gains `cleared_at` (`null` while the condition is on) and `lost` fields. Checked in tests and in headless Chromium in emulate mode (bar position at scroll); **not yet tried with a real UPS power cut, an RME unit or Shelly meter, or on a real phone, tablet or wall display**.
- **Loading a history file no longer stops Stagewatch for seconds at a time.** A loaded show was written in one long database transaction, so the live recorder, the one-second checks and the dashboards waited for it in 5 second stalls. It is now written a few thousand readings at a time with a pause between batches, under a temporary name that is only replaced by the real one when the whole show is in; a load that stops part way removes what it wrote, and if Stagewatch is killed mid-load the half-written day is hidden and removed at the next start. Timed with a synthetic 2 million reading day on a development machine: the 5 second stall and the lost seconds of live readings are gone. Not yet tried on a real show PC or a Raspberry Pi.
- **"Add warnings" on a power meter, or removing it, no longer deletes the load alarms of another meter** whose id starts with the first one's (for example meters "Rack" and "Rack B").
- **A config file that is not a Stagewatch config no longer wipes the admin PIN.** A `config.yaml` holding only someone else's settings (for example `foo: bar`) used to load as a blank config with no PIN, and the next save also overwrote the good `.bak`. It is now treated as unreadable: the previous good config is restored from `config.yaml.bak`, or the file is kept aside as `config.invalid.yaml` and network onboarding stays closed.
- **A damaged history database no longer stops Stagewatch starting.** If SQLite reports the file as not a database or malformed, it is renamed `stagewatch.sqlite3.corrupt-<time>` (never deleted, with its `-wal` and `-shm` files) and a new database is started, with an error in the log. Only genuine damage is treated this way: busy, locked, read-only or full-disk errors and a failed migration step stop the start as before and leave the file alone. Earlier history is not shown until that file is recovered; it has not been tried on a real damaged database from a show computer.
- **A torn update history no longer loses the record or reuses its numbers.** An unreadable `history.json` in the updater's state folder is kept as `history.corrupt-<time>.json`, and the next entry carries on well past the highest number found in it (a tear can cut an id short), so rollback and the "new since" check cannot pick the wrong entry.
- **Dashboard chart gaps are honest on short and long spans.** The main chart broke a line only where two points were more than 5 minutes apart. A 4 minute drop-out was bridged with a straight line, and on a span of more than about 50 hours the averaged points are further apart than that, so every line was cut into dots. The break is now 90 seconds (unchanged readings are stored once a minute), at least three point-spacings on a long span, and 2.5 of the sensor's own spacings for a node that reports less often than once a minute.
- **A config cut short at a line boundary no longer loses the admin PIN.** A save writes every section, admin included. A file that lost its `admin` section (cut off earlier in the file) while the last good copy had a PIN is now restored from `config.yaml.bak`; the cut file is kept as `config.invalid.yaml`.
- **A history database damaged by bit rot is found at start-up, and you are told.** After a start that followed an unclean stop, SQLite's quick check runs before the database is used; a damaged one is set aside as described above. Whenever a database is set aside there is a notice in the header, a marker on the timeline and an entry in the show report's system events. Stagewatch starts a new, empty database rather than restoring a backup.
- **Low disk space is announced.** Below 500 MB free on the disk holding the history, a quiet notice (fixed text; the figure is in the log) appears (checked at start and every five minutes) and an error is logged. A start that fails because the disk is full or read-only now logs one clear line instead of a traceback on every restart. Stagewatch still never deletes history by itself: how much history to keep is yours to decide.
- **An automatic clock change is noticed.** A computer with no battery clock that gets network time during a show (or any clock change made by hand outside Stagewatch) is detected within a second: a marker, a log line and a system event say how far it moved, and the timers that depend on the clock move with it. If the current show is under an hour old when the clock moves forward by a day or more, its start moves too, so the day report is no longer refused as far too long. Readings already saved keep their old times. Not tested on a real Pi without a clock.
- **A power cut in the middle of an update is undone at the next start.** The launcher now writes `applying.json` before it changes anything and removes it once the result is in the update history. If it finds one at start-up, it puts the install back on the commit it came from (restoring the data backup if that update had changed the database), and records "rolled back: interrupted". If that recovery itself fails, the launcher still starts the server, sets the journal aside as `applying.failed.json` and records the failure. A kill after the result was recorded does not undo a good update. Tested with a simulated interruption, not with a real power cut.
- **The show report no longer lists false outages for slow sensors.** A reading counted for 120 seconds at most, so a node that sleeps five minutes between readings showed a gap after every one (about 40 % coverage over 12 hours). A reading now counts for 120 seconds or 2.5 times the sensor's usual spacing (the lower quartile of its last few, so an outage does not count as usual), whichever is longer, up to an hour. A real outage is still a gap; a one-minute sensor is now held 150 seconds. Coverage figures for such sensors change slightly.
- **Failed backup folders are cleaned up.** A backup cut short (for example by a power cut) left a folder, with a full database copy, that no manifest listed and so never counted against the ten kept. Folders with no manifest and older than six hours are now removed by the next backup; `displaced-*` folders are never touched.
- **A failed sensor read can no longer blank the dashboards.** A reading that is not a number (NaN or infinity, which a sensor can send when a read fails) is now treated as "not available" for every kind of sensor, as it already was for sound level. Before, one such value made the snapshot fail and open screens stop updating.
- **One bad sensor can no longer stop the alarms.** Each step of the once-a-second check now runs on its own and a failure is logged (once a minute), so a pressure node reading 0 Pa no longer stops thresholds, schedule actions and sound limits. The speed of sound and dew point show as not available for such a reading.
- **A raised alarm now reaches the screens even if the history cannot be written** (disk full or database locked). The failure is logged.
- **Limits with an Above and a Below value now clear.** An alarm with both limits needed the value to be inside both by the hysteresis, which could be impossible (above 25, below 20, hysteresis 3), so it stayed raised for ever. It now clears from the side it crossed. Admin refuses a limit with no Above or Below value, or with Below not lower than Above, and says so.
- **A silent sensor now shows as stale on open screens.** A reading going stale by the passage of time was only told to screens when the sensor next sent something, which a silent one never does.
- **A screen that missed an alarm message is reconnected.** A slow or stalled connection used to lose alarm and reload messages without anyone knowing; it is now closed so the page reconnects and starts from a fresh snapshot. An error in one batch of readings no longer stops the live feed for every screen.
- **A connection that goes quiet is now noticed.** After a Wi-Fi roam a socket can stay open while nothing arrives. The page now treats 40 seconds of silence as a lost connection, shows the red banner and reconnects, and skips a damaged frame instead of failing.
- **Admin on a phone.** The Show day list on the Sensors tab could make the whole page scroll sideways when the dates were long; it now fits the screen.
- **Checks on every change.** The build now runs ruff (unused imports and variables, undefined names), and the nightly run reports known security advisories in the locked dependencies as a warning that never blocks a release. Two leftover unused lines in the tests were removed.
- Sensor in the sun: a flag now survives a short dropout of another sensor (up to the usual 5 minutes) instead of letting the hot sensor back into the site average, and is there when the sensor returns.
- **RME interfaces: unused AVB streams.** An AVB input stream with no channels set up on the unit now reads **Not in use**, not **CHECK**. A real AVB notice on a stream that is set up now shows the unit's reason.

- **Day / Night on every page.** The Day or Night choice you make on the start page, Admin or a dashboard is now applied before any page appears, so pages no longer flash the wrong theme. The schedule editor, Edit cards and Power distribution pages follow it too. In Day mode, green and amber text ("Online", "ok", the Raspberry Pi power warning) and blue links on grey panels are darker so they read clearly.

- **DirectOut GLOBCON: the dB figures no longer change the height of the row under the meters** (half-width card, 16 channels). Each figure now sits in a box of the same length and ends at the same place.
- **RME interfaces: timeline.** A power supply that drops and comes back within ten seconds now gives both markers, and a return to normal (power supply restored, clock locked, a health word back to Good) is never held back. The same marker is still only made once in ten seconds. When too many changes arrive in a minute, the notice names the unit, and once the minute is over the final state is marked if it changed.
- **RME interfaces: lost updates.** If Stagewatch has to throw away a change a unit sent (too many at once, too big or unreadable), the unit now shows as away and Stagewatch reconnects to read its whole status again, instead of carrying on with old values as if they were current. A unit that sends far too much is disconnected for a while.
- **RME interfaces: alarm log.** Each notice on a unit changes at most once every two seconds, so a lock that keeps flapping cannot fill the log.
- **RME interfaces: addresses.** Stagewatch now also refuses carrier-grade NAT (`100.64.x.x` to `100.127.x.x`), `0.x.x.x`, the broadcast address and IPv6 addresses with an interface name.
- **RME interfaces: names.** Leave the name empty when adding a unit and Admin fills in the unit's own name and asks you to check it, because the name can contain the unit's serial number. Long numbers and serial-looking words are left out of the default name.
- **RME interfaces: Admin.** Save no longer says "wait" straight after Test, and no more than two unit connections are open from Admin at once. Replace unit checks for a unit that has already been added. Clearing the Area now clears it on the device. A unit whose reading failed to start is tried again after 5 seconds, then less often, instead of never. The Equipment card now hides the RME power supplies by the device, not by its name.

## [0.7.0] - 2026-10-28

### Added

- **Device errors: Quiet this unit.** Tick it on an imported L-Acoustics or Meyer Sound unit you already know about (a Nebra unit that keeps disconnecting, say). Its problems stay listed, with their timeline and time in fault, but show greyed as Advisory (`quieted by you`), add nothing to the Stop and Alert figures and make no marker in later imports. Untick it to bring back the original wording. The show report lists quieted units. Saved in the settings (up to 200 units); older versions ignore it.
- **Meyer Sound Nebra log import (experimental).** `stagewatch import-log FILE` and the Admin **Import a log file** card now also read the Events CSV that Nebra exports (it works out which kind of file it has, or choose it). Disconnects count as Alerts and are paired with their reconnect for time in fault; a disconnect with no reconnect stays open to the end of the file. Lost stream locks are Advisories. Many units at once become one marker. A Hive client (another computer running Nebra) is kept as a system line without its computer's name. Lock changes that the LA Network Manager log already holds for the same unit are left out and counted, so the Device errors card never counts one event twice. Times are read in the site's time zone; the preview says when some fell in the hour the clocks go back or forward. Importing the same file twice adds nothing.
- **Nebra System Status Report preview.** `stagewatch import-log --format nebra-status FILE` prints a plain-words inventory (units Available, firmware versions, streams with a failure code, and with `--events FILE` the units the events file names but the report does not list). Preview only; serial numbers, MAC addresses and computer names are never read or shown.

### Changed

- **Power card: the frequency graph is no longer smoothed.** It is drawn as recorded, so the small swings (a few hundredths of a hertz) show. Power, current, voltage and the other measurements keep their display smoothing, and the note under the chart says which applies.

## [0.6.0] - 2026-10-23

### Added

- **Show report.** A new **Show report** card on the Admin Show day tab makes an end-of-day report for any show day: temperature, humidity, pressure, alarms, device outages, markers and every time Stagewatch was not recording (including an unexpected stop). Choose the whole day, doors to curfew, between two markers or your own times, tick the sections, then **Open report** (printable; save as PDF with Ctrl+P) or **Download ZIP** (the page plus CSV files). A **Sharing excerpt** leaves out who acknowledged alarms, marker sources, device fault detail, system events and the running order. Network addresses are always removed. `stagewatch report` makes the same report with Stagewatch stopped, or after a crash or power cut, from a copy of the history, without changing your data folder. Emulate mode can add a demo day. See [Show report](docs/admin/show-report.md).
- **Show report limits and privacy.** A report now stops early, with a plain message, when a range holds too many readings or the whole day is over 48 hours; it uses far less memory; hidden markers, SPL change notes (in excerpts) and phone numbers, host names, bare hardware addresses, ESPHome name tails and configured secrets are removed; the page carries its own content policy; long tables show 200 rows and point to the CSV. `stagewatch report` has no time limit unless you add `--timeout`, will not write inside the data folder or over an existing file (without `--force`), prints scrubbed names in `--list`, and clears old working copies.
- **About Stagewatch card.** A small optional dashboard card with the name, one line and a QR code that opens the Stagewatch project page (the address is printed under it). Off by default; add it under User dashboards, Edit cards. The QR code is drawn on the page, shows on a white square in light and dark, and needs no internet or data. Can be Half width. See [About Stagewatch](docs/cards/about.md).
- **Power distribution: Save to a file and Read a file.** Two buttons on the Power distribution page. **Save to a file** downloads your layout (points, roles, numbers, what feeds what, ways, lines, breaker and device limits, labels, the site-total ticks and the power demand settings) as `stagewatch-power-distribution-<date>.json`: a backup, a way to move the layout to another hub, or a start for the next event. Meters are matched by MAC, and the file has no addresses, passwords or tokens. **Read a file** shows a preview first (new, changed, already the same, and meters the file has that this hub does not, which are skipped and listed), and only **Apply to this hub** changes anything. It uses the same checks as Save, so a loop or a clash refuses the whole file with "Nothing has been changed". A file from a newer Stagewatch is refused with a clear message. Reading a file never removes a point or a meter. Admin only.

### Changed

- **The start page has a Day / Night button too.** The page with the list of dashboards now has the same **☀ Day** / **☾ Night** button as the dashboards and Admin. It follows the device until tapped, then remembers your choice in that browser, shared with the dashboards on that device.
- **Power distribution has its own Admin page.** The card on the Integrations tab is now a short one: a line of explanation, how many points and meters there are, how many things need a look, and an **Open Power distribution** button. The page (`/power-distribution`, admin login as for Edit cards, with a Back to Admin link and Day / Night) holds everything the card did, and is built for big systems: units are grouped under the supply that feeds them (units not fed from anything yet come last), each group folds away, with **Expand all** and **Collapse all**, a **Find** box, a **Show only** kind (for example only final distribution units) and a count of the units shown. The Save bar stays on screen, says when there are unsaved changes, and the page warns before you leave with them.
- **Removed two power settings that did nothing.** The "Nothing measures it (no meter)" tick box and the typed allowance on a point had no effect on any figure, so they are gone from the page. Saved settings still load and nothing needs changing.

## [0.5.0] - 2026-10-22

### Added

- **Windows: a clean-stop helper.** New `deploy/windows/stop-stagewatch.ps1` stops Stagewatch properly before you copy the data folder, and the backup and restore steps in the updating guide now use it.
- **Feather S3 with a 3.5" TFT FeatherWing node.** New `esphome/stagewatch-s3-featherwing35-ms8607.yaml` for the plain ESP32-S3 Feather (5477) with the 480x320 TFT FeatherWing (3651) and an MS8607. The screen shows temperature, humidity and pressure large, each with a one-hour graph and the lowest and highest of the hour, plus the IP address and Wi-Fi signal. It shows no Stagewatch data. Tested on hardware: the screen and the node work.
- **Power block diagram.** The power tree can now be drawn as a left-to-right diagram: supplies on the left, then intake units, main and final distribution, equipment, one box per unit with its name and the way and line on the connector. It appears as a live preview in Admin under Power distribution (redrawn as you edit, before you save, so a missing link or wrong feed is easy to see) and as a **Diagram** view on the Power tree card (List stays the default; your choice is remembered on that device). An optional **Show live power** switch adds the reading and load bar with words. It fits the wall screen, scrolls sideways and pinches on a phone, and can be saved as an image (SVG) or printed on one page. Read-only: nothing new is recorded.
- **Trend lines on the Power tree tiles.** Each metered unit now has a small line of its power over the last 30 minutes (choose 15, 30 or 60 under **Trend lines** on the card), drawn from the watts the meter already recorded: nothing new is recorded. It runs from 0 W at the bottom to that unit's busiest moment in the period at the top, with the figure still written beside it. A time the meter was not reading stays a gap, and a unit with no meter or no record yet has no line. One request for all the tiles every 45 seconds (paused while the tab is hidden), read from a copy of the database off the main loop, at most 60 units and 60 points each. New read-only `GET /api/power-tree/trend`. Nothing to set up.
- **Shelly circuit names from the meter, and no separate "whole meter" figures on multi-circuit meters.** When you add a Shelly, a name typed into the meter (in the Shelly app) fills the meter's **Name**, and a named circuit starts with that name as its label. Beside each circuit label in **Power distribution**, and the meter's name in the Shelly card, a **Use the device's name** button reads the name again on request, and shows **Name on the meter** when it differs from yours. What you type always wins. Stagewatch only reads: one extra `Shelly.GetConfig` (or `/settings` for a first-generation meter) per connection, never any write. A meter that has no names or does not answer simply keeps the default labels. A meter with several circuits now shows its circuits only; the sum for the whole meter and its demand figures appear only when you tick **All circuits, total**. Site totals, the tree, demand and generator figures still count each circuit once. Nothing to convert.
- **Power distribution: one row per meter, a "way" for every feed, and a basic and an advanced path.** A meter with one circuit (a PM Mini, 1PM, Plug, three-phase meter) is now **one row** in **Admin → Power distribution**, instead of a meter row and a circuit row for the same thing. A meter with two circuits has a header and a row per circuit. The **line** (Line 1, 2, 3) moved here from the Shelly card, which is now only the connection (name, area, address, how often it asks). The basic path is: choose what it is, check the number Stagewatch fills in, and say what feeds it (the likely unit is suggested). Under **More options**, or on every row with the new **Show advanced power options** switch: the **way** (the circuit number on the unit above), line, breaker or fuse rating, device limit and the typed allowance. A way is shown as "fed from CDU02-C2-L1" (CDU01-C1-3P for three-phase) in Admin and on the Power tree card; each way of a unit feeds one thing. Nothing alarms when a value is not set. Files saved before still load: a one-circuit meter's role and upstream, held on the meter, are moved onto its circuit once the meter has reported, and nothing is counted twice. An older version ignores the new fields.
- **Breaker or fuse rating next to the device limit.** In **Admin → Shelly power meters** the old Rating is now **Device limit (A)** (what the meter or relay can carry), with a new optional **Breaker or fuse rating (A)** for the meter and for each circuit. The Power card and the Power tree card measure the load against the **lower** of the two, say which one limits, and show the numbers as text beside the bar (for example "11.2 A of 13 A (86%)"). If the breaker is bigger than the device limit, Admin and the card add a quiet note that the device is the weak point; it never stops you saving. **Add warnings** now uses the lower limit. For a power point (generator, intake unit) the amp rating is its breaker or fuse and is labelled that way. Nothing to convert: files saved before still load, and an older version ignores the new number.
- **Upstream drop-down names units that have no role or number yet.** An option now reads "FDU01 · Stage left racks", or "FDU (no number) · Stage left racks" or "Stage left racks (no role)" so it is clear why a prefix is missing. It updates as you pick the role and type the number.
- **Power distribution (setting up who feeds whom).** A new **Power distribution** card in Admin lets you give each generator, grid supply or intake unit that has no meter a place in the chain (a "point"), and give each Shelly power meter, and each of its circuits, a role (generator or grid supply, intake switch unit, central distribution unit, final distribution unit, equipment, UPS or other), a number (shown as ISU01, CDU02, FDU03) and an Upstream: the one unit that feeds it. The drop-downs only offer sensible choices, several independent supplies are allowed, and Stagewatch refuses loops and a unit fed from the same level or from below. A UPS can have a type, and a point can be marked "not monitored" with a typed allowance; both are only stored for now. Meters with no role or no Upstream are listed as still to set up. Removing a point asks what to do with the units fed from it. Nothing is drawn or added up from this yet, and nothing is sent to any meter. Your settings file gains a `power_points` list and role, number and upstream on each meter and circuit; older versions ignore them.
- **Power tree card.** A new dashboard card, **Power tree**, draws the chain you set up in Power distribution: each supply (a generator or the grid, several side by side) with its intake units, distribution units and equipment below it. Each unit shows its power now, the current on each line and a load bar against its rating. A unit with no meter says NOT MONITORED, and a meter that is not answering or is old says so, never zero. For each metered unit that feeds others, Stagewatch works out the **Unmonitored (calculated)** load: its power minus the power of everything fed from it, only when all of those are reading. A UPS shows its loss between input and output. Each supply has its own monitored total, and the site total adds watts across supplies and says INCOMPLETE when any part is missing. Meters with no supply above them are shown in an Unassigned group. The calculated figures are saved with the other readings. Add the card in Edit cards; it is not added by default. The emulate demo now has two supplies, a UPS and units with no meter.
- **Power card: calculated neutral current.** With single-phase circuits assigned to Line 1, 2 and 3 in Admin, a **Calculated neutral** meter shows the neutral current implied by the three line currents (recorded with history, drawn under **Neutral and earth**). It is always labelled calculated, never measured, and says whether it used each circuit's power factor or is an **estimate (assumes equal power factor)**. No figure if a line has no circuit or any circuit is not reading. Fundamental frequency only: triplen harmonics can make a real neutral larger. Three-phase meters are left out. Emulate mode gains two more simulated meters on Lines 2 and 3.
- **Power card: reactive power, phase unbalance, demand with load factor, and a generator size suggestion.** All are marked "(calculated)", advisory, and recorded with history. Reactive power (var, kVAr) is worked out from volt-amps and watts where the meter does not send it (size only, no leading or lagging). Phase unbalance (the NEMA MG 1 current method, with each line's share) is shown for three-phase meters and for the circuits you set to Line 1, 2 and 3; it is in Totals and on the chart, and shows nothing if a line is missing or the average is under 1 A. Average demand over a 5, 15 or 30 minute window, the day's peak and the load factor are shown for the site total and each meter; gaps in the readings are left out and the figure says INCOMPLETE. A new **Power demand and generator size** card in Admin sets the window, the generator loading limit (80% by default), the generator power factor (0.8) and, if you want a warning, the size of the generator you have. The Power card then suggests a minimum generator size and the next standard size up from the show day's peak. It is a suggestion from measured demand only: it leaves out unmetered loads, starting surges, harmonics and later additions, and a qualified person must size the generator. Read-only toward the meters. Your settings file gains a `power_site` section; older versions ignore it.
- **Power card: apparent power for every meter.** Meters that do not report apparent power (a 2PM, 1PM, Plug, PM Mini, first-generation EM) now show it as volts times amps, or watts divided by power factor when there is no current, marked "(calculated)". It shows as VA, or kVA from 1,000 VA, is a new chart choice beside Power and Current, and appears in Totals as a **sum of VA** per line (a dash and a note if any circuit has no figure). No input, no figure: nothing is assumed.

- **Power card: graph by circuit, all on one graph, and Totals.** The chart's box can now show one circuit or phase of a meter (a switch of a 2PM, an EM channel, phase A, B or C), **All on one graph** (every circuit as its own line, with a key and different dash styles as well as colours, one kind of measurement at a time), or **Totals**: each line's watts, with single-phase circuits added up by their Line 1, 2 or 3 and a total for all lines. A line with a circuit that is not reading says INCOMPLETE instead of showing a part-total. Ready for neutral and earth-leakage currents to join later. Read-only; the choice is kept in the browser only.

- **Power card: combined load bar.** For a Shelly meter with two or more single-phase circuits (a 2PM with two 10 A outputs on a 16 A feed, or an EM with two channels), a new **Combined load bar** tickbox in Admin adds one extra bar to the Power card: the amps of all the circuits together against the meter's rating, with the usual warnings at 80% and 100%. If any circuit is not reading it says Unavailable rather than showing a part-total. Not offered for three-phase meters. Off by default; read-only toward the meters. The simulated Shelly EM shows it.

- **Power card: site total.** Each Shelly circuit in Admin has a new **Include in site total** tickbox. The Power card adds the watts of every ticked circuit, across meters, into one **Site total power** figure. If any ticked circuit is not reading, the total shows a dash and says which ones are missing, rather than a part-total. Off by default; read-only toward the meters.

- **Shelly: first-generation meters (Shelly EM).** Stagewatch now finds and reads a Gen1 Shelly EM (and 3EM) as well as second-generation meters. When a meter has no `/rpc` interface it is asked `GET /shelly` and `GET /status` instead; each energy-meter channel shows voltage, power, reactive power, power factor and energy in watt-hours exactly as sent. Still read-only (the relay is never read or switched); a Gen1 meter with a password is reported, not read. A simulated Shelly EM joins the emulate-mode meters.
- **FOH advice: Alignment drift and HF air loss cards.** Two new dashboard cards, switched off until you add them under **User dashboards → Edit cards**, and a **FOH advice** card in **Admin** (Show day tab) to set them up. **Alignment drift** lists your delay paths (delay towers, fills, sub to tops) with how far each has drifted since the newest **Aligned** marker today, in milliseconds, with the delay you have now and the delay that would match. A path shows **▲ CHECK** past its warn limit, never red. **HF air loss** shows, for FOH and Rear, how much top end (4 kHz and above) the air is estimated to take out, as the change since the newest **Soundcheck** marker: a signed figure in dB, in words ("less top end lost", "about the same") with a small grey "now 4.7 dB over 40 m". Choose octave (4k, 8k, 16k) or third-octave bands in Admin, or per screen with the **Octave / Third-octave** buttons on the card. Both work out the numbers from the site average temperature, humidity and pressure, assume the air is the same all along the throw, and say so. Advice only: Stagewatch never changes a delay, a processor or the mix, and it is not a measurement. Optional silent drift notice (or beep) with a marker. Tried in emulate mode and against hand-calculated figures only, not yet tested on hardware. Optional OSC numbers (drift and dB change, values not commands; the suggested delay is shown on screen only and is never sent out) with **FOH advice numbers (values only)** in the OSC output card. Guide: [FOH advice cards](docs/cards/foh-advice.md).
- **WitMotion: set up in Admin.** The sensors no longer need `config.yaml`. **Admin → Integrations → WitMotion tilt sensors** has a switch and a list of up to four sensors (name, Bluetooth address, axis, smoothing, optional target X and Y, and the On target and Close bands), with each sensor's live state (Connected with the age of its last data, or Link lost) and its setup small print. Saving takes effect at once with no restart: only the sensors you changed are restarted, one you removed leaves no gap or marker behind, and its history is kept. A **Find sensors** button listens for Bluetooth for about 8 seconds and lists sensors whose name starts `WT` with their signal, and **Add** fills in the address. It only listens: it never connects, pairs or changes a sensor. One search at a time. Addresses are shown in Admin only. A `config.yaml` that uses the older single-sensor fields still works (the card shows it as one sensor and Save moves it into the list). Tilt stays a guide, not a safety system, and target bands still never raise an alarm. Tried against a simulated scanner and in emulate only, not on real Bluetooth. The card also has a switch to turn off the **link lost** and **back** markers for a fragile link (the gap is still recorded).

### Changed

- **Docs:** the Admin guide now lists every Admin card under its tab, the card guide shows which cards can be half size and which are on by default, and the steps for adding Ontime, Smaart, GLOBCON, Shelly or an ESPHome node by address now point to the **Integrations** tab. The GLOBCON card guide now says the high-level triangles go with the colour. New guides cover the Device errors card and Import a log file (including the `stagewatch import-log` command). The six old pointer pages at the top of the guides folder are gone; the new guides are linked from the guides index.
- FOH advice cards: stale rows are greyed without fading, the CHECK word is darker in day mode for contrast, wall status and distances are larger, phone air-loss rows show an expand arrow, and the admin FOH advice controls are all at least 44 px.

- **Tilt card renamed Inclinometer** (Inclinometers with more than one sensor), now laid out as one compact tile per sensor, each with its own Online / Offline / Error indicator and greyed out (never hidden) while it has no data (the setup small print for all of them sits once, under "About these figures"), with a battery gauge beside each sensor's name: the approximate percentage, and "Low" in amber below 20 %. Each tile also shows a small 30-minute trend line under each angle (a break where the link was lost; under 1° of movement stays nearly flat), a rough battery **time left** (or **Charging**), worked out from the voltage over the last hour and shown only after half an hour of readings, and an optional **accuracy ±** figure per sensor, typed in Admin from the datasheet (WT901BLECL 0.05° still / 0.1° moving, WT9011DCL 0.2°). Admin can also show each sensor's body temperature on the Equipment card (off by default; it is the chip's temperature, not the air).
- **Inclinometer card:** it keeps the same size when a sensor shows **No data**, so the dashboard no longer jumps when the link drops.

### Fixed

- **Suggested delay is no longer sent out over OSC.** With **FOH advice numbers (values only)** ticked, Stagewatch now sends only the drift and the dB change. The suggested delay stays on screen for you to read, and is never sent to anything that could mistake it for a setting.
- **The "calculated, not measured" note on the neutral current now shows on the Power card.** It was being worked out but not passed to the dashboard.
- **Supplies placed under another supply are no longer counted twice** in the Power tree site total. Only the supplies at the top of the tree are added up, so a generator fed from another supply adds nothing extra.
- **Saving circuit names and ratings no longer wipes the rest.** Saving one circuit of a meter now changes only what you changed: other circuits, the way and the power tree settings stay as they were. A circuit the meter does not have is refused, and a change that would break the power tree rules is refused with nothing changed.
- **Power tree trend lines are lighter on the server.** The trend answer is reused for 10 seconds and worked out one at a time, however many screens are open.
- **Server freeze after a restart.** Rebuilding the day's figures after a restart scanned the whole history about 130 times on the main loop, so a server with hours of history could stop answering for over a minute. It now reads the history with an index and keeps running sums, and the rebuild runs off the main loop (a restart with 6 hours of history went from 91 s to 0.2 s). Slow sections and a stalled main loop now leave a warning in the log.
- **WitMotion settings are saved before they take effect.** Saving the sensors in Admin now writes the settings file first and only then restarts the changed sensors, so a failed save can no longer leave a sensor running on settings that were not kept.
- **Breaker and device limits ignore nonsense numbers.** A true/false value or a number that is not a real figure is no longer taken as a rating, so the lower-limit rule on the Power cards cannot be thrown off by it.
- **A second WitMotion sensor no longer appears in the ESPHome nodes list** on the Admin page.

## [0.4.0] - 2026-10-18

### Added

- **Tilt card: target angle.** Optionally set a target angle per sensor and watched axis (`target_x`, `target_y`, and the bands `on_target_deg` 0.2 and `close_deg` 1.0, in `config.yaml`). The Tilt card then shows the target, the signed difference (for example "+0.6° from target") and a marker with a shape and words: ✓ On target, ◆ Close, ✕ Off target. It uses the smoothed angle, handles the ±180° wrap, and shows nothing coloured on a gap. A guide for setting a hang; it never raises an alarm (alarms still come only from the thresholds you set). No saved-data change.
- **Tilt card (WitMotion).** A new **Tilt (WitMotion)** card shows each sensor's label and its roll (X, side to side) and/or pitch (Y, front to back) in large degrees, from the smoothed value. A gap or old reading shows **No data**, never the last angle, with how old the last data is. Where a threshold is set on a tilt reading, the number turns amber, orange or red with the words ADVISORY, ALERT or STOP. Small print under it shows what the sensor reports about itself (rate, bandwidth, install direction, axis mode, with "unknown" where it did not answer), the battery or "not available for this sensor model", and the sensor body temperature. It carries the note that tilt is a guide, not a rigging safety system. Add it from the dashboard card picker; the wall view shows only the big numbers. Works in emulate mode.
- **WitMotion: sensor settings read-out.** After each connection Stagewatch reads the sensor's return rate, bandwidth, install direction and axis mode (read only) and keeps them as small-print information, with "unknown" for anything the sensor does not answer, plus a warning if the rate is too slow to follow. Not recorded and not used by alarms. The Inclinometer (WitMotion) card shows it.
- **WitMotion tilt sensor over Bluetooth (first version).** Reads a WitMotion WT901BLE or WT9011DCL (the WT9011DCL's battery shows "not available for this sensor model"): tilt roll and pitch, peak acceleration, time since last data, battery (volts, and an approximate percentage) and the sensor's own chip temperature. Advisory only, never a safety system; all readings are Equipment and stored once a second. Stagewatch only listens and asks for battery and temperature; it never pairs with the sensor (that drops the link) and never changes its settings. If the link is lost every reading becomes a gap, with a **Tilt sensor link lost** marker and a **Tilt sensor back** marker, and nothing is filled in. Pick which tilt to watch (X, Y or both) and a smoothing time (off, 1, 2, 5 or 10 seconds; the raw tilt is recorded beside the smoothed one), set per sensor in `config.yaml`; sensors are found by Bluetooth address so a renamed sensor still works, and up to four can be used. Switch it on with `witmotion: enabled: true` in `config.yaml` (no Admin page yet). Checked against real captures of one WT901BLECL; the Bluetooth link itself has not yet been run on a Raspberry Pi, and Windows is untested. On a Pi the service needs Bluetooth access (see docs/integrations/witmotion.md). Works in emulate mode. Adds the `bleak` Bluetooth package. See docs/integrations/witmotion.md and docs/cards/witmotion-tilt.md. No saved-data change (older versions ignore the new setting).
- **OSC actions: on time from the running order.** Admin → **Action targets** lists where messages go (QLab, Companion and similar, on the local network, over UDP). On the Schedule page a new **Action (OSC)** line sends a message at its time, and optionally another at its end time; any other line (an act, doors) can carry messages at its own start and end. Typical uses: start the walk-in music, start and stop recording. Safeguards: only admins see or make them (never on dashboards, never in the CSV export; Print shows the label only); actions are **off after every start of Stagewatch** until someone presses **Arm actions**, and stay armed until switched off, with every change logged; an action is sent only if Stagewatch is running at its time and is never sent late; at most 5 messages per target in 10 seconds and 60 an hour; every send, miss and failure is in the **Action log**. Not for rigging, hoists, power or safety systems. Not yet tested with real QLab, Companion or Reaper. See [OSC actions](docs/admin/osc-actions.md).
- **OSC actions on threshold alarms.** Each threshold can send a message when its alarm is raised, cleared or acknowledged, with the reading, level or label as values, a cool-down (one send a minute unless changed), the same armed switch and limits. An alarm already active when Stagewatch starts sends nothing. OSC output destinations can also tick **Alarm messages** to get `/stagewatch/alarm/event` on each threshold alarm change.
- **Saved data:** this update adds a place for actions and the action log to the database. Stagewatch converts it automatically on the first start and keeps a backup copy first; going back to an older version restores that backup.

- **Onsite contacts.** Admin → **Onsite contacts** keeps a list of key people per event (job title, name, phone, radio, area, on duty). The new **Onsite contacts** card shows job title, name, radio and area; phone numbers only when allowed for the installation, the dashboard and the contact, with an optional PIN that screens ask for. Each event has its own list; copy one from an earlier event if you want. Admin reminds you to clear contacts from events that have ended. Contacts stay out of the config file, logs, diagnostics and the live feed.
- **Event documents (Plans on file).** Upload the event's safety and risk plans in Admin (**Documents** card): PDF up to 10 MB, Markdown or plain text up to 256 KB, 20 per event. Each is admin-only until you tick a dashboard. The new **Plans on file** card lists them; text opens in a full-screen reader, PDFs in a new tab. The wall shows titles only. Replacing a file keeps no old version. Kept in the data folder and in update backups. See [Plans on file](docs/cards/documents.md). Not yet tested on real screens.
- **Sound level limits.** Enter the licence limits in **Admin → Sound level limits**, for every day of the event or one day only, each with a time window and tied to one of the Smaart values you record (for example "LAeq 15"). A new **Sound level limits** card shows the limit now, the next change with a countdown, the curfew, and Smaart's live value beside it; the Sound level card gets a "Limit now 102 dB until 22:00, then 98" line. Over means Smaart's value is above the number, shown with the word OVER as well as colour; no reading is never shown as OK. Markers when a limit is first passed, when a limit changes and when the limits are edited, and quiet notices (they never sound) while over and 10 minutes before a limit drops. Guidance figures show on the cards only. Made only as things happen: nothing is filled in after Stagewatch was off. Stagewatch cannot check Smaart's Leq period and is not a compliance record. Every save is kept as a revision. No saved-data change. Not yet tested with a real Smaart.
- **Event logo.** Upload a logo for the current event in Admin (Event & show card, **Event logo**). It shows beside the title on dashboards and the wall screen, and optionally on the start page and Admin. Still PNG, JPEG or WebP up to 1 MB; an optional version for dark screens, or the light one inverted or on a white plate; **Use previous event's logo** for a new event. Only the current event's logo is public. Not yet tested on real screens.
- **Docs: Networking guide and putting a backup back.** A new Networking page (one network, or the sensor nodes on their own Wi-Fi with the Pi's Ethernet on the control network) is linked from Admin Help. Updating and backups now explains how to restore your own copy of the data folder on a Pi, Debian or Windows.
- **Admin: Device errors card (experimental).** Shows how many problems each device had in a show (or all days of an event): Stops, Alerts, Advisories and drop-outs, time in fault, a "flapping" tag for 3 or more problems within 10 minutes, and a timeline per device. Stagewatch devices and imported LA Network Manager units share one list, and the list says when Stagewatch was not running, since problems in that time can't be counted. A problem is counted once however many units report it at the same moment. Limit alarms (a stage that is too hot) are not device problems. Can be saved as CSV. Each device on the Devices card also shows its count for this show.
- **L-Acoustics Network Manager log import (experimental).** `stagewatch import-log FILE` reads a `Log_*.xml` from LA Network Manager, shows what it would add to a show day, and with `--write` stores the entries and adds markers for serious faults (faults on many units at once become one marker) and for "Standby All Units" and "Waking Up All Units". Importing the same file twice adds nothing. Admin has an **Import a log file** card that does the same (pick the file, show, time zone and clock offset, look at the preview, import) and lists imports with an Undo button. Session lines, which hold the laptop's addresses, are never stored. Read-only: it only reads a copy of the file. A live watcher comes later.
- **Admin: Calibration & hardware card.** Shows each sensor's board, offset, when it was last saved and how, and its history, with a note field (what you checked it against, and a note). A board held by the hardware check is explained there with the ways out, instead of in the node list. **Save calibration to a file** and **Read a file** back up or move offsets between hubs: reading a file shows what would be new, changed or for an unknown board and changes nothing until you press Apply. Sound levels and power meters are never adjusted by a file. Hardware addresses stay in Admin only. No saved-data change.
- **Schedule markers on the Sound level chart.** Doors, soundchecks and acts on and off stage now show on the Sound level chart as well as the history chart, so a loud moment can be matched to the plan. Same markers, nothing new is recorded.
- **Power card: this show day's figures.** Each meter now also shows, for the current show day (the site's day rollover, 06:00 unless changed in Admin): the **energy used** (the meter's own running total now, minus its total at the first reading of the show day), the **highest power** and **highest current** with the time of each, and the **lowest and highest voltage and frequency** with their times. These come only from the readings Stagewatch actually received, so they can miss a surge between two readings; they are advisory, not a measurement of inrush. If Stagewatch stops reading (it was off, restarted, or the meter stopped answering for more than 30 seconds) the card says "Not reading" with the times, and nothing is filled in or estimated for them. If the meter's energy total goes back (the meter was reset), the energy used before is kept, counting carries on from the new number, and the card says so. A new show day starts the figures afresh. After a restart Stagewatch rebuilds the show day so far from the readings it had already recorded.
- **Power card: load bar, UK voltage and frequency meters, warnings.** In **Admin → Shelly power meters** you can type a **rating in amps** for each meter (for example 16 for a PM Mini, or the breaker it watches). The card then shows a **load bar** that is green, amber from 80% (HIGH LOAD) and red from 100% (OVER RATING), with a mark for today's highest current. An **Add warnings** button makes two ordinary thresholds you can see and edit under Thresholds (a notice at 80%, an alarm at 100%); nothing is made without the click. Voltage and frequency each get a **swing meter** with the UK limits marked: voltage 216.2 to 253.0 V (230 V +10% / -6%), frequency red outside 49.5 to 50.5 Hz and amber outside 49.8 to 50.2 Hz, with the live reading and today's lowest to highest. A supply that is clearly not 230 V or 50 Hz is not judged. Voltage and frequency warnings raise a quiet notice in the alarm bar (it never sounds). Three-phase meters also show an estimated **phase imbalance**. All advisory: Stagewatch does not protect or switch anything. Meters saved before this simply have no rating (no saved-data change). The Shelly logo now appears on the Power card and the Shelly admin card.
- **Power card: labels, lines and a rating for each circuit.** In **Admin → Shelly power meters**, each meter now lists its circuits, where you can type a label, a rating that overrides the meter's, and (on a single-phase meter) which line it is on. Three-phase meters show **Line 1 (Brown)**, **Line 2 (Black)**, **Line 3 (Grey)** and **Neutral (Blue)**; a single-phase meter shows the line you assigned. Load bars and **Add warnings** use each circuit's own rating. These are labels you typed: Stagewatch cannot check which line a circuit is on. No saved-data change (older versions drop the new fields).
- **Power card: ready for more meter types.** The card can now show **line-to-line voltage** (a swing meter with a typical 400 V band of 376 to 440 V, shown only for meters that report it), **neutral current** as a share of the biggest line current (with a HIGH word at 50% or more), **voltage and current THD**, **reactive power**, and a meter's **own maximum** registers, clearly labelled "kept by the meter since its last reset" and never mixed with Stagewatch's show-day figures. Rows only appear when a meter sends the data. Nothing sends this yet: it is groundwork for Modbus meters such as the Eastron SDM630. Emulate mode now also has a simulated three-phase distro (uneven lines, a neutral that follows). Entity names for three-phase meters now read Line 1 (Brown), Line 2 (Black), Line 3 (Grey).
- **Power card: history chart.** Under the meters, a chart shows power, current, voltage or frequency over the last 15 minutes, 1 hour or the whole show (one line per phase on a three-phase meter, and a meter picker when there are several). It draws what was recorded; when Stagewatch was not reading, the line breaks and nothing is joined up or filled in.
- **Power card: shorter and easier to read.** Power, voltage, current, frequency and the meter's energy total are now all the same size and spread evenly across one row; the show-day figures (highest, lowest, energy used) fold away under one line, closed until you open it; the load, voltage and frequency bars sit side by side and are no longer full width. The card header shows **Online**, **Offline** or **Error** like the Ontime, Smaart and GLOBCON cards (the worst meter decides). The history chart's scale is fixed for voltage (the UK range, 216.2 to 253 V) and frequency (49 to 51 Hz); power and current start at 0 with the top following the readings. The history chart is smoothed over a short window (1 minute for an hour's view) for display only: gaps stay gaps, and short surges show in the meter's maximum, not the chart.
- **Raspberry Pi card (experimental; tested on a Raspberry Pi 4, 4 GB).** When Stagewatch runs on a Raspberry Pi, a new **Raspberry Pi** dashboard card and an **Admin → This Raspberry Pi** card show its CPU temperature, power supply (under-voltage), speed (throttling), load, memory, free disk space, Wi-Fi signal and how long it has been running. Being short of power, slowed down, 80 °C or more, or low on disk shows as a quiet warning in the dashboard header, and under-voltage and throttling add a marker when they start and stop. The readings are recorded as Equipment; the CPU temperature also shows on the **Equipment** card and, with **Show equipment sensors** ticked, on the history chart. Network addresses are shown on the admin page only. Read only: Stagewatch never changes a Pi setting. See [Raspberry Pi](docs/cards/raspberry-pi.md).
- **Dew point tile is optional.** In **Admin → User dashboards → Edit cards**, untick **Show dew point** beside the site tiles to leave it off that dashboard. It stays on unless you untick it.
- **Day / Night button on the admin page.** The admin page header now has the same **☀ Day** / **☾ Night** button as the dashboards. The choice is remembered by the browser and shared with the dashboards on that device.

### Changed

- **Admin page tidied up (GUI review).** Cards are grouped by task, with a tab for each group. Integrations are now tiles with a status chip in the header, and a new **Connections** card has **Add integration**, with a pop-out for adding Shelly meters and ESPHome nodes by address. Nodes found on the network get a shaded tile with **Adopt**. Smaart can now be removed from Admin. Help text stays visible where it explains setup and folds away only where it is reference detail. The Shelly **Save** button says that **Test** comes first, and looks switched off until then.
- **Edit cards has its own page, with a preview.** **Admin → User dashboards → Edit cards** moved to its own page. The preview follows changes you have not yet saved.
- **Dashboards (GUI review).** Cards fill the page without gaps and keep fixed sizes, with small print folded away and less repeated text. Each site tile shows a faint trend line under its figure. The Ontime Rundown events and the Schedule running order share one row style. On the wall, Markers and Sensors are sized to be read from a distance, and a card in alert or stop gets an edge you can see from across the room. Chart flags sit in one grouped row. The Tilt card shows a WitMotion badge in its header, and the Sound level and Admin cards show the Smaart logo.
- **Same time ranges on every chart.** Charts offer 15 minutes, 1 hour, 4 hours, 12 hours and Show.
- **Sound level chart and limits.** The chart draws the limits in force now and redraws when they change. The Limits card shows every limit in force as its own tile, with dB(A) or dB(C) taken from the Smaart value. The Sound level, Limits and Power cards have bigger figures.
- **Updated libraries.** aioesphomeapi, fastapi and websockets, the build tool (uv-build) and a GitHub Actions step were brought up to date. No change to how Stagewatch behaves.

### Fixed

- **Ontime Timer: a timer that is not running no longer turns the card Offline.** While Stagewatch is connected to Ontime, a stopped, ready or paused timer stays Online and shows its last state (for example Stopped). Previously the card went stale and then Offline because Ontime sends nothing while nothing changes. A running timer that stops updating still goes stale, as before.

## [0.3.0] - 2026-10-15

### Added

- **Power card and Shelly power meters (first version).** A new **Power** card shows watts, volts, amps, frequency and energy (watt-hours, the meter's running total, shown as Wh or kWh) from **Shelly power meters** on your local network. Add a meter under **Admin → Shelly power meters**: type its address, click **Test** to see its model, firmware and live readings, then **Save meter**. Stagewatch only reads: every few seconds it asks the meter for its readings (and nothing else), and it can never switch a relay, change a setting, restart or reset a meter. Power readings are always **Equipment**, so they never reach a site average, the speed of sound or the barometer, and are recorded exactly as the meter sends them. If a meter stops answering, its last readings stay on the card, dimmed, with their age and the words NO READING (never zero), a quiet notice is raised, and a **meter back** marker is added when it returns; nothing is filled in for the gap. Apparent power and power factor show only when a meter sends them. **Tried on one Shelly PM Mini Gen3 only**; other models are read by what they report but are untested, and a meter with a password is not supported yet. Planned, not built: breaker-rating warnings and meters that push their readings. Works in emulate mode with a simulated meter that drops out for 40 seconds every 5 minutes. **Going back to an older version** ignores the saved meters and forgets them at its next save (nothing else is affected).
- **Messages bell in the dashboard header.** A bell with a count and the worst kind of message (red `!` alarm, amber `▲` warning, blue `i` information; grey with no number when there is nothing). Tap it for a panel listing the same items as the alarm bar, worst first then newest, each with its age. It closes on a second tap, Esc or a tap elsewhere, and stays open as live updates arrive. It never flashes. It uses the alarm list dashboards already receive, so there are no new public fields. The wall screen does not show it.
- **Connection status in the dashboard header, beside the bell.** Shows **Online** (green `●`), **Offline** (amber `✕`) or **Error** (red `!`), always with the word (hidden on phones but still read out by screen readers). Tap, or press Enter or Space, for a panel with the state in words, when data last arrived, how long it has been connected or disconnected, and what to try. Online is shown only while the live feed is up and something has arrived in the last 40 seconds, so frozen figures never read as Online. Error means the server answered with a fault or a message could not be used. No addresses or technical text, and it never flashes. The wall screen shows a small mark and word only when not online.
- **Alarm bar: no pulsing under reduced motion.** A sounding alarm bar no longer pulses when the device asks for reduced motion; it stays solid (colour, words and symbol are unchanged).
- **Smaart wording.** The Sound level card, the Smaart device status and the Admin page no longer say "not yet tested against a live Smaart". They now say it has been tested live on Smaart Suite 9.6.4 and that other versions have not been tested.
- **XIAO ESP32C3 node files (not yet tested on hardware).** Three new ESPHome files for the Seeed XIAO ESP32C3 with a soldered STEMMA QT connector: an all-in-one DPS310 + SHT45 environment node, a budget BME280 node, and a TMP117 rack-temperature node (Equipment). The board needs its 2.4 GHz antenna fitted. Listed in docs/nodes/pressure-nodes.md.
- **DirectOut GLOBCON: boxes, mute status, matching title.** Each channel sits in its own box. A channel that is muted on the GLOBCON controller now shows **MUTED** (read from GLOBCON only: Stagewatch never sets a mute). The ▲ marks under the value are gone, and the card title and subtitle now look like the other cards.
- **Status on each card that reads an outside source.** The Ontime Timer, Ontime Rundown, Wall Clock (when it follows Ontime), Sound level (Smaart) and DirectOut GLOBCON cards each get a small **Online** (green `●`), **Offline** (amber `✕`) or **Error** (red `!`) beside their logo, always a symbol and a word. Tap it (or press Enter) to see, in plain words, how long since the last data, how long it has been that way, and what to try, such as checking Ontime is running, Smaart's API is on, or the Windows firewall allows GLOBCON. Stale data is never shown as Online, and a source that is connected but has sent nothing yet shows Offline with Waiting in the details. No addresses or technical text appear. On the wall screen the mark shows only when a source is not online. The old small green/red dot in the header is removed; the new header status replaces it. The cards' own badges (such as LIVE, FROZEN and PASSWORD NEEDED) stay, as they say more.
- **DirectOut GLOBCON: channel names beside the meters.** Each channel name now sits to the left of its meter, in larger text, and the words "no reading" / "no meter" are no longer drawn under an empty bar (the bar is simply empty; screen readers still hear the reason). On a half-width tablet card with all 16 channels there is no room beside the bar, so the name stays above it there.

- **Wall Clock LED ring: the seconds were one late.** The light for each second now comes on at that second (the 5-second light at :05, the 10-second light at :10 and so on); before, it lit one second late. At :00 only the top light is lit.
### Changed
- **Documentation reorganised.** The guides now live in folders (install, nodes, integrations, cards, admin) with a short index at docs/README.md, the README is a short introduction, developer notes are in CONTRIBUTING.md, and the integrations wish list has moved out of the repository. The old guide file names (using-stagewatch, first-sensor-node, feather-s3-tft-node, pressure-nodes, install-windows, install-raspberry-pi) stay as one-line pointers to the new pages until v0.4; docs/updating-and-backups.md has not moved.
- **Equipment card: smaller tiles.** A node's Temperature, Pressure and Humidity are now compact tiles that sit on one line and wrap onto more lines only when there are more sensors.
- **Quieter cards.** The Wall Clock no longer says "Stagewatch PC" in its title or "Stagewatch's own clock" under the time, the Ontime Timer no longer carries the line "From Ontime, not a Stagewatch timer", and the DirectOut GLOBCON card no longer shows "as reported by GLOBCON" or the footnote about the bars and the ▲ marks. The Wall Clock still warns when the clock is offline, stale or differs.
- **DirectOut GLOBCON: same meter height for 4, 8 and 16 channels.** On a half-width card, 16 channels were drawn much shorter than 4 or 8 because an older rule won; every channel count now uses the same height in each layout (phones with 16 channels keep their rows).
- **Admin Software card wording.** The Nightly note no longer says not to run it on show days; it says Nightly is checked only by machines and to try it away from a live show first.
- **DirectOut GLOBCON card heading.** The card title is now always **DirectOut GLOBCON**, with a subtitle such as **Controller 1 - Layer 1 - Channels 1-16** (controller name and layer label as GLOBCON reports them now).
- **DirectOut GLOBCON: every channel count in one row, one meter width.** At every card width (including half-width cards) the channels sit in one row of tall, narrow meters with the same width whether you show 4, 8 or 16 (they only shrink when the card is too narrow), and the channel name turns upright to fit. On a half-width tablet card with 16 channels the dB figure also turns upright. Phones keep their rows for 16 channels.

- **The Admin DirectOut GLOBCON card now says why it cannot connect.** While the link is down it shows the address Stagewatch is trying and a plain hint, for example "Nothing answered at 192.168.1.50:9091. Check that GLOBCON is running and that the Windows firewall on its computer allows port 9091." There is a hint for no answer, refused, address not found, a name that is not on the local network, something that is not GLOBCON, GLOBCON going silent and the connection being closed. A refused connection is now told apart from other failures. Only the Admin card shows the address; dashboards keep their short text with no address, and Stagewatch sends GLOBCON nothing new.

- **Sound level chart is easier to read in the light theme, and the wall note is quieter.** The three lines and their legend keys use darker colours in light mode only (at least 4.5:1 against the white card; the dark theme is unchanged), and still differ by solid, dashed and dotted style. On the wall screen the small note under the chart is tighter and muted (still 16px); tablet and phone are unchanged.
- **All Ontime settings are now in one Admin card called Ontime.** It holds the Connection (address, Test connection and the live status of the Wall Clock, Ontime Timer and Ontime Rundown cards), the Wall Clock's warning limit, and the event title switch for the Ontime Timer and Ontime Rundown, with one Save. The Wall Clock card keeps only its time source, format and date, with a pointer to the Ontime card; the separate Ontime Timer card is gone. The Ontime card starts closed, and stays open while Ontime cannot be reached. Nothing is saved differently: same settings, no change to saved files.
- **The dashboard header now stays at the top while a tablet or phone scrolls**, and is more compact on phones. The wall screen is unchanged.

- **Most Admin cards can now be folded away** by tapping their heading, so the page is shorter. Sensors, Event & show, Schedule, ESPHome nodes, Threshold alarms, Alarm notices, User dashboards and the Alarm log start open; Site, Software, OSC output, Security, Wall Clock, Ontime Timer, Barometer, Sound level (Smaart), DirectOut GLOBCON, Help and Integrations start closed. Stagewatch remembers each choice in that browser. A card that has something to tell you stays open (Site while the time zone is not set, Software while an update is available or running, OSC output while it has an error). **Expand all cards** and **Collapse all cards** at the top of the page open or close the rest. The Schedule summary now refreshes inside its card instead of replacing it.
- The **Connect a tablet** card in Admin can now be folded away by tapping its heading (open by default, and Stagewatch remembers your choice in that browser).
- The plain-digits **Wall Clock** is centred in its card and larger (up to 88 px on tablets, 56 px on phones, 220 px on the wall), with the note under it centred too.

- The **Ontime Rundown** card can also be set to half width (**Card width** in Edit cards), with a single-column list and smaller type.
- **Alarm bar: old notices time out, and connection problems read in plain words.** On dashboards, an acknowledged advisory notice now disappears 2 minutes after it was acknowledged, and a quiet (never beeping) advisory notice that has not changed for 30 minutes moves into an "Older notices (n)" fold-out, so nothing is hidden silently. A notice that is still beeping stays on the list until someone acknowledges it; a change of reason alone (for example "Timed out" to "Can't reach the node") updates the line but does not restart the timers. Alert and Stop alarms never time out. If a problem changes or comes back, the notice is shown again straight away with a fresh timer. Only the dashboard list changes: a missing node still shows Missing in the sensor list and in Admin. Both times are set in **Admin -> Alarm notices** (0 means never); saved settings gain an optional `alarms` section (`hide_acked_min`, `fold_old_min`): no schema change, no conversion; an older version ignores it and forgets it at its next save. The server's clock decides, so a page reload shows the same list. The alarm list gained the per-alarm fields `old`, `hide_in` and `fold_in`.
- **A node that cannot be reached is described in a short phrase, never a technical error.** The alarm line and the node's status now read, for example, "Feather ESP8266 + BME280: missing (can't reach the node)" instead of a long error text that included the node's IP address. The phrases are "Can't reach the node", "Connection refused", "Timed out", "Name not found", "Wrong encryption key", "API password not supported" and, for anything else, "Connection problem". Every device status text is also checked before it can reach a dashboard: anything that looks like an address, a host name or an error dump becomes "Connection problem". The full technical text is written to the log once per change.
- **Sound level: live values no longer show an updated time.** A value that has gone old still turns grey and shows its age ("Old reading, 12 s ago"); "Not available" and "No signal from Smaart" are unchanged. The line is reserved so a box does not change height.

### Added
- **The Admin Help card now links to the Stagewatch guides on GitHub**, grouped as Getting started, Day to day, Hardware and nodes and Reference. The links need an internet connection and open in a new tab; Stagewatch itself still works offline. A test checks that every linked file exists.
- **History chart: "Show equipment sensors".** A tick under the chart (off by default, remembered per browser) also draws Equipment sensors of the chosen kind, such as a rack temperature, as separate dashed lines named after the sensor. They never enter the site average or any site figure, and nothing new is sent to the dashboards.
- **"Sleeps between readings" for deep-sleep ESPHome nodes (not yet tested on a real deep-sleep node).** In **Admin -> ESPHome nodes**, type how many minutes a node sleeps between wake-ups. While it is out of contact but its last reading is no older than 2.5 times that (rounded up to whole minutes), the node and its sensors show **Sleeping** with the age of the last reading, instead of stale or missing, and no node-offline alarm is raised. After that limit it shows stale and missing as normal. The last real reading is kept as it was; Stagewatch never shows a zero or an invented value, and a node that has not reported yet is never shown as sleeping. While the reading is within the limit it still counts in the site average (Environment) as it did before. Leave the box empty and nothing changes. Saved settings gain an optional `sleep_minutes` on each ESPHome node: no schema change, no conversion; an older version ignores it and treats the node as always on. The public snapshot gains only `sleeps`, `sleeping` and `last_reading` on a node that has the setting, and `sleeping` on its sensors.
- **Integrations in Admin say how they get their data.** Each integration can now carry an optional `iot_class` of `local_push`, `local_poll` or `cloud`, shown as a small tag under its name: "Local, live push", "Local, checks every few seconds" or, as a warning, "Uses the internet". ESPHome, Ontime, Smaart and GLOBCON are marked local, live push; OSC output is left unmarked. An integration with no value shows no tag.
- **DirectOut GLOBCON card (names, layers and live level meters checked on one real controller; the scale for different channel types and password login not yet tested).** A new card shows the live level meters DirectOut's GLOBCON reports for one controller: a chosen group of channels as large bars with the channel number, GLOBCON's name for it and the level in dB, the controller's name and the layer's name as GLOBCON reports them right now, and the words "as reported by GLOBCON". Pick the controller (1 to 16) and the channels per dashboard under **Edit cards** (Channels 1 to 4, 5 to 8, 1 to 8, 9 to 12, 13 to 16, 9 to 16 or 1 to 16; strip numbers on the controller's current layer; every channel of the group is shown, and one GLOBCON says has no level meter shows an empty bar and "no meter", never zero; a dashboard saved earlier keeps "first 4 or 8 with a level" until you choose a group). The card can be made **Half** width like Wall Clock, with a compact grid for 16 channels; set GLOBCON's address (127.0.0.1, port 9091 to begin with) and an optional password under **Admin -> DirectOut GLOBCON**. It is read-only: Stagewatch sends GLOBCON only Ping, GET, SUBSCRIBE and UNSUBSCRIBE (and a log-in, only if you saved a password and GLOBCON asks for one) and can never send SET, UPDATE or ACTION, so it cannot move a fader, mute, solo, change a layer or run a function. A test fails if any other message is ever sent. Levels are shown exactly as GLOBCON reports them (no peak or RMS claim, no averaging or smoothing), GLOBCON's "no signal" (-250) shows as an empty bar, and if GLOBCON goes quiet the last levels stay on screen, dimmed and struck through, with their age; nothing is shown as zero, recorded or back-filled. Browsers get about four updates a second (GLOBCON sends ten). The device is an Equipment service: never part of the site averages, and its loss raises a quiet notice only. The wire format is read by a small hand-written decoder (no new package). Written from GLOBCON's own web page and checked against one recording of it; names, layers and labels checked on one real controller (2026-10); live level meters, the metering scale for different channel types and password login not yet tested. Saved settings gain an optional `globcon` section and a per-dashboard `globcon` option (`controller`, `strips`, and an optional `range` such as `9-16`): no schema change, no conversion; an older version ignores them and forgets them at its next save. The dashboards' public fields gain `globcon` (controller, strips and range only); the snapshot gains `globcon_meters`, which carries all 16 strips (label, whether GLOBCON gives it a meter, and the level) for each wanted controller so every dashboard can pick its own group. Try it with `--emulate`: the wall dashboard gets the card, with a simulated dropout every 90 seconds. Seen in a headless browser on the wall, tablet and phone sizes, not on real screens.
- **Calibration changes leave a marker.** Saving a sensor in Admin with a different calibration offset, or with **Include in average** switched on or off, adds one system marker to the timeline with the sensor's name and the old and new value (for example "Calibration changed: Stage Left Temp offset +0.3 °C (was 0 °C)"), so the crew can see why a site value stepped. One marker per save; nothing is added when a save changes nothing, when a sensor is first adopted, for an Equipment sensor's average tick, or at start-up. No schema change; it uses the existing system marker, so notes and hiding work as usual.
- **Half-size cards.** Under **Admin -> User dashboards -> Edit cards**, **Wall Clock** and **Ontime Timer** now have a **Size** choice (Full or Half). Half-size cards sit side by side with another half-size card on tablet and wall screens, and a lone half-size card stays half width. A phone always shows every card full width, and below 900 px wide a tablet screen shows one column. Every card stays Full unless you choose Half, so nothing changes by itself. The Wall Clock face and the Ontime Timer count and title shrink to fit the narrower card. Saved dashboards gain an optional `card_sizes` list (card name and `full` or `half`); there is no data conversion, no backup is needed and the schema versions are unchanged. An older version ignores it and drops it the next time it saves, so choose Half again after you upgrade.
- **Sound level: graph range.** **Admin → Sound level (Smaart)** has a new **Graph range**: **Automatic** fits the timeline to the readings (tidy multiples of 5 dB, never narrower than 20 dB, and the scale moves only when the readings leave it, so it does not jump on every sample; gaps and not-available values never count as zero) or **Custom** with **Min** and **Max** dB (0 to 200, at least 10 dB apart, prefilled 22 and 145). A custom graph never hides a reading outside it: the line runs to the edge, a small triangle marks it and a note under the graph says so; the numbers in the boxes are unaffected. Saved settings gain optional `chart_range`, `chart_min_db` and `chart_max_db` keys in the existing `spl` section (not written while automatic with the defaults): no schema change; a damaged range falls back to automatic; an older version ignores them, so going back to an older build drops the graph range at its next save. Saving only the range does not restart or re-login the Smaart connection. The only new public fields are those three, on the Sound level device. Not seen on a tablet, phone or wall in a real browser by the developer.
- **Sound level: locations.** Give the Sound level card a **Default location** and, once Smaart is connected, a **Location for this input** for each input (up to eight), for example "FOH" or "Stage left". The card title reads "Sound level · FOH" when every value has the same location; otherwise each value shows its own under its name. Locations are labels only: they are never part of an entity id, a stored key or the history, saving them does not restart or re-login the Smaart connection, and text is cleaned (40 characters, no control characters) and shown as plain text. A location whose input Smaart no longer lists shows as "Not listed now" with a Remove button. Saved settings gain optional `location` and `locations` keys in the existing `spl` section (not written when empty): no schema change, no conversion; an older version ignores them, so going back to an older build drops the locations and the graph range at its next save. The only new public field is `location` on a sound level value.
- **Sound level: a Refresh button.** After you rename an input in Smaart (or start a new one), press **Refresh** on **Admin → Sound level (Smaart)** and the input and value drop-downs read Smaart's names again, keeping what you chose where Smaart still lists it. A chosen input or value that Smaart no longer lists stays chosen, is marked "Smaart does not list this", and shows as not available (never zero, never moved to another input). It asks Smaart with the same "which inputs are active?" message Stagewatch already uses, so the list of messages sent to Smaart is unchanged, and at most once every 2 seconds. It says "Smaart is not connected" if there is no link. The drop-downs also follow Smaart's lists by themselves while the page is open. No settings change. Not tested against a live Smaart.
- **Sound level: the real Smaart connection, and a choice of input for each value.** Each of the (up to three) sound level values is now an **input** and a **value**, both picked from drop-downs filled with Smaart's own lists once Stagewatch is connected (for example "ASIO MADIface USB : Channel 7 (1)" and "SPL A Slow", "SPL C Slow", "LAeq 1", "LAeq 10"; the "FS Peak" value is left out, as Smaart's own page does). Values on different inputs are never combined. A value saved before this version has no input and means "the first input Smaart lists"; it keeps its name and its history. The old normal choices map to Smaart's wording ("SPL A Slow", "SPL C Slow", "LAeq 15"); if Smaart does not list "LAeq 15" the admin page says so and that value shows as not available, instead of guessing which LAeq you meant. **Written from Smaart's own web page script and now tested live on Smaart Suite 9.6.4**; other Smaart versions have not been tested (the Admin card says so). What Stagewatch sends to Smaart is a fixed list of exactly four messages, checked in one place and pinned by a test: ask whether a password is needed, ask for the list of inputs, send the API password (log-in only), and ask for one update a second. It never starts or stops measuring, never changes calibration, gain, logging, alarms or the mix, and never reads Smaart's history or log streams (so a gap stays a gap; nothing is back-filled). A reading Smaart marks as overload, or does not give, shows as a dash, never zero. Smaart's API password (if you set one in Smaart under Options → Preferences → API) is entered in **Admin → Sound level (Smaart)**; it is stored in the settings file like an ESPHome encryption key, is write-only (the page only says "a password is saved"; leaving the box empty keeps it, and a tick removes it), is never logged, and is left out of the support bundle. A wrong password is reported plainly and is **not** retried until you save a new one. If Smaart has no active inputs the page says to start logging in Smaart. Only Smaart's `/api/v4/` address is known; another Smaart version that answers differently is reported as "did not answer like Smaart's API". The port is the one Smaart's SPL web page uses (26000 is the usual example): please confirm it on your Smaart. Emulate mode now acts like this protocol: two inputs, the four values, no "LAeq 15", an occasional overload point and a dropout. Saved settings gain `meters` and `password` keys in the existing `spl` section (older `slots` are still read and still written for first-input values), so there is no data conversion, no backup is needed and the schema versions are unchanged; an older version ignores the new keys and drops them the next time it saves, so enter them again after you upgrade. Saving the Sound level settings with a password (even the same one) now logs in again at once, so "check it and save again" works after a refused password; the password is sent as plain text on the show network, so use one that is unique to Smaart; typed IPv4-in-IPv6 addresses are refused like public ones; a name that will not look up now times out instead of waiting; a numeric `password: 1234` in the settings file is read as text; an empty port means 26000; and the card's intro tucks the list of messages sent to Smaart into a fold-out.
- **Sound level shows which input a meter listens to.** When the software names the input (Smaart writes it like "ASIO MADIface USB : Channel 7 (1)"), the Sound level card and the Admin status show it as a small plain-text line, and time-weighted values read "SPL C Slow" as Smaart writes them (labels only; stored data and ids are unchanged). The real connection leaves the name empty until the developer kit has been read, so only emulate mode shows it, and nothing is shown when it is unknown.
- **Ontime Rundown card.** A new dashboard card shows where [Ontime](https://github.com/cpvalente/ontime) is in the day (the running event is highlighted in the event list), whether it is running **ahead** or **behind** (for example "▼ 4:10 BEHIND", with words and a triangle, never colour alone), the planned start and end, when Ontime expects to finish, when it started, and a bar for how far through the day it is. "On time" means within 30 seconds and is shown small and calm, because nothing needs attention (behind and ahead stay large); behind is amber, then orange, never red. It shows Ontime's own offset (whichever mode Ontime reports, labelled "vs plan" or "since start") and Ontime's own clock times, not converted to Stagewatch's time zone. It says so in words when the show has not started, has finished, or Ontime has no rundown, and shows "STALE" or "OFFLINE" (a gap, never a zero) when Ontime goes quiet. Tick **Ontime Rundown** under **Admin → User dashboards → Edit cards**; it is never added by default and uses the same Ontime address and the same single connection as the Wall Clock and Ontime Timer cards. Stagewatch still only listens and sends nothing to Ontime, with one deliberate addition: while a dashboard has this card it makes one extra read-only request, `GET /data/rundowns/current`, for the **event list** (cue, title, start and end time, skipped), when the running event changes and at least once a minute (never more often than every 5 seconds, no redirects followed, 1 MiB limit, a failed read keeps the last list marked "may be out of date"). The card also shows the **title and note of the running event** and the list of events around it (a tablet shows the running event with 2 before and 8 after, a phone 4 after, a wall 10 after). **Anyone who can open the dashboard can see these titles and notes**, so keep the card off dashboards that should not show them, or untick **Show the event title on dashboards** in the Ontime Timer card on the Admin page: that one switch now hides titles and notes on both the Timer and the Rundown card (the list keeps cues and times). If the running event cannot be found in the list, the card says so and shows no list; it never guesses a position. Colours, custom fields and triggers are never read. **Ahead and behind follow Ontime's own screen, confirmed on a real Ontime 4.14.0: a positive offset is behind and a negative one is ahead.** **Experimental:** only one situation has been recorded from a real Ontime 4.14.0 (running event 9 of 16, offset 0). What "finished" and "no rundown" look like, groups and milestones in the list, and a multi-day rundown are assumptions, covered by hand-made test data and listed in the user guide. If Ontime sends a rundown block Stagewatch can't read, the card keeps the last figures that made sense, strikes them through and says "CAN'T READ" until a readable block arrives; it never guesses. `--emulate` puts the card high on the wall dashboard with a story from not started through amber and orange, ahead, no rundown loaded and finished, with stale and offline gaps. There are no new settings, so there is no data conversion and no backup is needed; if you go back to an older version after ticking this card, the older version drops the card the next time you save dashboards there, so tick it again after you upgrade.
- **Sound level (Smaart), first part.** A new **Sound level** card shows up to three sound level values you choose, normally **A Slow**, **C Slow** and **LAeq 15 min**, with their timeline on one chart. Stagewatch records the numbers **exactly as the measurement software sends them**: it never averages, smooths, rounds or corrects them, and a value the software does not give shows as a dash, never as zero. If the software goes quiet or away, that is a gap in the chart (the line breaks), the card says so, and one marker is added when the readings come back. On a long view the chart shows the last reading in each interval and says so. Sound levels are never part of the site average and cannot be given a calibration offset. The address starts as this computer (`127.0.0.1`) on port `26000`; both can be changed. Set it up under **Admin → Sound level (Smaart)** (switch it on, choose the values) and add the card with **User dashboards → Edit cards**; it stays hidden until values are set up and is never added by default. **This is not tested against a real Smaart.** Stagewatch was written without the Smaart developer kit (Rational Acoustics supply it on request), so the real connection can reach Smaart but cannot read a value yet; the simulated source in **emulate mode** (`--emulate`) shows how the card behaves, including a dropout and a value that is not available. The Smaart address must be on your local network: public addresses and number-like names (such as 134744072 or 0x8.0x8.0x8.0x8) are refused, and a name is looked up and checked each time it connects. A saved address that is no longer acceptable is cleared with a warning instead of resetting your settings. Stagewatch only listens: it sends nothing to Smaart and never changes calibration, gain, logging, alarms or the mix. Saved settings only add a new `spl` section, so there is no data conversion, no backup is needed and the schema versions are unchanged; an older version ignores the section and drops it the next time it saves.
- **Environment and Equipment roles.** Each ESPHome node now has a **Role**: **Environment** (the air at the site, as before) or **Equipment** (gear, such as an amp rack or a power supply). Equipment readings are never part of the site average, the speed of sound, the dew point, the barometer or the accuracy weighting, so a hot rack cannot pull the site temperature up. Choose the role when you adopt a node (Environment is pre-selected) or later in the **ESPHome nodes** list. In **Sensors: calibration & averaging**, a sensor can follow its node or be set to Environment or Equipment on its own, the node folds sit under **Environment** and **Equipment** headings, and the Average tick and accuracy boxes grey out on Equipment rows ("Equipment readings are never averaged"). Every node you already have stays Environment, so nothing changes until you change a role. On dashboards, the **Sensors** table gets the same two headings when you have any Equipment sensor, the history chart plots only Environment sensors, and a new **Equipment** card (never switched on by default; add it with **Edit cards**) shows each Equipment reading by node. It stays hidden while you have none. Threshold alarms work on both roles, and an Equipment threshold looks only at its own sensor. Emulate mode has a new "Rack 1 (sim)" Equipment node. If you go back to an older version, it ignores roles and averages every sensor again, and it drops the roles the next time it saves, so set them again after you upgrade.
- Admin page: each sensor in **Sensors: calibration & averaging** can now have an **Accuracy** (the maker's ± figure, in °C, %RH or hPa) marked **typical** or **maximum**. A **Preset…** list fills in the typical figure for common parts (SHT45, TMP117, DPS310, BME280, BMP280, MS8607) from the manufacturers' pages, and leaves the box empty, with a note, where no clear figure was found (SHT40, SHT41, MPL3115A2, and the BME280 and BMP280 temperature). The figure stays with the board, like its offset, and shows only on the Admin page. A new switch, **Weight the average by accuracy** (off by default), makes sensors with a smaller figure count for more in the site average, but only for a kind where every sensor in the average has a figure and the figures are all typical or all maximum. No sensor counts for more than 80 % (the card says when that limit applies), so the average still covers every place you put a sensor. Otherwise that kind keeps equal weights and the card says why. A **Share** column shows how much each sensor counts right now. If you go back to an older version, it ignores these new settings and drops them the next time it saves, so you would need to type them in again.
- Admin page: **Connect a tablet** now has one fold-out section per dashboard, plus one for the home page, each with its QR code and addresses (up to 3 start open, otherwise only the first). **Software** is folded into **Installed**, **Updates**, **History**, **Data backups** and **Displaced data**, each with a one-line status; **Updates** stays open while an update is available or running. Both cards have **Expand all** and **Collapse all**, and Stagewatch remembers your choices in this browser.
- Admin page: **Sensors: calibration & averaging** now has one fold-out section per node, showing its status, how many sensors it has and any offset (for example "offset: Pressure -1.0 hPa"). Nodes with an offset, or that are not ok, start open. Stagewatch remembers which you open in this browser, and **Expand all** and **Collapse all** sit at the top of the card.
- Dashboards: a sensor with a calibration offset now shows a `*` after its value in the **Sensors** table, with a note under the table such as "* Calibration offset applied: Feather S3 -1.0 hPa". The chart key marks the sensor too, and the Site average line when a sensor in that average has an offset. The change appears on open dashboards straight away.
- ESPHome nodes: two new all-in-one environment node files (S3 Feather or XIAO ESP32C6, with a DPS310 and a Sensirion SHT45) report pressure, air temperature and humidity from one box; the pressure nodes guide covers parts, wiring and where to place the SHT45. Not yet tested on hardware.
- ESPHome nodes: four new pressure (barometer) node files and a build guide, [Pressure nodes](docs/nodes/pressure-nodes.md), for an ESP32-S3 Feather or a XIAO ESP32C6 with a DPS310, and a Feather HUZZAH with an MPL3115A2 or a BME280/BMP280. They are checked by ESPHome but not yet tested on real boards.
- Ontime Timer: a new dashboard card that shows the countdown **Ontime** is running, with the
  event's title, so the stage manager's timer sits next to your alarms and readings. It shows the
  time left (m:ss, or h:mm:ss from an hour), a progress bar, and the state in words with a symbol:
  ▶ RUNNING, ▶ ROLLING, ⏸ PAUSED, ● READY or ■ STOPPED. Tablets also show time added or removed,
  when the item finishes and how long it has run. The card turns amber and then orange using
  **Ontime's own warning and danger times** for that event, with words such as "UNDER 2 MIN". If
  Ontime doesn't send them, it uses the warning minutes you set under **Admin → Site**. When the time
  is up it counts on as -0:01, -0:02 in orange with "▲ OVER" (never red). If nothing arrives from
  Ontime the time is struck through and says "▲ STALE", and if Ontime is gone it says "▲ OFFLINE";
  an old countdown is never shown as live. Tick **Ontime Timer** under **Admin → User dashboards →
  Edit cards**. It uses the same **Ontime address** as the Wall Clock (the address box and
  **Test connection** now show whenever either card is switched on) and shares the one connection:
  Stagewatch still only listens and never sends anything to Ontime, and it reads only the main
  timer and the loaded event's title and warning times, not your rundown, notes or messages. The
  event title is shown on every dashboard by default; untick **Admin → Ontime Timer → Show the event
  title on dashboards** to hide it. This is Ontime's timer on a screen, not a Stagewatch timer and
  not a cue. It is **experimental**: only the "rolling" state has been checked against a real Ontime
  (4.14.0); pause, ready, stopped, running over and added time are built and tested but still to
  be checked against the real thing. If Ontime stops, a quiet notice appears in the alarm bar (never
  a sound), the same one the Wall Clock uses. `--emulate` puts the card on the wall dashboard and
  runs a three-minute story: running, paused, time added, running over, stopped, ready, stale and
  offline. Action needed: none. If you go back to an older version of Stagewatch after ticking this
  card, the older version doesn't know the card: the next time you save dashboards there it is
  taken off, and the title setting is forgotten (event titles go back to being shown), so you would
  tick the card and untick the title option again. When Ontime doesn't send its own warning times, the
  card says "Warning times from Stagewatch settings" so you know where the colours come from.
- Dashboards: a new **Barometer** card, for outdoor events and anywhere with a pressure sensor (a BME280
  node). It shows the **sea-level pressure** on an old-style dial (the words Stormy, Rain, Change, Fair and
  Very dry sit at their traditional places), how the pressure has **changed over the last 3 hours** in the Met
  Office's words (steady, rising or falling slowly, quickly or very rapidly), a small hand for where it was
  3 hours ago, and a rough **Pressure hint** with a weather picture. When pressure falls by 3.6 hPa or more in
  3 hours (the Met Office's "falling quickly") the card shows **FALLING QUICKLY** with ▼▼ and a reminder to check
  wind, lightning and the forecast. The card is a guide from pressure at this site only. It is not a forecast and
  never replaces the Met Office forecast and warnings or your event's weather plan. The wall layout shows big
  numbers instead of a dial. It says "Collecting pressure history, trend ready about 21:30" until 3 hours of unbroken readings exist, and
  shows a gap (never a guess) if the sensor or Stagewatch stopped for more than 3 minutes, and says "Not enough readings to give a trend yet" when readings are too thin.
  The Pressure hint uses the Zambretti method, which has odd corners at low pressure and in winter (see the user guide); it is never a forecast. Pressure readings that are not plausible are ignored. Tick it under
  **Admin → User dashboards → Edit cards**; it is never switched on by default. Pressure is shown in hPa only.
  The sea-level figure uses the measured temperature and the altitude in **Admin → Site**.
- Admin: **Set altitude from today's sea-level pressure** (in the Site card). Type the sea-level pressure
  from the Met Office, a weather app or the nearest airport (QNH); Stagewatch works out the altitude that makes
  the barometer read that figure and asks you to confirm before it saves anything. **Admin → Barometer** sets the
  hemisphere (for the summer and winter months of the hint) and an optional silent alarm and marker when pressure
  falls quickly (off by default, never sounds). `--emulate` has demo weather buttons (settled high, slow fall,
  front arriving, storm, clearing, sensor dropout, no sensor).
  If you go back to an older version of Stagewatch, it forgets the Barometer settings; nothing else changes.
- Wall Clock: the card now has **three looks**, chosen for each dashboard: plain digits (as
  before), an **LED ring** (an outer ring of 60 lights for the seconds, an inner ring of 12 brighter lights for the hours,
  and the time in the middle) and **7-segment digits** like a studio clock. The ring and 7-segment looks
  are always red on black, by day and by night. Choose the look under **Admin → User dashboards →
  Edit cards → Wall Clock look**. Under **Admin → Wall Clock** you can also choose 24-hour or
  12-hour (am/pm), show the date. A ring on a card narrower than about 280 pixels shows plain digits. "Differs",
  "stale" and "offline" are shown with words and a ▲ as well as a dashed outline or a line through
  the time, never colour alone. `--emulate` gives the three stock dashboards one look each, and the
  clock cycles through live, differs, stale and offline every two minutes.
- Wall Clock: a new time source, **Stagewatch PC**, the clock of the computer running Stagewatch.
  It is the standard for **new** installations. An installation already set to Ontime stays on
  Ontime. One source serves the whole installation, and Stagewatch never switches to another
  by itself: if Ontime stops, the card shows "Stale" and then "offline". Choose the source under
  **Admin → Wall Clock → Time source**. Action needed: none. If you go back to an older version
  of Stagewatch after choosing Stagewatch PC, the older version sets the Wall Clock settings back to
  Ontime and keeps a copy of your old settings file next to it (`config.invalid.yaml`); your PIN and
  other settings are kept. It also forgets the looks you chose, so you would choose them again.
- Schedule card: you can now choose its **warning times**. In **Admin → Site → Warning times
  (minutes)**, type the minutes before an item ends, for example `15, 5, 1!` (up to 8 times, 1 to
  240 minutes). The card goes amber at the first time and orange at every later one, with a tag
  such as "5 MIN". The next item turns amber within the last time. Put `!` after a time to make the
  card flash at that time: the left edge, the tag and the progress bar fade slowly about once a
  second, and stop when the item ends. With "reduce motion" switched on in the device, they stay
  steady and stronger instead. The standard is still `15, 5` with no flashing. One list applies to
  every dashboard. Visual only; no sound. Your saved settings are not changed (a Nightly
  "flash the last step" tick becomes a `!` on the smallest time). An older version of Stagewatch
  ignores these settings.
- Dashboards: a **Wall Clock** card shows the time of day from your Ontime rundown (version 4.14 tested)
  in large HH:MM:SS, as Ontime sends it. If it differs from Stagewatch's own time by more than your
  limit (2 s unless you change it), the card says by how much, and tells you to check the time zones
  when the difference is whole hours. It says "Ontime offline" when it can't hear Ontime, and "Stale"
  if nothing has arrived for 3 s. Stagewatch only listens to Ontime: it never sends it anything and
  does not read your rundown. Switch it on under **Admin → User dashboards → Edit cards**, then set the
  Ontime address in the new **Wall Clock** card (**Test connection** checks it). It is not on any
  dashboard by default, and Stagewatch does not contact Ontime until a dashboard has the card.
  If Ontime can't be reached you get a quiet on-screen notice, never a sound. Experimental until
  tested with a real show. `--emulate` shows a clock with an occasional short dropout.
- Admin: services such as Ontime are listed under **Integrations**, not in the ESPHome nodes table
  or on the Sensors card.
- Markers: you can add a **note** to any marker, to say what happened or what was changed.
  Tap a marker, then **Add note** or **Edit note** under the drift panel. Notes are plain text,
  new lines are fine, up to 1,000 characters. Every open screen shows the change straight away.
- Markers: **Hide** takes a marker off the chart and out of the list. It stays in the history,
  the drift numbers and reports. Tick **Show hidden (n)** under the marker list to see hidden
  markers (dimmed), and tap **Un-hide** to put one back. Any dashboard allowed to add markers can
  write notes and hide or un-hide any marker. Deleting a marker still needs the admin PIN.
- Markers: notes are shown on every screen on the show network, so the note box now says so and
  asks you not to put names or phone numbers in. Changes to a marker's note or hidden state are
  written to the log (who and what, never the text). An alarm's marker can't be changed while
  that alarm is still active. Adding an item to the schedule after its time has passed never
  puts a marker in the past.
- Alarms: when someone taps **Acknowledge**, the alarm's **ALARM:** marker is hidden, so the
  chart doesn't fill up with alarms already dealt with. An alarm that clears by itself keeps its
  marker on the chart.
- Schedule card: NOW now has a progress bar showing how much of the item's planned time has gone
  (it turns amber and orange with the last 15 and 5 minutes). When the next item starts as this one
  ends, NEXT shows only its start time, not the same countdown twice.
- Schedule: Stagewatch now puts a blue ◆ marker on the chart at each soundcheck, at doors, and
  when each act goes on stage and comes off ("Kestrel Road on stage"). Off stage only appears if
  the act has an end time or the curfew cuts it off. Markers sit at the planned times. Each line
  in the schedule editor has a **Marker** tick box (ticked for soundcheck, doors and act lines)
  to leave a line out or add one, and **Add markers from the schedule** at the top of the page
  switches them all off. Saving again or restarting never adds the same marker twice. A
  marker is only placed if Stagewatch is running as the moment passes. If it was off, that
  moment gets no marker and is never added later; the gap in the data and the "Stagewatch was
  off" marker show why.
- Dashboards: a **Day / Night** button in the top bar switches between the light and dark
  look. Each screen remembers its choice; until you tap it, it follows the device's own setting.
- Sensors card: new **Signal** and **Battery** columns for nodes that report them (for example
  the Feather node). Signal shows in dBm with "good", "fair" or "weak", in amber when weak;
  battery shows in %, in amber with "low" under 20 %. The columns only appear when a node has
  them, and neither is ever counted in the site averages.
- ESPHome nodes: a new sensor node for the Adafruit ESP32-S3 TFT Feather with an MS8607 sensor. Its screen shows temperature, humidity and pressure, plus dots for Wi-Fi and Stagewatch. A new step-by-step guide covers building and adopting it. Not yet tested on real hardware. **Action needed:** add a `wifi_ap_password` line to your `secrets.yaml` (see `secrets.example.yaml`) before building this node.
- Dashboards: a new Schedule card shows what's on NOW (and how long it has left), what's NEXT
  (with a countdown). On a tablet it also shows the running
  order, with finished items greyed out. Tap an act to see its setlist. On a phone it's a short
  strip; tap it to see the rest. On a wall screen it's a large NOW / NEXT strip you can
  read from across the room. It never beeps.
  The card stays hidden until the show day has a schedule. If a dashboard has a Stage set, it
  shows only that stage's items, plus items with no stage.
- Admin page: a new Schedule card for the current show day. Add, remove and reorder items, and
  set each one's start and end time, kind (doors, act, changeover, curfew or other), title, stage
  and setlist. The setlist box shows a preview of how it will look on dashboards. To bring in a
  running order, paste it (or open a CSV or text file) and click **Preview**. Any line Stagewatch
  can't read is listed by its line number, and you then add the rest in one click. **Load demo
  day** fills in an example running order around the current time. If someone else changes the
  schedule while you're editing, Stagewatch tells you and keeps what you typed. Click **Reload**
  to see their version: your own list is then kept as text in the Paste box, so you can copy
  from it.
- Day schedule (used by the Schedule cards above): Stagewatch can now store the running order for each show day, with doors, acts, changeovers
  and curfew, an optional stage per item, and a plain-text or Markdown setlist per act. Times
  are 24-hour site time. A time earlier than the day rollover (06:00 by default) counts as the
  next morning, so "23:00–00:30" works. You can paste a running order as lines such as
  `19:00 Doors` or `19:30-20:15 Support`, as CSV (`start,end,title,kind,stage`, including Excel's
  "CSV UTF-8" files), or copied straight from a spreadsheet. You see a preview first, and any
  line Stagewatch can't read is listed by its line number. Limits: 300 items, 120 characters per
  title, 8 KB per setlist. Anyone on the show network can read the schedule; only the admin can
  change it. If you change the site's time zone or the show's day, every item keeps its local
  time (for example 19:00 stays 19:00, even across a clock change). On the night the clocks go
  forward, a time that doesn't exist (01:00–01:59 in the UK) is refused with a note saying
  which time to use instead. If two people edit the schedule at once, the second save is
  refused with "The schedule was changed elsewhere", so nobody's change is lost silently.
  A tab left open on an earlier day can't overwrite today's schedule either. Emulate mode starts
  with a "Demo Festival", Day 1, and a demo running order around the current time.
- Private site-config backup (`scripts/site_config.py`) now tracks an explicit list of files:
  `config.yaml`, event logos, on-site contacts, and event documents and templates. Backups,
  `config.yaml.bak`, temp files, `emulate/`, the key, the history database and logs are never
  included, and `push` refreshes the repo's `.gitignore` each time (and stops tracking anything
  it now excludes). Contacts and documents may hold personal data, so keep that repo private.
- Quiet notices: an alarm can now be marked silent. It shows in the alarm bar as a calm grey
  notice, never beeps, never needs an Acknowledge, and does not change the alarm level sent over
  OSC. The alarm log marks these entries with "(silent)". Nothing uses it yet; the Wall Clock
  source will, so a venue without Ontime never beeps.
- Dashboards: you can now choose which cards each dashboard shows, and in what order. In
  **Admin → User dashboards**, click **Edit cards** on a dashboard, tick the cards you want and
  use ▲ and ▼ to order them, then click **Save dashboards**. Your existing dashboards keep
  exactly the cards they show today. A dashboard with no cards shows only alarms.
- Dashboards: each dashboard can follow a **Stage** (for example "Main stage"), set in the same
  panel. Cards that show one stage, such as the schedule, use it.
- Dashboards: the **Open on a tablet** address and QR code is now a card. Wall screens keep it,
  and you can add it to any other dashboard too.
- Dashboards: when the temperature is outside 0–30 °C, or the air pressure outside 75–102 kPa,
  a quiet note under **Speed of sound** (and in the marker drift panel) says the figures are
  approximate. That is the range the speed-of-sound formula is tested for. The values are still
  shown and used, and it is not an alarm.
- Site time: set the show site's time zone under **Admin → Site → Time zone**. Every time on
  dashboards and the admin page (the clock, the chart, markers, the alarm log, show start times)
  then shows site time in 24-hour format, even on a tablet set to the wrong zone or country.
  Until you set it, Stagewatch uses the time zone of the computer it runs on, and the Site card
  says so in amber, with a button to use the zone of the browser you are on.
- Admin → Site: **New show day starts at** (06:00 unless you change it). A show day runs until
  that time next morning, so a reading or marker at 01:30 still counts as the night before.
  Keep it at 03:00 or later, so it stays clear of the hour when the clocks change.
- Dashboards: the chart's time labels stay on whole site hours when the clocks change during
  the time shown.
- Admin → Site: if a time zone or show-day start time isn't accepted, the message now says what
  to type, and that nothing has been changed. The new Site fields and the **Use ... from this
  browser** button are now at least 44 px tall for gloved fingers.
- ESPHome nodes: on a shared show network, other people's devices no longer clutter your
  **Discovered node** list. Click **Ignore** next to a node to hide it. **Show ignored** lists the
  hidden ones, and **Unignore** brings one back. You can ignore up to 200 nodes. Stagewatch only
  connects to nodes you adopt, so ignoring changes nothing else.
- Show history: Stagewatch now records when it starts and stops. After a crash, a power cut or
  the PC switching off without shutting Stagewatch down, it adds a marker such as "Stagewatch
  restarted after an unexpected stop (down about 4 min)", so the gap is easy to see on the chart.
- Show history is written safely to disk every minute, so a power cut loses at most about the
  last minute of readings.
- Supported browsers are listed in the using guide: dashboards on iOS 12 or later and recent
  Chrome, Edge, Firefox and Safari; the admin page on iOS 13 or later.
- A message if JavaScript is turned off.
- Events and show days: the admin **Shows** card is now **Event & show**. An event (a festival,
  a tour leg) is a group of show days. Click **Next day (same event)** to start Day 2, or
  **New event…** to end the current event and start a new one. Both ask you to confirm first.
  Markers, alarms and history belong to the current day, as before. Your existing shows are kept
  in an event called "Event 1", which you can rename.
- Events and show days: each day has a date. Stagewatch works it out from the site time and the
  **New show day starts at** time, so a day started after midnight still gets the right date.
  You can change it under **Rename or change the date**. Previous shows are listed by event.
- Dashboards: the line under the site name now reads *Dashboard · Event · Day*, for example
  "FOH · Summer Festival · Day 2".
- ESPHome nodes: sensor calibration now follows the physical board, not the name you gave it.
  Stagewatch reads each node's hardware address (its MAC) when it connects. If you change a
  node's address in Admin, its offsets stay with it. Your existing offsets are copied across the
  first time each node connects after the update, and readings stay exactly the same. If you go
  back to 0.2.0, your offsets still apply there too.
- ESPHome nodes: Stagewatch ignores a node's readings, and shows it as **fault**, when:
  - a different board answers at its address ("different hardware at this address");
  - the same board is added twice ("same board as another device");
  - a board you calibrated before is added under a new name ("board needs checking in
    Admin"), so old offsets are never used without you saying so.
  - **Admin → ESPHome nodes** explains each fault in plain words under the node's status and offers the way out: use the new board with or without the old calibration, start fresh, or accept a board that gave no hardware address. For the same board added twice, remove one of the two nodes.

  Readings never mix into the wrong board's history. The hardware address is shown on the
  admin page only, never on dashboards or in alarms. A MAC can be faked, so set an encryption
  key on every node to stop other devices pretending to be yours.

### Changed

- The **Wall Clock** card also shows the small Ontime logo while its time comes from Ontime (not for the Stagewatch PC clock).

- The **Ontime Timer** and **Ontime Rundown** cards show a small Ontime logo in their header corner, the same size and place as the Stagewatch badge on the Sound level card.

- The **Wall Clock** card no longer says "Matches Stagewatch" under an Ontime time that agrees; a line appears only when the time differs, is stale or offline.

- The **Ontime Timer** card shows the event title larger and bolder (32 px on tablets, 24 px on phones, 64 px on the wall), in full text colour, so it stands out from the count.

- The **Sound level** card shows a small Stagewatch badge in its header corner (26 px on dashboards, 44 px on the wall).
- Admin → Site: the altitude label now says the altitude is also used for the barometer's sea-level figure
  (it used to say it was only used without a pressure sensor).
- Wall Clock LED ring: the 60 lights for the seconds are now an outer ring, and the 12 hour marks
  are a separate inner ring that is always lit. The seconds fill up: every second that has passed
  in the minute stays lit, and all the lights go out at the start of the next minute (none are lit
  at :00). The "Ring light" choice is gone, because the ring always fills up. Action needed: none;
  a saved "ring" setting is kept but ignored. When the time goes stale, the lit lights freeze and dim.
- Admin: the **Wall Clock look** choice now sits on the Wall Clock line under **User dashboards**
  **Edit cards**, and only shows while the Wall Clock card is ticked for that dashboard.
- The schedule card no longer has a separate curfew timer. Instead, the act on now counts down to
  its end time (if it has one), turning amber at 15 minutes ("15 MIN") and orange at 5 ("5 MIN").
  NOW and NEXT now sit side by side, and the curfew is still listed in the running order.
- The schedule editor now has its own page, so Admin is shorter. On Admin, the Schedule card
  shows the day, how many items there are, and what is on NOW and NEXT. Click **Open schedule
  editor** to change the running order. It uses the same admin PIN: if you open the page without
  logging in, Stagewatch asks for the PIN and brings you back. The new page also has **Export
  CSV** (a spreadsheet file of the running order, without setlists) and **Print** (a clean
  black-on-white running order with the setlists, which you can also save as a PDF). The kind
  list in the editor follows the server, so new kinds appear without any change here.
- Schedule card after the show: the card goes calm ("Finished") instead of counting hours. Once the day changes over and
  nobody has pressed Next day, tablets and phones show a small note ("Yesterday's schedule ...
  Start the next day in Admin") and the wall screen hides the card. NEXT turns amber with
  "STARTS IN 5 MIN" for its last five minutes. An item with no end time no longer shows a countdown under NOW, just its
  start time.
- Schedule kinds: Venue Access, Load In, Crew Call, Soundcheck and Load Out join Doors, Act,
  Changeover and Curfew, and an import picks them up from titles ("Video Load In", "Matt
  Soundcheck"). An item that starts after the curfew, such as Load Out, now shows as NOW while
  it runs instead of the card saying the show is over.
- Wall screen: chart marker
  labels are larger. On touch screens marker tabs are taller and easier to tap. In the running
  order, finished items are easier to read.
- Markers on the chart are easier to read. Labels now stack in up to three rows instead of
  piling on top of each other, and when there is still no room a marker shrinks to a small
  tab you can tap to select it. Markers are coloured by where they came from, and each also
  has its own shape: amber ▼ for crew marks, grey ■ for Stagewatch's own notes, orange ▲ for
  alarms (blue ◆ and purple ● are kept for the schedule and contacts). The marker list shows the
  same shape and colour. The marker you select always keeps its full label.
- Dates and numbers now always use UK style, whatever language the tablet or browser is set
  to. Dates run day, month, year ("Fri 2 Oct 2026, 14:05"), and large numbers have a comma
  for thousands ("1,013.2 hPa").
- Dashboards: a dashboard with no cards now says so, and where to choose cards, instead of
  showing a blank screen. On wall screens the "approximate" note and the small lines under each
  tile are larger. In **Edit cards**, the ▲ and ▼ buttons have a clear outline in the light theme.
- Admin page: the **User dashboards** card now spans the full width, to make room for
  **Edit cards**. **OSC output** sits next to **Security**, and the **Alarm log** below them.
- Windows install guide: a new section for PCs with more than one network card. It covers
  setting each network to Private and fixing "Unidentified network" show networks that Windows
  keeps as Public.
- Windows install guide: a new step suggests turning off Fast Startup on show PCs, so a normal
  shut down is recorded as "the computer restarted or lost power" rather than an unexpected stop.
- Saved data: this update converts your settings and show history to a new format, ready for
  events, show days, running orders, the Wall Clock, marker notes, hidden markers and schedule
  markers. If you already run a test build from before marker notes, its show history is
  converted once more, the same safe way. Stagewatch takes a backup automatically
  before it updates. Going back to the older version (**Admin → Software → Roll back…**) restores
  that backup, so your data is exactly as it was before the update. Anything recorded after the
  update is set aside in the backups folder, not deleted. The conversion takes a few seconds, even
  with a long history.
- If you run Stagewatch from a downloaded copy (not installed), it saves a safety copy of your show
  history as `stagewatch.sqlite3.pre-v3.bak` in your data folder before converting it. It keeps
  only the two newest of these copies and deletes older ones. You can delete them once you are
  happy with the new version.
- Show history: all your existing shows are kept and grouped into one event called "Event 1".
- Dashboards look the same as before after the update, and saving **User dashboards** in the admin
  page keeps what each dashboard shows.
- Install guides: the `-Ref main` step is no longer needed now that v0.2.0 is released.
- Raspberry Pi / Linux: there is now only one way to install. `install.sh` always sets up the
  protected, updatable install (own `stagewatch` user, program in `/opt/stagewatch`, data in
  `/var/lib/stagewatch`). `--managed` is still accepted but does nothing. Tested on a Debian 13.7
  virtual machine; still not tested on real Raspberry Pi hardware.

### Fixed

- **Ontime Rundown card: "can't read" when the show ran off plan.** A real Ontime sends a negative "expected rundown end" while the rundown is running early or late; the card refused it. It is now read. Checked against a real Ontime 4.14.0 capture.

- **Sound level (Smaart): an input with brackets in its name was dropped.** Smaart names its streams with percent-encoding and brackets (for example `Channel 7 (1)`), and the first live test showed the card stuck on "Connected, but no values are arriving" because the only input was refused. Brackets and a few other harmless characters are now accepted; paths that could change the host (a leading `//`, `@`, `?`, `#`, `\`, `..`) are still refused. Checked against a real capture from Smaart Suite 9.6.4.
- XIAO ESP32C6 nodes: an optional external-antenna block (off by default; the built-in antenna stays
  the default) and a guide section on when to use it. Not yet tested on hardware.
- Admin: the adopted ESPHome nodes list now has an **Address** column: the IP address each node is
  connected on now ("Not connected" while it is down) and the name it was adopted with. Only the admin
  page shows it, never the dashboards.
- Charts: each chart now starts on a sensible scale (temperature 10 to 30 °C, humidity 0 to 100 %,
  pressure 980 to 1040 hPa, speed of sound 335 to 350 m/s) and stays on it while the readings fit,
  so the lines no longer jump about. If a reading goes outside, only that side of the scale grows.
- Sensor nodes: a battery gauge that reads a little over 100 % (or under 0) is now shown as 100 % (or 0 %). A reading that is not a number is ignored, never shown as 0 %.
- Site settings now show at once. Changing the smoothing time, outlier rejection, which
  sensors count towards the average, or a sensor offset used to ease in over a minute or two;
  now the site values jump straight to the new figure. Normal readings are still smoothed.
- The admin page no longer wipes text you are typing. Its five-second refresh used to rebuild the
  page while you were in a text area, or after you had typed into a field and clicked away; it now
  leaves the page alone until you save, and only updates the live values.
- After an update, a tablet or browser could keep using some old page files and show a broken
  admin page or dashboard until it was refreshed by hand (for example a dashboard showing only
  its top bar). Pages now ask for their files by a fingerprint of each file's contents, and
  browsers check for new files each time a page loads, so nobody needs to press Ctrl+F5 after an
  update, including when updating from 0.2.0.
- Old iPads and other browsers without a date picker show a plain box for dates. You can now
  type the date there as dd/mm/yyyy, and the day is written out underneath so you can check it.
- Software: after an update, a roll back and another update, **Roll back...** showed against two
  entries in the update history. It now shows only on the newest one.
- Security: Stagewatch now refuses messages larger than 64 KB from a dashboard's live connection.
  Normal dashboards are not affected.
- Windows: stopping or reinstalling Stagewatch with the install, uninstall or reset-PIN scripts
  was recorded as "Stagewatch restarted after an unexpected stop". The scripts now ask Stagewatch
  to stop properly first, so it is recorded as a normal stop.
- If the computer restarts or loses power, Stagewatch now says "Stagewatch was off for about 25 min
  (the computer restarted or lost power)" on the chart, with no alarm. "Unexpected stop" is kept
  for when Stagewatch itself stopped while the computer stayed on. On Windows with Fast Startup, a
  normal shutdown can still show as "unexpected stop". On Linux and Raspberry Pi, where the
  computer stops Stagewatch properly before restarting, the chart says "(the computer was
  restarted or shut down)" instead.
- Readings are no longer lost if the history file is busy for a moment while Stagewatch saves
  them: Stagewatch keeps them and tries again.
- Raspberry Pi / Linux: in-app updates were refused with "unsafe_permissions" on Debian 13, whose
  default settings make new folders group-writable. The installer now sets safe permissions itself
  and repairs an existing install. **Action needed** if you installed on Debian 13 before this fix:
  run the installer again (your data is kept), then check for updates.
- Update history showed "0.2.0 → 0.2.0" for Nightly updates. When the version number is the same, it now
  also shows which build, for example "0.2.0 (3d4f56e) → 0.2.0 (3f91b89)".
- Update checks failed with "Update source not reachable" (or were refused) when the project had no Nightly build published yet, even on the Stable channel. A missing Nightly build no longer blocks Stable updates or re-running the installers.
- Old browsers (such as the 2016 Edge on Windows 10) showed a blank page. Stagewatch now says
  **This browser is too old for Stagewatch** and what to use instead.
- Dashboards now work on iPads with iOS 12 (iPad Air 1, mini 2 and 3): the history chart, alarm
  colours, the alarm sound button and the spacing in the top bar no longer break on old Safari.

### Removed

- The Wall Clock **Blink the colons** option is removed: it was unstable. The colons are always steady. A saved `colon_blink` setting is ignored.
- The older Linux install, where the service ran from your own downloaded folder as your own user
  and could not be updated from the admin page.
  **Action needed** if you used it: run `bash deploy/pi/install.sh --kiosk` again from your
  Stagewatch folder (leave off `--kiosk` if you did not use it). The installer stops the old
  service, switches you over and **keeps your data**; it also saves a safety copy of it as
  `/var/lib/stagewatch.pre-managed-<date>` that you can delete once you are happy.

### Security
- The "Open on a tablet" footer now gives the address on the network the screen is using, never an
  address from another network card (for example the venue internet or a VPN).
- Dashboard titles (up to 80 characters) and stage names can no longer contain hidden or control
  characters that could make them read misleadingly on screens.
- When the admin page sent something invalid, the error reply repeated back what was sent,
  which could include a PIN typed into the wrong place. Error replies now say only which field was
  wrong and why.

## [0.2.0] - 2026-10-01

### Highlights
- **Update from the admin page.** Admin → Software checks for new versions, updates with one tap
  (admin PIN required) and can roll back if anything goes wrong. Your data is backed up
  automatically when an update changes how it is stored. Choose **Stable** or **Nightly** (newest,
  less tested).
- **Starts by itself when the PC switches on**, before anyone logs in, and restarts itself if it
  crashes. Windows installs into a protected `C:\Stagewatch` folder, and your show data lives
  separately in `C:\ProgramData\Stagewatch`. Tested on Windows 11 and Windows 10. A Raspberry Pi /
  Linux version is included: tested on Debian 13.7 in a virtual machine, **not yet on Raspberry Pi
  hardware**.
- **Connect a tablet:** the admin page shows each dashboard's address and a QR code to scan. Wall
  screens show one in the footer.
- **Alarm sound button** on every dashboard: tap it at soundcheck to hear a test beep and arm the
  alarm sound.
- **"Disconnected" banner** when a screen loses its connection, so old readings never look live.
- **Download diagnostics** (Admin → Help): one zip to send when asking for help, with passwords,
  keys and the PIN removed.
- **Forgotten admin PIN:** simple reset scripts for Windows and Raspberry Pi.
- **New step-by-step guides:** install on Windows or a Raspberry Pi, build your first sensor node,
  and use Stagewatch on show day.
- **Action needed if your ESPHome nodes use an API password:** that is no longer supported (ESPHome
  itself removed it in 2026.1). Re-flash those nodes with an API encryption key instead; the
  first-sensor-node guide shows how.

The sections below list every change in detail.

### Removed
- ESPHome API password support (removed upstream in ESPHome 2026.1; use the API encryption key). Old `config.yaml` files with a `password` on an ESPHome node still load; the value is dropped on the next save.

### Security
- Upgraded `cryptography` to 50.0.1 (fixes GHSA advisories for PKCS#7 decryption timing, certificate path building and wildcard name constraints). The lock file now covers Windows and Linux only, the supported platforms.
- Config validation/YAML errors no longer log input values (`hide_input_in_errors` on all config
  models; the load/salvage path logs section names, error types and line/column only, no tracebacks),
  so a bad `noise_psk` or `password` can't leak into `stagewatch.log`.
- `stagewatch reset-admin-pin` refuses while a Stagewatch server is running on that data folder
  (server writes `server.lock`; `--force` overrides), also clears the PIN in `config.yaml.bak`, and
  the README now warns that anyone on the network can set the new PIN until you do.
- The `nightly` promote job only runs from `main`, so a manual dispatch from another branch can't
  move the nightly branch.
- The Windows install is now managed-only. The previous installer ran a SYSTEM task from a
  user-writable checkout, so any process running as that user could escalate to SYSTEM.
  The new install lives in an Administrators-owned, ACL-locked `C:\Stagewatch` with its own
  toolchain, and keeps data in a protected `C:\ProgramData\Stagewatch`. The Pi gets an
  equivalent `install.sh --managed` (dedicated no-login user, hardened unit; untested on hardware).
- In-app updates require re-entering the admin PIN (wrong PINs count towards the login rate limit),
  are admin + same-origin only, and return short error categories to the UI (git/uv output goes to the
  log only). The updater refuses non-managed installs, downgrades, targets outside `main`, moved tags
  and targets that add dependency sources. The channel choice lives in `config.yaml`; the
  installer-written managed marker is never modified by the server.
- All request bodies are capped (64 KiB by default; `413` beyond that, per-route override hook).
- An invalid `config.yaml` can no longer reset the admin PIN. Previously the file was moved aside
  and the app started on defaults, so `/api/admin/setup` was open to anyone on the LAN. Now the PIN
  hash and every other section that still validates are salvaged (bad list entries are dropped
  individually), earlier `config.invalid*.yaml` files are never overwritten, and if the PIN cannot
  be recovered `/api/admin/setup` answers 409 "recovery required" and the admin page explains how to
  recover. New local-only command `stagewatch reset-admin-pin --data-dir <dir>` reopens onboarding
  (not reachable over HTTP).
- Update pre-apply permission check also verifies the owner (Administrators/SYSTEM) of the repo
  root, `.git`, `.venv`, `.uv` and `src`, and write access on `src/stagewatch`, the venv scripts
  dir, the uv dir and `.git/stagewatch`.
- Dependency-source check also flags `editable`/`virtual` lock sources (except the project itself)
  and wheel/sdist URLs outside pypi.org / files.pythonhosted.org.
- Build info (`/api/info`) runs git with the hardened flags/environment and a 3 s timeout.

### Fixed
- `-Emulate` on a managed install no longer mixes simulated data into the real data folder. Emulate
  mode now ALWAYS uses `<data folder>/emulate` (resolved in one place, `resolve_data_dir`), including
  when the launcher passes the marker's `--data-dir`. The marker's `data_dir` stays the real folder;
  in-app updates stay available in emulate mode, and backups/restores act on the real folder only (the
  `emulate` subfolder is never backed up or restored). `reset-admin-pin --emulate` targets it too.
- Power-cut safety: config saves, PIN reset and the updater's atomic writes flush and `fsync` the
  temp file before the rename (and the directory on POSIX). `config.yaml.bak` keeps the previous good
  config (same secrets, same folder protection, never part of the site-config repo), and an empty or
  unparseable `config.yaml` is restored from it before the salvage path runs.
- Stray `.config-*.yaml` temp files (data dir) and `*.tmp` files (updater state dir) left by
  interrupted saves are removed at startup when older than a minute.
- Launcher: `server-console.log` is rotated at launcher start (3 old copies, 5 MB cap) and now
  captures only stderr (the server already writes its own rotating `stagewatch.log`).
- Launcher watchdog: a supervised server that is alive but stops answering `/api/info` on localhost
  for about two minutes (after a startup grace period, and never while an update is pending) is
  restarted.
- Update check: a `nightly` branch that is not part of `main`'s history is reported as
  "not part of the main branch history" instead of "up to date".
- Request-body cap: drains a bounded amount (1 MiB / 2 s) of a refused body before the 413, so
  clients no longer see a connection reset.
- A refused or rejected update now leaves a timeline marker instead of a dangling "Updating
  software" marker (versions and reason category only).
- A successful manual rollback that restored a data backup now records `restored_backup: true`.
- The dirty flag in build info refreshes every 60 s instead of being frozen at startup.
- Re-created release tag: the check names the changed tag; recovery is documented in the README.
- Windows installer: the target folder is created and ACL-locked before cloning (previously a fresh
  `C:\Stagewatch` was user-writable until the clone finished); ownership is set to Administrators
  again after `uv sync` so the updater's owner check cannot fail on newly created files; the mDNS
  firewall rule now names the real interpreter (the venv `python.exe` is only a redirector, so the
  rule never matched); a failed clone (for example a private repository) leaves nothing behind and
  says why; re-running waits for the old server to release its files.
- Pi installer: `--managed` no longer exits silently on an unknown ref or when no release tag exists
  (`set -e` fired before the message); runs from `/` so `sudo -u stagewatch` works when your home is
  private; takes over a data folder left by the non-managed mode; missing option values are reported.
- Windows install guide: the download commands now switch on TLS 1.2 first. Some Windows 10 PCs
  otherwise fail with "Could not create SSL/TLS secure channel".
- Pi kiosk: disables screen blanking on X11, suppresses Chromium's "restore pages" bubble after a
  power cut, and reports a missing browser instead of failing cryptically.

### Changed
- The admin "software restarting" screen and the ESPHome key hint now say where the launcher log is
  (Windows `C:\ProgramData\Stagewatch\logs\launcher.log`, Pi `/var/lib/stagewatch/logs/launcher.log`) and
  suggest Download diagnostics; `esphome/secrets.example.yaml` shows the PowerShell and
  `openssl rand -base64 32` key commands.
- Admin Software card polish: Installed / Updates / History sections, an "Update available"
  panel (versions, full commit, scrollable plain-text changes), a labelled confirm dialog
  (PIN focus only on non-touch devices so the keyboard doesn't hide the changelog), history as
  a list with an always-visible "Roll back" button on phones, a full-screen "restarting"
  overlay with elapsed time that blocks stray taps and reloads the page, the card refreshing
  itself when a new build is confirmed, 44 px targets, and better text contrast on the
  accent-coloured buttons and the header badge.
- The default data folder is now per-user and outside the source checkout
  (`%USERPROFILE%\StagewatchData` on Windows, `~/.local/share/stagewatch` on Linux), so code
  updates and re-clones never touch an installation's data. Emulate mode uses a
  separate `emulate` subfolder.

### Added
- **Reset-PIN helper scripts** for managed installs: `deploy/windows/reset-admin-pin.ps1` (checks it
  is elevated, stops the "Stagewatch" task, resets, starts it again, prints the next step) and
  `deploy/pi/reset-admin-pin.sh` (untested on hardware). The admin "Recovery required" text and the
  docs point at them instead of the long one-liner.
- **Alarm sound button** on every dashboard: a permanent, labelled "Alarm sound: On/Off" button
  that arms audio at soundcheck (plays a test beep), remembered per device. The wall layout hides it
  only once sound already works (kiosk); otherwise it is shown.
- **"Disconnected from Stagewatch - reconnecting..."** banner (dashboards and admin) after 3 s
  without a live connection, with elapsed seconds; on-screen values look stale until it reconnects.
- **Connect a tablet** card in Admin: the `http://<LAN IPv4>:<port>/d/<slug>` address (plus the
  `<name>.local` one) and a QR code for each dashboard (`GET /api/admin/connect`, admin only). The wall
  dashboard footer shows one address and a QR code (`GET /api/dashboard/<slug>/address`, wall layout
  only). QR codes are drawn locally with the vendored MIT `qrcode-generator` 1.4.4 (no CDN).
- **Download diagnostics** (Admin -> Help, `GET /api/admin/diagnostics`, admin + same-origin): a zip
  (max 10 MB) with version/build, platform, uptime, the last 2000 lines of `stagewatch.log`,
  `launcher.log` and `server-console.log`, updater status/history, device list, recent alarms and the
  config with every secret redacted (by key name and by value pattern; PIN hash, `noise_psk`,
  passwords and `secret.key` are never included).
- Beginner-friendly user guides in `docs/`: start here, install on Windows, install on a Raspberry Pi,
  build your first sensor node, using Stagewatch on show day, updating and backups (including a
  forgotten PIN), troubleshooting and a glossary; the README now points to them first.
- **In-app updater** (Admin -> Software): Stable and Nightly channels, check/update/roll back with a
  PIN confirmation, changelog and full commit id shown before updating, automatic data backup when the
  config/database format changes, update history, backup and displaced-data sizes, and an
  "update available" badge in the admin header only. Works on managed installs only (409 `not_managed`
  elsewhere). `GET /api/admin/software`, `POST .../check|update|rollback`, `PUT .../channel`.
- `build_info()` / `/api/info` report `describe` (`0.2.0+14.gabc1234`), `channel`, `managed` and
  `supervised`.
- `scripts/updater_sandbox.py`: offline fake remote + managed clone for trying updates end to end.
- `stagewatch.launcher`: stdlib-only supervisor that restarts a crashed server with backoff, runs it
  in a kill-on-close Job Object on Windows, and (exit code 75) applies a pending update or
  rollback, health-checks it via a handshake file and rolls back automatically on failure.
  Update state lives in the admin-only `.git/stagewatch/` folder, never the data folder.
  If a manual rollback fails its health check, the data the restore displaced is put back.
- Managed installs: `deploy/windows/install-service.ps1` (rewritten; `-Channel`, `-Ref`,
  `-InstallDir`) and `deploy/pi/install.sh --managed`, with a `.git/stagewatch-managed.json` marker.
- Data backup/restore for updates (`stagewatch.backup`): consistent SQLite snapshot, sha256
  manifest kept in the admin-only state folder, retention of 10, displaced data kept on restore.
- GitHub Actions: `ci.yml` (tests and secret scan on Windows) and `nightly.yml` (fast-forwards
  the `nightly` branch to a tested main commit).
- `--print-data-dir` option.
- ESPHome example configs for the Adafruit Feather ESP32-S3 and ESP32-S3 TFT (environment node with
  STEMMA QT sensors; **untested on hardware**, pins and calibration are examples only).
- `SECURITY.md`: how to report a security problem privately, and Dependabot checks for outdated
  dependencies and GitHub Actions.
- GPL-3.0 licence.
- `scripts/site_config.py`: keep an installation's `config.yaml` in a separate
  **private** git repository (refuses public remotes; never includes `secret.key`,
  the database or logs).

## [0.1.0] - 2026-09-29

### Added
- Core hub with Home Assistant-style devices, entities, areas, event bus and a
  standard device status (OK / Initializing / Compromised / Fault / Missing / Not present).
- **ESPHome integration**: mDNS discovery, admin-controlled adopt/remove, native API
  streaming with automatic reconnect, encryption-key support, and emulate mode
  (three simulated nodes, one of which drops out periodically).
- Site-average environment: robust mean with outlier rejection, EMA smoothing,
  stale-sensor exclusion, per-sensor calibration offset and include/exclude.
- Derived speed of sound (Cramer 1993) using measured pressure, falling back to
  ISA pressure from site altitude; dew point.
- **Markers** on the timeline with "Δ since marker", including the change in sound
  travel time over a configurable reference distance.
- Threshold alarms (advisory / alert / stop) with hysteresis, hold time,
  acknowledge, sounder, and automatic markers for alert/stop.
- Device-offline advisory alarms.
- SQLite recorder: per-show history, markers and alarm log; new-show action.
- Web UI served by the hub: user dashboards (tablet / phone / wall layouts, per-dashboard
  marker and ack permissions, live WebSocket updates with auto-reconnect) and a
  PIN-protected admin console with first-run onboarding.
- OSC output: `/stagewatch/avg/env`, `/stagewatch/alarm`, optional per-node messages.
- Autostart: a Windows scheduled task at boot, and a Raspberry Pi systemd service
  with an optional Chromium kiosk.
- Version tracking: build info (version, git commit, schema versions) in the API,
  admin UI and logs; config and database schema versions with migration hooks.

[Unreleased]: https://github.com/MrFreekie/stagewatch/compare/v0.7.0...HEAD
[0.7.0]: https://github.com/MrFreekie/stagewatch/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/MrFreekie/stagewatch/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/MrFreekie/stagewatch/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/MrFreekie/stagewatch/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/MrFreekie/stagewatch/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/MrFreekie/stagewatch/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/MrFreekie/stagewatch/releases/tag/v0.1.0
