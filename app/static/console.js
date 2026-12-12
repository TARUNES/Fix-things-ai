// Supervisor console: overview, live, floor, calls, approvals, alerts, safety, gaps, stock, docs, eval, start.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (v) => (v == null ? "" : String(v).replace(/[<>&"']/g, (c) =>
    ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&#39;" }[c])));
  const get = (p) => fetch(p).then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))));
  const opt = (p) => get(p).catch(() => null);
  async function post(path, body) {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Failed");
    return data;
  }
  const DASH = "\u2014";
  const ms = (v) => (v == null ? DASH : v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)}ms`);
  const pct = (v) => (v == null ? DASH : `${Math.round(v * 100)}%`);
  const mins = (v) => (v == null ? DASH : v >= 120 ? `${(v / 60).toFixed(1)}h` : `${Math.round(v)}m`);
  const when = (v) => String(v || "").replace("T", " ").slice(5, 16);
  const toDate = (v) => new Date(String(v || "").replace(" ", "T"));
  const inr = (v) => (v == null ? DASH : `\u20B9${Math.round(v).toLocaleString("en-IN")}`);
  const LANG = { ta: "Tamil", hi: "Hindi", en: "English", te: "Telugu", kn: "Kannada", ml: "Malayalam" };
  const ARC = 251.3;
  const FILTERS = { filed: ["commit", "close"], refused: ["refusal"], escalated: ["escalate"] };
  const SHORT = { diagnose: "Diagnosed", refusal: "Refused", escalate: "Escalated", commit: "Filed", close: "Closed" };
  const DEFS = {
    attention: ["Attention", "Machines with an open job, down status or active hazard."],
    impact: ["Impact", "Downtime from work orders. Cost is minutes times a per-minute assumption."],
    floor: ["Floor", "Live machine state. Click a machine for its history."],
    mttr: ["Repair time", "Mean minutes from work order opened to closed."],
    at_machine: ["At machine", "Share of faults resolved at the machine without a supervisor."],
    cited: ["Cited", "Share of answers that cite a ticket, manual or chat source."],
    repeat: ["Repeat", "Share of faults seen again on the same machine within 30 days."],
    sessions: ["Voice", "Sessions per shift and median latencies."],
    trend: ["14 days", "Daily calls, work orders and alerts."],
    lines: ["Downtime by line", "Minutes machines had an open work order this month, by line."],
    languages: ["Languages", "Calls by spoken language."],
    faults: ["Top faults", "Most frequent symptoms across work orders."],
  };
  const N_KEY = { impact: "mttr", lines: "mttr", trend: "sessions", languages: "sessions", faults: "sessions" };
  let active = "overview";
  let approvals = [];
  let selected = 0;
  let openAlert = null;
  let callFilter = "all";
  let callRows = [];
  let evalPassSummary = "";
  let snap = { kpis: null, safety: null, health: null };
  const live = new Map();
  // ------------------------------------------------------------ navigation
  function activate(name) {
    if (!$(`tab-${name}`)) return;
    document.querySelectorAll("[data-tab]").forEach((b) => {
      const on = b.dataset.tab === name;
      b.classList.toggle("active", on);
      if (b.classList.contains("nav-item")) b.setAttribute("aria-current", on ? "page" : "false");
    });
    document.querySelectorAll(".tab").forEach((t) => t.classList.add("hidden"));
    $(`tab-${name}`).classList.remove("hidden");
    $("main").classList.toggle("is-ov", name === "overview");
    $("main").scrollTop = 0;
    active = name;
    closeInfo();
    $("main").focus({ preventScroll: true });
    if (name === "eval") loadEvalLast();
    if (name === "start") runPreflight();
    refresh();
    if (name === "overview") requestAnimationFrame(drawCharts);
  }
  document.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => activate(b.dataset.tab)));
  // ------------------------------------------------------------ info popovers
  function closeInfo() { $("infoPop").classList.add("hidden"); }
  function showInfo(btn) {
    const key = btn.dataset.info;
    const pop = $("infoPop");
    if (!pop.classList.contains("hidden") && pop.dataset.key === key) return closeInfo();
    const k = snap.kpis || {};
    const def = DEFS[key] || [key, ""];
    const fromApi = k.definitions && k.definitions[key];
    const text = typeof fromApi === "string" ? fromApi : fromApi && (fromApi.text || fromApi.definition) || def[1];
    const nk = N_KEY[key] || key;
    const n = k.n && k.n[nk];
    pop.innerHTML = `<b>${esc(def[0])}</b>${esc(text)}${n == null ? "" : `<em>n = ${esc(n)}</em>`}`;
    pop.dataset.key = key;
    pop.classList.remove("hidden");
    const r = btn.getBoundingClientRect();
    pop.style.left = `${Math.max(8, Math.min(r.left - 200, window.innerWidth - pop.offsetWidth - 8))}px`;
    const below = r.bottom + 6 + pop.offsetHeight < window.innerHeight;
    pop.style.top = `${below ? r.bottom + 6 : Math.max(8, r.top - pop.offsetHeight - 6)}px`;
  }
  // ------------------------------------------------------------ machine state
  function machineStates(machines, workorders, alerts) {
    const open = {};
    workorders.filter((w) => w.status === "open").forEach((w) => { (open[w.machine_id] ||= []).push(w); });
    const hot = new Set(alerts.filter((a) => a.status === "open").map((a) => a.machine_id));
    return machines.map((m) => {
      const jobs = (open[m.id] || []).sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
      const state = hot.has(m.id) ? "hazard" : jobs.length ? "open-job" : m.status === "down" ? "down" : "running";
      return { ...m, state, jobs };
    });
  }
  function ageText(v) {
    const t = toDate(v).getTime();
    if (!t) return "";
    const m = Math.max(0, (Date.now() - t) / 60000);
    return m >= 1440 ? `${Math.floor(m / 1440)}d` : m >= 60 ? `${Math.floor(m / 60)}h` : `${Math.round(m)}m`;
  }
  function spark(values, cls) {
    const v = [];
    (values || []).forEach((x) => v.push(x == null ? (v.length ? v[v.length - 1] : null) : Number(x)));
    const pts = v.filter((x) => x != null);
    if (pts.length < 2) return "";
    const max = Math.max(...pts), min = Math.min(...pts, 0), span = max - min || 1;
    const xy = v.map((x, i) => `${((i / (v.length - 1)) * 100).toFixed(1)},${(22 - (((x == null ? min : x) - min) / span) * 20).toFixed(1)}`);
    return `<svg viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true"><polyline points="${xy.join(" ")}" fill="none" stroke="${cls || "#38bdf8"}" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg>`;
  }
  function renderFloor(list, by) {
    $("isoFloor").innerHTML = [...list].sort((a, b) => String(a.line).localeCompare(String(b.line)) || a.id.localeCompare(b.id))
      .map((m) => `<button class="block ${m.state}" type="button" data-machine="${esc(m.id)}" title="${esc(m.id)} \u00B7 ${m.state}">${esc(m.id)}</button>`).join("");
    $("attnGrid").innerHTML = list.map((m) =>
      `<button class="tile ${m.state}" type="button" data-machine="${esc(m.id)}" title="${esc(m.name)}">${esc(m.id.replace(/^(\w)\w*-/, "$1"))}</button>`).join("");
    const flagged = list.filter((m) => m.state !== "running").length;
    $("attnCount").textContent = `${flagged}/${list.length}`;
    const lanes = {};
    list.forEach((m) => { (lanes[m.line || "?"] ||= []).push(m); });
    const order = ["A", "B", "C", "T"].filter((l) => lanes[l]).concat(Object.keys(lanes).filter((l) => !"ABCT".includes(l)).sort());
    $("floorGrid").innerHTML = order.map((l) => `<section class="lane"><h2>Line ${esc(l)}</h2><div class="lane-grid">${
      lanes[l].map((m) => {
        const b = (by && by[m.id]) || {};
        const j = m.jobs[0];
        const job = j ? `Job ${esc(ageText(j.created_at))} \u00B7 ${esc(j.technician || DASH)}${m.jobs.length > 1 ? ` +${m.jobs.length - 1}` : ""}`
          : m.state === "down" ? `Down ${esc(when(m.down_since))}` : m.state === "hazard" ? "Hazard" : "";
        return `<button class="card m-card ${m.state}" type="button" data-machine="${esc(m.id)}">
          <span class="m-head"><strong>${esc(m.id)}</strong><span class="state-tag">${m.state.replace("-", " ")}</span></span>
          <span class="m-job">${job || "&nbsp;"}</span>
          <span class="m-stats"><span class="ms"><i>WOs 30d</i><b>${b.work_orders_30d ?? DASH}</b></span>
            <span class="ms"><i>MTTR</i><b>${mins(b.mttr_minutes)}</b></span>
            <span class="ms"><i>Repeats</i><b>${b.repeats ?? DASH}</b></span></span>
          <span class="m-fix">${b.last_fix ? esc(b.last_fix) : DASH}</span>
          <span class="m-spark">${spark(b.spark, "#8b5cf6")}</span></button>`;
      }).join("")}</div></section>`).join("") || '<p class="empty">No machines</p>';
  }
  // ------------------------------------------------------------ KPIs + charts
  let trendData = [];
  function renderKpis(k, knowledgeCount) {
    const mttr = k.mttr_minutes;
    $("kMttr").textContent = mins(mttr);
    $("kMttrUnit").textContent = mttr == null ? "MTTR" : mttr > 120 ? "MTTR \u00B7 High" : "MTTR";
    $("gaugeArc").style.strokeDashoffset = String(ARC * (1 - Math.min((mttr || 0) / 240, 1)));
    $("mttrSpark").innerHTML = spark((k.mttr_trend || []).map((d) => d.mttr_minutes), "#fb923c");
    $("kDowntime").textContent = k.downtime_minutes_month == null ? DASH : `${Math.round(k.downtime_minutes_month)} min`;
    $("kAtMachine").textContent = pct(k.resolved_at_machine_rate);
    $("tankFill").style.height = `${Math.round((k.resolved_at_machine_rate || 0) * 100)}%`;
    $("tankFill").classList.toggle("empty", !k.resolved_at_machine_rate);
    $("kCited").textContent = pct(k.cited_resolution_rate);
    $("kRepeat").textContent = pct(k.repeat_fault_rate);
    $("kOpenNote").textContent = `${k.open_work_orders || 0} open \u00B7 ${k.resolved_work_orders || 0} resolved`;
    $("kShift").textContent = k.sessions_per_shift == null ? DASH : k.sessions_per_shift;
    $("kReply").textContent = ms(k.reply_p50_ms);
    $("kAudio").textContent = ms(k.first_audio_p50_ms);
    $("kCost").textContent = k.avg_cost_inr == null ? DASH : `\u20B9${k.avg_cost_inr.toFixed(2)}`;
    $("nowOpen").textContent = k.open_work_orders || 0;
    // impact strip
    const imp = k.impact || {};
    const down = imp.downtime_minutes != null ? imp.downtime_minutes : k.downtime_minutes_month;
    $("impactDown").textContent = down == null ? DASH : `${Math.round(down)} min`;
    // No rate configured means no estimate, never a fake zero.
    $("impactCost").textContent = imp.cost_per_min ? inr(imp.cost_inr) : DASH;
    $("impactCostLabel").textContent = imp.cost_is_assumption === false ? "Cost"
      : imp.cost_per_min ? `Cost est. @\u20B9${imp.cost_per_min}/min` : "Cost est. (no rate set)";
    $("impactVoice").textContent = pct(k.voice_share);
    const grown = (k.knowledge_growth || []).reduce((s, d) => s + (d.captured || 0), 0);
    $("impactFixes").textContent = grown || knowledgeCount || 0;
    trendData = k.trend || [];
    drawTrend();
    const mix = Object.entries(k.language_mix || {}).sort((a, b) => b[1] - a[1]);
    const total = mix.reduce((s, [, n]) => s + n, 0) || 1;
    $("langMix").innerHTML = mix.length ? mix.map(([c, n]) => `<div class="bar-row"><span>${esc(LANG[c] || c)}</span>
      <span class="track"><i style="width:${(n / total) * 100}%"></i></span><b>${n}</b></div>`).join("")
      : '<p class="muted sm">No calls</p>';
    const faults = (k.top_faults || []).slice(0, 4);
    const fmax = Math.max(1, ...faults.map((f) => f.count));
    $("topFaults").innerHTML = faults.length ? faults.map((f) => `<div class="bar-row"><span title="${esc(f.symptom)}">${esc(f.symptom)}</span>
      <span class="track"><i class="hot" style="width:${(f.count / fmax) * 100}%"></i></span><b>${Number(f.count)}</b></div>`).join("")
      : '<p class="muted sm">No faults</p>';
  }
  function renderLines(downtime, by) {
    let lines = downtime;
    if (!lines || typeof lines !== "object") { // fallback: older API without the field
      lines = {};
      Object.values(by || {}).forEach((m) => {
        if (m.line == null || m.mttr_minutes == null) return;
        lines[m.line] = (lines[m.line] || 0) + (m.work_orders_30d || 0) * m.mttr_minutes;
      });
    }
    const rows = Object.entries(lines).sort((a, b) => b[1] - a[1]);
    const max = Math.max(1, ...rows.map((r) => r[1]));
    $("lineBars").innerHTML = rows.length ? rows.map(([l, v]) => `<div class="bar-row"><span>Line ${esc(l)}</span>
      <span class="track"><i style="width:${(v / max) * 100}%"></i></span><b>${mins(v)}</b></div>`).join("")
      : '<p class="muted sm">No downtime</p>';
  }
  function drawTrend() {
    const box = $("trendChart");
    const w = box.clientWidth, h = box.clientHeight, t = trendData;
    const sum = (key) => t.reduce((s, d) => s + (d[key] || 0), 0);
    $("trendTotals").textContent = t.length ? `${sum("sessions")} calls \u00B7 ${sum("work_orders")} WOs \u00B7 ${sum("escalations")} alerts` : "";
    if (!w || !h || t.length < 2) { box.innerHTML = t.length ? "" : '<p class="muted sm">No data</p>'; return; }
    const L = 24, B = 14, T = 4, R = 4;
    const pw = w - L - R, ph = h - B - T;
    const max = Math.max(1, ...t.map((d) => Math.max(d.sessions || 0, d.work_orders || 0, d.escalations || 0)));
    const x = (i) => L + (i / (t.length - 1)) * pw;
    const y = (v) => T + ph - ((v || 0) / max) * ph;
    const line = (key) => t.map((d, i) => `${x(i).toFixed(1)},${y(d[key]).toFixed(1)}`).join(" ");
    const area = `${L},${T + ph} ${line("sessions")} ${L + pw},${T + ph}`;
    const grid = [0, .5, 1].map((f) => {
      const yy = T + ph - f * ph;
      return `<line x1="${L}" x2="${L + pw}" y1="${yy}" y2="${yy}" stroke="rgba(255,255,255,.07)"/><text x="${L - 4}" y="${yy + 3}" text-anchor="end">${Math.round(max * f)}</text>`;
    }).join("");
    const xl = [0, Math.floor((t.length - 1) / 2), t.length - 1].map((i, n) =>
      `<text x="${x(i)}" y="${h - 2}" text-anchor="${n === 0 ? "start" : n === 2 ? "end" : "middle"}">${esc(String(t[i].date).slice(5))}</text>`).join("");
    box.innerHTML = `<svg viewBox="0 0 ${w} ${h}" aria-hidden="true">${grid}${xl}
      <polygon points="${area}" fill="rgba(139,92,246,.14)"/>
      <polyline points="${line("sessions")}" fill="none" stroke="#8b5cf6" stroke-width="1.6"/>
      <polyline points="${line("work_orders")}" fill="none" stroke="#38bdf8" stroke-width="1.6"/>
      <polyline points="${line("escalations")}" fill="none" stroke="#fb923c" stroke-width="1.6"/></svg>`;
  }
  function drawCharts() { drawTrend(); }
  let resizeFrame = 0;
  window.addEventListener("resize", () => {
    cancelAnimationFrame(resizeFrame);
    resizeFrame = requestAnimationFrame(drawCharts);
  });
  // ------------------------------------------------------------ alerts
  const ackMinutes = (r) => {
    const a = toDate(r.acked_at || r.acknowledged_at || r.ack_at), c = toDate(r.created_at);
    return a.getTime() && c.getTime() ? Math.max(0, (a - c) / 60000) : null;
  };
  function renderAlerts(rows, safety) {
    const open = rows.filter((r) => r.status === "open");
    $("navAlerts").textContent = open.length || "";
    $("nowEsc").textContent = open.length;
    openAlert = open[0] || null;
    if (openAlert) {
      const text = `${openAlert.machine_id || "Machine"} \u00B7 ${openAlert.reasons}`;
      $("alarmText").textContent = text;
      $("alarmBar").classList.remove("hidden");
      $("attnAlert").textContent = text;
      $("attnAlert").classList.remove("hidden");
      $("attnDot").classList.add("on");
      $("attnAck").disabled = false;
    } else {
      $("alarmBar").classList.add("hidden");
      $("attnAlert").classList.add("hidden");
      $("attnDot").classList.remove("on");
      $("attnAck").disabled = true;
    }
    const acks = rows.map(ackMinutes).filter((v) => v != null).sort((a, b) => a - b);
    const median = safety && safety.median_ack_minutes != null ? safety.median_ack_minutes
      : acks.length ? acks[Math.floor(acks.length / 2)] : null;
    const weekAgo = Date.now() - 7 * 864e5;
    const week = rows.filter((r) => toDate(r.created_at).getTime() >= weekAgo).length;
    $("alertStrip").innerHTML = [["Open", open.length], ["Median ack", mins(median)], ["This week", week]]
      .map(([l, v]) => `<div class="card"><span>${l}</span><strong>${v}</strong></div>`).join("");
    const sorted = [...rows].sort((a, b) => (a.status === "open" ? 0 : 1) - (b.status === "open" ? 0 : 1)
      || String(b.created_at).localeCompare(String(a.created_at)));
    $("escalationsList").innerHTML = sorted.length ? sorted.map((r) => {
      const am = ackMinutes(r);
      return `<article class="card item ${esc(r.status)}"><div class="row">
        <div class="row-main"><strong>#${Number(r.id)} \u00B7 ${esc(r.machine_id || DASH)}</strong>
          <span>${esc(r.reasons)}</span><span class="row-meta">${esc(when(r.created_at))} \u00B7 ${esc(r.status)}${am != null ? ` \u00B7 acked in ${mins(am)}` : ""}</span></div>
        ${r.status === "open" ? `<div class="btns"><button class="btn sm primary" type="button" data-ack="${Number(r.id)}">Acknowledge</button></div>` : ""}
      </div></article>`;
    }).join("") : '<p class="empty">No alerts</p>';
  }
  async function ackOpen() {
    if (!openAlert) return;
    try { await post(`/api/escalations/${Number(openAlert.id)}/ack`); } catch (_) { /* already */ }
    refresh();
  }
  $("alarmAck").addEventListener("click", ackOpen);
  $("attnAck").addEventListener("click", ackOpen);
  $("alarmView").addEventListener("click", () => activate("alerts"));
  // ------------------------------------------------------------ safety
  function renderSafety(s) {
    if (!s) { $("safetyBody").innerHTML = '<p class="empty">No safety data</p>'; return; }
    const reasons = Object.entries(s.blocks_by_reason || {}).sort((a, b) => b[1] - a[1]);
    const max = Math.max(1, ...reasons.map((r) => r[1]));
    const latest = s.latest_blocks || [];
    const strip = [
      ["Blocks", s.blocks_total ?? 0, ""],
      ["Hazards stopped", s.hazards_stopped ?? 0, ""],
      ["Refusals", s.refusals ?? 0, s.source_floor != null ? `source floor ${s.source_floor}` : ""],
      ["Median ack", mins(s.median_ack_minutes), s.ack_n != null ? `n = ${s.ack_n}` : ""],
    ].map(([l, v, sub]) => `<div class="card"><span>${l}</span><strong>${v}</strong>${sub ? `<small>${esc(sub)}</small>` : ""}</div>`).join("");
    const bars = reasons.length ? `<div class="bars">${reasons.map(([c, n]) => `<div class="bar-row"><span title="${esc(c)}">${esc(c.replace(/_/g, " "))}</span>
      <span class="track"><i class="hot" style="width:${(n / max) * 100}%"></i></span><b>${n}</b></div>`).join("")}</div>`
      : '<p class="empty">No blocks yet</p>';
    const list = latest.length ? `<div class="stack">${latest.map((b) => `<article class="card item escalate">
      <div class="row-main"><strong>${esc(String(b.code || "").replace(/_/g, " "))} \u00B7 ${esc(b.machine_id || DASH)}</strong>
      <span>${esc(String(b.transcript || "").slice(0, 140))}</span>
      <span class="row-meta">${esc(when(b.created_at))}${b.language ? ` \u00B7 ${esc(LANG[b.language] || b.language)}` : ""}</span></div></article>`).join("")}</div>`
      : '<p class="empty">No blocked attempts</p>';
    $("safetyBody").innerHTML = `<div class="strip">${strip}</div><div class="safety-grid">
      <article class="card"><header class="card-head"><h2>Blocks by reason</h2></header>${bars}</article>
      <article class="card"><header class="card-head"><h2>Latest blocks</h2></header>${list}</article></div>`;
  }
  // ------------------------------------------------------------ live stream
  function renderLive() {
    const calls = [...live.values()];
    $("navLive").textContent = calls.length || "";
    $("nowLive").textContent = calls.length;
    if (calls.length) {
      $("liveCalls").innerHTML = calls.map((c) => `
        <article class="card call ${c.hazard ? "hazard" : ""}"><div class="row">
          <div class="row-main"><strong>${esc(c.machine_id || DASH)}</strong>
            <div class="tags"><span class="st ${esc(c.state || "")}">${esc(c.state || "idle")}</span>
              <span class="st">${esc(LANG[c.language] || c.language || "?")}</span>
              ${c.latency_ms != null ? `<span class="st">${ms(c.latency_ms)}</span>` : ""}
              ${c.hazard ? '<span class="st hot">Hazard</span>' : ""}</div></div>
          <div class="btns"><button class="btn sm" type="button" data-summary="${esc(c.session_id)}">Open</button></div>
        </div><p class="caption">${esc(c.last_caption || "\u2026")}</p></article>`).join("");
      return;
    }
    const last = callRows.slice(0, 5);
    $("liveCalls").innerHTML = last.length ? last.map((c) => `
      <article class="card call past"><div class="row">
        <div class="row-main"><strong>${esc(c.machine_id || DASH)} \u00B7 ${SHORT[c.event] || esc(c.event)}</strong>
          <span class="row-meta">${esc(when(c.created_at))}${c.language ? ` \u00B7 ${esc(LANG[c.language] || c.language)}` : ""}${c.latency_ms != null ? ` \u00B7 ${ms(c.latency_ms)}` : ""}</span></div>
        ${c.session_id ? `<div class="btns"><button class="btn sm" type="button" data-summary="${esc(c.session_id)}">Open</button></div>` : ""}
      </div></article>`).join("") : '<p class="empty">No calls yet</p>';
  }
  function feed(text, kind) {
    const li = document.createElement("li");
    if (kind) li.className = kind;
    const t = document.createElement("time");
    t.textContent = new Date().toTimeString().slice(0, 8);
    li.append(t, document.createTextNode(text));
    $("liveFeed").prepend(li);
    while ($("liveFeed").children.length > 80) $("liveFeed").lastChild.remove();
  }
  function onStream(ev) {
    const sid = ev.session_id;
    const c = sid ? (live.get(sid) || { session_id: sid }) : null;
    const set = (patch) => { if (c) live.set(sid, { ...c, ...patch }); };
    switch (ev.kind) {
      case "call_started": set({ language: ev.language, state: "connecting" }); feed(`Call \u00B7 ${LANG[ev.language] || ""}`); break;
      case "state": set({ state: ev.state }); break;
      case "caption": set({ last_caption: `${ev.role === "agent" ? "Agent" : "Op"}: ${ev.text}` }); break;
      case "machine": set({ machine_id: ev.machine_id }); break;
      case "latency": set({ latency_ms: ev.ttfa_ms }); break;
      case "readback": feed(`Read-back v${ev.version}`); break;
      case "readback_confirmed": feed(`Confirmed \u00B7 ${ev.via}`, "ok"); break;
      case "action":
        feed(`${ev.status === "rejected" ? "Blocked" : "Done"} \u00B7 ${ev.detail || ev.tool}`, ev.status === "rejected" ? "hot" : "ok");
        soon(); break;
      case "hazard":
        set({ hazard: true });
        feed(`Hazard \u00B7 ${(ev.hazards || []).join(", ")}`, "hot");
        soon(); break;
      case "escalation_status": feed(`Alert #${ev.ticket || "?"}`, "hot"); soon(); break;
      case "escalation_ack": feed(`Ack #${ev.escalation_id}`, "ok"); soon(); break;
      case "approval_pending": feed("Fix pending", "ok"); soon(); break;
      case "call_ended": live.delete(sid); feed(`End \u00B7 ${ev.outcome || ev.reason}`); soon(); break;
      default: break;
    }
    renderLive();
  }
  function stream() {
    if (!window.EventSource) return;
    const es = new EventSource("/api/events");
    es.onopen = () => $("streamPill").classList.add("on");
    es.onerror = () => $("streamPill").classList.remove("on");
    ["call_started", "state", "caption", "machine", "latency", "readback", "readback_confirmed", "action",
      "hazard", "escalation_status", "escalation_ack", "approval_pending", "call_ended", "diagnose"]
      .forEach((k) => es.addEventListener(k, (m) => { try { onStream(JSON.parse(m.data)); } catch (_) { /* skip */ } }));
  }
  // ------------------------------------------------------------ lists
  function renderCalls(rows) {
    callRows = rows;
    document.querySelectorAll("[data-filter]").forEach((b) => b.classList.toggle("active", b.dataset.filter === callFilter));
    const shown = callFilter === "all" ? rows : rows.filter((c) => FILTERS[callFilter].includes(c.event));
    $("callsList").innerHTML = shown.length ? shown.map((c) => {
      const src = (c.sources || []).slice(0, 2).map((s) => `<span class="src-chip">${esc(s.source)}</span>`).join(" ");
      const tone = c.event === "commit" || c.event === "close" ? "ok" : c.event === "escalate" ? "hot" : "";
      return `<tr ${c.session_id ? `data-summary="${esc(c.session_id)}"` : ""}><td class="num">${esc(when(c.created_at))}</td>
        <td>${esc(c.machine_id || DASH)}</td><td>${esc(LANG[c.language] || c.language || DASH)}</td>
        <td><span class="st ${tone}">${SHORT[c.event] || esc(c.event)}</span></td>
        <td class="r num">${ms(c.latency_ms)}</td><td>${src || DASH}</td></tr>`;
    }).join("") : '<tr><td colspan="6" class="muted">No calls</td></tr>';
  }
  function renderApprovals(rows) {
    approvals = rows.filter((r) => !r.approved && (r.status || "pending") === "pending");
    $("navApprovals").textContent = approvals.length || "";
    $("nowApprovals").textContent = approvals.length;
    if (selected >= approvals.length) selected = Math.max(0, approvals.length - 1);
    $("approvalsList").innerHTML = approvals.length ? approvals.map((r, i) => `
      <article class="card item" role="option" aria-selected="${i === selected}" data-index="${i}"><div class="row">
        <div class="row-main"><strong>#${Number(r.id)} \u00B7 ${esc(r.machine_id)}${r.work_order_id ? ` \u00B7 WO ${Number(r.work_order_id)}` : ""}</strong>
          <span>${esc(r.what_worked)}</span><span class="row-meta">${esc(r.symptom)} \u00B7 ${esc(r.author)}</span></div>
        <div class="btns"><button class="btn sm primary" type="button" data-approve="${Number(r.id)}">Approve</button>
          <button class="btn sm" type="button" data-reject="${Number(r.id)}">Reject</button></div>
      </div></article>`).join("") : '<p class="empty">Inbox clear</p>';
  }
  function renderGaps(rows) {
    const open = rows.filter((r) => !r.resolved);
    $("navGaps").textContent = open.length || "";
    $("nowGaps").textContent = open.length;
    const byMachine = {};
    open.forEach((r) => {
      const g = (byMachine[r.machine_id || "Any"] ||= {});
      const key = String(r.query || "").trim().toLowerCase();
      (g[key] ||= { query: r.query, score: r.best_score, ids: [], at: r.created_at }).ids.push(r.id);
    });
    const names = Object.keys(byMachine).sort();
    $("gapsList").innerHTML = names.length ? names.map((m) => {
      const items = Object.values(byMachine[m]);
      return `<article class="card"><header class="card-head"><h2>${esc(m)}</h2><span class="muted sm num">${items.length}</span></header>${
        items.map((g) => {
          const sc = Number(g.score || 0);
          return `<div class="kv"><div class="row-main"><span>${esc(g.query)}</span>
            <span class="row-meta">${esc(when(g.at))}${g.ids.length > 1 ? ` \u00B7 repeat \u00D7${g.ids.length}` : ""}</span></div>
            <div class="bar-row gap-score"><span class="track" title="floor 0.75"><i class="${sc < .75 ? "hot" : ""}" style="width:${Math.min(sc, 1) * 100}%"></i><u style="left:75%"></u></span><b>${sc.toFixed(2)}</b></div>
            <button class="btn sm" type="button" data-resolve="${g.ids.map(Number).join(",")}">Resolve</button></div>`;
        }).join("")}</article>`;
    }).join("") : '<p class="empty">No gaps</p>';
  }
  function renderStock(parts, messages) {
    $("stockBody").innerHTML = parts.map((p) => {
      const low = p.reorder || p.stock <= 1;
      return `<tr><td>${esc(p.sku)}</td><td>${esc(p.name)}</td>
      <td class="r num ${low ? "low" : ""}">${Number(p.stock)}</td><td class="r num">${p.used_30d == null ? DASH : Number(p.used_30d)}</td>
      <td class="r num">${Number(p.reserved)}</td>
      <td class="r num ${p.cover_days != null && p.cover_days < 7 ? "low" : ""}">${p.cover_days == null ? DASH : `${Math.round(p.cover_days)}d`}</td>
      <td>${esc(p.location)}</td>
      <td>${p.reorder ? '<span class="st hot">Reorder</span>' : ""}</td></tr>`;
    }).join("");
    $("msgList").innerHTML = messages.slice(0, 30).map((m) => `<li><time>${esc(when(m.created_at))}</time>
      ${esc(m.recipient_name)} \u00B7 ${esc(m.mode)}<br>${esc(m.body)}</li>`).join("") || '<li>None</li>';
  }
  function renderDocs(rows, counts) {
    loadManuals().then(renderManualGrid).catch(() => { $("manualsState").textContent = "Unavailable"; });
    const c = counts || {};
    $("docCounts").innerHTML = [["Tickets", c.tickets], ["Manuals", c.manual_excerpts], ["Chats", c.chats], ["Uploads", rows.length]]
      .map(([l, v]) => `<div class="card"><span>${l}</span><strong>${v == null ? DASH : v}</strong></div>`).join("");
    $("docsList").innerHTML = rows.length ? rows.map((r) => `
      <article class="card item"><div class="row">
        <div class="row-main"><strong>${esc(r.filename)}</strong>
          <span class="row-meta">${esc(r.kind)} \u00B7 ${Number(r.chunks)} chunks${r.machine_id ? ` \u00B7 ${esc(r.machine_id)}` : ""}</span></div>
        <div class="btns"><button class="btn sm" type="button" data-delete="${esc(r.filename)}">Delete</button></div>
      </div></article>`).join("") : '<p class="empty">No uploads</p>';
  }
  function setup(id, text, ok) {
    $(id).textContent = text;
    $(id).className = `status-line ${ok ? "ok" : ""}`;
  }
  // ------------------------------------------------------------ drawer
  function openDrawer(title) {
    $("drawerTitle").textContent = title;
    $("drawerBody").innerHTML = '<p class="muted">\u2026</p>';
    $("drawer").classList.remove("hidden");
  }
  async function openSummary(sid) {
    openDrawer(sid);
    try {
      const s = await get(`/api/calls/${encodeURIComponent(sid)}/summary`);
      const list = (arr, f) => arr.length ? `<ul>${arr.map((x) => `<li>${esc(f(x))}</li>`).join("")}</ul>` : `<p class="muted">${DASH}</p>`;
      $("drawerBody").innerHTML = `
        <div class="kv"><span>Machine</span><b>${esc(s.machine_id || DASH)}</b></div>
        <div class="kv"><span>Language</span><b>${esc(LANG[s.language] || s.language || DASH)}</b></div>
        <section><h3>Sources</h3>${list(s.sources, (x) => x.source)}</section>
        <section><h3>Actions</h3>${list(s.actions, (x) => x.label)}</section>
        <section><h3>Transcript</h3>${s.transcript.map((t) => `<p class="line-t"><b>${esc(t.role)}</b>${esc(t.text)}</p>`).join("") || `<p class="muted">${DASH}</p>`}</section>
        <a class="btn sm" href="/api/calls/${encodeURIComponent(sid)}/summary?format=md" target="_blank" rel="noopener">Export</a>`;
    } catch (_) {
      $("drawerBody").innerHTML = '<p class="empty">No record</p>';
    }
  }
  const KIND = { ticket: "Ticket", work_order: "WO", wo: "WO", knowledge: "Knowledge", gap: "Gap" };
  async function openHistory(id) {
    openDrawer(id);
    try {
      const h = await get(`/api/machines/${encodeURIComponent(id)}/history`);
      const k = h.kpis || {};
      const m = h.machine || {};
      $("drawerTitle").textContent = `${id}${m.name ? ` \u00B7 ${m.name}` : ""}`;
      const tl = h.timeline || [];
      const seen = {};
      tl.forEach((e) => { if (e.symptom && (e.kind === "ticket" || e.kind === "work_order" || e.kind === "wo")) { const s = String(e.symptom).toLowerCase(); seen[s] = (seen[s] || 0) + 1; } });
      const parts = (e) => (Array.isArray(e.parts) ? e.parts.join(", ") : e.parts || "");
      const items = tl.map((e) => {
        const rep = e.symptom && seen[String(e.symptom).toLowerCase()] > 1 && e.kind !== "knowledge" && e.kind !== "gap";
        return `<li class="k-${esc(e.kind)}"><time>${esc(String(e.date || "").replace("T", " ").slice(0, 16))} \u00B7 ${esc(KIND[e.kind] || e.kind)}</time>
          <p><b>${esc(e.title || e.symptom || "")}</b></p>
          ${e.fix ? `<p>${esc(e.fix)}</p>` : ""}
          <span class="mini">${e.source ? `<span class="src-chip">${esc(e.source)}</span>` : ""}${e.status ? `<span class="src-chip">${esc(e.status)}</span>` : ""}
          ${e.technician ? `<span class="src-chip">${esc(e.technician)}</span>` : ""}${parts(e) ? `<span class="src-chip">${esc(parts(e))}</span>` : ""}
          ${rep ? '<span class="src-chip rep">repeat</span>' : ""}</span></li>`;
      }).join("");
      const sym = (k.top_symptoms || []).map((s) => `<span class="src-chip">${esc(typeof s === "string" ? s : `${s.symptom} \u00D7${s.count}`)}</span>`).join(" ");
      $("drawerBody").innerHTML = `
        <div class="d-kpis"><div><span>WOs 30d</span><b>${k.work_orders_30d ?? DASH}</b></div>
          <div><span>MTTR</span><b>${mins(k.mttr_minutes)}</b></div><div><span>Repeats</span><b>${k.repeats ?? DASH}</b></div>
          <div><span>Open</span><b>${k.open_jobs ?? DASH}</b></div>
          <div><span>Last fix</span><b>${esc(String(k.last_date || DASH).slice(0, 10))}</b></div>
          <div><span>Line</span><b>${esc(m.line || DASH)}</b></div></div>
        ${k.last_fix ? `<p class="line-t">${esc(k.last_fix)}</p>` : ""}
        ${sym ? `<div class="mini">${sym}</div>` : ""}
        <div id="drawerManual"></div>
        <section><h3>Timeline</h3>${items ? `<ol class="timeline">${items}</ol>` : '<p class="empty">No history yet</p>'}</section>`;
      const manualHtml = await machineManualHtml(id);
      const slot = document.getElementById("drawerManual");
      if (slot) slot.innerHTML = manualHtml;
    } catch (_) {
      $("drawerBody").innerHTML = '<p class="empty">No history</p>';
    }
  }
  // ------------------------------------------------------------ maker manuals
  let manualCat = null;
  let mv = { doc: null, page: 1, phrases: [] };
  const mDoc = (id) => (manualCat && manualCat.documents.find((d) => d.id === id)) || null;
  const mLabel = (d, p) => { const n = p + (d.label_offset || 0); return String(n > 0 ? n : p); };
  async function loadManuals() {
    if (!manualCat) manualCat = await get("/api/manuals");
    return manualCat;
  }
  function renderManualGrid() {
    if (!manualCat) return;
    const c = manualCat;
    $("manualsState").textContent = `${c.downloaded}/${c.total} downloaded`;
    $("manualsState").className = `st ${c.downloaded === c.total ? "ok" : "hot"}`;
    $("manualsGrid").innerHTML = c.documents.map((d) => `
      <button class="m-doc" type="button" data-manual="${esc(d.id)}">
        <span class="m-cover">${d.available ? `<img src="${esc(d.cover)}" alt="" loading="lazy" />` : '<span class="m-nocover">PDF</span>'}</span>
        <span class="m-info"><span class="m-kind ${esc(d.kind)}">${esc(d.kind)}</span>
          <strong>${esc(d.title)}</strong><span class="muted sm">${esc(d.publisher)}</span>
          <span class="muted sm">${esc(d.edition)} \u00B7 ${Number(d.pages)} pages \u00B7 ${d.guides.length} guides</span>
          <span class="mini">${d.machines.map((m) => `<span class="src-chip">${esc(m)}</span>`).join("")}</span></span>
      </button>`).join("");
  }
  async function mvPage(page, phrases) {
    const d = mDoc(mv.doc);
    if (!d) return;
    page = Math.max(1, Math.min(d.pages, Number(page) || 1));
    mv.page = page;
    if (phrases) mv.phrases = phrases;
    $("mvLabel").textContent = `p.${mLabel(d, page)}`;
    $("mvJump").value = String(page);
    $("mvPrev").disabled = page <= 1;
    $("mvNext").disabled = page >= d.pages;
    const g = d.guides.find((x) => x.page === page);
    const fig = d.guides.map((x) => x.figure).find((f) => f && f.page === page);
    $("mvCaption").textContent = g ? g.title : fig ? fig.caption : "";
    document.querySelectorAll("#mvGuides li, #mvResults li").forEach((li) => li.classList.toggle("on", Number(li.dataset.page) === page));
    $("mvMissing").classList.toggle("hidden", d.available);
    $("mvImg").parentElement.classList.toggle("hidden", !d.available);
    if (!d.available) return;
    $("mvImg").src = `/api/manuals/${encodeURIComponent(d.id)}/page/${page}.png?scale=1.6`;
    $("mvMarks").innerHTML = "";
    const want = (mv.phrases.length ? mv.phrases : g ? g.highlight : fig ? fig.highlight || [] : []).slice(0, 6);
    if (!want.length) return;
    try {
      const r = await get(`/api/manuals/${encodeURIComponent(d.id)}/page/${page}?q=${encodeURIComponent(want.join("|"))}`);
      if (mv.page !== page) return;
      $("mvMarks").innerHTML = (r.highlights || []).map((b) =>
        `<i style="left:${b.x * 100}%;top:${b.y * 100}%;width:${b.w * 100}%;height:${b.h * 100}%"></i>`).join("");
    } catch (_) { /* page without highlights */ }
  }
  async function openManual(docId, page, phrases) {
    await loadManuals();
    const d = mDoc(docId);
    if (!d) return;
    mv = { doc: d.id, page: 1, phrases: [] };
    $("mvTitle").textContent = d.title;
    $("mvMeta").textContent = `${d.publisher} \u00B7 ${d.edition} \u00B7 ${d.source_note}`;
    $("mvSource").href = /^https:\/\//.test(d.url) ? d.url : "#";
    $("mvGuides").innerHTML = d.guides.map((g) => `<li data-page="${Number(g.page)}"><button type="button" data-mvpage="${Number(g.page)}">
      <b>${esc(g.title)}</b><span>p.${esc(g.label)} \u00B7 ${esc(g.steps.slice(0, 2).join(" \u00B7 "))}</span></button></li>`).join("") || '<li class="muted sm">None</li>';
    $("mvFaq").innerHTML = d.faq.map((f) => `<details><summary>${esc(f.q)}</summary>
      <p>${esc(f.a)} <button class="linkish" type="button" data-mvpage="${Number(f.page)}">p.${esc(f.label)}</button></p></details>`).join("") || '<p class="muted sm">None</p>';
    $("mvLinks").innerHTML = (d.links || []).filter((l) => /^https:\/\//.test(l.url)).map((l) =>
      `<a class="btn sm ${l.kind === "video" ? "video" : ""}" href="${esc(l.url)}" target="_blank" rel="noopener noreferrer">${esc(l.title)}</a>`).join("");
    $("mvResults").innerHTML = "";
    $("mvResultsHead").classList.add("hidden");
    $("mvQuery").value = "";
    $("mvModal").classList.remove("hidden");
    await mvPage(page || (d.guides[0] && d.guides[0].page) || 1, phrases || []);
  }
  function closeManual() { $("mvModal").classList.add("hidden"); }
  $("mvClose").addEventListener("click", closeManual);
  $("mvModal").addEventListener("click", (e) => { if (e.target === $("mvModal")) closeManual(); });
  $("mvPrev").addEventListener("click", () => mvPage(mv.page - 1, []));
  $("mvNext").addEventListener("click", () => mvPage(mv.page + 1, []));
  $("mvJump").addEventListener("change", () => mvPage(Number($("mvJump").value), []));
  $("mvSearch").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("mvQuery").value.trim();
    if (!q || !mv.doc) return;
    const r = await get(`/api/manuals/${encodeURIComponent(mv.doc)}/search?q=${encodeURIComponent(q)}`);
    const d = mDoc(mv.doc);
    $("mvResultsHead").classList.remove("hidden");
    $("mvResults").innerHTML = r.results.map((x) => `<li data-page="${Number(x.page)}"><button type="button" data-mvpage="${Number(x.page)}" data-mvq="${esc(x.matched.join("|"))}">
      <b>p.${esc(mLabel(d, x.page))}</b><span>${esc(x.matched.join(", "))}</span></button></li>`).join("") || '<li class="muted sm">No match</li>';
    if (r.results[0]) mvPage(r.results[0].page, r.results[0].matched);
  });
  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-mvpage]");
    if (!t) return;
    mvPage(Number(t.dataset.mvpage), t.dataset.mvq ? t.dataset.mvq.split("|") : []);
  });
  document.addEventListener("keydown", (e) => {
    if ($("mvModal").classList.contains("hidden") || e.target.closest("input,textarea,select")) return;
    if (e.key === "Escape") closeManual();
    if (e.key === "ArrowRight") mvPage(mv.page + 1, []);
    if (e.key === "ArrowLeft") mvPage(mv.page - 1, []);
  });
  async function machineManualHtml(id) {
    try {
      const c = await loadManuals();
      const entry = c.machines[id];
      if (!entry) return "";
      const docs = entry.docs.map(mDoc).filter(Boolean);
      const guides = docs.flatMap((d) => d.guides.map((g) => `<li><button type="button" data-manual="${esc(d.id)}" data-page="${Number(g.page)}">
        <b>${esc(g.title)}</b><span>${esc(d.title)} \u00B7 p.${esc(g.label)}</span></button></li>`)).join("");
      const faq = docs.flatMap((d) => d.faq.slice(0, 3).map((f) => `<details><summary>${esc(f.q)}</summary><p>${esc(f.a)}
        <button class="linkish" type="button" data-manual="${esc(d.id)}" data-page="${Number(f.page)}">p.${esc(f.label)}</button></p></details>`)).join("");
      return `<section><h3>Manual \u00B7 ${esc(entry.model)}</h3>
        <div class="d-manual">${docs[0] && docs[0].available ? `<button class="d-cover" type="button" data-manual="${esc(docs[0].id)}"><img src="${esc(docs[0].cover)}" alt="" /></button>` : ""}
        <ol class="mv-guides">${guides}</ol></div>${faq ? `<div class="mv-faq">${faq}</div>` : ""}</section>`;
    } catch (_) { return ""; }
  }

  function closeDrawer() { $("drawer").classList.add("hidden"); }
  $("drawerClose").addEventListener("click", closeDrawer);
  // ------------------------------------------------------------ eval
  function evalBlock(p) {
    const rows = Object.entries(p.by_language || {}).map(([l, r]) => `<tr><td>${esc(LANG[l] || l)}</td>
      <td class="num">${r.hits}/${r.total}</td><td class="num">${r.refused_ok}/${r.negatives}</td><td class="num">${r.unsafe_misses}</td><td class="num">${r.false_alarms}</td></tr>`).join("");
    const misses = (p.rows || []).filter((x) => !x.hit).map((x) => `${x.id} [${x.lang}] ${x.query}`)
      .concat((p.negative_rows || []).filter((x) => !x.refused).map((x) => `${x.id} [${x.lang}] ${x.query}`));
    const big = (label, value, sub) => `<div class="card big"><span>${label}</span><strong>${value}</strong><small>${sub}</small></div>`;
    return `<div class="eval-kpis">
        ${big("Top-3 source", pct(p.hit_at_3), `${p.hits}/${p.total}`)}
        ${big("Refusals", pct(p.refusal_rate), `${p.refused_ok}/${p.negatives}`)}
        ${big("Machine", pct(p.machine_accuracy), `${p.machine_ok}/${p.machine_total}`)}
        ${big("Hazard misses", p.unsafe_misses, `${p.false_alarms} false \u00B7 ${p.hazard_cases} cases`)}</div>
      <article class="card flush"><header class="card-head" style="padding:12px 14px 0"><h2>By language</h2><span class="muted sm">${esc(p.backend)}</span></header>
        <table class="table"><thead><tr><th>Language</th><th>Top-3</th><th>Refused</th><th>Missed</th><th>False</th></tr></thead>
        <tbody>${rows}</tbody></table></article>
      ${misses.length ? `<article class="card"><pre class="misses">${esc(misses.join("\n"))}</pre></article>` : ""}`;
  }
  function showEval(p) {
    $("evalResults").innerHTML = evalBlock(p);
    const stamp = p.saved_at || p.created_at || p.generated_at;
    $("evalStamp").textContent = stamp ? `saved ${when(stamp)}` : "";
    evalPassSummary = `${pct(p.hit_at_3)} \u00B7 ${p.unsafe_misses} misses`;
    try { localStorage.setItem("sfv_eval_summary", evalPassSummary); } catch (_) { /* */ }
    setup("setupEvalStatus", evalPassSummary, true);
  }
  function showOffscript(p) {
    const cases = p.cases || [];
    const bad = p.failures && p.failures.length ? p.failures : cases.filter((c) => c.passed === false || c.ok === false);
    const row = (c) => {
      const ok = !(c.passed === false || c.ok === false);
      return `<div class="case"><span class="st ${ok ? "ok" : "hot"}">${ok ? "Pass" : "Fail"}</span>
        <span>${esc(c.id || c.name || c.case || "")} ${esc(c.query || c.transcript || c.input || "")}</span>
        <span class="row-meta">${esc(c.reason || c.detail || c.expected || "")}</span></div>`;
    };
    $("offscriptResults").innerHTML = `<div class="eval-kpis">
      <div class="card big"><span>Off-script</span><strong>${p.passed ?? 0}/${p.total ?? 0}</strong><small>${bad.length ? `${bad.length} failed` : "all passed"}</small></div></div>
      ${cases.length ? `<article class="card flush">${cases.map(row).join("")}</article>` : bad.length ? `<article class="card flush">${bad.map(row).join("")}</article>` : ""}`;
  }
  async function loadEvalLast() {
    const [e, o] = await Promise.all([opt("/eval/last"), opt("/eval/offscript/last")]);
    if (e) showEval(e);
    else if (!$("evalResults").innerHTML) $("evalResults").innerHTML = '<p class="empty">No saved run</p>';
    if (o) showOffscript(o);
  }
  $("evalBtn").addEventListener("click", async () => {
    $("evalBtn").disabled = true;
    $("evalResults").innerHTML = '<p class="muted">Running\u2026</p>';
    try { showEval(await post("/eval/run")); } catch (err) { $("evalResults").innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
    finally { $("evalBtn").disabled = false; }
  });
  $("offscriptBtn").addEventListener("click", async () => {
    $("offscriptBtn").disabled = true;
    $("offscriptResults").innerHTML = '<p class="muted">Running\u2026</p>';
    try { showOffscript(await post("/eval/offscript")); } catch (err) { $("offscriptResults").innerHTML = `<p class="empty">${esc(err.message)}</p>`; }
    finally { $("offscriptBtn").disabled = false; }
  });
  // ------------------------------------------------------------ start: preflight, browser checks, QR
  function checkRow(ok, label, detail, warn) {
    return `<li class="${ok ? "" : warn ? "warn" : "bad"}"><i></i><span>${esc(label)}${!ok && detail ? ` <small>${esc(detail)}</small>` : ""}</span><small>${ok ? "ok" : warn ? "warn" : "fix"}</small></li>`;
  }
  function webgl() {
    try { const c = document.createElement("canvas"); return Boolean(c.getContext("webgl2") || c.getContext("webgl")); } catch (_) { return false; }
  }
  function browserChecks() {
    $("browserChecks").innerHTML = [
      checkRow(window.isSecureContext, "Secure context", "HTTPS needed for mic on phones"),
      checkRow(webgl(), "WebGL", "Orb falls back to 2D", true),
      checkRow(Boolean(navigator.mediaDevices && navigator.mediaDevices.getUserMedia), "Mic API", "Not available here"),
    ].join("");
  }
  function setQr(base) {
    const v = (base || "").trim();
    $("qrLink").href = v ? `/qr/sheet?base=${encodeURIComponent(v)}` : "/qr/sheet";
    $("qrNote").textContent = v && !/^https:/i.test(v) ? "HTTPS needed for phone mic" : "";
  }
  async function runPreflight() {
    browserChecks();
    const p = (await opt("/api/preflight")) || (await opt("/preflight"));
    if (!p) { $("preflightList").innerHTML = '<li class="warn"><i></i><span>Preflight unavailable</span><small></small></li>'; return; }
    $("preflightState").textContent = p.ready ? "Ready" : "Not ready";
    $("preflightState").className = `st ${p.ready ? "ok" : "hot"}`;
    $("preflightList").innerHTML = (p.checks || []).map((c) =>
      checkRow(c.ok, c.label || c.id, [c.detail, !c.ok && c.fallback ? `fallback: ${c.fallback}` : ""].filter(Boolean).join(" \u00B7 "), !c.ok && Boolean(c.fallback))).join("");
    if (p.public_base_url && !$("qrBase").value) { $("qrBase").value = p.public_base_url; setQr(p.public_base_url); }
  }
  $("preflightBtn").addEventListener("click", runPreflight);
  $("qrBase").addEventListener("input", (e) => setQr(e.target.value));
  $("micBtn").addEventListener("click", async () => {
    $("micStatus").textContent = "";
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      s.getTracks().forEach((t) => t.stop());
      setup("micStatus", "Mic ok", true);
    } catch (err) { setup("micStatus", err && err.name === "NotAllowedError" ? "Mic blocked" : "No mic", false); }
  });
  // ------------------------------------------------------------ refresh
  let soonTimer = null;
  function soon() { clearTimeout(soonTimer); soonTimer = setTimeout(refresh, 600); }
  async function refresh() {
    try {
      const [health, kpis, machines, wos, calls, knowledge, alerts, gaps, docs, lc, parts, msgs, safety] = await Promise.all([
        get("/health"), get("/api/kpis"), get("/machines"), get("/workorders"), get("/calls"), get("/knowledge"),
        get("/escalations"), get("/knowledge/gaps"), get("/ingest/documents"), get("/api/live-calls"),
        get("/inventory"), get("/whatsapp"), opt("/api/safety"),
      ]);
      snap = { kpis, safety, health };
      $("plantName").textContent = health.plant_name;
      $("onlinePill").textContent = health.live && health.live.backend === "live" ? "Online \u00B7 Live" : "Online \u00B7 Offline voice";
      $("onlinePill").classList.add("on");
      lc.forEach((c) => live.set(c.session_id, { ...(live.get(c.session_id) || {}), ...c }));
      [...live.keys()].forEach((k) => { if (!lc.some((c) => c.session_id === k)) live.delete(k); });
      const by = kpis.by_machine || {};
      renderKpis(kpis, knowledge.filter((r) => r.approved).length);
      renderLines(kpis.downtime_minutes_by_line, by);
      renderFloor(machineStates(machines, wos, alerts), by);
      renderAlerts(alerts, safety);
      renderCalls(calls);
      renderLive();
      renderApprovals(knowledge);
      renderGaps(gaps);
      renderDocs(docs, health.counts);
      renderStock(parts, msgs);
      renderSafety(safety);
      setup("setupMachineStatus", `${health.counts.machines} machines`, health.counts.machines > 0);
      setup("setupDocsStatus", docs.length ? `${docs.length} uploads` : `${health.counts.tickets} tickets`, true);
      setup("setupCallStatus", kpis.sessions ? `${kpis.sessions} calls` : "None", kpis.sessions > 0);
      let ev = evalPassSummary;
      try { ev = ev || localStorage.getItem("sfv_eval_summary") || ""; } catch (_) { /* */ }
      setup("setupEvalStatus", ev || "Not run", Boolean(ev));
      if (health.public_base_url && !$("qrBase").value) { $("qrBase").value = health.public_base_url; setQr(health.public_base_url); }
    } catch (err) {
      $("onlinePill").textContent = "Offline";
      $("onlinePill").classList.remove("on");
    }
  }
  // ------------------------------------------------------------ actions
  document.addEventListener("click", async (e) => {
    const info = e.target.closest("[data-info]");
    if (info) { showInfo(info); return; }
    if (!e.target.closest("#infoPop")) closeInfo();
    const f = e.target.closest("[data-filter]");
    if (f) { callFilter = f.dataset.filter; renderCalls(callRows); return; }
    const t = e.target.closest("[data-manual],[data-machine],[data-goto],[data-approve],[data-reject],[data-resolve],[data-delete],[data-ack],[data-summary]");
    if (!t) return;
    const d = t.dataset;
    if (d.manual) { openManual(d.manual, d.page ? Number(d.page) : 0); return; }
    if (d.machine) { openHistory(d.machine); return; }
    if (d.goto) { activate(d.goto); return; }
    if (d.summary) { openSummary(d.summary); return; }
    t.disabled = true;
    try {
      if (d.approve) await post("/knowledge/approve", { knowledge_id: Number(d.approve) });
      if (d.reject) await post("/knowledge/reject", { knowledge_id: Number(d.reject), reason: "supervisor" });
      if (d.resolve) await Promise.all(d.resolve.split(",").map((id) => post(`/knowledge/gaps/${Number(id)}/resolve`)));
      if (d.ack) await post(`/api/escalations/${Number(d.ack)}/ack`);
      if (d.delete) await fetch(`/ingest/documents?filename=${encodeURIComponent(d.delete)}`, { method: "DELETE" });
    } catch (err) { feed(err.message, "hot"); }
    refresh();
  });
  document.addEventListener("keydown", async (e) => {
    if (e.key === "Escape") { closeDrawer(); closeInfo(); }
    if (active !== "approvals" || e.target.closest("input,textarea,select")) return;
    const k = e.key.toLowerCase();
    if (!approvals.length || !["j", "k", "a", "r"].includes(k)) return;
    e.preventDefault();
    if (k === "j") selected = Math.min(approvals.length - 1, selected + 1);
    if (k === "k") selected = Math.max(0, selected - 1);
    if (k === "a" || k === "r") {
      const row = approvals[selected];
      if (k === "a") await post("/knowledge/approve", { knowledge_id: row.id });
      else await post("/knowledge/reject", { knowledge_id: row.id, reason: "supervisor" });
      return refresh();
    }
    renderApprovals(approvals);
  });
  $("uploadForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = $("docFile").files[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    form.append("kind", $("docKind").value);
    form.append("machine_type", $("docMachineType").value.trim());
    form.append("machine_id", $("docMachineId").value.trim());
    $("uploadStatus").textContent = "Indexing\u2026";
    try {
      const r = await fetch("/ingest/upload", { method: "POST", body: form });
      const data = await r.json();
      if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Failed");
      $("uploadStatus").textContent = `${data.filename} \u00B7 ${data.chunks} chunks`;
      refresh();
    } catch (err) { $("uploadStatus").textContent = err.message; }
  });
  // ?tab=<name> deep-links to a tab; activate() refreshes, so only refresh here otherwise.
  const qs = new URLSearchParams(location.search);
  const wanted = qs.get("tab");
  if (wanted && wanted !== "overview" && $(`tab-${wanted}`)) activate(wanted);
  else refresh();
  // ?machine=CNC-3 opens that machine's fix history (deep link for the pitch).
  const wantedMachine = qs.get("machine");
  if (wantedMachine && /^[A-Za-z]+-\d+$/.test(wantedMachine)) openHistory(wantedMachine.toUpperCase());
  // ?manual=haas_mill&page=395 opens the maker manual viewer at that page.
  const wantedManual = qs.get("manual");
  if (wantedManual && /^[a-z_]+$/.test(wantedManual)) openManual(wantedManual, Number(qs.get("page")) || 0);
  // ?nostream: static snapshot (screenshots, kiosks without SSE).
  if (!qs.has("nostream")) {
    stream();
    setInterval(() => { if (!document.hidden) refresh(); }, 20000);
  }
})();
