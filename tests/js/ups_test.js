// Node test for the UPS card logic (SW.ups in ups.js): status words, an offline UPS keeps its last values with
// their age, the wall shows less, the charge and load are numbers as well as bars, nothing odd breaks it.
// The messages are SYNTHETIC, shaped like the "ups_units" message. Run: node tests/js/ups_test.js
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC = path.join(__dirname, "..", "..", "src", "stagewatch", "web", "static");
const ctx = { Math, Object, Array, String, Number, JSON, console, isFinite, Set, Map };
ctx.SW = { num: (n, d) => Number(n).toFixed(d) };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(STATIC, "ups.js"), "utf8"), ctx, { filename: "ups.js" });
const ups = vm.runInContext("SW.ups", ctx);

let fails = 0, count = 0;
function eq(got, exp, what) {
  count++;
  const g = JSON.stringify(got), e = JSON.stringify(exp);
  if (g !== e) { fails++; console.log(`FAIL ${what}\n  got ${g}\n  exp ${e}`); }
}

const OK = { id: "rack", name: "Rack UPS", model: "Smart-UPS 1000", status: "ok", status_word: "OK", status_symbol: "tick", link_up: true,
  on_battery: false, battery_pct: 100, runtime_min: 30, load_pct: 18, input_v: 230, input_hz: 50, output_v: 230, output_hz: 50, battery_temp_c: 24, test: "passed", notes: [] };

let v = ups.unitView(OK, 0, "tablet");
eq([v.state, v.word, v.symbol, v.power, v.charge, v.runtime, v.load], ["ok", "OK", "✓", "On mains", "100 %", "30 min", "18 %"], "healthy tablet view");
eq([v.input, v.output, v.temp, v.test], ["230 V, 50.0 Hz", "230 V, 50.0 Hz", "24 °C", "passed"], "detail rows");
eq([v.chargeBar, v.loadBar, v.dim, v.ageNote], [100, 18, false, ""], "bars and no age note");

v = ups.unitView(Object.assign({}, OK, { status: "battery", status_word: "ON BATTERY", status_symbol: "triangle", on_battery: true, battery_pct: 61.4, runtime_min: 14.2, cause: "blackout",
  notes: [{ level: 2, text: "on battery" }, { level: 1, text: "battery needs replacing" }] }), 0, "tablet");
eq([v.word, v.symbol, v.power, v.charge, v.runtime, v.cause], ["ON BATTERY", "▲", "On battery", "61 %", "14 min", "blackout"], "on battery is words and a symbol");
eq(v.notes, [{ text: "on battery", alert: true }, { text: "battery needs replacing", alert: false }], "notes carry their level");
eq(ups.unitView(Object.assign({}, OK, { cause: "none", on_battery: false }), 0, "tablet").cause, "", "no cause shown on mains");

// offline: last values stay, labelled with how long ago, dimmed
v = ups.unitView(Object.assign({}, OK, { status: "offline", status_word: "OFFLINE", status_symbol: "dash", link_up: false, last_age_s: 95 }), 25, "tablet");
eq([v.dim, v.word, v.symbol, v.charge, v.ageNote], [true, "OFFLINE", "—", "100 %", "OFFLINE, last heard 2 min ago"], "offline keeps values, adds the age since the message");
eq(ups.unitView({ status: "offline" }, 0, "tablet").ageNote, "OFFLINE, no readings received", "never heard");
// starting shows dashes, never zeros
v = ups.unitView({ id: "x", status: "starting" }, 0, "tablet");
eq([v.word, v.charge, v.runtime, v.load, v.chargeBar, v.input, v.ageNote], ["Starting", "—", "—", "—", 0, "—", "Waiting for the first reading"], "starting is dashes");
// the wall shows less
v = ups.unitView(OK, 0, "wall");
eq([v.layout, v.input, v.notes, v.test], ["wall", undefined, undefined, undefined], "wall has no detail rows");
eq(ups.unitView(OK, 0, "phone").layout, "phone", "phone layout");
// garbage never throws and never shows a zero for a missing value
v = ups.unitView({ id: 5, name: 123, status: "weird", battery_pct: "high", runtime_min: -3, notes: "x" }, NaN, "tablet");
eq([v.state, v.name, v.charge, v.runtime, v.chargeBar], ["starting", "UPS", "—", "—", 0], "garbage is safe");
eq(ups.unitView(Object.assign({}, OK, { battery_pct: 250 }), 0, "tablet").chargeBar, 100, "bar is clamped");
// runtime words
eq([ups.runtimeText(0.4), ups.runtimeText(14.2), ups.runtimeText(125), ups.runtimeText(null)], ["under 1 min", "14 min", "2 h 05 min", "—"], "runtime words");
// message handling
eq(ups.units(null), [], "no message, no units");
eq(ups.units({ units: [OK, null, 5, OK, OK, OK, OK] }).length, 4, "at most four, objects only");
eq(ups.cardClass([{ state: "ok" }, { state: "battery" }]), "ups-has-battery", "an on-battery UPS marks the card");
eq(ups.cardClass([{ state: "offline" }]), "", "an offline UPS does not");

if (fails) { console.log(`${fails} of ${count} failed`); process.exit(1); }
console.log(`ups_test: ${count} checks passed`);
