// Node test for the amplifier card logic (SW.amps in amps.js): status words, an offline amp keeps its last values
// with their age, the wall shows less, clip and limit are shown live, nothing odd breaks it.
// The messages are SYNTHETIC, shaped like the "la_amps" message. Run: node tests/js/amps_test.js
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC = path.join(__dirname, "..", "..", "src", "stagewatch", "web", "static");
const ctx = { Math, Object, Array, String, Number, JSON, console, isFinite, Set, Map };
ctx.SW = { num: (n, d) => Number(n).toFixed(d) };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(STATIC, "amps.js"), "utf8"), ctx, { filename: "amps.js" });
const amps = vm.runInContext("SW.amps", ctx);

let fails = 0, count = 0;
function eq(got, exp, what) {
  count++;
  const g = JSON.stringify(got), e = JSON.stringify(exp);
  if (g !== e) { fails++; console.log(`FAIL ${what}\n  got ${g}\n  exp ${e}`); }
}

const chans = (n, bad) => Array.from({ length: n }, (_, i) => ({ index: i + 1, state: i + 1 === bad ? "protected" : "ok", clip: false, limit: false, fault: i + 1 === bad }));
const OK = { id: "foh1", name: "FOH 1", status: "ok", status_word: "OK", status_symbol: "tick", link_up: true, state: "ready",
  temperature: 41.2, humidity: 30, channels: chans(4), fans: [{ index: 1, error: false, ratio: 40 }], notes: [] };

let v = amps.ampView(OK, 0, "tablet");
eq([v.state, v.word, v.symbol, v.mode, v.temp, v.humidity], ["ok", "OK", "✓", "ready", "41 °C", "30 %"], "healthy tablet view");
eq([v.channels.length, v.channels[0].word, v.channels[0].bad, v.fans, v.notes], [4, "OK", false, "Fan 1: 40 %", []], "channels, fans, notes");

const live = amps.ampView(Object.assign({}, OK, { channels: [{ index: 1, state: "ok", clip: true, limit: true }] }), 0, "tablet");
eq([live.channels[0].live, live.channels[0].bad, live.state], ["CLIP LIM", false, "ok"], "clip and limit are shown live and are not a fault");

const bad = amps.ampView(Object.assign({}, OK, { status: "fault", status_word: "FAULT", status_symbol: "triangle", channels: chans(4, 3),
  notes: [{ level: 2, text: "channel 3 protected" }, { level: 1, text: "fan 2 fault" }] }), 0, "tablet");
eq([bad.state, bad.symbol, bad.channels[2].word, bad.channels[2].symbol, bad.notes.map((n) => n.alert)], ["fault", "▲", "PROTECTED", "▲", [true, false]], "fault view");
eq(amps.cardClass([bad]), "amp-has-fault", "a fault marks the card");
eq(amps.cardClass([v, amps.ampView({ status: "offline" }, 0, "tablet")]), "", "offline does not mark the card");

const off = amps.ampView(Object.assign({}, OK, { status: "offline", last_age_s: 20 }), 40, "tablet");
eq([off.dim, off.word, off.symbol, off.ageNote, off.temp], [true, "OFFLINE", "—", "OFFLINE, last heard 1 min ago", "41 °C"], "offline keeps last values with their age");
eq(amps.ampView({ status: "offline" }, 0, "tablet").ageNote, "OFFLINE, no readings received", "offline with no age");

const wait = amps.ampView({ id: "x", status: "starting" }, 0, "tablet");
eq([wait.word, wait.temp, wait.channels.length, wait.ageNote], ["Starting", "—", 0, "Waiting for the first reading"], "starting");

const wall = amps.ampView(OK, 0, "wall");
eq([wall.layout, wall.fans, wall.notes], ["wall", undefined, undefined], "the wall shows less");

const odd = amps.ampView({ name: 5, status: "weird", channels: "x", temperature: "hot", notes: [null, 3] }, "x", "huh");
eq([odd.state, odd.name, odd.temp, odd.channels.length, odd.layout], ["starting", "Amplifier", "—", 0, "tablet"], "odd input does not break it");
eq(amps.list(null), [], "no message");
eq(amps.list({ amps: [null, { id: "a" }, 3] }).length, 1, "only objects are kept");
eq(amps.list({ amps: Array.from({ length: 100 }, (_, i) => ({ id: String(i) })) }).length, 64, "at most 64 amplifiers");

console.log(`${count - fails}/${count} passed`);
process.exit(fails ? 1 : 0);
