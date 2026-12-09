"use strict";
(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const esc = (value) =>
    String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const nf = (n) => (n == null ? "–" : Number(n).toLocaleString());
  const ms = (v) => (v == null ? "–" : v >= 1000 ? (v / 1000).toFixed(v >= 10000 ? 0 : 1) + " s" : Math.round(v) + " ms");
  const pct = (v) => (v == null ? "–" : Math.round(v * 100) / 100 + "%");
  const dur = (sec) => {
    sec = Math.max(0, Math.round(sec));
    if (sec < 60) return sec + "s";
    const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
    return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
  };
  const when = (iso) =>
    iso ? new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "–";
  const ago = (iso) => (iso ? dur((Date.now() - new Date(iso)) / 1000) + " ago" : "never");

  // ---------------------------------------------------------------- api
  async function api(path, { method = "GET", body } = {}) {
    const headers = { "X-Requested-With": "gwc-admin" };
    let payload;
    if (typeof body === "string") { headers["Content-Type"] = "text/csv"; payload = body; }
    else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
    const response = await fetch("/admin/api" + path, { method, headers, body: payload, credentials: "same-origin" });
    if (response.status === 401 && path !== "/login") { showLogin(); throw new Error("Signed out"); }
    const text = await response.text();
    let data = null;
    try { data = JSON.parse(text); } catch { /* not JSON */ }
    if (!response.ok) {
      const detail = data && data.detail;
      throw new Error(typeof detail === "string" ? detail : detail ? "Invalid input" : response.statusText);
    }
    return data;
  }

  function toast(message, kind = "") {
    const el = document.createElement("div");
    el.className = "toast " + kind;
    el.textContent = message;
    $("#toasts").append(el);
    setTimeout(() => el.remove(), 5000);
  }

  // ---------------------------------------------------------------- charts (plain SVG, no library)
  const niceMax = (v) => {
    if (v <= 0) return 4;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    const n = v / p;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
  };
  const axisTime = (t, spanHours) => {
    const d = new Date(t * 1000);
    return spanHours > 48
      ? d.toLocaleDateString(undefined, { month: "short", day: "numeric" })
      : d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  };
  function frame(points, max, spanHours, W, H, L, R, T, B, unit) {
    let out = "";
    for (let i = 0; i <= 4; i++) {
      const y = T + ((H - T - B) * i) / 4;
      out += `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="#ececf0"/>`;
      out += `<text x="${L - 6}" y="${y + 4}" text-anchor="end">${unit(max - (max * i) / 4)}</text>`;
    }
    const n = points.length, ticks = Math.min(6, n);
    for (let i = 0; i < ticks; i++) {
      const idx = Math.round((i * (n - 1)) / Math.max(ticks - 1, 1));
      const x = L + ((W - L - R) * (idx + 0.5)) / n;
      out += `<text x="${x}" y="${H - 5}" text-anchor="middle">${axisTime(points[idx].t, spanHours)}</text>`;
    }
    return out;
  }
  function stackedSvg(points, series, spanHours, W, H) {
    const L = 40, R = 8, T = 10, B = 24;
    const max = niceMax(Math.max(0, ...points.map((p) => series.reduce((s, k) => s + (p[k.key] || 0), 0))));
    const slot = (W - L - R) / points.length, bar = Math.max(2, slot * 0.68);
    let out = frame(points, max, spanHours, W, H, L, R, T, B, (v) => (v >= 1e6 ? +(v / 1e6).toFixed(1) + "M" : v >= 1e4 ? Math.round(v / 1e3) + "k" : v >= 10 ? Math.round(v) : +v.toFixed(1)));
    points.forEach((p, i) => {
      let y = H - B;
      const x = L + slot * i + (slot - bar) / 2;
      const tip = `${axisTime(p.t, spanHours)}\n` + series.map((k) => `${k.label}: ${p[k.key] || 0}`).join("\n");
      out += `<g><title>${esc(tip)}</title><rect x="${x}" y="${T}" width="${bar}" height="${H - T - B}" fill="transparent"/>`;
      for (const k of series) {
        const h = ((p[k.key] || 0) / max) * (H - T - B);
        if (h > 0) { y -= h; out += `<rect x="${x}" y="${y}" width="${bar}" height="${h}" rx="2" fill="${k.color}"/>`; }
      }
      out += "</g>";
    });
    return `<svg viewBox="0 0 ${W} ${H}">${out}</svg>`;
  }
  function linesSvg(points, series, spanHours, W, H) {
    const L = 46, R = 8, T = 10, B = 24;
    const max = niceMax(Math.max(0, ...points.flatMap((p) => series.map((k) => p[k.key] || 0))));
    const slot = (W - L - R) / points.length;
    let out = frame(points, max, spanHours, W, H, L, R, T, B, ms);
    for (const k of series) {
      let d = "", pen = false, dots = "";
      points.forEach((p, i) => {
        const v = p[k.key];
        if (v == null) { pen = false; return; }
        const x = L + slot * (i + 0.5), y = H - B - (v / max) * (H - T - B);
        d += `${pen ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)} `;
        pen = true;
        dots += `<circle cx="${x}" cy="${y}" r="5" fill="transparent"><title>${esc(axisTime(p.t, spanHours) + "\n" + k.label + ": " + ms(v))}</title></circle><circle cx="${x}" cy="${y}" r="2.4" fill="${k.color}" pointer-events="none"/>`;
      });
      out += `<path d="${d}" fill="none" stroke="${k.color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>${dots}`;
    }
    return `<svg viewBox="0 0 ${W} ${H}">${out}</svg>`;
  }

  // Charts are drawn at the size of their box (so text stays readable) and redrawn when it changes.
  const registry = new WeakMap();
  let pendingCharts = [];
  const deferred = (fn) => { pendingCharts.push(fn); return `<div class="chart" data-c="${pendingCharts.length - 1}"></div>`; };
  const stacked = (points, series, span) => deferred((W, H) => stackedSvg(points, series, span, W, H));
  const lines = (points, series, span) => deferred((W, H) => linesSvg(points, series, span, W, H));
  const resizer = new ResizeObserver((entries) => entries.forEach((e) => { const fn = registry.get(e.target); if (fn) paint(e.target, fn); }));
  function paint(el, fn) {
    const w = Math.round(el.clientWidth);
    if (w < 60 || el._w === w) return;
    el._w = w;
    el.innerHTML = fn(w, Math.min(420, Math.max(230, el.clientHeight || 230)));
  }
  function mountCharts(root) {
    root.querySelectorAll(".chart[data-c]").forEach((el) => {
      const fn = pendingCharts[+el.dataset.c];
      el.removeAttribute("data-c");
      registry.set(el, fn);
      paint(el, fn);
      resizer.observe(el);
    });
    pendingCharts = [];
  }
  const legend = (series) => `<div class="legend">${series.map((k) => `<span><i style="background:${k.color}"></i>${esc(k.label)}</span>`).join("")}</div>`;
  const hasData = (points, keys) => points.some((p) => keys.some((k) => p[k]));
  const nothing = (text) => `<div class="empty">${esc(text)}</div>`;

  function strip(values, start, bucket) {
    const cells = values
      .map((v, i) => {
        const cls = v == null ? "" : v >= 0.999 ? "g" : v >= 0.5 ? "y" : "r";
        const label = `${when(new Date((start + i * bucket) * 1000).toISOString())} · ${v == null ? "no data" : Math.round(v * 100) + "% up"}`;
        return `<i class="${cls}" title="${esc(label)}"></i>`;
      })
      .join("");
    return `<div class="strip">${cells}</div><div class="strip-axis"><span>${when(new Date(start * 1000).toISOString())}</span><span>now</span></div>`;
  }

  // ---------------------------------------------------------------- modal
  function openModal({ title, body, footer = "", wide = false }) {
    closeModal();
    const root = $("#modal-root");
    root.innerHTML = `<div class="overlay"><div class="modal ${wide ? "wide" : ""}" role="dialog" aria-modal="true">
      <header><h2>${esc(title)}</h2><button class="btn ghost sm" data-close aria-label="Close">✕</button></header>
      <div class="body">${body}</div><footer>${footer}</footer></div></div>`;
    root.firstElementChild.addEventListener("mousedown", (e) => { if (e.target === e.currentTarget) closeModal(); });
    root.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", closeModal));
    return root;
  }
  function closeModal() { $("#modal-root").innerHTML = ""; }
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

  // ---------------------------------------------------------------- pages
  const icon = (d) => `<svg viewBox="0 0 24 24">${d}</svg>`;
  const PAGES = {
    overview: { label: "Overview", sub: "Is everything working, and how busy is it?", render: overview,
      icon: icon('<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>') },
    health: { label: "Health & uptime", sub: "Every component, its uptime and downtime", render: healthPage,
      icon: icon('<path d="M3 12h4l3-8 4 16 3-8h4"/>') },
    gateway: { label: "LLM gateway", sub: "LiteLLM: models, routing, fallbacks, tokens and MCP tools", render: gatewayPage,
      icon: icon('<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/><path d="M7 7h.01M7 17h.01"/>') },
    traffic: { label: "Traffic", sub: "Requests, response times and failures", render: trafficPage,
      icon: icon('<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>') },
    employees: { label: "Employees", sub: "Who is allowed to use the assistant", render: employeesPage,
      icon: icon('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6M16 4.5a3.5 3.5 0 0 1 0 7M18 14.2c2.2.7 3.5 2.5 3.5 5.3"/>') },
    activity: { label: "Activity log", sub: "Everything the application recorded", render: activityPage,
      icon: icon('<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>') },
    architecture: { label: "Architecture", sub: "How the application is built", render: architecturePage,
      icon: icon('<path d="M12 3 3 8l9 5 9-5-9-5zM3 13l9 5 9-5M3 17.5l9 5 9-5" transform="translate(0 -2)"/>') },
  };
  let current = { reload: null, timer: null };

  let navId = 0;
  async function go() {
    const key = PAGES[location.hash.slice(1)] ? location.hash.slice(1) : "overview";
    const page = PAGES[key];
    const mine = ++navId;  // a slow load or auto-refresh of a page we left must not draw over this one
    document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === key));
    $("#title").textContent = page.label;
    $("#subtitle").textContent = page.sub;
    clearInterval(current.timer);
    current = { reload: null, timer: null };
    const mineCurrent = current;
    const box = document.createElement("div");  // each page draws into its own box; an old page's box is thrown away
    box.innerHTML = '<div class="empty">Loading…</div>';
    $("#view").replaceChildren(box);
    window.scrollTo(0, 0);
    try {
      await page.render(box, mineCurrent);
      if (mine === navId) stamp(true);
    } catch (error) {
      if (mine === navId) {
        if (error.message !== "Signed out") box.innerHTML = `<div class="notice bad">Could not load this page: ${esc(error.message)}</div>`;
        stamp(false);
      }
    }
    if (mine !== navId) return;
    if (mineCurrent.reload) {
      const reload = mineCurrent.reload;
      mineCurrent.timer = setInterval(async () => {
        if (mine !== navId || document.hidden || $("#modal-root").firstElementChild) return;
        try { await reload(); if (mine === navId) stamp(true); } catch { if (mine === navId) stamp(false); }
      }, 30000);
    }
  }
  function stamp(ok) {
    $("#live").classList.toggle("stale", !ok);
    $("#live-text").textContent = ok ? "Updated " + new Date().toLocaleTimeString() : "Connection problem";
  }

  const kpi = (label, value, note = "", cls = "") =>
    `<div class="card kpi ${cls}"><div class="label">${esc(label)}</div><div class="value">${value}</div><div class="note">${note}</div></div>`;
  const STATUS_TEXT = { up: "Up", down: "Down", unknown: "No data" };

  // ----- overview
  async function overview(view, cur) {
    const draw = async () => {
      const [ov, h, tr, ev] = await Promise.all([
        api("/overview"), api("/health?hours=24"), api("/traffic?hours=24"), api("/events?limit=8&status=failure"),
      ]);
      const app = h.components.find((c) => c.key === "app");
      const a24 = app?.availability["24h"], a7 = app?.availability["7d"];
      const state = {
        healthy: ["All systems operational", "Every monitored component answered its last check."],
        degraded: ["Running, with a problem", "The application is up, but a service it uses is not answering."],
        down: ["Not working", "The database is unreachable, so messages cannot be answered."],
      }[h.overall];
      const c = ov.chat, w = ov.webhook, e = ov.employees;
      const rate = c.total ? ((c.completed / c.total) * 100).toFixed(1) + "%" : "–";
      const series = [
        { key: "chat_done", color: "#7030b1", label: "Answered" },
        { key: "chat_blocked", color: "#f97316", label: "Blocked by guardrails" },
        { key: "chat_failed", color: "#dc2626", label: "Failed" },
      ];
      view.innerHTML = `
        <section class="hero ${h.overall}">
          <div><div class="state"><span class="dot"></span><div><h2>${state[0]}</h2><div class="lead">${state[1]}<br>Running for ${dur(h.uptime_seconds)} (since ${when(h.started_at)})</div></div></div></div>
          <div class="stats">
            <div class="stat"><div class="n">${pct(a24)}</div><div class="l">Uptime 24 h</div></div>
            <div class="stat"><div class="n">${pct(a7)}</div><div class="l">Uptime 7 days</div></div>
            <div class="stat"><div class="n">${a24 == null ? "–" : dur((100 - a24) / 100 * 86400)}</div><div class="l">Downtime 24 h</div></div>
          </div>
        </section>
        <div class="grid g4">
          ${kpi("Messages · 24 h", nf(c.total), `${nf(c.completed)} answered · ${nf(c.failed)} failed · ${nf(c.blocked)} blocked`, "accent")}
          ${kpi("Success rate", rate, c.total ? `error rate ${c.error_rate}%` : "no messages yet", c.failed ? "warn" : "accent")}
          ${kpi("Avg response", ms(c.avg_ms), `95th percentile ${ms(c.p95_ms)}`, "accent")}
          ${kpi("Webhook calls · 24 h", nf(w.count), `avg acknowledge ${ms(w.avg_ms)} · ${nf(w.rejected)} rejected`, w.errors ? "warn" : "accent")}
        </div>
        <div class="grid g4">
          ${kpi("Active users · 24 h", nf(c.active_users), `of ${nf(e.active)} active employees`)}
          ${kpi("Employees", `${nf(e.active)}<small>/ ${nf(e.total)}</small>`, `${nf(e.connected)} connected to Microsoft`)}
          ${kpi("Drafts waiting", nf(ov.pending_drafts), "waiting for the employee to confirm")}
          ${kpi("Model tokens · 24 h", nf(c.input_tokens + c.output_tokens), `${nf(c.input_tokens)} in · ${nf(c.output_tokens)} out · ${nf(c.tool_calls)} tool calls`)}
        </div>
        <div class="grid g21">
          <div class="card"><div class="head"><h2>Messages, last 24 hours</h2>${legend(series)}</div>
            ${hasData(tr.points, ["chat_done", "chat_failed", "chat_blocked"]) ? stacked(tr.points, series, 24) : nothing("No messages in the last 24 hours")}</div>
          <div class="card"><div class="head"><h2>Services</h2><a href="#health" class="small">Details →</a></div><div class="mini">
            ${h.components.map((x) => `<div class="row"><span class="l"><span class="dot ${x.status}"></span>${esc(x.label)}</span>
              <span class="muted small">${x.latency_ms != null ? ms(x.latency_ms) : esc(x.detail || "")}</span></div>`).join("")}
          </div></div>
        </div>
        <div class="grid g2">
          <div class="card"><div class="head"><h2>Response time</h2>${legend([{ color: "#7030b1", label: "Average" }, { color: "#f97316", label: "95th percentile" }])}</div>
            ${hasData(tr.points, ["chat_avg_ms"]) ? lines(tr.points, [{ key: "chat_avg_ms", color: "#7030b1", label: "Average" }, { key: "chat_p95_ms", color: "#f97316", label: "95th percentile" }], 24) : nothing("No answered messages yet")}</div>
          <div class="card"><div class="head"><h2>Recent failures</h2><a href="#activity" class="small">All activity →</a></div>
            ${eventsTable(ev.items, true)}</div>
        </div>`;
      mountCharts(view);
    };
    await draw();
    cur.reload = draw;
  }

  function eventsTable(items, compact = false) {
    if (!items.length) return nothing("Nothing to show");
    return `<div class="scroll"><table><thead><tr><th>When</th><th>Event</th>${compact ? "" : "<th>Status</th>"}<th>Employee</th>${compact ? "" : '<th class="num">Time</th><th>Details</th>'}</tr></thead><tbody>
      ${items.map((e) => `<tr><td class="small">${when(e.at)}</td><td><b>${esc(e.type)}</b></td>
        ${compact ? "" : `<td><span class="pill ${e.status}">${esc(e.status)}</span></td>`}
        <td>${e.employee ? esc(e.employee) : e.employee_id ? "#" + e.employee_id : '<span class="muted">–</span>'}</td>
        ${compact ? "" : `<td class="num">${e.duration_ms != null ? ms(e.duration_ms) : "–"}</td><td>${e.details ? `<details><summary>view</summary><pre>${esc(JSON.stringify(e.details, null, 1))}</pre></details>` : ""}</td>`}</tr>`).join("")}
      </tbody></table></div>`;
  }

  // ----- health
  const RANGES = [["24 h", 24], ["7 days", 168], ["30 days", 720]];
  const rangeSeg = (hours) => `<div class="seg" id="range">${RANGES.map(([l, v]) => `<button data-v="${v}" class="${v === hours ? "on" : ""}">${l}</button>`).join("")}</div>`;
  const COMP_NOTE = {
    app: "This process. It records a heartbeat every minute; a missing heartbeat counts as downtime.",
    database: "Neon Postgres: chat history, drafts, audit.",
    mcp_server: "Outlook, Calendar and Teams tools (Microsoft Graph).",
    llm_gateway: "LiteLLM proxy in front of Claude, with Domo as the fallback.",
    decision_router: "Jev: scores every message before the agent runs.",
    domo_ai: "Domo AI endpoint (reachability only).",
    whatsapp_api: "Meta WhatsApp Cloud API (reachability only).",
  };
  async function healthPage(view, cur) {
    let hours = 24;
    const draw = async () => {
      const [h, inc] = await Promise.all([api(`/health?hours=${hours}`), api(`/incidents?days=${Math.min(30, Math.ceil(hours / 24))}`)]);
      view.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
          <div class="muted">Probed every ${h.interval_seconds} s · running for <b>${dur(h.uptime_seconds)}</b></div>${rangeSeg(hours)}</div>
        <div class="card"><div class="head"><h2>Components</h2><div class="legend"><span><i style="background:#22c55e"></i>Up</span><span><i style="background:#f97316"></i>Partly down</span><span><i style="background:#dc2626"></i>Down</span><span><i style="background:#e5e5ea"></i>No data</span></div></div>
          ${h.components.map((c) => {
            const a = c.availability;
            return `<div class="comp"><div><div class="name">${esc(c.label)}</div>
              <div style="margin:5px 0"><span class="pill ${c.status}">${STATUS_TEXT[c.status]}</span></div>
              <div class="meta">${esc(COMP_NOTE[c.key] || "")}</div>
              <div class="meta" style="margin-top:4px">${c.latency_ms != null ? "Last answer " + ms(c.latency_ms) : esc(c.detail || "")}${c.checked_at ? " · " + ago(c.checked_at) : ""}</div></div>
              <div><div class="av">
                <div><b>${pct(a["24h"])}</b><span>Uptime 24 h</span></div><div><b>${pct(a["7d"])}</b><span>7 days</span></div><div><b>${pct(a["30d"])}</b><span>30 days</span></div>
                <div><b>${a["24h"] == null ? "–" : dur((100 - a["24h"]) / 100 * 86400)}</b><span>Downtime 24 h</span></div>
                <div><b>${ms(a.avg_ms_24h)}</b><span>Avg answer</span></div></div>
                ${strip(c.timeline, h.timeline_start, h.bucket_seconds)}</div></div>`;
          }).join("")}
        </div>
        <div class="card"><div class="head"><h2>Incidents</h2><span class="muted small">last ${Math.min(30, Math.ceil(hours / 24))} day(s)</span></div>
          ${inc.length ? `<div class="scroll"><table><thead><tr><th>Component</th><th>What happened</th><th>Started</th><th>Lasted</th><th>Detail</th></tr></thead><tbody>
            ${inc.map((i) => `<tr><td><b>${esc(i.component)}</b></td><td><span class="pill ${i.kind === "failing" ? "warn" : "down"}">${esc(i.kind === "failing" ? "Not answering" : "Application not running")}</span></td>
              <td>${when(i.start)}</td><td>${dur(i.seconds)}</td><td class="muted">${esc(i.detail || "")}</td></tr>`).join("")}</tbody></table></div>` : nothing("No downtime recorded in this period 🎉")}
        </div>`;
      $("#range").addEventListener("click", (e) => { const v = e.target.dataset.v; if (v) { hours = +v; draw(); } });
    };
    await draw();
    cur.reload = draw;
  }

  // ----- LLM gateway (LiteLLM)
  const GROUP_COLORS = { sonnet: "#7030b1", haiku: "#f97316", domo: "#2a9d8f" };
  const groupColor = (g) => GROUP_COLORS[g] || "#6b7280";
  const ERROR_HINT = {
    401: "Wrong or missing API key", 403: "Key not allowed", 404: "Model not found", 408: "Timed out", 429: "Rate limited",
    500: "Provider error", 502: "Provider error", 503: "Provider unavailable", 529: "Provider overloaded",
  };
  const money = (v) => (v == null ? "n/a" : "$" + v.toFixed(v < 1 ? 4 : 2));
  const checkCard = (rows) => `<div class="card"><div class="head"><h2>Model test</h2><span class="muted small">a tiny request sent to each model through the proxy · ${new Date().toLocaleTimeString()}</span></div>
    <table><tbody>${rows.map((x) => `<tr><td><b>${esc(x.group || x.model)}</b><div class="muted small mono">${esc(x.model)}</div></td>
      <td><span class="pill ${x.ok ? "up" : "down"}">${x.ok ? "Answered" : "Failed"}</span></td><td class="small">${esc(x.error || "")}</td></tr>`).join("")}</tbody></table></div>`;

  async function gatewayPage(view, cur) {
    let hours = 24, checkResult = null;
    const draw = async () => {
      const d = await api(`/gateway?hours=${hours}`);
      const models = d.models || [];
      const groups = models.map((m) => m.group);
      const hist = d.history || { points: [], totals: {} };
      const tot = (key) => groups.reduce((s, g) => s + ((hist.totals[g] || {})[key] || 0), 0);
      const requests = tot("requests"), failures = tot("failures"), fallbacks = tot("fallbacks");
      const tokens = tot("input_tokens") + tot("output_tokens");
      const latCount = tot("latency_count");
      const avgMs = latCount ? (tot("latency_sum") / latCount) * 1000 : null;
      const cost = models.reduce((s, m) => {
        const t = hist.totals[m.group] || {};
        return m.price_in ? s + ((t.input_tokens || 0) * m.price_in + (t.output_tokens || 0) * (m.price_out || 0)) / 1e6 : s;
      }, 0);
      const P = hist.points.map((p) => ({
        ...p,
        fail_all: groups.reduce((s, g) => s + (p[`fail_${g}`] || 0), 0),
        fb_all: groups.reduce((s, g) => s + (p[`fb_${g}`] || 0), 0),
      }));
      const by = (prefix) => groups.map((g) => ({ key: `${prefix}_${g}`, color: groupColor(g), label: g }));
      const failSeries = [{ key: "fail_all", color: "#dc2626", label: "Failures" }, { key: "fb_all", color: "#f97316", label: "Fallbacks" }];
      const r = d.routing || {};
      const chain = (r.fallbacks || [])
        .map((f) => Object.entries(f).map(([from, to]) => `<b>${esc(from)}</b> → ${to.map((t) => `<b>${esc(t)}</b>`).join(" → ")}`).join(""))
        .join("<br>");
      const m = d.mcp;

      view.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
          <div class="muted">LiteLLM proxy · ${d.configured ? esc(d.reachable ? "reachable" : "not reachable" + (d.error ? " (" + d.error + ")" : "")) : "not configured"}</div>
          <div style="display:flex;gap:10px;align-items:center">${d.reachable ? '<button class="btn" id="check">Test every model now</button>' : ""}${rangeSeg(hours)}</div>
        </div>
        ${!d.configured ? '<div class="notice warn">LiteLLM is not configured. Set <b>LITELLM_BASE_URL</b> and <b>LITELLM_API_KEY</b> in the backend .env to see the gateway here.</div>' : ""}
        ${d.configured && !d.reachable ? '<div class="notice bad">The LiteLLM proxy is not answering, so live details are missing. Start it with <b>litellm\\start_litellm.bat</b>. History below is from earlier snapshots.</div>' : ""}
        <div id="check-box">${checkResult ? checkCard(checkResult) : ""}</div>
        <div class="grid g4">
          ${kpi("Proxy", `<span class="pill ${d.reachable ? "up" : "down"}">${d.reachable ? "Reachable" : "Down"}</span>`, `uptime ${pct(d.uptime_percent)} · ${d.in_flight ?? 0} in flight`, "accent")}
          ${kpi("Model requests", nf(requests), "attempts on a model, retries included", "accent")}
          ${kpi("Failures", nf(failures), requests ? `${((failures / requests) * 100).toFixed(1)}% of attempts` : "none yet", failures ? "warn" : "accent")}
          ${kpi("Fallbacks used", nf(fallbacks), "a backup model answered instead", fallbacks ? "warn" : "accent")}
        </div>
        <div class="grid g4">
          ${kpi("Avg model latency", ms(avgMs), "time the provider took")}
          ${kpi("Tokens", nf(tokens), `${nf(tot("input_tokens"))} in · ${nf(tot("output_tokens"))} out`)}
          ${kpi("Estimated Claude cost", money(models.some((x) => x.price_in) ? cost : null), "tokens × list price; Domo is not priced")}
          ${kpi("Response cache", d.cache ? esc(d.cache.type || "?") : "–", d.cache ? `${esc(d.cache.status)} · keeps answers ${d.cache.ttl ?? "?"} s` : "no information")}
        </div>
        <div class="card"><div class="head"><h2>Models</h2><span class="muted small">counters since the proxy last started</span></div>
          ${models.length ? `<div class="scroll"><table><thead><tr><th>Model</th><th>State</th><th>Limits</th><th>Price / 1M tokens</th><th class="num">Requests</th><th class="num">Failed</th><th class="num">Fallbacks</th><th class="num">Avg time</th><th class="num">Tokens in/out</th><th class="num">Cost</th></tr></thead><tbody>
            ${models.map((x) => `<tr><td><span class="dot" style="background:${groupColor(x.group)}"></span> <b>${esc(x.group)}</b><div class="muted small mono">${esc(x.underlying)}</div></td>
              <td><span class="pill ${x.state === "healthy" ? "up" : "warn"}">${esc(x.state)}</span></td>
              <td class="small" style="white-space:nowrap">${x.rpm ? nf(x.rpm) + " req/min" : "no limit"}<br>${x.tpm ? nf(x.tpm) + " tok/min" : "&nbsp;"}<br>timeout ${x.timeout ?? "–"} s<br>context ${x.context ? Intl.NumberFormat("en", { notation: "compact" }).format(x.context) : "–"}</td>
              <td class="small">${x.price_in != null ? `$${x.price_in} in<br>$${x.price_out} out` : "n/a"}</td>
              <td class="num">${nf(x.requests)}</td><td class="num">${nf(x.failures)}</td><td class="num">${nf(x.fallbacks)}</td>
              <td class="num">${ms(x.avg_ms)}</td><td class="num">${nf(x.input_tokens)} / ${nf(x.output_tokens)}</td><td class="num">${money(x.cost)}</td></tr>`).join("")}
          </tbody></table></div>` : nothing("No model information yet")}</div>
        <div class="grid g2">
          <div class="card"><div class="head"><h2>Requests per model</h2>${legend(by("req"))}</div>${hasData(P, groups.map((g) => `req_${g}`)) ? stacked(P, by("req"), hours) : nothing("No history yet. Snapshots are saved every minute.")}</div>
          <div class="card"><div class="head"><h2>Failures and fallbacks</h2>${legend(failSeries)}</div>${hasData(P, ["fail_all", "fb_all"]) ? stacked(P, failSeries, hours) : nothing("No failures or fallbacks in this period 🎉")}</div>
          <div class="card"><div class="head"><h2>Model latency</h2>${legend(by("lat"))}</div>${hasData(P, groups.map((g) => `lat_${g}`)) ? lines(P, by("lat"), hours) : nothing("No answered requests in this period")}</div>
          <div class="card"><div class="head"><h2>Input tokens per model</h2>${legend(by("tin"))}</div>${hasData(P, groups.map((g) => `tin_${g}`)) ? stacked(P, by("tin"), hours) : nothing("No input tokens in this period")}</div>
          <div class="card"><div class="head"><h2>Output tokens per model</h2>${legend(by("tout"))}</div>${hasData(P, groups.map((g) => `tout_${g}`)) ? stacked(P, by("tout"), hours) : nothing("No output tokens in this period")}</div>
        </div>
        <div class="grid g2">
          <div class="card"><div class="head"><h2>Routing and reliability</h2><span class="muted small">from litellm_config.yaml</span></div>
            ${d.routing ? `<table><tbody>
              <tr><td class="muted">Routing strategy</td><td><b>${esc(r.strategy)}</b></td></tr>
              <tr><td class="muted">Retries</td><td><b>${r.retries}</b> per request, then the fallback</td></tr>
              <tr><td class="muted">Overall timeout</td><td><b>${r.timeout} s</b></td></tr>
              <tr><td class="muted">Cool-down</td><td>after <b>${r.allowed_fails}</b> failures a model is skipped for <b>${r.cooldown} s</b></td></tr>
              <tr><td class="muted">Fallback chain</td><td>${chain || "none"}</td></tr>
              <tr><td class="muted">Retries by error</td><td class="small">${Object.entries(r.retry_policy || {}).map(([k, v]) => `${esc(k.replace("Retries", "").replace(/([A-Z])/g, " $1").trim())}: <b>${v}</b>`).join("<br>")}</td></tr>
              <tr><td class="muted">Metrics sent to</td><td class="small">${(r.callbacks || []).map(esc).join(", ") || "–"}</td></tr></tbody></table>` : nothing("Settings unavailable")}</div>
          <div class="card"><div class="head"><h2>Why requests failed</h2><span class="muted small">since the proxy started</span></div>
            ${(d.failures || []).length ? `<table><thead><tr><th>Model</th><th>Error</th><th>Meaning</th><th class="num">Count</th></tr></thead><tbody>
              ${d.failures.map((f) => `<tr><td><b>${esc(f.model)}</b></td><td class="small mono">${esc(f.error)}<br>HTTP ${esc(f.status)}</td><td class="small">${esc(ERROR_HINT[f.status] || "")}</td><td class="num">${nf(f.count)}</td></tr>`).join("")}</tbody></table>` : nothing("No failures since the proxy started 🎉")}
            <div class="head" style="margin-top:18px"><h2>Fallbacks</h2></div>
            ${(d.fallbacks || []).length ? `<table><thead><tr><th>Asked for</th><th>Answered by</th><th>Because</th><th class="num">Count</th></tr></thead><tbody>
              ${d.fallbacks.map((f) => `<tr><td><b>${esc(f.from)}</b></td><td><b>${esc(f.to)}</b></td><td class="small mono">${esc(f.error)} (${esc(f.status)})</td><td class="num">${nf(f.count)}</td></tr>`).join("")}</tbody></table>` : nothing("No fallbacks used")}</div>
        </div>
        <div class="card"><div class="head"><h2>MCP gateway and tools</h2>
          <span class="pill ${m.gateway_in_use ? "on" : "unknown"}">${m.gateway_in_use ? "Calls go through the gateway" : "Calls go straight to the MCP server"}</span></div>
          <p class="muted small" style="margin-top:0">Gateway: <span class="mono">${esc(m.gateway_url || "not set (MCP_GATEWAY_URL)")}</span> · MCP server: <span class="mono">${esc(m.server_url || "not set")}</span></p>
          ${(m.servers || []).length ? `<div class="scroll"><table><thead><tr><th>Server on the gateway</th><th>URL</th><th>Transport</th><th>Headers passed on</th></tr></thead><tbody>
            ${m.servers.map((s) => `<tr><td><b>${esc(s.name)}</b></td><td class="mono small">${esc(s.url)}</td><td>${esc(s.transport)}</td><td class="small">${(s.forwarded_headers || []).map(esc).join(", ")}</td></tr>`).join("")}</tbody></table></div>` : ""}
          <div class="head" style="margin-top:18px"><h2>Tool calls</h2><span class="muted small">last ${hours} h · from our audit trail</span></div>
          ${m.tools.length ? `<div class="scroll"><table><thead><tr><th>Tool</th><th>Kind</th><th class="num">Calls</th><th class="num">Failed</th><th class="num">Avg time</th><th class="num">95th percentile</th><th>Last call</th></tr></thead><tbody>
            ${m.tools.map((t) => `<tr><td class="mono"><b>${esc(t.tool)}</b></td><td><span class="pill ${t.kind === "write" ? "warn" : "unknown"}">${esc(t.kind)}</span></td><td class="num">${nf(t.calls)}</td><td class="num">${nf(t.failures)}</td><td class="num">${ms(t.avg_ms)}</td><td class="num">${ms(t.p95_ms)}</td><td class="small">${ago(t.last)}</td></tr>`).join("")}</tbody></table></div>` : nothing("No tool calls in this period")}
          ${m.errors.length ? `<div class="head" style="margin-top:18px"><h2>Top tool errors</h2></div><table><tbody>${m.errors.map((e) => `<tr><td class="mono"><b>${esc(e.tool)}</b></td><td class="small">${esc(e.error || "")}</td><td class="num">${nf(e.count)}</td></tr>`).join("")}</tbody></table>` : ""}
        </div>`;
      mountCharts(view);
      $("#range").addEventListener("click", (e) => { const v = e.target.dataset.v; if (v) { hours = +v; draw(); } });
      $("#check")?.addEventListener("click", async (e) => {
        e.target.disabled = true;
        e.target.textContent = "Testing…";
        try { checkResult = (await api("/gateway/check", { method: "POST" })).models; } catch (err) { toast(err.message, "bad"); }
        draw();
      });
    };
    await draw();
    cur.reload = draw;
  }

  // ----- traffic
  async function trafficPage(view, cur) {
    let hours = 24;
    const draw = async () => {
      const t = await api(`/traffic?hours=${hours}`);
      const P = t.points.map((p) => ({ ...p, webhook_ok: Math.max(0, p.webhook - p.webhook_errors - p.webhook_rejected) }));
      const sum = (k) => P.reduce((s, p) => s + (p[k] || 0), 0);
      const done = sum("chat_done");
      const avg = done ? P.reduce((s, p) => s + (p.chat_avg_ms || 0) * p.chat_done, 0) / done : null;
      const web = [
        { key: "webhook_ok", color: "#7030b1", label: "Accepted" },
        { key: "webhook_rejected", color: "#f97316", label: "Rejected (4xx)" },
        { key: "webhook_errors", color: "#dc2626", label: "Errors (5xx)" },
      ];
      const chat = [
        { key: "chat_done", color: "#7030b1", label: "Answered" },
        { key: "chat_blocked", color: "#f97316", label: "Blocked" },
        { key: "chat_failed", color: "#dc2626", label: "Failed" },
      ];
      view.innerHTML = `
        <div style="display:flex;justify-content:flex-end">${rangeSeg(hours)}</div>
        <div class="grid g4">
          ${kpi("Webhook calls", nf(sum("webhook")), `${nf(sum("webhook_rejected"))} rejected · ${nf(sum("webhook_errors"))} errors`, "accent")}
          ${kpi("Messages answered", nf(done), `${nf(sum("chat_failed"))} failed · ${nf(sum("chat_blocked"))} blocked`, "accent")}
          ${kpi("Avg response", ms(avg), "answered messages", "accent")}
          ${kpi("Peak response", ms(Math.max(0, ...P.map((p) => p.chat_p95_ms || 0)) || null), "highest 95th percentile in a period", "accent")}
        </div>
        <div class="grid g2">
          <div class="card"><div class="head"><h2>Webhook calls</h2>${legend(web)}</div>${hasData(P, ["webhook"]) ? stacked(P, web, hours) : nothing("No webhook calls recorded in this period")}</div>
          <div class="card"><div class="head"><h2>Messages handled by the agent</h2>${legend(chat)}</div>${hasData(P, ["chat_done", "chat_failed", "chat_blocked"]) ? stacked(P, chat, hours) : nothing("No messages in this period")}</div>
          <div class="card"><div class="head"><h2>Answer time</h2>${legend([{ color: "#7030b1", label: "Average" }, { color: "#f97316", label: "95th percentile" }])}</div>
            ${hasData(P, ["chat_avg_ms"]) ? lines(P, [{ key: "chat_avg_ms", color: "#7030b1", label: "Average" }, { key: "chat_p95_ms", color: "#f97316", label: "95th percentile" }], hours) : nothing("No answered messages in this period")}</div>
          <div class="card"><div class="head"><h2>Webhook acknowledge time</h2><span class="muted small">how fast we reply 200 to Meta</span></div>
            ${hasData(P, ["webhook_avg_ms"]) ? lines(P, [{ key: "webhook_avg_ms", color: "#7030b1", label: "Average" }], hours) : nothing("No webhook calls in this period")}</div>
        </div>
        <div class="grid g21">
          <div class="card"><div class="head"><h2>Routes</h2></div>
            ${t.routes.length ? `<div class="scroll"><table><thead><tr><th>Route</th><th class="num">Requests</th><th class="num">Rejected</th><th class="num">Errors</th><th class="num">Avg</th><th class="num">Slowest</th></tr></thead><tbody>
              ${t.routes.map((r) => `<tr><td class="mono">${esc(r.route)}</td><td class="num">${nf(r.count)}</td><td class="num">${nf(r.rejected)}</td><td class="num">${nf(r.errors)}</td><td class="num">${ms(r.avg_ms)}</td><td class="num">${ms(r.max_ms)}</td></tr>`).join("")}</tbody></table></div>` : nothing("No requests recorded yet")}</div>
          <div class="card"><div class="head"><h2>Failures by type</h2></div>
            ${t.failures.length ? `<table><tbody>${t.failures.map((f) => `<tr><td><b>${esc(f.event)}</b></td><td class="num">${nf(f.count)}</td></tr>`).join("")}</tbody></table>` : nothing("No failures 🎉")}</div>
        </div>`;
      mountCharts(view);
      $("#range").addEventListener("click", (e) => { const v = e.target.dataset.v; if (v) { hours = +v; draw(); } });
    };
    await draw();
    cur.reload = draw;
  }

  // ----- employees
  const PLUS = '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>';
  async function employeesPage(view, cur) {
    const state = { q: "", state: "all", page: 1, size: 25 };
    view.innerHTML = `
      <div class="card">
        <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:16px">
          <input class="input" id="q" placeholder="Search name, email, phone or ID" style="max-width:320px">
          <div class="seg" id="state"><button data-v="all" class="on">All</button><button data-v="active">Active</button><button data-v="inactive">Inactive</button></div>
          <div style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap">
            <a class="btn" href="/admin/api/employees/export.csv" download>Export CSV</a>
            <button class="btn" id="import">Import CSV</button>
            <button class="btn primary" id="add">${PLUS} Add employee</button>
          </div>
        </div>
        <div id="table"></div>
      </div>`;
    const load = async () => {
      const qs = new URLSearchParams({ q: state.q, state: state.state, page: state.page, size: state.size });
      const d = await api("/employees?" + qs);
      const pages = Math.max(1, Math.ceil(d.total / state.size));
      $("#table").innerHTML = d.items.length
        ? `<div class="scroll"><table><thead><tr><th>ID</th><th>Employee</th><th>WhatsApp number</th><th>Status</th><th>Microsoft</th><th>Last message</th><th></th></tr></thead><tbody>
          ${d.items.map((e) => `<tr><td class="mono">${e.employee_id}</td>
            <td class="who"><b>${esc(e.first_name + " " + e.last_name)}</b><span>${esc(e.email)}</span></td>
            <td class="mono">${esc(e.phone_number || "–")}</td>
            <td><span class="pill ${e.is_active ? "active" : "inactive"}">${e.is_active ? "Active" : "Inactive"}</span></td>
            <td><span class="pill ${e.connected ? "on" : "unknown"}">${e.connected ? "Connected" : "Not connected"}</span></td>
            <td class="small">${e.last_message_at ? ago(e.last_message_at) : '<span class="muted">never</span>'}</td>
            <td><div class="actions"><button class="btn sm" data-edit="${e.employee_id}">Edit</button>
              <button class="btn sm" data-toggle="${e.employee_id}" data-active="${e.is_active}">${e.is_active ? "Deactivate" : "Activate"}</button>
              <button class="btn sm dangero" data-remove="${e.employee_id}">Remove</button></div></td></tr>`).join("")}
          </tbody></table></div>
          <div class="pager"><span>${nf(d.total)} employee${d.total === 1 ? "" : "s"}</span><span>
            <button class="btn sm" id="prev" ${state.page <= 1 ? "disabled" : ""}>←</button> Page ${state.page} of ${pages}
            <button class="btn sm" id="next" ${state.page >= pages ? "disabled" : ""}>→</button></span></div>`
        : nothing(state.q || state.state !== "all" ? "No employee matches" : "No employees yet. Add one, or import a CSV.");
      $("#prev")?.addEventListener("click", () => { state.page--; load(); });
      $("#next")?.addEventListener("click", () => { state.page++; load(); });
      $("#table").onclick = (ev) => {
        const b = ev.target.closest("button");
        if (!b) return;
        const row = d.items.find((x) => String(x.employee_id) === (b.dataset.edit || b.dataset.toggle || b.dataset.remove));
        if (b.dataset.edit) employeeForm(row, load);
        else if (b.dataset.toggle) toggle(row, load);
        else if (b.dataset.remove) removeEmployee(row, load);
      };
    };
    let debounce;
    $("#q").addEventListener("input", (e) => { clearTimeout(debounce); debounce = setTimeout(() => { state.q = e.target.value; state.page = 1; load(); }, 250); });
    $("#state").addEventListener("click", (e) => {
      const v = e.target.dataset.v;
      if (!v) return;
      state.state = v; state.page = 1;
      document.querySelectorAll("#state button").forEach((b) => b.classList.toggle("on", b.dataset.v === v));
      load();
    });
    $("#add").addEventListener("click", () => employeeForm(null, load));
    $("#import").addEventListener("click", () => importDialog(load));
    await load();
    cur.reload = load;
  }

  async function toggle(e, done) {
    try {
      await api(`/employees/${e.employee_id}`, { method: "PATCH", body: { is_active: !e.is_active } });
      toast(`${e.first_name} is now ${e.is_active ? "inactive" : "active"}`, "ok");
      done();
    } catch (err) { toast(err.message, "bad"); }
  }

  function employeeForm(e, done) {
    const edit = !!e;
    const root = openModal({
      title: edit ? "Edit employee" : "Add employee",
      body: `<div class="form2">
        <div class="field"><label>Employee ID</label><input class="input" id="f-id" inputmode="numeric" value="${esc(e?.employee_id ?? "")}" ${edit ? "disabled" : ""}></div>
        <div class="field"><label>WhatsApp number</label><input class="input" id="f-phone" placeholder="919876543210" value="${esc(e?.phone_number ?? "")}"></div>
        <div class="field"><label>First name</label><input class="input" id="f-first" value="${esc(e?.first_name ?? "")}"></div>
        <div class="field"><label>Last name</label><input class="input" id="f-last" value="${esc(e?.last_name ?? "")}"></div></div>
        <div class="field"><label>Work email</label><input class="input" id="f-email" type="email" value="${esc(e?.email ?? "")}"></div>
        <label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="f-active" ${e?.is_active ?? true ? "checked" : ""}> Active (allowed to use the assistant)</label>
        <p class="muted small" style="margin:0">The number is digits only, with the country code and no “+”. It must match the WhatsApp number the employee writes from.</p>
        <div class="notice bad hidden" id="f-error"></div>`,
      footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" id="f-save">Save</button>',
    });
    $("#f-save", root).addEventListener("click", async () => {
      const body = {
        first_name: $("#f-first").value, last_name: $("#f-last").value, email: $("#f-email").value,
        phone_number: $("#f-phone").value, is_active: $("#f-active").checked,
      };
      try {
        if (edit) await api(`/employees/${e.employee_id}`, { method: "PATCH", body });
        else await api("/employees", { method: "POST", body: { ...body, employee_id: $("#f-id").value } });
        closeModal();
        toast(edit ? "Employee updated" : "Employee added", "ok");
        done();
      } catch (err) { const box = $("#f-error"); box.textContent = err.message; box.classList.remove("hidden"); }
    });
  }

  function removeEmployee(e, done) {
    const root = openModal({
      title: `Remove ${e.first_name} ${e.last_name}?`,
      body: `<div class="notice warn">This permanently deletes their <b>chat history, saved drafts and Microsoft connection</b>. Audit records stay, without the name. It cannot be undone.</div>
        <p class="muted" style="margin:0">${e.is_active ? "To stop them using the assistant without deleting anything, deactivate them instead." : "They are already inactive."}</p>
        <div class="notice bad hidden" id="r-error"></div>`,
      footer: `<button class="btn" data-close>Cancel</button>${e.is_active ? '<button class="btn" id="r-deact">Deactivate instead</button>' : ""}<button class="btn danger" id="r-go">Remove permanently</button>`,
    });
    $("#r-deact", root)?.addEventListener("click", () => { closeModal(); toggle(e, done); });
    $("#r-go", root).addEventListener("click", async () => {
      try { await api(`/employees/${e.employee_id}`, { method: "DELETE" }); closeModal(); toast(`${e.first_name} was removed`, "ok"); done(); }
      catch (err) { const box = $("#r-error"); box.textContent = err.message; box.classList.remove("hidden"); }
    });
  }

  function importDialog(done) {
    let csv = null, existing = "skip";
    const root = openModal({
      wide: true,
      title: "Import employees from CSV",
      body: `<div class="notice ok">First row = column names. Required: <b>employee_id, first_name, last_name, email</b>. Optional: <b>phone_number, is_active</b>.
          <a href="/admin/api/employees/template.csv" download>Download a template</a></div>
        <div class="drop" id="drop"><div><b>Choose a CSV file</b> or drop it here</div><div class="muted small" id="file-name">Up to 5,000 rows · UTF-8</div>
          <input type="file" id="file" accept=".csv,text/csv" hidden></div>
        <div class="field"><label>If an employee ID is already in the system</label>
          <select class="input" id="existing"><option value="skip">Skip it (keep what is there)</option><option value="update">Update it with the file’s details</option></select></div>
        <div id="preview"></div>`,
      footer: '<button class="btn" data-close>Cancel</button><button class="btn primary" id="go" disabled>Import</button>',
    });
    const drop = $("#drop", root), file = $("#file", root), go = $("#go", root);
    const preview = async () => {
      if (csv == null) return;
      go.disabled = true;
      $("#preview", root).innerHTML = '<div class="empty">Checking…</div>';
      try {
        const r = await api(`/employees/import?dry_run=true&existing=${existing}`, { method: "POST", body: csv });
        $("#preview", root).innerHTML = `<div class="sum">
          <div><b>${nf(r.created)}</b><span>New</span></div><div><b>${nf(r.updated)}</b><span>Updated</span></div>
          <div><b>${nf(r.skipped_existing)}</b><span>Already there</span></div><div><b style="color:${r.error_count ? "var(--bad)" : "inherit"}">${nf(r.error_count)}</b><span>Rows with problems</span></div></div>
          ${r.errors.length ? `<div class="errlist">${r.errors.map((x) => `<div><b>Line ${x.line}</b><span>${esc(x.message)}</span></div>`).join("")}</div>
            <div class="muted small">Rows with problems are skipped; the rest are imported.${r.error_count > r.errors.length ? " Only the first 100 problems are listed." : ""}</div>` : ""}`;
        const n = r.created + r.updated;
        go.disabled = n === 0;
        go.textContent = n ? `Import ${nf(n)} employee${n === 1 ? "" : "s"}` : "Nothing to import";
      } catch (err) {
        $("#preview", root).innerHTML = `<div class="notice bad">${esc(err.message)}</div>`;
      }
    };
    const take = async (f) => { if (!f) return; $("#file-name", root).textContent = f.name; csv = await f.text(); preview(); };
    drop.addEventListener("click", () => file.click());
    file.addEventListener("change", () => take(file.files[0]));
    ["dragover", "dragenter"].forEach((n) => drop.addEventListener(n, (e) => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach((n) => drop.addEventListener(n, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
    drop.addEventListener("drop", (e) => take(e.dataTransfer.files[0]));
    $("#existing", root).addEventListener("change", (e) => { existing = e.target.value; preview(); });
    go.addEventListener("click", async () => {
      go.disabled = true;
      try {
        const r = await api(`/employees/import?dry_run=false&existing=${existing}`, { method: "POST", body: csv });
        closeModal();
        toast(`Imported ${r.created} new, ${r.updated} updated${r.error_count ? `, ${r.error_count} skipped` : ""}`, "ok");
        done();
      } catch (err) { $("#preview", root).innerHTML = `<div class="notice bad">${esc(err.message)}</div>`; }
    });
  }

  // ----- activity
  async function activityPage(view, cur) {
    const f = { status: "", type: "", limit: 100 };
    const draw = async () => {
      const qs = new URLSearchParams({ limit: f.limit, ...(f.status && { status: f.status }), ...(f.type && { type: f.type }) });
      const d = await api("/events?" + qs);
      view.innerHTML = `<div class="card">
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px">
          <select class="input" id="f-status" style="max-width:170px"><option value="">All results</option><option value="failure" ${f.status === "failure" ? "selected" : ""}>Failures only</option><option value="success" ${f.status === "success" ? "selected" : ""}>Successes only</option></select>
          <select class="input" id="f-type" style="max-width:260px"><option value="">All event types</option>${d.types.map((t) => `<option ${t === f.type ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>
          <select class="input" id="f-limit" style="max-width:130px">${[50, 100, 250, 500].map((n) => `<option ${n === f.limit ? "selected" : ""}>${n}</option>`).join("")}</select>
        </div>${eventsTable(d.items)}</div>`;
      $("#f-status").onchange = (e) => { f.status = e.target.value; draw(); };
      $("#f-type").onchange = (e) => { f.type = e.target.value; draw(); };
      $("#f-limit").onchange = (e) => { f.limit = +e.target.value; draw(); };
    };
    await draw();
    cur.reload = draw;
  }

  // ----- architecture
  async function architecturePage(view) {
    view.innerHTML = '<iframe class="arch" src="/admin/assets/architecture.html" title="Application architecture"></iframe>';
  }

  // ---------------------------------------------------------------- boot & login
  function showLogin() {
    clearInterval(current.timer);
    $("#app").classList.add("hidden");
    $("#login").classList.remove("hidden");
    $("#u").focus();
  }
  async function boot() {
    const me = await api("/me");
    $("#login").classList.add("hidden");
    $("#app").classList.remove("hidden");
    $("#who").textContent = me.user;
    $("#env").textContent = me.environment;
    $("#nav").innerHTML = Object.entries(PAGES).map(([k, p]) => `<a href="#${k}" data-page="${k}">${p.icon}${esc(p.label)}</a>`).join("");
    go();
  }
  $("#login-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const box = $("#login-error");
    box.classList.add("hidden");
    try {
      await api("/login", { method: "POST", body: { username: $("#u").value, password: $("#p").value } });
      $("#p").value = "";
      await boot();
    } catch (err) { box.textContent = err.message; box.classList.remove("hidden"); }
  });
  $("#logout").addEventListener("click", async () => { try { await api("/logout", { method: "POST" }); } finally { showLogin(); } });
  $("#refresh").addEventListener("click", go);
  window.addEventListener("hashchange", () => { if (!$("#app").classList.contains("hidden")) go(); });
  boot().catch(() => showLogin());
})();
