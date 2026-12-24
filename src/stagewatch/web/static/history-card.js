// Admin "History files" card: see the recorded days and the free disk space, download chosen days as a
// file (a backup you keep somewhere else), and load such a file back in. Nothing here deletes history.
// Text is only ever set as text (SW.h).
"use strict";
SW.historyCard = (function () {
  const MARGIN = 200 * 1000 * 1000;   // the server keeps this much free when it decides a copy fits

  function bytes(n) {
    if (!Number.isFinite(n)) return "—";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (n >= 1000 && i < units.length - 1) { n /= 1000; i++; }
    return i === 0 ? `${Math.round(n)} B` : `${n.toFixed(1)} ${units[i]}`;
  }
  const st = { at: 0, days: null, disk: null, max: 62, failed: "", picked: new Set(), up: null };

  function card() {
    const h = SW.h, toast = SW.toast;
    const body = h("div", {});
    const diskBox = h("div", {});
    const listBox = h("div", {});
    const loadBox = h("div", {});

    const drawDisk = () => {
      diskBox.replaceChildren();
      const d = st.disk;
      if (!d) return;
      const used = d.total ? Math.min(100, Math.round((d.used / d.total) * 100)) : 0;
      const bar = h("progress", { max: "100", value: String(used), "aria-label": "Disk used" });
      const room = d.days_left > 3650 ? "room for years" : `room for about ${d.days_left} more days`;
      const left = d.days_left === null ? "" : ` At the pace so far (about ${bytes(d.per_day)} a day) that is ${room}. This is a guess.`;
      diskBox.append(
        h("p", {}, h("strong", {}, `${bytes(d.free)} free`), ` of ${bytes(d.total)} on the disk that holds the history. The history itself is ${bytes(d.history)}.${left}`),
        bar);
      if (d.low) diskBox.append(h("p", { class: "notice" }, "Low on space: Stagewatch cannot save readings when the disk is full. Download the old days you want to keep, then free some space (this page never deletes history)."));
    };

    const picked = () => (st.days || []).filter((d) => st.picked.has(d.day));
    const drawList = () => {
      listBox.replaceChildren();
      if (st.failed) { listBox.append(h("p", { class: "muted" }, st.failed)); return; }
      if (!st.days) { listBox.append(h("p", { class: "muted" }, "Looking…")); return; }
      if (!st.days.length) { listBox.append(h("p", { class: "muted" }, "No days are recorded yet.")); return; }
      const sum = h("p", { class: "muted hint" });
      const dl = h("button", { type: "button", class: "primary touch" }, "Download chosen days");
      const update = () => {
        const p = picked();
        const size = p.reduce((a, d) => a + d.bytes, 0);
        sum.textContent = p.length ? `${p.length} day${p.length === 1 ? "" : "s"} chosen, about ${bytes(size)}.` : "Tick the days to download.";
        dl.disabled = !p.length;
      };
      const rows = st.days.map((d) => {
        const cb = h("input", { type: "checkbox", checked: st.picked.has(d.day), "aria-label": SW.fmtDay(d.day) });
        cb.addEventListener("change", () => { if (cb.checked) st.picked.add(d.day); else st.picked.delete(d.day); update(); });
        d._cb = cb;
        return h("label", { class: "row field inline" }, cb, " ", h("strong", {}, SW.fmtDay(d.day)),
          ` · ${d.shows.join(", ")} · about ${bytes(d.bytes)}`, d.current ? " · recording now, saved up to now" : "");
      });
      const setAll = (days) => {
        const want = new Set(days.map((d) => d.day));
        st.days.forEach((d) => { d._cb.checked = want.has(d.day); if (d._cb.checked) st.picked.add(d.day); else st.picked.delete(d.day); });
        update();
      };
      dl.addEventListener("click", () => {
        const p = picked();
        if (!p.length) return;
        if (p.length > st.max) { toast(`Pick at most ${st.max} days at a time.`, true); return; }
        const need = p.reduce((a, d) => a + d.bytes, 0) + MARGIN;
        if (st.disk && st.disk.free < need) { toast("There is not enough free space on this computer to make that file. Pick fewer days.", true); return; }
        toast("Making the file. A big day can take a minute before the download starts.");
        const a = h("a", { href: `/api/admin/history/download?days=${encodeURIComponent(p.map((d) => d.day).sort().join(","))}`, download: "", rel: "noopener" });
        document.body.append(a); a.click(); a.remove();
      });
      listBox.append(
        h("div", { class: "row" },
          h("button", { type: "button", class: "touch", onclick: () => setAll(st.days) }, "Tick all"),
          h("button", { type: "button", class: "touch", onclick: () => setAll(st.days.slice(0, 7)) }, "Tick the last 7"),
          h("button", { type: "button", class: "touch", onclick: () => setAll([]) }, "Tick none")),
        h("div", {}, rows), sum, dl);
      update();
    };

    const refresh = async () => {
      try {
        const r = await SW.api("GET", "/api/admin/history");
        st.at = Date.now();
        st.days = r.days || []; st.disk = r.disk; st.max = r.max_days || 62; st.failed = "";
        const known = new Set(st.days.map((d) => d.day));
        st.picked = new Set([...st.picked].filter((d) => known.has(d)));
      } catch (err) { st.failed = err.message || "Could not read the history."; }
      drawDisk(); drawList();
    };

    // Loading a file back in: choose it, see what is in it, then confirm.
    const drawLoad = () => {
      loadBox.replaceChildren();
      const file = h("input", { type: "file", accept: ".sqlite3,application/octet-stream", "aria-label": "History file" });
      const status = h("p", { class: "muted", role: "status" });
      file.addEventListener("change", () => {
        const f = file.files && file.files[0];
        if (!f) return;
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/admin/history/upload");
        xhr.setRequestHeader("Content-Type", "application/octet-stream");
        xhr.upload.onprogress = (e) => { if (e.lengthComputable) status.textContent = `Sending… ${Math.round((e.loaded / e.total) * 100)}%`; };
        xhr.onload = () => {
          let data = null;
          try { data = JSON.parse(xhr.responseText); } catch (_) { /* no body */ }
          if (xhr.status !== 200 || !data) { status.textContent = (data && typeof data.detail === "string") ? data.detail : "The file could not be checked."; return; }
          st.up = data; drawConfirm();
        };
        xhr.onerror = () => { status.textContent = "The file could not be sent."; };
        status.textContent = "Sending…";
        xhr.send(f);
      });
      loadBox.append(h("label", { class: "field" }, "Choose a history file", file), status);
    };
    const drawConfirm = () => {
      const u = st.up;
      loadBox.replaceChildren();
      if (!u.new_shows) {
        loadBox.append(h("p", {}, "Every day in that file is already here. Nothing would change."),
          h("button", { type: "button", class: "touch", onclick: async () => { await discard(); } }, "Choose another file"));
        return;
      }
      const days = u.days.map((d) => SW.fmtDay(d)).join(", ");
      const go = h("button", { type: "button", class: "primary touch" }, `Load ${u.new_shows} show${u.new_shows === 1 ? "" : "s"}`);
      go.addEventListener("click", async () => {
        go.disabled = true;
        toast("Loading. A big file can take several minutes. Keep this page open.");
        try {
          const r = await SW.api("POST", `/api/admin/history/load?token=${encodeURIComponent(u.token)}`);
          toast(`Loaded ${r.added} show${r.added === 1 ? "" : "s"}${r.skipped ? ` (${r.skipped} already here)` : ""}.`);
          st.up = null; drawLoad(); refresh();
        } catch (err) { toast(err.message, true); go.disabled = false; }
      });
      loadBox.append(
        h("p", {}, `This file holds ${u.shows} show${u.shows === 1 ? "" : "s"} (${days}) and ${String(u.readings).replace(/\B(?=(\d{3})+(?!\d))/g, ",")} readings. ${u.new_shows} of them are new here.`),
        h("p", { class: "muted hint" }, "Days already here are left alone and nothing is overwritten or deleted. Loaded days are added as past days: they never become the day being recorded."),
        h("div", { class: "row" }, go, h("button", { type: "button", class: "touch", onclick: async () => { await discard(); } }, "Cancel")));
    };
    const discard = async () => {
      const u = st.up; st.up = null;
      if (u) { try { await SW.api("POST", `/api/admin/history/discard?token=${encodeURIComponent(u.token)}`); } catch (_) { /* expires by itself */ } }
      drawLoad();
    };

    body.append(
      h("p", { class: "muted hint" }, "Keep a copy of old days somewhere else. Each download is one file holding the days you tick: their readings, markers, alarms and running order. It is a backup of the history only, not of your settings. Nothing on this page deletes history."),
      diskBox, listBox,
      h("details", { class: "card-about" }, h("summary", {}, "Load days from a file"),
        h("p", { class: "muted hint" }, "Only files made by this page. The file is checked first and only readings, markers, alarms and running order are taken from it: never settings, PINs, OSC actions or add-ons."),
        loadBox));
    drawDisk(); drawList();
    if (st.up) drawConfirm(); else drawLoad();
    if (!st.days || Date.now() - st.at > 60000) refresh();   // the page redraws often; the list is read at most once a minute
    return SW.card("History files", body);
  }
  card.state = st;
  card.bytes = bytes;
  return card;
})();
