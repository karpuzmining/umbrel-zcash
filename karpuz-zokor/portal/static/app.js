(function () {
  "use strict";

  var TABS = ["overview", "miners", "connect", "setup"];
  var state = null;
  var addressDirty = false;
  var storageDirty = false;
  var offline = false;
  var chartCtx = null;

  function $(id) { return document.getElementById(id); }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  }

  function fmtInt(n) {
    if (n === null || n === undefined || isNaN(n)) return null;
    return Math.round(n).toLocaleString("en-US");
  }

  // Sol/s with a unit that fits the size.
  function fmtHash(n) {
    if (n === null || n === undefined || isNaN(n)) return null;
    var units = [["GSol/s", 1e9], ["MSol/s", 1e6], ["kSol/s", 1e3], ["Sol/s", 1]];
    for (var i = 0; i < units.length; i++) {
      if (Math.abs(n) >= units[i][1]) {
        var v = n / units[i][1];
        return { value: v >= 100 ? v.toFixed(0) : v.toFixed(2), unit: units[i][0] };
      }
    }
    return { value: "0", unit: "Sol/s" };
  }

  function fmtShares(n) {
    if (n === null || n === undefined || isNaN(n)) return "\u2014";
    return Number(n).toLocaleString("en-US", { maximumFractionDigits: 2 });
  }

  function fmtAgo(seconds) {
    if (seconds === null || seconds === undefined) return "";
    if (seconds < 5) return "just now";
    if (seconds < 90) return Math.round(seconds) + " s ago";
    if (seconds < 5400) return Math.round(seconds / 60) + " min ago";
    if (seconds < 172800) return Math.round(seconds / 3600) + " h ago";
    return Math.round(seconds / 86400) + " d ago";
  }

  function fmtTime(unix) {
    if (!unix) return "";
    var d = new Date(unix * 1000);
    return d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  function setTile(id, value, unit, note) {
    var node = $(id);
    node.textContent = "";
    if (value === null || value === undefined) {
      node.textContent = "\u2014";
      node.classList.add("dim");
    } else {
      node.classList.remove("dim");
      node.appendChild(document.createTextNode(value));
      if (unit) node.appendChild(el("small", "", unit));
    }
    if (note !== undefined) $(id + "-note").textContent = note;
  }

  function emptyState(title, text) {
    var box = el("div", "empty");
    box.appendChild(el("strong", "", title));
    if (text) box.appendChild(el("p", "", text));
    return box;
  }

  function setPill(id, label, kind) {
    var p = $(id);
    p.className = "pill" + (kind ? " " + kind : "");
    p.lastChild.textContent = label;
  }

  // Tabs
  function showTab(name) {
    if (TABS.indexOf(name) < 0) name = "overview";
    TABS.forEach(function (t) {
      $("view-" + t).hidden = t !== name;
    });
    document.querySelectorAll(".tab").forEach(function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-tab") === name ? "true" : "false");
    });
    if (state) render(state);
  }

  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-tab]");
    if (!t) return;
    var name = t.getAttribute("data-tab");
    if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
    showTab(name);
  });
  window.addEventListener("hashchange", function () { showTab(location.hash.slice(1)); });

  // Copy
  function copyText(text, button) {
    function done() {
      var old = button.textContent;
      button.textContent = "Copied";
      button.classList.add("done");
      setTimeout(function () { button.textContent = old; button.classList.remove("done"); }, 1400);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, function () { fallback(text, done); });
    } else {
      fallback(text, done);
    }
  }
  function fallback(text, done) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); done(); } catch (e) {}
    document.body.removeChild(ta);
  }

  function copyRow(label, sub, value, placeholder) {
    var row = el("div", "row");
    var lab = el("div", "row-label", label);
    if (sub) lab.appendChild(el("small", "", sub));
    row.appendChild(lab);
    var val = el("div", "row-value" + (value ? "" : " placeholder"), value || placeholder || "Not available");
    row.appendChild(val);
    var btn = el("button", "copy", "Copy");
    btn.type = "button";
    if (!value) btn.disabled = true;
    else btn.addEventListener("click", function () { copyText(value, btn); });
    row.appendChild(btn);
    return row;
  }

  function kv(list, rows) {
    list.textContent = "";
    rows.forEach(function (r) {
      list.appendChild(el("dt", "", r[0]));
      list.appendChild(el("dd", "", r[1]));
    });
  }

  // Chart
  function drawChart(history, pool) {
    var box = $("chart");
    box.textContent = "";
    if (!pool.available) {
      box.appendChild(emptyState("No pool stats yet", pool.state === "waiting"
        ? "The pool starts after a payout address is saved."
        : "The pool has not written stats to Redis. This is normal while the node is syncing or the pool is starting."));
      $("chart-meta").textContent = "";
      return;
    }
    var pts = (history || []).filter(function (h) { return h && h.time; });
    if (pts.length < 2) {
      box.appendChild(emptyState("Not enough history yet", "The pool records stats about every 15 seconds. The chart appears once there are a few samples."));
      $("chart-meta").textContent = "";
      return;
    }
    var w = box.clientWidth || 640, h = box.clientHeight || 230;
    var padR = 10, padT = 12, padB = 26;
    var max = 0;
    pts.forEach(function (p) { if (p.hashrate > max) max = p.hashrate; });
    var top = max > 0 ? max * 1.15 : 1;
    // Size the left gutter to the widest y-axis label so nothing is clipped.
    var labels = [];
    for (var k = 0; k <= 3; k++) {
      var lv = fmtHash(top * k / 3);
      labels.push(max > 0 ? (lv.value + " " + lv.unit) : "0");
    }
    var ctx = chartCtx || (chartCtx = document.createElement("canvas").getContext("2d"));
    var widest = 0;
    if (ctx) {
      ctx.font = "11px 'Plex Mono', ui-monospace, monospace";
      labels.forEach(function (t) { widest = Math.max(widest, ctx.measureText(t).width); });
    }
    if (!widest) widest = Math.max.apply(null, labels.map(function (t) { return t.length; })) * 7;
    var narrow = w < 420;
    var padL = Math.ceil(widest) + (narrow ? 12 : 18);
    var t0 = pts[0].time, t1 = pts[pts.length - 1].time;
    var span = Math.max(1, t1 - t0);
    function x(t) { return padL + (t - t0) / span * (w - padL - padR); }
    function y(v) { return padT + (1 - v / top) * (h - padT - padB); }
    var ns = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 " + w + " " + h);
    svg.setAttribute("preserveAspectRatio", "none");
    function add(tag, attrs, text) {
      var n = document.createElementNS(ns, tag);
      Object.keys(attrs).forEach(function (k) { n.setAttribute(k, attrs[k]); });
      if (text !== undefined) n.textContent = text;
      svg.appendChild(n);
      return n;
    }
    var defs = document.createElementNS(ns, "defs");
    defs.innerHTML = '<linearGradient id="fill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#27e5f7" stop-opacity="0.28"/><stop offset="1" stop-color="#27e5f7" stop-opacity="0"/></linearGradient>';
    svg.appendChild(defs);
    for (var i = 0; i <= 3; i++) {
      var v = top * i / 3;
      var yy = y(v);
      add("line", { x1: padL, x2: w - padR, y1: yy, y2: yy, stroke: "#34383d", "stroke-width": 1 });
      var lab = fmtHash(v);
      add("text", { x: padL - (narrow ? 6 : 10), y: yy + 4, fill: "#948f85", "font-size": 11, "text-anchor": "end", "font-family": "Plex Mono, monospace" },
        labels[i]);
    }
    var d = pts.map(function (p, i) { return (i ? "L" : "M") + x(p.time).toFixed(1) + " " + y(p.hashrate).toFixed(1); }).join(" ");
    add("path", { d: d + " L" + x(t1).toFixed(1) + " " + y(0).toFixed(1) + " L" + x(t0).toFixed(1) + " " + y(0).toFixed(1) + " Z", fill: "url(#fill)" });
    add("path", { d: d, fill: "none", stroke: "#f03cf0", "stroke-width": 2, "stroke-linejoin": "round" });
    var last = pts[pts.length - 1];
    add("circle", { cx: x(last.time), cy: y(last.hashrate), r: 4, fill: "#fbb8fb", stroke: "#f03cf0", "stroke-width": 2 });
    add("text", { x: padL, y: h - 6, fill: "#948f85", "font-size": 11, "font-family": "Plex Mono, monospace" }, fmtTime(t0));
    add("text", { x: w - padR, y: h - 6, fill: "#948f85", "font-size": 11, "text-anchor": "end", "font-family": "Plex Mono, monospace" }, fmtTime(t1));
    box.appendChild(svg);
    var mins = Math.round(span / 60);
    $("chart-meta").textContent = "Last " + (mins >= 1 ? mins + " min" : span + " s");
  }

  function scrollWrap(table) {
    var wrap = el("div", "table-scroll");
    wrap.appendChild(table);
    return wrap;
  }

  function blocksTable(blocks) {
    var table = el("table");
    var thead = el("thead");
    var hr = el("tr");
    var blockCols = [["Height", "num"], ["Block", ""], ["Worker", ""], ["Found", "num"]];
    blockCols.forEach(function (c) { hr.appendChild(el("th", c[1], c[0])); });
    thead.appendChild(hr);
    table.appendChild(thead);
    var tb = el("tbody");
    blocks.forEach(function (b) {
      var tr = el("tr");
      tr.appendChild(el("td", "num", fmtInt(b.height)));
      tr.appendChild(el("td", "mono hash-short", b.hash ? b.hash.slice(0, 10) + "..." + b.hash.slice(-6) : ""));
      tr.appendChild(el("td", "", String(b.worker || "").replace(/\./g, ".\u200b")));
      tr.appendChild(el("td", "num", fmtTime(b.time)));
      Array.prototype.forEach.call(tr.children, function (td, i) { td.setAttribute("data-label", blockCols[i][0]); });
      tb.appendChild(tr);
    });
    table.appendChild(tb);
    return table;
  }

  function workersTable(workers) {
    var table = el("table", "workers-table");
    var thead = el("thead");
    var hr = el("tr");
    var workerCols = [["Worker", ""], ["Hashrate", "num"], ["Shares (5 min)", "num"], ["Rejected (5 min)", "num"], ["Shares (total)", "num"], ["Rejected (total)", "num"], ["Difficulty", "num"], ["Best share", "num"]];
    workerCols.forEach(function (c) { hr.appendChild(el("th", c[1], c[0])); });
    thead.appendChild(hr);
    table.appendChild(thead);
    var tb = el("tbody");
    workers.forEach(function (wk) {
      var tr = el("tr");
      tr.appendChild(el("td", "", String(wk.name || "").replace(/\./g, ".\u200b")));
      var hs = fmtHash(wk.hashrate);
      tr.appendChild(el("td", "num", hs ? hs.value + " " + hs.unit : "\u2014"));
      tr.appendChild(el("td", "num", fmtShares(wk.shares)));
      tr.appendChild(el("td", "num", fmtShares(wk.invalid_shares)));
      tr.appendChild(el("td", "num", fmtShares(wk.total_shares)));
      tr.appendChild(el("td", "num", fmtShares(wk.total_invalid)));
      tr.appendChild(el("td", "num", wk.difficulty === null || wk.difficulty < 0 ? "\u2014" : String(wk.difficulty)));
      tr.appendChild(el("td", "num", typeof wk.best_share === "number" ? fmtDifficulty(wk.best_share) : "\u2014"));
      Array.prototype.forEach.call(tr.children, function (td, i) { td.setAttribute("data-label", workerCols[i][0]); });
      tb.appendChild(tr);
    });
    table.appendChild(tb);
    return table;
  }

  function fmtDifficulty(n) {
    if (typeof n !== "number" || !isFinite(n)) return "\u2014";
    if (n >= 1000) return Math.round(n).toLocaleString("en-US");
    if (n >= 100) return n.toFixed(1);
    if (n >= 1) return n.toFixed(2);
    return n.toPrecision(3);
  }

  function renderBestShare(pool, configured) {
    var box = $("hero-best-value"), note = $("hero-best-note");
    var best = pool && pool.best_share;
    if (best && typeof best.difficulty === "number") {
      box.textContent = fmtDifficulty(best.difficulty);
      box.classList.remove("dim");
      var parts = [];
      if (best.worker) parts.push("by " + best.worker);
      if (best.time) parts.push(fmtAgo(Math.max(0, Math.floor(Date.now() / 1000) - best.time)));
      note.textContent = parts.length ? parts.join(", ") : "Highest difficulty reached by an accepted share";
    } else {
      box.textContent = "\u2014";
      box.classList.add("dim");
      note.textContent = configured ? "No accepted shares yet" : "Available after setup";
    }
  }

  function poolUnavailableText(pool) {
    if (pool.state === "waiting") return "Available after setup";
    if (pool.state === "no stats yet") return "The pool has not written stats yet.";
    return "Pool stats are not reachable.";
  }

  function render(s) {
    state = s;
    var node = s.node || {};
    var pool = s.pool || { available: false, state: "unreachable" };

    // Pills
    if (!s.configured) setPill("pill-node", "Node waiting", "");
    else if (node.reachable && node.synced) setPill("pill-node", "Node synced", "ok");
    else if (node.reachable) setPill("pill-node", "Node syncing", "warn");
    else setPill("pill-node", "Node starting", "warn");

    if (!s.configured) setPill("pill-pool", "Pool waiting", "");
    else if (pool.available && pool.age !== null && pool.age > 180) setPill("pill-pool", "Pool stats stale", "warn");
    else if (pool.available) setPill("pill-pool", "Pool reporting", "ok");
    else setPill("pill-pool", "Pool no stats", "");

    // Hero. When the pool reports a hashrate, the hero leads with it and the
    // node status moves to the line below. Otherwise the status is the heading.
    var hero = $("hero-title"), text = $("hero-text"), actions = $("hero-actions");
    var figure = $("hero-figure"), side = $("hero-side");
    actions.textContent = "";
    figure.hidden = true;
    side.hidden = true;
    side.textContent = "";
    $("hero-kicker").textContent = "Overview";
    hero.classList.remove("hero-status");
    if (!s.configured) {
      hero.textContent = "Set your payout address to start";
      text.textContent = "Zokor runs a Zakura Zcash node and a solo pool. Both wait until you save a transparent t1 or t3 address. Blocks found by your miners pay that address directly.";
      var b = el("button", "btn primary", "Open setup");
      b.type = "button"; b.setAttribute("data-tab", "setup");
      actions.appendChild(b);
    } else if (!node.reachable) {
      hero.textContent = "Node is starting";
      text.textContent = "The payout address is saved. Zakura is starting or not reachable yet. The first start can take a few minutes.";
    } else if (!node.synced) {
      hero.textContent = "Node is syncing";
      var pct = typeof node.progress === "number" ? (node.progress * 100).toFixed(2) + "% verified" : "";
      text.textContent = "Zakura is catching up with the Zcash network" + (pct ? " (" + pct + ")" : "") + ". The pool can hand out work once the node is synced.";
    } else {
      hero.textContent = "Node is synced";
      text.textContent = pool.available
        ? "Your node is up to date with the Zcash network. Connect miners from the Connect tab."
        : "Your node is up to date. Pool stats are not available yet.";
      var c = el("button", "btn ghost", "Connection details");
      c.type = "button"; c.setAttribute("data-tab", "connect");
      actions.appendChild(c);
    }

    var heroHash = pool.available ? fmtHash(pool.hashrate) : null;
    if (heroHash) {
      $("hero-kicker").textContent = "Pool hashrate";
      $("hero-figure-value").textContent = heroHash.value;
      $("hero-figure-unit").textContent = heroHash.unit;
      figure.hidden = false;
      var status = hero.textContent;
      hero.classList.add("hero-status");
      hero.textContent = "";
      hero.appendChild(el("span", "status-dot" + (node.synced ? " ok" : ""), ""));
      hero.appendChild(document.createTextNode(status));
      var facts = [];
      if (pool.workers_online !== null && pool.workers_online !== undefined) facts.push(["Workers online", fmtInt(pool.workers_online)]);
      if (pool.blocks_found !== null && pool.blocks_found !== undefined) facts.push(["Blocks found", fmtInt(pool.blocks_found)]);
      if (node.reachable && node.blocks !== null && node.blocks !== undefined) facts.push(["Node height", fmtInt(node.blocks)]);
      facts.forEach(function (f) {
        var d = el("div", "hero-fact");
        d.appendChild(el("dt", "", f[0]));
        d.appendChild(el("dd", "", f[1]));
        side.appendChild(d);
      });
      side.hidden = facts.length === 0;
    }

    renderBestShare(pool, s.configured);

    // Tiles
    if (node.reachable) {
      setTile("t-height", fmtInt(node.blocks), null, node.headers !== null && node.headers !== undefined ? "Headers " + fmtInt(node.headers) : "Best known block");
      if (node.synced) {
        setTile("t-sync", "Synced", null, "Up to date with the network");
        $("t-sync-bar").hidden = true;
      } else if (typeof node.progress === "number") {
        setTile("t-sync", (node.progress * 100).toFixed(2), "%", node.estimated_height ? "Estimated tip " + fmtInt(node.estimated_height) : "Verification progress");
        $("t-sync-bar").hidden = false;
        $("t-sync-bar").firstChild.style.width = Math.max(0, Math.min(100, node.progress * 100)) + "%";
      } else {
        setTile("t-sync", "Syncing", null, "Progress not reported");
        $("t-sync-bar").hidden = true;
      }
    } else {
      var why = !s.configured ? "Waiting for a payout address" : "Node is starting or not reachable";
      setTile("t-height", null, null, why);
      setTile("t-sync", null, null, why);
      $("t-sync-bar").hidden = true;
    }

    if (pool.available) {
      var hs = fmtHash(pool.hashrate);
      if (hs) setTile("t-hash", hs.value, hs.unit, pool.updated ? "Stats updated " + fmtAgo(pool.age) : "Latest stats window");
      else setTile("t-hash", null, null, "Hashrate not in the latest stats");
      setTile("t-workers", pool.workers_online === null ? null : fmtInt(pool.workers_online), null, "Seen in the latest stats window");
      setTile("t-blocks", pool.blocks_found === null || pool.blocks_found === undefined ? null : fmtInt(pool.blocks_found), null, "Recorded by the pool");
    } else {
      var pwhy = poolUnavailableText(pool);
      setTile("t-hash", null, null, pwhy);
      setTile("t-workers", null, null, pwhy);
      setTile("t-blocks", null, null, pwhy);
    }

    drawChart(pool.history, pool);

    // Node card
    var tag = $("node-tag");
    var rows;
    if (node.reachable) {
      tag.textContent = node.synced ? "Synced" : "Syncing";
      tag.className = "tag " + (node.synced ? "ok" : "warn");
      rows = [
        ["Height", fmtInt(node.blocks) || "\u2014"],
        ["Headers", fmtInt(node.headers) || "\u2014"],
        ["Estimated tip", fmtInt(node.estimated_height) || "\u2014"],
        ["Verified", typeof node.progress === "number" ? (node.progress * 100).toFixed(2) + "%" : "\u2014"],
        ["Peers", node.peers === null || node.peers === undefined ? "\u2014" : fmtInt(node.peers)],
        ["Difficulty", typeof node.difficulty === "number" ? fmtInt(node.difficulty) : "\u2014"],
        ["Version", node.version ? node.version.replace(/\//g, " ").trim() : "\u2014"],
        ["Storage", node.pruned === true ? "Pruned" : (node.pruned === false ? "Full" : ((s.storage && s.storage.mode === "pruned") ? "Pruned" : "Full"))]
      ];
      if (node.pruned === true && node.pruneheight !== null && node.pruneheight !== undefined) {
        rows.push(["Prune height", fmtInt(node.pruneheight) || "\u2014"]);
      }
    } else {
      tag.textContent = s.configured ? "Starting" : "Waiting";
      tag.className = "tag";
      rows = [["Status", s.configured ? "Starting or not reachable" : "Waiting for a payout address"]];
    }
    kv($("node-kv"), rows);

    // Stratum rows
    var user = s.payout_address;
    function fillStratum(container, full) {
      container.textContent = "";
      container.appendChild(copyRow("Stratum URL", "ASIC miners, difficulty 64", s.stratum_url));
      container.appendChild(copyRow("Low difficulty", "Small miners, difficulty 0.000125", s.cpu_stratum_url));
      if (full) {
        container.appendChild(copyRow("Username", "Your payout address", user, "Save a payout address first"));
        container.appendChild(copyRow("Username with worker", "Optional worker name", user ? user + ".worker1" : null, "Save a payout address first"));
        container.appendChild(copyRow("Password", "Not checked", "x"));
      } else {
        container.appendChild(copyRow("Username", "Your payout address", user, "Save a payout address first"));
      }
    }
    fillStratum($("ov-stratum"), false);
    fillStratum($("connect-rows"), true);

    // Blocks
    var bb = $("ov-blocks");
    bb.textContent = "";
    if (pool.available && pool.blocks && pool.blocks.length) bb.appendChild(scrollWrap(blocksTable(pool.blocks)));
    else if (pool.available) bb.appendChild(emptyState("No blocks found yet", "Blocks your miners find are listed here with the height, worker, and time."));
    else bb.appendChild(emptyState("No block records yet", poolUnavailableText(pool)));

    // Miners
    if (pool.available) {
      setTile("m-valid", pool.valid_shares === null || pool.valid_shares === undefined ? null : fmtInt(pool.valid_shares));
      setTile("m-invalid", pool.invalid_shares === null || pool.invalid_shares === undefined ? null : fmtInt(pool.invalid_shares));
      var mh = fmtHash(pool.hashrate);
      setTile("m-hash", mh ? mh.value : null, mh ? mh.unit : null);
      $("miners-meta").textContent = pool.updated ? "Stats updated " + fmtAgo(pool.age) : "";
    } else {
      setTile("m-valid", null); setTile("m-invalid", null); setTile("m-hash", null);
      $("miners-meta").textContent = "";
    }
    var wb = $("workers");
    wb.textContent = "";
    if (pool.available && pool.workers && pool.workers.length) wb.appendChild(scrollWrap(workersTable(pool.workers)));
    else if (pool.available) wb.appendChild(emptyState("No workers in the latest stats window", "Workers appear here after they submit shares. Check the Connect tab for the stratum settings."));
    else wb.appendChild(emptyState("Worker stats are not available", poolUnavailableText(pool)));
    var note = $("workers-note");
    var recent = "Shares (5 min) and Rejected (5 min) count the five minutes before the latest pool stats.";
    if (pool.available && pool.worker_totals_since) {
      var since = new Date(pool.worker_totals_since * 1000).toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" });
      note.textContent = recent + " Total columns count each worker's shares since " + since + ", when per-worker recording began. Earlier pool shares are included only in the pool totals above.";
    } else {
      note.textContent = recent + " Total shares and total rejected count each worker's shares from when per-worker recording began. Worker totals are not available yet.";
    }

    // Setup
    $("setup-tag").textContent = s.configured ? "Saved" : "Not set";
    $("setup-tag").className = "tag" + (s.configured ? " ok" : "");
    var input = $("address");
    if (s.payout_address && !addressDirty && document.activeElement !== input) input.value = s.payout_address;
    kv($("setup-kv"), [
      ["Saved address", s.payout_address || "Not set"],
      ["Node", node.reachable ? (node.synced ? "Synced" : "Syncing") : (s.configured ? "Starting or not reachable" : "Waiting for an address")],
      ["Pool stats", pool.available ? "Reporting" : (s.configured ? "Not available" : "Waiting for an address")]
    ]);

    renderStorage(s);

    $("foot-updated").textContent = "Experimental software";
  }

  function refresh() {
    return fetch("/api/status", { cache: "no-store" })
      .then(function (r) {
        if (!r.ok) throw new Error("status " + r.status);
        return r.json();
      })
      .then(function (s) {
        offline = false;
        render(s);
      })
      .catch(function () {
        offline = true;
        setPill("pill-node", "Dashboard offline", "bad");
        setPill("pill-pool", "Status unavailable", "bad");
        if (!state) {
          $("hero-title").textContent = "Cannot reach the dashboard service";
          $("hero-text").textContent = "The page could not load status from the Zokor app. It retries every 15 seconds.";
        }
      });
  }

  function selectedStorage() {
    var checked = document.querySelector('input[name="storage-mode"]:checked');
    return checked ? checked.value : "archive";
  }

  function storageNeedsConfirm(s, mode) {
    var st = (s && s.storage) || {};
    if (mode === (st.mode || "archive")) return false;
    if (mode === "pruned") return !!st.needs_confirm_to_pruned;
    return !!st.needs_confirm_to_archive;
  }

  function updateStorageConfirm() {
    var box = $("storage-confirm");
    var text = $("storage-confirm-text");
    var label = $("storage-confirm-label");
    var mode = selectedStorage();
    if (!state || !storageNeedsConfirm(state, mode)) {
      box.hidden = true;
      $("storage-confirm-check").checked = false;
      return;
    }
    box.hidden = false;
    if (mode === "pruned") {
      text.textContent = "Switching this full node to pruned storage is one-way. Zakura will delete historic transaction data and keep the last 10,000 blocks. Returning to Full later wipes the chain and requires a full resync.";
      label.textContent = "I understand that pruning is one-way and cannot be undone without a full resync.";
    } else {
      text.textContent = "Switching this pruned node back to Full storage wipes the current chain state. Zakura must sync from genesis again, which needs 300+ GB of disk and a long time.";
      label.textContent = "I understand that the pruned chain will be wiped and the node will resync from genesis.";
    }
  }

  function renderStorage(s) {
    var st = s.storage || {};
    var mode = st.mode || "archive";
    var tag = $("storage-tag");
    if (st.pending) {
      tag.textContent = "Applying";
      tag.className = "tag warn";
    } else {
      tag.textContent = mode === "pruned" ? "Pruned" : "Full";
      tag.className = "tag ok";
    }
    if (!storageDirty) {
      $("storage-archive").checked = mode !== "pruned";
      $("storage-pruned").checked = mode === "pruned";
    }
    var applied = st.applied === "pruned" ? "Pruned" : (st.applied === "archive" ? "Full" : "Not applied yet");
    kv($("storage-kv"), [
      ["Saved mode", mode === "pruned" ? "Pruned" : "Full (archive)"],
      ["Applied mode", applied],
      ["Disk estimate", mode === "pruned" ? (st.disk_pruned || "12-20 GB") : (st.disk_full || "300+ GB")],
      ["Retention", mode === "pruned" ? ((st.retention_blocks || 10000).toLocaleString("en-US") + " blocks") : "Full history"]
    ]);
    updateStorageConfirm();
  }

  $("address").addEventListener("input", function () { addressDirty = true; });
  document.querySelectorAll('input[name="storage-mode"]').forEach(function (input) {
    input.addEventListener("change", function () {
      storageDirty = true;
      updateStorageConfirm();
    });
  });

  $("payout-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var m = $("form-msg");
    var btn = $("save-btn");
    btn.disabled = true;
    fetch("/api/payout", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Zokor-Request": "1" },
      body: JSON.stringify({ address: $("address").value })
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, j: j }; });
    }).then(function (res) {
      if (res.ok) {
        m.textContent = "Saved. The node and the pool start with this address.";
        m.className = "msg";
        addressDirty = false;
      } else {
        m.textContent = res.j.error || "Could not save.";
        m.className = "msg err";
      }
      return refresh();
    }).catch(function () {
      m.textContent = "Could not reach the app.";
      m.className = "msg err";
    }).then(function () { btn.disabled = false; });
  });

  $("storage-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var m = $("storage-msg");
    var btn = $("storage-save-btn");
    var mode = selectedStorage();
    var needs = state ? storageNeedsConfirm(state, mode) : false;
    if (needs && !$("storage-confirm-check").checked) {
      m.textContent = "Confirm the storage change before saving.";
      m.className = "msg err";
      return;
    }
    btn.disabled = true;
    fetch("/api/storage", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Zokor-Request": "1" },
      body: JSON.stringify({ mode: mode, confirm: needs })
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, j: j }; });
    }).then(function (res) {
      if (res.ok) {
        m.textContent = res.j.unchanged
          ? "Storage is already set to this mode."
          : "Saved. The node and the pool restart to apply this storage mode. The pool waits until the node is synced before it hands out work.";
        m.className = "msg";
        storageDirty = false;
        $("storage-confirm-check").checked = false;
      } else {
        m.textContent = res.j.error || "Could not save.";
        m.className = "msg err";
      }
      return refresh();
    }).catch(function () {
      m.textContent = "Could not reach the app.";
      m.className = "msg err";
    }).then(function () { btn.disabled = false; });
  });

  var resizeTimer;
  window.addEventListener("resize", function () {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(function () { if (state) drawChart((state.pool || {}).history, state.pool || { available: false }); }, 150);
  });

  showTab(location.hash.slice(1) || "overview");
  refresh();
  setInterval(refresh, 15000);
})();
