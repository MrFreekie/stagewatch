// Amplifier card: what to show (SW.amps.ampView, pure) and the card's DOM, built once per amplifier and updated
// in place. The server sends a "la_amps" message whenever something changes: per amplifier its name, a status
// word (OK / STANDBY / CHECK / FAULT / OFFLINE / Starting), temperature and humidity as reported, each output
// channel's state with live clip and limit marks, fans, and a short list of what is wrong. Everything is shown
// as the amplifier reported it; nothing here is smoothed, guessed or sent back to the amplifier, and no
// address or login ever reaches this page. Clip and limit are live only: they are never stored or sounded.
//
// Every state has a word and a symbol as well as colour. An amplifier that is offline keeps its last values on
// screen, dimmed and struck through, labelled with how long ago they were true. Text goes in with textContent only.
"use strict";

SW.amps = (function () {
  const amps = {};

  amps.SYMBOLS = { tick: "✓", dash: "—", triangle: "▲", cross: "✖", circle: "●" };
  const STATES = { ok: "ok", standby: "standby", check: "check", fault: "fault", offline: "offline", starting: "starting" };
  const MAX = 64;
  const isNum = (x) => typeof x === "number" && isFinite(x);
  const text = (x, max) => (typeof x === "string" ? x.slice(0, max || 80) : "");

  amps.ageText = function (s) {
    if (!isNum(s) || s < 0) return "a while";
    if (s < 10) return "a few seconds";
    if (s < 60) return `${Math.round(s / 10) * 10} s`;
    if (s < 3600) return `${Math.round(s / 60)} min`;
    const m = Math.round(s / 60);
    return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
  };

  amps.channelView = function (c) {
    c = c && typeof c === "object" ? c : {};
    const state = text(c.state, 20);
    const bad = c.fault === true || (state && state !== "ok");
    const live = [c.clip === true ? "CLIP" : "", c.limit === true ? "LIM" : ""].filter(Boolean).join(" ");
    return {
      index: isNum(c.index) ? Math.round(c.index) : 0, bad,
      word: bad ? (state && state !== "ok" ? state.toUpperCase() : "FAULT") : "OK",
      symbol: bad ? amps.SYMBOLS.triangle : amps.SYMBOLS.tick, live,
    };
  };

  // One amplifier as the card shows it. `a` is an amp from the "la_amps" message; `since` is how many seconds ago
  // the message arrived; `layout` is tablet, phone or wall.
  amps.ampView = function (a, since, layout) {
    a = a && typeof a === "object" ? a : {};
    const state = Object.prototype.hasOwnProperty.call(STATES, a.status) ? a.status : "starting";
    const wall = layout === "wall";
    const offline = state === "offline", waiting = state === "starting";
    const v = {
      id: text(a.id, 40), name: text(a.name, 40) || "Amplifier", state,
      word: waiting ? "Starting" : text(a.status_word, 20) || state.toUpperCase(),
      symbol: amps.SYMBOLS[a.status_symbol] || "—", dim: false, ageNote: "",
      layout: wall ? "wall" : layout === "phone" ? "phone" : "tablet",
    };
    v.cls = `amp-${state}`;
    const elapsed = isNum(since) && since > 0 ? since : 0;
    if (offline) {
      v.dim = true; v.word = "OFFLINE"; v.symbol = amps.SYMBOLS.dash;
      v.ageNote = isNum(a.last_age_s) ? `OFFLINE, last heard ${amps.ageText(a.last_age_s + elapsed)} ago` : "OFFLINE, no readings received";
    } else if (waiting) {
      v.ageNote = "Waiting for the first reading";
    }
    const show = !waiting;
    v.mode = show && text(a.state, 12) ? text(a.state, 12) : "";
    v.temp = show && isNum(a.temperature) ? `${SW.num(a.temperature, 0)} °C` : "—";
    v.humidity = show && isNum(a.humidity) ? `${SW.num(a.humidity, 0)} %` : "—";
    v.channels = show ? (Array.isArray(a.channels) ? a.channels : []).slice(0, 16).map(amps.channelView) : [];
    if (!wall) {
      v.fans = show ? (Array.isArray(a.fans) ? a.fans : []).slice(0, 8).filter((f) => f && typeof f === "object")
        .map((f) => `Fan ${isNum(f.index) ? f.index : "?"}: ${f.error === true ? "FAULT" : isNum(f.ratio) ? `${Math.round(f.ratio)} %` : "—"}`).join(", ") : "";
      v.notes = show ? (Array.isArray(a.notes) ? a.notes : []).filter((n) => n && typeof n === "object").slice(0, 8)
        .map((n) => ({ text: text(n.text, 80), alert: n.level >= 2 })) : [];
    }
    return v;
  };

  amps.list = function (m) {
    if (!m || typeof m !== "object" || !Array.isArray(m.amps)) return [];
    return m.amps.filter((a) => a && typeof a === "object").slice(0, MAX);
  };

  // The card's own class: a fault on any amplifier marks the wall edge (never an offline or standby one).
  amps.cardClass = (views) => (views.some((v) => v.state === "fault") ? "amp-has-fault" : "");

  const setText = (el, s) => { if (el.textContent !== s) el.textContent = s; };
  const setClass = (el, c) => { if (el.className !== c) el.className = c; };
  const setHidden = (el, hide) => { if (el.hidden !== hide) el.hidden = hide; };

  amps.createTile = function () {
    const h = SW.h;
    const t = {
      name: h("span", { class: "amp-name" }), mode: h("span", { class: "amp-mode" }),
      sym: h("span", { class: "amp-sym", "aria-hidden": "true" }), word: h("span", { class: "amp-word" }),
      temp: h("span", {}), humidity: h("span", {}), fans: h("span", {}),
      chans: h("ul", { class: "amp-chans" }), notes: h("ul", { class: "amp-notes" }), age: h("p", { class: "amp-age", role: "status" }),
    };
    const row = (label, ...kids) => h("div", { class: "amp-row" }, h("span", { class: "amp-label" }, label), h("span", { class: "amp-val" }, ...kids));
    t.rowFans = row("Fans", t.fans);
    t.el = h("article", { class: "amp-tile" },
      h("div", { class: "amp-head" }, h("div", { class: "amp-title" }, t.name, t.mode), h("div", { class: "amp-status", role: "status" }, t.sym, t.word)),
      t.chans, row("Temp", t.temp), row("Humidity", t.humidity), t.rowFans, t.notes, t.age);
    t.update = function (v) {
      setClass(t.el, `amp-tile ${v.cls}${v.dim ? " amp-dim" : ""}`);
      setText(t.name, v.name); setText(t.mode, v.mode); setHidden(t.mode, !v.mode);
      setText(t.sym, v.symbol); setText(t.word, v.word);
      setText(t.temp, v.temp); setText(t.humidity, v.humidity);
      const sigc = v.channels.map((c) => `${c.index}|${c.bad ? 1 : 0}|${c.word}|${c.live}`).join("\n");
      if (t.chans.dataset.sig !== sigc) {
        t.chans.dataset.sig = sigc;
        t.chans.replaceChildren(...v.channels.map((c) => h("li", { class: c.bad ? "amp-chan amp-chan-bad" : "amp-chan" },
          h("span", { class: "amp-chan-n" }, String(c.index)), h("span", { class: "amp-chan-s" }, `${c.symbol} ${c.word}`),
          c.live ? h("span", { class: "amp-live" }, c.live) : "")));
      }
      const detail = v.fans !== undefined;   // the wall shows less
      [t.rowFans, t.notes].forEach((el) => setHidden(el, !detail));
      if (detail) {
        setText(t.fans, v.fans || "—");
        const sig = v.notes.map((n) => `${n.alert ? 1 : 0}|${n.text}`).join("\n");
        if (t.notes.dataset.sig !== sig) {
          t.notes.dataset.sig = sig;
          t.notes.replaceChildren(...v.notes.map((n) => h("li", { class: n.alert ? "amp-note amp-alert" : "amp-note" }, `▲ ${n.text}`)));
        }
      }
      setClass(t.age, v.ageNote ? "amp-age" : "amp-age amp-quiet");
      setText(t.age, v.ageNote);
      SW.slot(t.age, !v.ageNote);
    };
    return t;
  };

  // Builds the card body once and returns {nodes, update(list, since, layout) -> views}. Tiles are kept by id and
  // only added or removed when the list of amplifiers changes.
  amps.createUi = function () {
    const h = SW.h;
    const grid = h("div", { class: "amp-grid" });
    const empty = h("p", { class: "muted amp-empty", hidden: true }, "No amplifiers set up. Add one in Admin, on the Integrations tab.");
    const foot = h("p", { class: "muted amp-foot" }, "Reads the amplifiers; never changes them. Clip and limit are live only. Not a protection system.");
    const ui = { nodes: [grid, empty, foot], tiles: new Map() };
    ui.update = function (list, since, layout) {
      list = amps.list({ amps: list });
      const keep = new Set(list.map((a) => text(a.id, 40)));
      for (const id of [...ui.tiles.keys()]) if (!keep.has(id)) ui.tiles.delete(id);
      const views = [], order = [];
      list.forEach((a) => {
        const v = amps.ampView(a, since, layout);
        let t = ui.tiles.get(v.id);
        if (!t) { t = amps.createTile(); ui.tiles.set(v.id, t); }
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

  return amps;
})();
