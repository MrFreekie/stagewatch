// Node test for the wall paging maths (SW.wallPager in wallpager.js): how cards are cut into pages.
// Run: node tests/js/wall_pager_test.js
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const STATIC = path.join(__dirname, "..", "..", "src", "stagewatch", "web", "static");
const ctx = { Math, Object, Array, JSON, console, parseFloat, RegExp, SW: {} };
ctx.document = undefined;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(STATIC, "wallpager.js"), "utf8"), ctx, { filename: "wallpager.js" });
const wp = vm.runInContext("SW.wallPager", ctx);

let fails = 0;
function eq(got, exp, what) {
  const g = JSON.stringify(got), e = JSON.stringify(exp);
  if (g !== e) { fails++; console.log(`FAIL ${what}: got ${g}, expected ${e}`); }
}
// cards stacked with a 16 px gap
const stack = (hs, alerts) => { let t = 0; return hs.map((h, i) => { const it = { top: t, height: h, alert: !!(alerts && alerts[i]) }; t += h + 16; return it; }); };

eq(wp.plan([], 800), [], "no cards, no pages");
eq(wp.plan(stack([300, 200]), 800).length, 1, "short stack is one page");
eq(wp.plan(stack([300, 300, 300]), 700).map((p) => [p.first, p.last]), [[0, 1], [2, 2]], "third card starts page two");
eq(wp.plan(stack([400, 400]), 816).length, 1, "exactly fits: one page");
eq(wp.plan(stack([400, 400]), 815).length, 2, "one px over: two pages");
// every card is on exactly one page, in order
const many = stack([120, 500, 90, 700, 300, 250, 80, 600, 410, 40]);
const pg = wp.plan(many, 900);
let seen = []; for (const p of pg) for (let i = p.first; i <= p.last; i++) seen.push(i);
eq(seen, many.map((_, i) => i), "no card lost or repeated");
for (const p of pg) eq(many[p.last].top + many[p.last].height - many[p.first].top <= 900 || p.first === p.last, true, "a page never runs past the screen");
// a card taller than the screen has its own page and says how far it overflows
const tall = wp.plan(stack([200, 3700, 200]), 800);
eq(tall.map((p) => [p.first, p.last, p.overflow]), [[0, 0, 0], [1, 1, 2900], [2, 2, 0]], "tall card alone, with its overflow");
// alert pages
const al = wp.plan(stack([500, 500, 500, 500], [false, false, true, false]), 1100);
eq(al.map((p) => p.alert), [false, true], "page with an alert card is flagged");
eq(wp.sequence(al), [1, 0, 1], "alert page first, then all pages in order");
eq(wp.sequence(wp.plan(stack([500, 500, 500]), 600)), [0, 1, 2], "no alerts: plain order");
// time on a page
eq(wp.dwell({ overflow: 0 }, 15), 15, "normal page");
eq(wp.dwell({ overflow: 600 }, 15), 25, "tall card gets glide time");
// address option
eq(wp.seconds(""), 15, "default seconds");
eq(wp.seconds("?page=0"), null, "page=0 turns paging off");
eq(wp.seconds("?x=1&page=30"), 30, "seconds from the address");
eq(wp.seconds("?page=1"), 5, "floor");
eq(wp.seconds("?page=9999"), 120, "ceiling");
if (fails) { console.log(fails + " failed"); process.exit(1); }
console.log("ok");
