// L-Acoustics amplifiers, Admin card: the words and the form rules (pure; no DOM). The server checks everything
// again; these only say it in crew words. Read-only toward the amplifier: the server only sends HTTP GET and never
// a setting or a command. The login is write-only and kept in its own locked file on the Stagewatch computer:
// it is never shown back, only "set / not set".
"use strict";
SW.ampAdmin = (function () {
  const aa = {};
  aa.MAX = 64;
  aa.SECURITY = "Put the amplifiers on the show network. They use plain HTTP (no encryption), so keep them on a network you trust, and change the factory password. Stagewatch only reads: it cannot mute an output, change a setting, put an amplifier in standby or reboot it.";
  aa.NOTE = "Not yet tested on a real amplifier. Written from the LA12X endpoint list: other models may leave some readings empty. Temperature is shown as the amplifier reports it, assumed to be in degrees Celsius.";
  aa.LOGIN = "Leave the user name and password empty if HTTP authentication is switched off on the amplifier. The login is saved in its own locked file, never in the settings, and is never shown again.";
  aa.portOk = (v) => v === "" || v === undefined || (/^\d{1,5}$/.test(String(v)) && Number(v) >= 1 && Number(v) <= 65535);

  // Body for POST /api/admin/la-amps/test, POST /api/admin/la-amps and PUT /api/admin/la-amps/{id}. `f` is the
  // form's values. A password left empty is not sent, so a saved one is kept.
  aa.body = function (f, opts) {
    opts = opts || {};
    const b = { host: String(f.host || "").trim() };
    const p = Number(f.port);
    if (f.port !== "" && f.port !== undefined && Number.isInteger(p) && p >= 1 && p <= 65535) b.port = p;
    if (f.name !== undefined) { b.name = String(f.name || "").trim(); b.area = String(f.area || "").trim(); }
    const poll = Number(f.poll_s);
    if (f.poll_s !== "" && f.poll_s !== undefined && Number.isInteger(poll)) b.poll_s = poll;
    if (String(f.user || "").trim()) b.user = String(f.user).trim();
    if (f.password) b.password = f.password;
    if (opts.id) b.id = opts.id;
    if (opts.clearLogin) b.clear_login = true;
    return b;
  };

  // A rule the server also has. Returns "" if fine.
  aa.check = function (f, saved) {
    if (!String(f.host || "").trim()) return "Enter the address of the amplifier.";
    if (!aa.portOk(f.port)) return "The port must be a number from 1 to 65535.";
    const poll = f.poll_s === "" || f.poll_s === undefined ? null : Number(f.poll_s);
    if (poll !== null && !(Number.isInteger(poll) && poll >= 2 && poll <= 300)) return "Seconds between readings must be from 2 to 300.";
    if (f.password && !String(f.user || "").trim() && !(saved && saved.login_set)) return "Enter the user name too.";
    return "";
  };

  aa.ADVICE = "Check the amplifier is switched on and runs firmware 2.13.0 or later, the address is right, and this computer can reach it. If HTTP authentication is on, the user name and password must match.";

  // The Test answer as lines to show: { ok, lines, warn, name }. Only the model, name and firmware the amp gave.
  aa.testView = function (r) {
    if (!r || typeof r !== "object") return { ok: false, lines: ["Could not read the answer. Nothing has been changed."], warn: true };
    if (r.ok === true) {
      const parts = [r.model ? String(r.model).slice(0, 40) : "Amplifier"];
      if (r.firmware) parts.push(`firmware ${String(r.firmware).slice(0, 30)}`);
      if (r.unit_name) parts.push(`named '${String(r.unit_name).slice(0, 40)}'`);
      return { ok: true, warn: false, name: typeof r.unit_name === "string" ? r.unit_name : "",
        lines: [`${parts.join(", ")}. Reading works (${Number(r.channels) || 0} output channels).`, "Nothing has been changed on the amplifier."] };
    }
    return { ok: false, warn: true, lines: [typeof r.message === "string" && r.message ? r.message : "That did not work.", aa.ADVICE, "Nothing has been changed."] };
  };

  // One line under an amplifier's name: model, firmware and whether a login is saved.
  aa.facts = function (a) {
    a = a || {};
    const parts = [];
    if (a.model) parts.push(String(a.model).slice(0, 30));
    if (a.firmware) parts.push(`firmware ${String(a.firmware).slice(0, 20)}`);
    parts.push(a.login_set ? "login saved" : "no login");
    return parts.join(" · ");
  };

  // The one status the card header chip shows: the worst amplifier decides.
  aa.chipInput = function (list, now) {
    list = Array.isArray(list) ? list : [];
    if (!list.length) return null;
    if (list.some((a) => a.status === "missing" || a.phase === "down")) return { source: "amps", reported: "offline", dataAt: null };
    if (list.some((a) => a.status === "initializing" || a.phase === "starting")) return { source: "amps", reported: "waiting", dataAt: null };
    return { source: "amps", reported: "ok", dataAt: now };
  };

  aa.removeText = (name) => `Remove the amplifier ${name}? Stagewatch stops reading it and forgets its login. Its history and markers are kept, and it can be added again.`;
  return aa;
})();
