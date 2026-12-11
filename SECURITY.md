# Security policy

Stagewatch runs on show control networks and can update itself, so security
reports are taken seriously, even though this is a one-person, 100 % vibe-coded
project (see the [notices](docs/integrations/README.md#notices)).

## Reporting a vulnerability

Please **don't open a public issue**. Use GitHub's private reporting instead:
**Security → Report a vulnerability** on this repository
(<https://github.com/MrFreekie/stagewatch/security/advisories/new>).

Include what you found, how to reproduce it, and which version or commit you tested.
You'll get a reply as soon as practical; fixes go out through the Stable channel.

## Supported versions

Only the latest release on the Stable channel (and the current Nightly) receive fixes.

## Scope notes

- Stagewatch is designed for a **private show network**, not the public internet.
- It is an **advisory tool**, not a certified safety system (see the [notices](docs/integrations/README.md#notices)).
- Please don't test against installations you don't own.
- Stagewatch's dashboards have no login. Anyone on the show network can see them. The admin page needs a PIN.
- RME units (12Mic and similar) have no authentication: they accept changes from any device on their network,
  including gain and 48 V. Keep the AVB and control network separate. Stagewatch sends no commands or settings; it only
  opens the link and answers the unit's keep-alive. It holds no unit credentials (see [RME interfaces](docs/integrations/rme.md)).
- UPS network cards are read over SNMP and only read: Stagewatch sends GET requests and nothing that changes a setting,
  an outlet or the UPS. SNMP v1 and v2c send the community string as plain text, so use a read-only string on a private
  network, or SNMP v3. The community string and v3 keys are stored as plain text in the config file (like the Wi-Fi
  password), are never shown back in Admin or sent to a dashboard, and are left out of the diagnostics download. The
  card's address must be a private network address (see [UPS network cards](docs/integrations/ups.md)).

- **Internet icon.** Every 5 minutes Stagewatch sends one plain request to github.com (the host the updater already
  uses) with no site name, version or other identifying detail. It can be turned off in Admin, **Internet check**.
- **Wi-Fi card.** The crew internet password is stored as plain text in the config file and sent to every dashboard
  that has the card, because the card shows it. It is left out of the snapshot, logs, diagnostics and show report.
  Use guest or crew internet only, never the show network.

## How the admin page is protected

- The PIN is stored as a salted PBKDF2 hash. Sessions are signed cookies (HttpOnly, SameSite strict).
  Changing the PIN logs out every other session.
- Requests that come from another web page (cross-origin) are refused, and repeated wrong PINs are
  rate-limited.
- ESPHome encryption keys and saved passwords are never sent back to the browser.
- **The clock button (Raspberry Pi / Debian only).** The Admin **Clock** card can set the computer's
  clock from the browser. Stagewatch never runs a shell and never runs as root. It runs one
  root-owned file, `/usr/local/sbin/stagewatch-set-time`, through `sudo -n`, with an argument list.
  A sudoers rule, `/etc/sudoers.d/stagewatch-set-time`, lets the Stagewatch service user run that
  one file and nothing else (the installer checks it with `visudo -cf` first). The file takes a
  single whole number of seconds, refuses anything else or any year outside 2025 to 2099, and sets
  the clock (and the hardware clock if there is one). The request needs the admin login, is
  refused from another web page, and is limited to one change every 10 seconds; a jump of more
  than 5 seconds must be confirmed. The trade-off: `sudo` needs the service's "no new privileges"
  and "restrict SUID" systemd protections turned off, so the installer adds a drop-in,
  `/etc/systemd/system/stagewatch.service.d/clock-helper.conf`, for that. Because of this
  trade-off it is **off by default**: switch it on with `install.sh --clock-button` or by running
  `install-clock-helper.sh` from your own checkout, and remove it with
  `install-clock-helper.sh --uninstall`. The script runs as root, so it refuses to run from
  `/opt/stagewatch` (a folder the service user owns and the updater rewrites). The
  copy in `/usr/local/sbin` is not updated by in-app updates; run the installer line again to refresh it.
- Stagewatch checks the `Host` header of every request and WebSocket (against DNS rebinding, where a web page on the internet points its own name at an address on the show network). It answers an IP address, `localhost`, a single-word computer name, a `<name>.local` name, or a name you list under `allowed_hosts` in `config.yaml`. Anything else gets a plain refusal (421). Other people's names for this computer, such as `showpc.lan`, must be listed.
- The in-app updater refuses downgrades, targets that are not on `main`, moved release tags and
  changes to where dependencies come from, and only runs code from the pinned GitHub origin. It
  **cannot** protect you if the GitHub account itself is compromised. Maintainers should turn on
  two-factor sign-in and set repository rules: no force-push or deletion on `main`, only GitHub
  Actions may update `nightly`, and no update or deletion of `v*` tags.
