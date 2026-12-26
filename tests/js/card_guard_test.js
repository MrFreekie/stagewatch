// Node test for SW.cardGuard (common.js): one card throwing must not stop the others, and the fault
// stays until that same card draws cleanly.  Run: node tests/js/card_guard_test.js
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC = path.join(__dirname, "..", "..", "src", "stagewatch", "web", "static");
const ctx = { Intl, Date, Number, Math, Object, Array, String, Set, console, window: {}, document: {} };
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

const seen = [];
const g = SW.cardGuard((name) => seen.push(name));
const drawn = [];
g.run("power", () => { throw new Error("odd meter value"); });
g.run("spl_live", () => drawn.push("spl_live"));         // a later card still draws
eq(drawn, ["spl_live"], "later card drawn after an earlier one threw");
eq(g.faulty(), true, "header is faulty after a card threw");
eq(seen, ["power"], "the throw is reported once, by name");

g.run("spl_live", () => drawn.push("spl_live again"));   // another card drawing fine does not clear it
eq(g.faulty(), true, "another card drawing fine does not clear the fault");
eq(g.names(), ["power"], "the failing card stays listed");

g.run("power", () => {});                                // its own next clean draw does
eq(g.faulty(), false, "the card's own clean draw clears the fault");
eq(g.names(), [], "nothing listed");

g.run("old_card", () => { throw new Error("x"); });
g.prune(["power"]);                                      // the card was taken off the dashboard
eq(g.faulty(), false, "a removed card no longer holds the header on Error");

if (fails) process.exit(1);
console.log("ok");
