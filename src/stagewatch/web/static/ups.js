// UPS card: what to show (SW.ups.unitView, pure) and the card's DOM, built once per UPS and updated in
// place. The server sends a "ups_units" message whenever something changes: per UPS its name, model, a status
// word (OK / CHECK / ON BATTERY / OFFLINE / Starting), battery charge and runtime, load, input and output
// readings and a short list of what is wrong. Everything is shown as the UPS reported it; nothing here is
// smoothed, guessed or sent back to the UPS, and no address or secret ever reaches this page.
//
// Every state has a word and a symbol as well as colour; the charge and the load are numbers as well as bars.
// A UPS that is offline keeps its last values on screen, dimmed and struck through, labelled with how long
// ago they were true: an old value is never shown as live. Text goes in with textContent only.
"use strict";

SW.ups = (function () {
  const ups = {};

  ups.SYMBOLS = { tick: "✓", dash: "—", triangle: "▲", cross: "✖", circle: "●" };
  const STATES = { ok: "ok", check: "check", battery: "battery", offline: "offline", starting: "starting" };
  const isNum = (x) => typeof x === "number" && isFinite(x);
  const text = (x, max) => (typeof x === "string" ? x.slice(0, max || 80) : "");

  ups.ageText = function (s) {
    if (!isNum(s) || s < 0) return "a while";
    if (s < 10) return "a few seconds";
    if (s < 60) return `${Math.round(s / 10) * 10} s`;
    if (s < 3600) return `${Math.round(s / 60)} min`;
    const m = Math.round(s / 60);
    return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
  };

  const pct = (v) => (isNum(v) ? `${Math.round(v)} %` : "—");
  const volts = (v) => (isNum(v) ? `${SW.num(v, 0)} V` : "—");
  const hertz = (v) => (isNum(v) ? `${SW.num(v, 1)} Hz` : "—");
  ups.runtimeText = function (min) {
    if (!isNum(min) || min < 0) return "—";
    if (min < 1) return "under 1 min";
    if (min < 120) return `${Math.round(min)} min`;
    const m = Math.round(min);
    return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
  };
  ups.inOutText = (v, hz) => [volts(v), hertz(hz)].join(", ");
  ups.barWidth = (v) => (isNum(v) ? Math.max(0, Math.min(100, v)) : 0);

  // One UPS as the card shows it. `u` is a unit from the "ups_units" message; `since` is how many seconds ago the
  // message arrived (the UPS's own age is as at that moment); `layout` is tablet, phone or wall.
  ups.unitView = function (u, since, layout) {
    u = u && typeof u === "object" ? u : {};
    const state = Object.prototype.hasOwnProperty.call(STATES, u.status) ? u.status : "starting";
    const wall = layout === "wall";
    const offline = state === "offline";
    const waiting = state === "starting";
    const v = {
      id: text(u.id, 40), name: text(u.name, 40) || "UPS", model: text(u.model, 40), state,
      word: waiting ? "Starting" : text(u.status_word, 20) || state.toUpperCase(),
      symbol: ups.SYMBOLS[u.status_symbol] || "—", dim: false, ageNote: "",
      layout: wall ? "wall" : layout === "phone" ? "phone" : "tablet",
    };
    v.cls = `ups-${state}`;
    const elapsed = isNum(since) && since > 0 ? since : 0;
    if (offline) {
      v.dim = true; v.word = "OFFLINE"; v.symbol = ups.SYMBOLS.dash;
      v.ageNote = isNum(u.last_age_s) ? `OFFLINE, last heard ${ups.ageText(u.last_age_s + elapsed)} ago` : "OFFLINE, no readings received";
    } else if (waiting) {
      v.ageNote = "Waiting for the first reading";
    }
    v.power = waiting ? "—" : u.on_battery === true ? "On battery" : u.on_battery === false ? "On mains" : "—";
    v.charge = waiting ? "—" : pct(u.battery_pct);
    v.chargeBar = waiting ? 0 : ups.barWidth(u.battery_pct);
    v.runtime = waiting ? "—" : ups.runtimeText(u.runtime_min);
    v.load = waiting ? "—" : pct(u.load_pct);
    v.loadBar = waiting ? 0 : ups.barWidth(u.load_pct);
    if (!wall) {
      v.input = waiting ? "—" : ups.inOutText(u.input_v, u.input_hz);
      v.output = waiting ? "—" : ups.inOutText(u.output_v, u.output_hz);
      v.cause = !waiting && u.on_battery === true && text(u.cause, 30) && u.cause !== "none" ? text(u.cause, 30) : "";
      v.test = waiting || !u.test ? "—" : text(u.test, 20);
      v.temp = !waiting && isNum(u.battery_temp_c) ? `${SW.num(u.battery_temp_c, 0)} °C` : "—";
      v.notes = waiting ? [] : (Array.isArray(u.notes) ? u.notes : []).filter((n) => n && typeof n === "object").slice(0, 8)
        .map((n) => ({ text: text(n.text, 80), alert: n.level >= 2 }));
    }
    return v;
  };

  ups.units = function (m) {
    if (!m || typeof m !== "object" || !Array.isArray(m.units)) return [];
    return m.units.filter((u) => u && typeof u === "object").slice(0, 4);
  };

  // The card's own class: the worst unit decides the wall edge (on battery only, never an offline unit).
  ups.cardClass = (views) => (views.some((v) => v.state === "battery") ? "ups-has-battery" : "");

  const setText = (el, s) => { if (el.textContent !== s) el.textContent = s; };
  const setClass = (el, c) => { if (el.className !== c) el.className = c; };
  const setHidden = (el, hide) => { if (el.hidden !== hide) el.hidden = hide; };

  ups.createTile = function () {
    const h = SW.h;
    const bar = (cls) => { const fill = h("span", { class: "ups-fill" }); return { fill, el: h("span", { class: `ups-bar ${cls}`, "aria-hidden": "true" }, fill) }; };
    const t = {
      name: h("span", { class: "ups-name" }), model: h("span", { class: "ups-model" }),
      sym: h("span", { class: "ups-sym", "aria-hidden": "true" }), word: h("span", { class: "ups-word" }),
      power: h("div", { class: "ups-power" }), charge: h("span", { class: "ups-big" }), runtime: h("span", {}),
      load: h("span", {}), input: h("span", {}), output: h("span", {}), temp: h("span", {}), test: h("span", {}),
      cause: h("span", { class: "ups-cause muted" }), notes: h("ul", { class: "ups-notes" }), age: h("p", { class: "ups-age", role: "status" }),
    };
    t.chargeBar = bar("ups-charge-bar"); t.loadBar = bar("ups-load-bar");
    const row = (label, ...kids) => h("div", { class: "ups-row" }, h("span", { class: "ups-label" }, label), h("span", { class: "ups-val" }, ...kids));
    t.rowInput = row("Input", t.input); t.rowOutput = row("Output", t.output);
    t.rowTemp = row("Battery", t.temp); t.rowTest = row("Self-test", t.test);
    t.el = h("article", { class: "ups-tile" },
      h("div", { class: "ups-head" }, h("div", { class: "ups-title" }, t.name, t.model), h("div", { class: "ups-status", role: "status" }, t.sym, t.word)),
      h("div", { class: "ups-main" }, t.power, h("div", { class: "ups-charge" }, t.charge, t.chargeBar.el)),
      row("Runtime", t.runtime),
      row("Load", t.load, t.loadBar.el),
      t.rowInput, t.rowOutput, t.rowTemp, t.rowTest, t.cause, t.notes, t.age);
    t.update = function (v) {
      setClass(t.el, `ups-tile ${v.cls}${v.dim ? " ups-dim" : ""}`);
      setText(t.name, v.name); setText(t.model, v.model); setHidden(t.model, !v.model);
      setText(t.sym, v.symbol); setText(t.word, v.word);
      setText(t.power, v.power); setText(t.charge, v.charge); setText(t.runtime, v.runtime); setText(t.load, v.load);
      t.chargeBar.fill.style.width = `${v.chargeBar}%`; t.loadBar.fill.style.width = `${v.loadBar}%`;
      const detail = v.input !== undefined;   // the wall shows less
      [t.rowInput, t.rowOutput, t.rowTemp, t.rowTest, t.notes, t.cause].forEach((el) => setHidden(el, !detail));
      if (detail) {
        setText(t.input, v.input); setText(t.output, v.output); setText(t.temp, v.temp); setText(t.test, v.test);
        setText(t.cause, v.cause ? `Cause: ${v.cause}` : ""); setHidden(t.cause, !v.cause);
        const sig = v.notes.map((n) => `${n.alert ? 1 : 0}|${n.text}`).join("\n");
        if (t.notes.dataset.sig !== sig) {
          t.notes.dataset.sig = sig;
          t.notes.replaceChildren(...v.notes.map((n) => h("li", { class: n.alert ? "ups-note ups-alert" : "ups-note" }, `▲ ${n.text}`)));
        }
      }
      setClass(t.age, v.ageNote ? "ups-age" : "ups-age ups-quiet");
      setText(t.age, v.ageNote);
      SW.slot(t.age, !v.ageNote);
    };
    return t;
  };

  // Builds the card body once and returns {nodes, update(units, since, layout) -> views}. Tiles are kept by
  // unit id and only added or removed when the list of units changes.
  ups.createUi = function () {
    const h = SW.h;
    const grid = h("div", { class: "ups-grid" });
    const empty = h("p", { class: "muted ups-empty", hidden: true }, "No UPS set up. Add one in Admin, on the Integrations tab.");
    const foot = h("p", { class: "muted ups-foot" }, "Reads the UPS; never changes it. Not a protection system.");
    const ui = { nodes: [grid, empty, foot], tiles: new Map() };
    ui.update = function (units, since, layout) {
      const list = ups.units({ units });
      const keep = new Set(list.map((u) => text(u.id, 40)));
      for (const id of [...ui.tiles.keys()]) if (!keep.has(id)) ui.tiles.delete(id);
      const views = [], order = [];
      list.forEach((u) => {
        const v = ups.unitView(u, since, layout);
        let t = ui.tiles.get(v.id);
        if (!t) { t = ups.createTile(); ui.tiles.set(v.id, t); }
        t.update(v);
        order.push(t.el); views.push(v);
      });
      const same = grid.children.length === order.length && order.every((el, i) => grid.children[i] === el);
      if (!same) grid.replaceChildren(...order);
      grid.setAttribute("data-n", String(order.length));
      setHidden(empty, order.length > 0);
      setHidden(foot, order.length === 0);
      return views;
    };
    return ui;
  };

  return ups;
})();
