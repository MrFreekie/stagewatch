// Add-on registry (generic). An installed add-on (core/addons.py) ships static/*.js files, which the server joins
// into /addons/bundle.js. That script calls SW.addons.registerCard() and SW.addons.registerAdmin() to say what it
// draws. With no add-on installed the bundle is empty and nothing here does anything.
//
//   SW.addons.registerCard({ name, id, title, about, wide, render(el, ctx), empty(ctx) })
//     name: the add-on's name; id: the card id (also registered by the add-on on the server);
//     ctx = { data: what the add-on's server side last published, layout }
//   SW.addons.registerAdmin({ name, title, render(ctx) -> Node })
//     ctx = { api, h, field, val, run, toast, refresh, emulate }  (the admin page's own helpers)
// Text must go in with textContent / SW.h only, as everywhere else.
"use strict";
SW.addons = (function () {
  const a = { cards: {}, admin: [] };
  const okName = (s) => typeof s === "string" && /^[a-z][a-z0-9_]{0,31}$/.test(s);
  a.registerCard = function (def) {
    if (!def || !okName(def.name) || typeof def.id !== "string" || !SW.validCardId(def.id) || typeof def.render !== "function") return;
    a.cards[def.id] = def;
  };
  a.registerAdmin = function (def) {
    if (!def || !okName(def.name) || typeof def.render !== "function") return;
    a.admin.push(def);
  };
  // [title, about] for the cards editor.
  a.cardInfo = function (id) {
    const d = a.cards[id];
    return d ? [String(d.title || id), String(d.about || "")] : null;
  };
  return a;
})();
