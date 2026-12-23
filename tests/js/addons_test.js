// Node test for the add-on registry (SW.addons in addons.js): only well-formed cards and admin panels are kept.
// Run: node tests/js/addons_test.js
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const STATIC = path.join(__dirname, "..", "..", "src", "stagewatch", "web", "static");
const ctx = { Object, Array, String, console };
ctx.SW = { validCardId: (s) => typeof s === "string" && /^[a-z][a-z0-9_]*(#\d+)?$/.test(s) };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(STATIC, "addons.js"), "utf8"), ctx, { filename: "addons.js" });
const A = vm.runInContext("SW.addons", ctx);

let fails = 0, count = 0;
function eq(got, exp, what) {
  count++;
  const g = JSON.stringify(got), e = JSON.stringify(exp);
  if (g !== e) { fails++; console.log(`FAIL ${what}\n  got ${g}\n  exp ${e}`); }
}

eq(Object.keys(A.cards), [], "empty to start");
A.registerCard({ name: "demo", id: "demo_card", title: "Demo", about: "About", render() {} });
A.registerCard({ name: "Bad Name", id: "x_card", render() {} });
A.registerCard({ name: "demo", id: "bad id!", render() {} });
A.registerCard({ name: "demo", id: "no_render" });
A.registerCard(null);
eq(Object.keys(A.cards), ["demo_card"], "only the well-formed card is kept");
eq(A.cardInfo("demo_card"), ["Demo", "About"], "card info");
eq(A.cardInfo("missing"), null, "unknown card");
A.registerAdmin({ name: "demo", title: "Demo", render() {} });
A.registerAdmin({ name: "demo", title: "No render" });
A.registerAdmin({ name: "9bad", render() {} });
eq(A.admin.length, 1, "only the well-formed admin panel is kept");

console.log(`${count - fails}/${count} passed`);
process.exit(fails ? 1 : 0);
