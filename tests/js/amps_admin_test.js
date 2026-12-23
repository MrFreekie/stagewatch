// Node test for the amplifier Admin logic (SW.ampAdmin in amps-admin.js): request bodies, form checks, Test
// answer words, facts and the header chip. SYNTHETIC input. Run: node tests/js/amps_admin_test.js
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC = path.join(__dirname, "..", "..", "src", "stagewatch", "web", "static");
const ctx = { Math, Object, Array, String, Number, JSON, console, isFinite };
ctx.SW = {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(STATIC, "amps-admin.js"), "utf8"), ctx, { filename: "amps-admin.js" });
const aa = vm.runInContext("SW.ampAdmin", ctx);

let fails = 0, count = 0;
function eq(got, exp, what) {
  count++;
  const g = JSON.stringify(got), e = JSON.stringify(exp);
  if (g !== e) { fails++; console.log(`FAIL ${what}\n  got ${g}\n  exp ${e}`); }
}

eq(aa.body({ host: " 192.168.1.5 ", port: "", user: "admin", password: "", poll_s: "" }), { host: "192.168.1.5", user: "admin" }, "empty password is not sent");
eq(aa.body({ host: "10.0.0.2", port: "8080", name: " A ", area: "FOH", user: "", password: "pw", poll_s: "3" }, { id: "a1", clearLogin: true }),
  { host: "10.0.0.2", port: 8080, name: "A", area: "FOH", poll_s: 3, password: "pw", id: "a1", clear_login: true }, "full body");
eq(aa.check({ host: "" }, null), "Enter the address of the amplifier.", "address needed");
eq(aa.check({ host: "10.0.0.2", port: "99999" }, null), "The port must be a number from 1 to 65535.", "bad port");
eq(aa.check({ host: "10.0.0.2", poll_s: "1" }, null), "Seconds between readings must be from 2 to 300.", "bad interval");
eq(aa.check({ host: "10.0.0.2", password: "x", user: "" }, null), "Enter the user name too.", "password without user");
eq(aa.check({ host: "10.0.0.2", password: "x", user: "" }, { login_set: true }), "", "a saved user is enough");
eq(aa.check({ host: "10.0.0.2", port: "", user: "", password: "" }, null), "", "fine");

const ok = aa.testView({ ok: true, model: "LA12X", unit_name: "FOH 1", firmware: "2.17.0", channels: 4 });
eq([ok.ok, ok.name, ok.lines[0]], [true, "FOH 1", "LA12X, firmware 2.17.0, named 'FOH 1'. Reading works (4 output channels)."], "test ok");
const bad = aa.testView({ ok: false, message: "The amplifier needs a login" });
eq([bad.ok, bad.warn, bad.lines[0], bad.lines.length], [false, true, "The amplifier needs a login", 3], "test failed");
eq(aa.testView(null).ok, false, "unreadable answer");
eq(aa.facts({ model: "LA12X", firmware: "2.17.0", login_set: true }), "LA12X · firmware 2.17.0 · login saved", "facts");
eq(aa.chipInput([], 5), null, "no chip without amps");
eq(aa.chipInput([{ status: "ok", phase: "up" }, { status: "missing", phase: "down" }], 5).reported, "offline", "worst decides");
eq(aa.chipInput([{ status: "ok", phase: "up" }], 5), { source: "amps", reported: "ok", dataAt: 5 }, "all fine");
eq(/never shown|never in the settings/.test(aa.LOGIN) && /cannot mute/.test(aa.SECURITY) && /Not yet tested/.test(aa.NOTE), true, "honest words");

console.log(`${count - fails}/${count} passed`);
process.exit(fails ? 1 : 0);
