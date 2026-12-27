// Wall paging: a wall screen cannot scroll, so the cards are cut into pages that each fit the screen
// and shown one after another. The alarm bar stays where it is on every page. A card taller than one
// screen gets a page of its own and glides down through itself while it is shown. Nothing is
// skipped: every card is on exactly one page. SW.wallPager.plan is pure (tested in node); the
// rest reads the page and moves the cards with a transform (and a data attribute, as cards rewrite their own class), so the cards' own layout, sizes and
// timers are left alone. The look can be turned off with ?page=0, and the seconds per page set with ?page=20.
"use strict";

SW.wallPager = (function () {
  const wp = {};
  wp.DEFAULT_SECONDS = 15;
  wp.MIN_SECONDS = 5;
  wp.MAX_SECONDS = 120;
  wp.SCROLL_PX_PER_S = 60;     // how fast a card taller than the screen glides past

  // items: [{top, height, alert}] in page order (top and height in px, same origin), avail: px a page may use.
  // Returns pages [{first, last, alert, overflow}]: a page holds whole items from first to last; overflow is
  // how many px a lone, too-tall item runs past the page (0 otherwise).
  wp.plan = function (items, avail) {
    const pages = [];
    let cur = null;
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      if (cur && (it.top + it.height) - items[cur.first].top <= avail) {
        cur.last = i; cur.alert = cur.alert || !!it.alert;
        continue;
      }
      cur = { first: i, last: i, alert: !!it.alert, overflow: Math.max(0, it.height - avail) };
      pages.push(cur);
    }
    return pages;
  };

  // The order pages are shown in: pages with an alert or stop level first, then every page in order.
  // So with nothing wrong it is just 1, 2, 3 ...; with something wrong the page that holds it comes round twice as often.
  wp.sequence = function (pages) {
    const seq = [];
    for (let i = 0; i < pages.length; i++) if (pages[i].alert) seq.push(i);
    for (let i = 0; i < pages.length; i++) seq.push(i);
    return seq;
  };

  // Seconds to show a page for: the base time, plus the time to glide through a too-tall card.
  wp.dwell = function (page, base) { return base + (page.overflow || 0) / wp.SCROLL_PX_PER_S; };

  // Seconds per page from the address (?page=20); null means paging is off (?page=0).
  wp.seconds = function (search) {
    const m = /[?&]page=(\d+(?:\.\d+)?)(&|$)/.exec(search || "");
    if (!m) return wp.DEFAULT_SECONDS;
    const n = parseFloat(m[1]);
    if (n === 0) return null;
    return Math.min(wp.MAX_SECONDS, Math.max(wp.MIN_SECONDS, n));
  };

  // ------------------------------------------------------------------ the page side
  let on = false, timer = null, replanTimer = null, seq = [], pos = 0, pages = [], items = [], anchor = 0, base = wp.DEFAULT_SECONDS;
  let ind = null, ro = null, mo = null, currentFirst = null;
  const root = typeof document === "undefined" ? null : document.documentElement;

  const alertIn = (el) => el.hasAttribute("data-level") || !!el.querySelector("[data-level]");

  function measure() {
    const main = document.getElementById("main");
    const bar = document.getElementById("alarms");
    const foot = document.getElementById("wall-address");
    const kids = Array.prototype.filter.call(main.children, (el) =>
      el !== bar && el.id !== "no-cards" && !el.hidden && el.offsetHeight > 0);
    const shown = bar && bar.classList.contains("show") && bar.offsetHeight > 0;
    anchor = shown ? bar.offsetTop + bar.offsetHeight + 16 : (kids.length ? kids[0].offsetTop : 0);
    const footH = foot && !foot.hidden ? foot.offsetHeight : 0;
    const avail = Math.max(120, window.innerHeight - anchor - 16 - footH - 32);   // 32: the page marker's row
    items = kids.map((el) => ({ el: el, top: el.offsetTop, height: el.offsetHeight, alert: alertIn(el) }));
    return avail;
  }

  function show(i) {
    const main = document.getElementById("main");
    const page = pages[seq[i]];
    if (!page) return;
    pos = i; currentFirst = page.first;
    for (let k = 0; k < items.length; k++) {
      const el = items[k].el, here = k >= page.first && k <= page.last;
      el.style.transition = "none";
      if (here) el.removeAttribute("data-wall-away"); else el.setAttribute("data-wall-away", "");
    }
    const start = items[page.first].top - anchor;
    main.style.setProperty("--wall-shift", -start + "px");
    const secs = wp.dwell(page, base);
    if (page.overflow > 0) {   // glide down through the tall card: after a moment, over the rest of the time
      const el = items[page.first].el;
      setTimeout(function () {
        if (!on || pos !== i) return;
        el.style.transition = "transform " + Math.max(1, secs - 4) + "s linear";
        main.style.setProperty("--wall-shift", -(start + page.overflow) + "px");
      }, 1500);
    }
    drawMarker();
    clearTimeout(timer);
    if (seq.length > 1 || page.overflow > 0) timer = setTimeout(function () { show((i + 1) % seq.length); }, secs * 1000);
  }

  function drawMarker() {
    if (!ind) {
      ind = document.createElement("div");
      ind.id = "wall-pages";
      ind.setAttribute("aria-hidden", "true");
      document.body.appendChild(ind);
    }
    const n = pages.length;
    ind.hidden = n < 2;
    const cur = seq[pos];
    let dots = "";
    for (let i = 0; i < n; i++) dots += i === cur ? "●" : "○";
    ind.textContent = (cur + 1) + " / " + n + "  " + dots;
  }

  function replan() {
    if (!on) return;
    const main = document.getElementById("main");
    clearTimeout(timer);
    for (const k of main.children) { k.style.transition = "none"; k.removeAttribute("data-wall-away"); }
    main.style.setProperty("--wall-shift", "0px");
    const avail = measure();
    pages = wp.plan(items, avail);
    if (pages.length < 2 && !(pages[0] && pages[0].overflow > 0)) {   // everything fits: no paging at all
      root.classList.remove("wall-paged");
      if (ind) ind.hidden = true;
      return;
    }
    root.classList.add("wall-paged");
    seq = wp.sequence(pages);
    let start = 0;   // stay on the page that holds what was on screen
    if (currentFirst !== null) for (let i = 0; i < seq.length; i++) if (pages[seq[i]].first <= currentFirst && currentFirst <= pages[seq[i]].last) { start = i; break; }
    show(start);
  }

  function later() { clearTimeout(replanTimer); replanTimer = setTimeout(replan, 400); }

  // Called on every snapshot: switches paging on for a wall layout (not in the editor preview), off otherwise.
  wp.sync = function (wantOn) {
    const secs = wp.seconds(location.search);
    const want = !!wantOn && secs !== null;
    if (want === on) return;   // while on, the observers below notice changes
    on = want;
    if (on) {
      base = secs;
      window.addEventListener("resize", later);
      if (typeof ResizeObserver !== "undefined") {
        ro = new ResizeObserver(later);
        ro.observe(document.getElementById("main"));
        ro.observe(document.getElementById("alarms"));
      }
      mo = new MutationObserver(later);
      mo.observe(document.getElementById("main"), { subtree: true, attributes: true, attributeFilter: ["hidden", "data-level"] });
      later();
    } else {
      window.removeEventListener("resize", later);
      if (ro) ro.disconnect();
      if (mo) mo.disconnect();
      clearTimeout(timer); clearTimeout(replanTimer);
      root.classList.remove("wall-paged");
      const main = document.getElementById("main");
      for (const k of main.children) { k.style.transition = ""; k.removeAttribute("data-wall-away"); }
      main.style.removeProperty("--wall-shift");
      if (ind) ind.hidden = true;
    }
  };

  return wp;
})();
