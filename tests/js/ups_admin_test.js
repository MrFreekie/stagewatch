// Node test for the UPS Admin words and checks (SW.upsAdmin in ups-admin.js): the Test answer in plain words,
// nothing private echoed, the bodies sent to the server (a secret box left empty is not sent), the form
// checks and the card header chip. Answers are SYNTHETIC. Run: node tests/js/ups_admin_test.js
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC = path.join(__dirname, "..", "..", "src", "stagewatch", "web", "static");
const ctx = { Math, Object, Array, String, Number, JSON, console, isFinite, Set, Map };
ctx.SW = {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(STATIC, "ups-admin.js"), "utf8"), ctx, { filename: "ups-admin.js" });
const ua = vm.runInContext("SW.upsAdmin", ctx);

let fails = 0, count = 0;
function eq(got, exp, what) {
  count++;
  const g = JSON.stringify(got), e = JSON.stringify(exp);
  if (g !== e) { fails++; console.log(`FAIL ${what}\n  got ${g}\n  exp ${e}`); }
}

// Test answers
let v = ua.testView({ ok: true, make: "apc", model: "Smart-UPS 1000", firmware: "UPS 15.5", name: "Rack UPS", readings: 20 });
eq([v.ok, v.warn, v.name], [true, false, "Rack UPS"], "good answer");
eq(v.lines[0].startsWith("Smart-UPS 1000, firmware UPS 15.5, named 'Rack UPS'. Reading works"), true, "model, firmware and name");
eq(v.lines[v.lines.length - 1], "Nothing has been changed on the UPS.", "says nothing changed");
v = ua.testView({ ok: true, make: "eaton", readings: 4 });
eq(v.lines[0].startsWith("Eaton. Reading works"), true, "falls back to the make when the card gives no model");
v = ua.testView({ ok: false, message: "No answer from the UPS card" });
eq([v.ok, v.warn, v.lines[0], v.lines[v.lines.length - 1]], [false, true, "No answer from the UPS card", "Nothing has been changed."], "failure");
eq(ua.testView(null).ok, false, "garbage answer");
eq(ua.testView({ ok: false }).lines[0], "That did not work.", "failure without a sentence");

// bodies: only what applies to the version; an empty secret is not sent
const base = { host: " 192.168.1.60 ", port: "", make: "apc", version: "2c", community: "", user: "ignored", auth_protocol: "sha", auth_key: "", priv_protocol: "aes128", priv_key: "", poll_s: "" };
eq(ua.body(base), { host: "192.168.1.60", make: "apc", version: "2c" }, "v2c body, secret left empty");
eq(ua.body(Object.assign({}, base, { community: "ro", port: "1161", poll_s: "15" })), { host: "192.168.1.60", make: "apc", version: "2c", port: 1161, poll_s: 15, community: "ro" }, "v2c with secret and options");
eq(ua.body(Object.assign({}, base, { version: "3", user: " op ", auth_key: "authsecret1" })),
  { host: "192.168.1.60", make: "apc", version: "3", user: "op", auth_protocol: "sha", priv_protocol: "aes128", auth_key: "authsecret1" }, "v3 body sends no community and no empty key");
eq(ua.body(base, { id: "rack" }).id, "rack", "test borrows a saved unit's secrets");
eq(ua.body({ host: "h", make: "auto", version: "1", name: " N ", area: " A " }).name, "N", "name is trimmed");
eq(ua.body(base, { clearSecrets: true }).clear_secrets, true, "clear secrets");

// checks
eq(ua.check({ host: "", version: "2c" }, null), "Enter the address of the UPS card.", "needs an address");
eq(ua.check({ host: "h", version: "2c", port: "70000" }, null), "The port must be a number from 1 to 65535.", "port range");
eq(ua.check({ host: "h", version: "2c", port: "" }, null), "", "v2c is fine");
eq(ua.check({ host: "h", version: "3", user: "", port: "" }, null), "SNMPv3 needs a user name.", "v3 needs a user");
eq(ua.check({ host: "h", version: "3", user: "u", auth_protocol: "none", priv_protocol: "aes128", port: "" }, null), "SNMPv3 encryption needs authentication.", "priv needs auth");
eq(ua.check({ host: "h", version: "3", user: "u", auth_protocol: "sha", auth_key: "", priv_protocol: "none", port: "" }, null).startsWith("Enter the SNMPv3 authentication key"), true, "new unit needs an auth key");
eq(ua.check({ host: "h", version: "3", user: "u", auth_protocol: "sha", auth_key: "", priv_protocol: "none", port: "" }, { auth_key_set: true }), "", "saved key is kept");
eq(ua.check({ host: "h", version: "3", user: "u", auth_protocol: "sha", auth_key: "short", priv_protocol: "none", port: "" }, null), "The authentication key needs 8 characters or more.", "short key");
eq(ua.check({ host: "h", version: "3", user: "u", auth_protocol: "sha", auth_key: "authsecret1", priv_protocol: "aes128", priv_key: "", port: "" }, null).startsWith("Enter the SNMPv3 encryption key"), true, "needs an encryption key");

// facts and chip
eq(ua.facts({ make_in_use: "rfc1628", version: "3", phase: "up", on_battery: true, battery_pct: 61.4 }), "Other make · SNMP 3 · on battery · battery 61%", "facts on battery");
eq(ua.facts({ make: "auto", version: "2c", phase: "down" }), "Find out · SNMP 2c", "facts when away say nothing about power");
eq(ua.chipInput([], 5), null, "no units, no chip");
eq(ua.chipInput([{ status: "ok", phase: "up" }, { status: "missing", phase: "down" }], 5).reported, "offline", "worst unit decides");
eq(ua.chipInput([{ status: "initializing", phase: "starting" }], 5).reported, "waiting", "waiting");
eq(ua.chipInput([{ status: "ok", phase: "up" }], 5), { source: "ups", reported: "ok", dataAt: 5 }, "ok");

if (fails) { console.log(`${fails} of ${count} failed`); process.exit(1); }
console.log(`ups_admin_test: ${count} checks passed`);
