// UPS network cards (APC, Eaton and others), Admin card: the words and the form rules (pure; no DOM). The
// server checks everything again; these only say it in crew words. Read-only toward the card: the server only
// asks for readings and never sends a setting or a command. The community string and the SNMPv3 keys are
// write-only: they are never shown back, only "set / not set".
"use strict";
SW.upsAdmin = (function () {
  const ua = {};
  ua.MAX = 4;
  ua.SECURITY = "Put the UPS card on the show network and give it a read-only community string or an SNMPv3 user. Stagewatch only reads: it cannot switch an outlet, start a test, change a setting or shut the UPS down.";
  ua.NOTE = "Not yet tested on a real card. The readings come from the published APC, Eaton and standard UPS MIB layouts, so a card may leave some of them empty.";
  ua.MAKES = [["auto", "Find out (try the standard MIB, then APC)"], ["apc", "APC (Smart-UPS network card)"], ["eaton", "Eaton"], ["rfc1628", "Other make (standard UPS MIB)"]];
  ua.VERSIONS = [["2c", "SNMP v2c"], ["3", "SNMP v3"], ["1", "SNMP v1"]];
  ua.AUTH = [["sha", "SHA"], ["sha256", "SHA-256"], ["sha512", "SHA-512"], ["sha224", "SHA-224"], ["sha384", "SHA-384"], ["md5", "MD5 (old cards)"], ["none", "None"]];
  ua.PRIV = [["aes128", "AES-128"], ["aes192", "AES-192"], ["aes256", "AES-256"], ["des", "DES (old cards)"], ["none", "None"]];
  ua.makeName = (k) => (ua.MAKES.find((m) => m[0] === k) || [k, k])[1].replace(/ \(.*\)$/, "");
  ua.portOk = (v) => v === "" || (/^\d{1,5}$/.test(String(v)) && Number(v) >= 1 && Number(v) <= 65535);

  // Which secret boxes apply to a version.
  ua.usesCommunity = (version) => version === "1" || version === "2c";
  ua.usesUser = (version) => version === "3";

  // Body for POST /api/admin/ups/test, POST /api/admin/ups and PUT /api/admin/ups/{id}. `f` is the form's values.
  // A secret box left empty is not sent, so a saved one is kept; only what applies to the version is sent.
  ua.body = function (f, opts) {
    opts = opts || {};
    const b = { host: String(f.host || "").trim(), make: f.make, version: f.version };
    const p = Number(f.port);
    if (f.port !== "" && f.port !== undefined && Number.isInteger(p) && p >= 1 && p <= 65535) b.port = p;
    if (f.name !== undefined) { b.name = String(f.name || "").trim(); b.area = String(f.area || "").trim(); }
    const poll = Number(f.poll_s);
    if (f.poll_s !== "" && f.poll_s !== undefined && Number.isInteger(poll)) b.poll_s = poll;
    if (ua.usesCommunity(f.version)) {
      if (f.community) b.community = f.community;
    } else {
      b.user = String(f.user || "").trim();
      b.auth_protocol = f.auth_protocol;
      b.priv_protocol = f.priv_protocol;
      if (f.auth_key) b.auth_key = f.auth_key;
      if (f.priv_key) b.priv_key = f.priv_key;
    }
    if (opts.id) b.id = opts.id;
    if (opts.clearSecrets) b.clear_secrets = true;
    return b;
  };

  // A rule the server also has: v3 with encryption needs authentication; keys need 8 characters. Returns "" if fine.
  ua.check = function (f, saved) {
    if (!String(f.host || "").trim()) return "Enter the address of the UPS card.";
    if (!ua.portOk(f.port)) return "The port must be a number from 1 to 65535.";
    if (f.version === "3") {
      if (!String(f.user || "").trim()) return "SNMPv3 needs a user name.";
      if (f.priv_protocol !== "none" && f.auth_protocol === "none") return "SNMPv3 encryption needs authentication.";
      const haveAuth = f.auth_key || (saved && saved.auth_key_set);
      const havePriv = f.priv_key || (saved && saved.priv_key_set);
      if (f.auth_protocol !== "none" && !haveAuth) return "Enter the SNMPv3 authentication key (8 characters or more).";
      if (f.auth_key && f.auth_key.length < 8) return "The authentication key needs 8 characters or more.";
      if (f.priv_protocol !== "none" && !havePriv) return "Enter the SNMPv3 encryption key (8 characters or more).";
      if (f.priv_key && f.priv_key.length < 8) return "The encryption key needs 8 characters or more.";
    }
    return "";
  };

  ua.ADVICE = "Check the card is switched on, the address is right, and this computer can reach it. For v3 the user, keys and protocols must match the card. An old card may only offer v1 or v2c, or older protocols such as MD5 and DES.";

  // The Test answer as lines to show: { ok, lines, warn, name }. Only the make, model, firmware and name the card gave.
  ua.testView = function (r) {
    if (!r || typeof r !== "object") return { ok: false, lines: ["Could not read the answer. Nothing has been changed."], warn: true };
    if (r.ok === true) {
      const parts = [r.model ? String(r.model).slice(0, 40) : ua.makeName(r.make)];
      if (r.firmware) parts.push(`firmware ${String(r.firmware).slice(0, 30)}`);
      if (r.name) parts.push(`named '${String(r.name).slice(0, 40)}'`);
      const lines = [`${parts.join(", ")}. Reading works (${Number(r.readings) || 0} readings, read with the ${ua.makeName(r.make)} list).`, "Nothing has been changed on the UPS."];
      return { ok: true, lines, warn: false, name: typeof r.name === "string" ? r.name : "" };
    }
    return { ok: false, warn: true, lines: [typeof r.message === "string" && r.message ? r.message : "That did not work.", ua.ADVICE, "Nothing has been changed."] };
  };

  // One line under a unit's name: the list in use, version, and a word on mains or battery with the charge.
  ua.facts = function (u) {
    u = u || {};
    const parts = [];
    if (u.make_in_use || u.make) parts.push(ua.makeName(u.make_in_use || u.make));
    parts.push(`SNMP ${u.version || "2c"}`);
    if (u.phase === "up") {
      if (u.on_battery === true) parts.push("on battery");
      else if (u.on_battery === false) parts.push("on mains");
      if (typeof u.battery_pct === "number") parts.push(`battery ${Math.round(u.battery_pct)}%`);
    }
    return parts.join(" · ");
  };

  // The one status the card header chip shows: the worst unit decides.
  ua.chipInput = function (units, now) {
    const list = Array.isArray(units) ? units : [];
    if (!list.length) return null;
    if (list.some((u) => u.status === "missing" || u.phase === "down")) return { source: "ups", reported: "offline", dataAt: null };
    if (list.some((u) => u.status === "initializing" || u.phase === "starting")) return { source: "ups", reported: "waiting", dataAt: null };
    return { source: "ups", reported: "ok", dataAt: now };
  };

  ua.removeText = (name) => `Remove the UPS ${name}? Stagewatch stops reading it. Its history and markers are kept, and it can be added again.`;
  return ua;
})();
