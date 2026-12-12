// Node test for SW.connect (common.js): a bad frame is skipped, and a feed that goes silent (a half-open socket
// after a Wi-Fi roam never closes by itself) is dropped and reopened, with the page told it is down.
// Run: node tests/js/connect_test.js   (tests/test_connect_watchdog.py runs it when node is installed)
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC = path.join(__dirname, "..", "..", "src", "stagewatch", "web", "static");
const timers = [];   // fake setInterval/setTimeout: run by hand
let clock = 0;
const ctx = { Intl, Date, Number, Math, Object, Array, String, JSON, console, window: {}, document: {},
  location: { protocol: "http:", host: "stage.local" },
  setInterval: (fn, ms) => { timers.push({ fn, ms, every: true }); return timers.length; },
  clearInterval: (id) => { if (timers[id - 1]) timers[id - 1].dead = true; },
  setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; } };
ctx.Element = function () {};
ctx.Element.prototype = { replaceChildren() {} };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(STATIC, "common.js"), "utf8"), ctx, { filename: "common.js" });
const SW = vm.runInContext("SW", ctx);

let fails = 0;
function eq(got, exp, what) {
  const g = JSON.stringify(got), e = JSON.stringify(exp);
  if (g !== e) { fails++; console.log(`FAIL ${what}: got ${g}, expected ${e}`); }
}

const sockets = [];
class FakeSocket {
  constructor(url) { this.url = url; this.readyState = 0; this.closed = false; this.sent = []; sockets.push(this); }
  send(s) { this.sent.push(s); }
  close() { this.closed = true; this.readyState = 3; }
}
const runWatchdogs = () => timers.filter((t) => t.every && !t.dead && t.ms <= 5000).forEach((t) => t.fn());

const got = [], status = [];
const conn = SW.connect("?dashboard=foh", (m) => got.push(m), (up) => status.push(up),
  { silentMs: 40000, now: () => clock, WebSocket: FakeSocket });
eq(sockets.length, 1, "one socket opened");
eq(sockets[0].url, "ws://stage.local/ws?dashboard=foh", "url");
sockets[0].readyState = 1; sockets[0].onopen();
eq(status, [true], "told it is up");

// a malformed frame is skipped, not thrown, and the next good one still arrives
sockets[0].onmessage({ data: "{not json" });
sockets[0].onmessage({ data: '{"type":"pong"}' });
eq(got, [{ type: "pong" }], "bad frame skipped, good frame delivered");

// quiet for less than the limit: nothing happens
clock = 30000; runWatchdogs();
eq([sockets.length, status], [1, [true]], "30 s of silence is tolerated");

// hearing something resets the clock
sockets[0].onmessage({ data: '{"type":"pong"}' });
clock = 60000; runWatchdogs();
eq(sockets.length, 1, "a message 30 s ago keeps the socket");

// silent past the limit: reported down at once, the dead socket is closed, a new one is opened
clock = 71000; runWatchdogs();
eq(status, [true, false], "silence past the limit is reported as down");
eq(sockets[0].closed, true, "the silent socket is closed");
eq(sockets.length, 2, "and a new one is opened straight away");

// the old socket's late events are ignored
sockets[0].onclose && sockets[0].onclose();
eq(status, [true, false], "a closed-by-us socket does not report twice");

// the new one comes up
sockets[1].readyState = 1; sockets[1].onopen();
eq(status, [true, false, true], "back up");

// a normal close still reconnects with a delay
sockets[1].onclose();
eq(status, [true, false, true, false], "a close is reported");
const retry = timers.filter((t) => !t.every).pop();
eq(retry.ms, 1000, "first retry after 1 s");
retry.fn();
eq(sockets.length, 3, "reconnected");

// send works only while open
sockets[2].readyState = 1;
conn.send({ type: "ping" });
eq(sockets[2].sent, ['{"type":"ping"}'], "send");

if (fails) { console.log(`${fails} failed`); process.exit(1); }
console.log("connect: all passed");
