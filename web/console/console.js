// Supervisor console. Plain ES module, no framework. All untrusted text goes through textContent.

const $ = (id) => document.getElementById(id);

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

async function api(path, opts = {}) {
  const init = { credentials: "same-origin", ...opts };
  if (opts.json !== undefined) {
    init.method = init.method || "POST";
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(opts.json);
  }
  const r = await fetch(path, init);
  if (r.status === 401) {
    showLogin();
    throw new Error("unauthorized");
  }
  const data = r.headers.get("content-type")?.includes("json") ? await r.json() : null;
  if (!r.ok) throw new Error(data?.detail || `HTTP ${r.status}`);
  return data;
}

const fmtTime = (iso) => {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  return d.toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
};
const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)}%`);
const ms = (v) => (v == null ? "–" : `${Math.round(v)} ms`);

// ---------------------------------------------------------------- state
const calls = new Map(); // id -> call record (summary + live detail)
let selectedCall = null;
let notes = [];
let selectedNote = 0;
let events = null;
let lastSeq = 0;

// ---------------------------------------------------------------- auth
function showLogin() {
  $("app").hidden = true;
  $("login").hidden = false;
  events?.close();
  events = null;
  $("passcode").focus();
}

$("loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("loginError").textContent = "";
  const r = await fetch("/api/auth/login", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ passcode: $("passcode").value }),
  });
  if (!r.ok) {
    $("loginError").textContent = (await r.json().catch(() => ({}))).detail || "Sign in failed";
    return;
  }
  $("passcode").value = "";
  boot();
});

$("logout").addEventListener("click", async () => {
  await fetch("/api/auth/logout", { method: "POST" });
  showLogin();
});

// ---------------------------------------------------------------- tabs
function showTab(name) {
  document.querySelectorAll(".view").forEach((v) => (v.hidden = v.dataset.view !== name));
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("on", a.dataset.tab === name));
  if (name === "floor") loadFloor();
  if (name === "help") renderHelp();
  if (name === "approvals") loadNotes();
  if (name === "orders") loadOrders();
  if (name === "metrics") loadMetrics();
  if (name === "setup") renderSetup(currentSub);
}
window.addEventListener("hashchange", () => showTab(location.hash.slice(1) || "calls"));

// ---------------------------------------------------------------- live events
function connectEvents() {
  events?.close();
  events = new EventSource(`/api/events?after=${lastSeq}`);
  events.onopen = () => $("liveDot").classList.add("on");
  events.onerror = () => $("liveDot").classList.remove("on"); // EventSource retries by itself
  events.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    lastSeq = Math.max(lastSeq, ev.seq);
    onEvent(ev);
  };
}

function liveCall(id) {
  if (!calls.has(id)) {
    calls.set(id, { id, status: "live", started_at: new Date().toISOString(), machine: "",
      transcript: [], sources: [], actions: [], latencies_ms: [], escalations: [], hazard: false });
  }
  return calls.get(id);
}

function onEvent(ev) {
  const id = ev.session_id;
  switch (ev.kind) {
    case "call_started": liveCall(id).operator = ev.operator; break;
    case "machine": liveCall(id).machine = ev.machine; break;
    case "caption": {
      const c = liveCall(id);
      const last = c.transcript[c.transcript.length - 1];
      if (last && last.role === ev.role && !last.closed) last.text += ev.text;
      else c.transcript.push({ role: ev.role, text: ev.text });
      break;
    }
    case "turn_end": {
      const c = calls.get(id);
      const last = c?.transcript[c.transcript.length - 1];
      if (last) last.closed = true;
      break;
    }
    case "sources": {
      const c = liveCall(id);
      for (const s of ev.sources || []) {
        if (!c.sources.some((x) => x.citation === s.citation)) c.sources.push(s);
      }
      if (ev.status === "no_verified_fix") c.noFix = true;
      c.stock = ev.stock || c.stock;
      break;
    }
    case "action": liveCall(id).actions.push({ tool: ev.tool, status: ev.status, detail: ev.detail }); break;
    case "readback": liveCall(id).readback = ev.fields; break;
    case "latency": liveCall(id).latencies_ms.push(ev.ttfa_ms); break;
    case "hazard": liveCall(id).hazard = true; liveCall(id).hazards = ev.hazards; break;
    case "escalation":
      if (id) {
        const c = liveCall(id);
        if (!c.escalations.includes(ev.ticket)) c.escalations.push(ev.ticket);
      }
      showAlert(ev);
      break;
    case "call_ended": {
      const c = liveCall(id);
      c.status = "ended";
      c.outcome = ev.outcome;
      c.wo_id = ev.wo_id;
      break;
    }
    case "error":
      if (ev.code === "live_unavailable") {
        const a = $("alert");
        a.hidden = false;
        a.textContent = `AI service unavailable: ${ev.detail || ev.message}`;
        a.onclick = () => { a.hidden = true; };
      }
      return;
    case "approval_pending":
    case "approval_decided":
      refreshApprovalCount();
      if (!document.querySelector('[data-view="approvals"]').hidden) loadNotes();
      break;
    default:
      return;
  }
  renderCallList();
  if (id && id === selectedCall) renderCallDetail(calls.get(id));
  if (["action", "call_ended", "escalation", "machine_status"].includes(ev.kind)
      && !document.querySelector('[data-view="floor"]').hidden) loadFloor();
}

function showAlert(ev) {
  const a = $("alert");
  a.hidden = false;
  a.textContent = `${ev.ticket} · ${ev.severity?.toUpperCase()} · ${ev.machine}: ${ev.reason}` +
    (ev.notified ? "" : " · supervisor message NOT delivered");
  a.onclick = () => {
    a.hidden = true;
    if (ev.session_id) { location.hash = "calls"; selectCall(ev.session_id); }
  };
}

// ---------------------------------------------------------------- calls
async function loadCalls() {
  const list = await api("/api/calls");
  for (const s of list) {
    const existing = calls.get(s.id);
    calls.set(s.id, existing ? { ...s, ...existing, status: existing.status === "live" && s.status === "ended" ? "ended" : existing.status } : s);
  }
  renderCallList();
}

function renderCallList() {
  const all = [...calls.values()].sort((a, b) =>
    (b.status === "live") - (a.status === "live") || (b.started_at || "").localeCompare(a.started_at || ""));
  const box = $("callList");
  if (!all.length) {
    box.replaceChildren(h("p", { class: "empty", style: "padding:16px" }, "No calls yet."));
    return;
  }
  box.replaceChildren(...all.map((c) => {
    const ttfa = c.latencies_ms?.length ? c.latencies_ms[c.latencies_ms.length - 1] : c.ttfa_ms;
    const outcome = c.status === "live" ? h("span", { class: "tag live" }, "Live")
      : (c.outcome || "").replaceAll("_", " ");
    return h("button", { class: `item${c.id === selectedCall ? " sel" : ""}`, onclick: () => selectCall(c.id) },
      h("div", { class: "l1" },
        h("span", { class: "t" }, c.machine || "Machine not set"),
        (c.hazard || c.escalations?.length) ? h("span", { class: "tag hazard" }, c.hazard ? "Hazard" : "Escalated") : null,
        h("span", { class: "r" }, fmtTime(c.started_at))),
      h("div", { class: "l2" }, outcome, c.wo_id ? ` · ${c.wo_id}` : "", ttfa ? ` · ${ttfa} ms` : ""));
  }));
}

async function selectCall(id) {
  selectedCall = id;
  renderCallList();
  let c = calls.get(id);
  if (!c || c.status !== "live" || !c.transcript?.length) {
    try {
      const doc = await api(`/api/calls/${encodeURIComponent(id)}`);
      c = { ...(c || {}), ...doc, status: c?.status === "live" ? "live" : doc.status };
      calls.set(id, c);
    } catch { /* live call not yet persisted */ }
  }
  renderCallDetail(calls.get(id));
}

function renderCallDetail(c) {
  const box = $("callDetail");
  if (!c) { box.replaceChildren(h("p", { class: "empty" }, "Select a call.")); return; }
  const lat = c.latencies_ms || [];
  const median = lat.length ? [...lat].sort((a, b) => a - b)[Math.floor(lat.length / 2)] : null;

  const head = h("div", { class: "dhead" },
    h("h2", {}, c.machine || "Machine not set"),
    h("span", { class: "meta" }, c.status === "live" ? "Live call" : (c.outcome || "").replaceAll("_", " ")),
    h("span", { class: "meta" }, fmtTime(c.started_at)),
    h("span", { class: "meta num" }, lat.length ? `First audio ${lat[lat.length - 1]} ms · median ${median} ms` : "No latency yet"));

  const banner = (c.hazard || c.escalations?.length)
    ? h("div", { class: "banner" },
        h("strong", {}, c.hazard ? `Hazard: ${(c.hazards || []).join(", ")}` : "Escalated"),
        c.escalations?.length ? ` · ${c.escalations.join(", ")}` : "")
    : null;

  const convo = h("div", { class: "convo" }, ...(c.transcript || []).map((m) =>
    h("div", { class: `msg ${m.role}` },
      h("span", { class: "who" }, m.role === "user" ? "Operator" : "Agent"),
      h("span", { class: "txt" }, m.text))));

  const sources = (c.sources || []).length
    ? h("ul", { class: "facts" }, ...c.sources.map((s) =>
        h("li", {}, h("div", { class: "k" }, s.citation), h("div", { class: "s" }, s.snippet || ""))))
    : h("p", { class: "empty" }, c.noFix || c.retrieval_status === "no_verified_fix" ? "No verified fix found." : "None yet.");

  const stock = (c.stock || []).length
    ? h("ul", { class: "facts" }, ...c.stock.map((s) =>
        h("li", {}, h("span", { class: "k" }, s.name), " ",
          h("span", { class: s.remaining > 0 ? "ok" : "bad" }, `${s.remaining} in stock`))))
    : null;

  const actions = (c.actions || []).filter((a) => a.tool !== "retrieve_knowledge");
  const actionList = actions.length
    ? h("ul", { class: "facts" }, ...actions.map((a) => {
        const good = ["created", "reserved", "sent", "confirmed", "notified", "note_drafted"].includes(a.status);
        return h("li", {},
          h("span", { class: "k" }, a.tool.replaceAll("_", " ")), " ",
          h("span", { class: good ? "ok" : "bad" }, a.status.replaceAll("_", " ")),
          a.detail || a.wo_id || a.ticket ? h("div", { class: "s" }, a.detail || a.wo_id || a.ticket) : null);
      }))
    : h("p", { class: "empty" }, "No actions yet.");

  // Lead with labelled widgets built from the session, so the supervisor reads state, not chat.
  const act = (name) => actions.find((a) => a.tool === name);
  const firstUser = (c.transcript || []).find((m) => m.role === "user");
  const spareA = act("reserve_spare");
  const notifyA = act("notify_technician");
  const cites = (c.sources || []).map((s) => s.citation).join(", ");
  const state = (c.hazard || c.escalations?.length) ? "down" : (c.wo_id ? "job_open" : "running");
  const kv = (label, val) => (val == null || val === "") ? null
    : h("div", { class: "kv" }, h("span", { class: "kv-k" }, label), h("span", { class: "kv-v" }, val));
  const summary = h("div", { class: "summary" },
    kv("Machine", h("span", {}, (c.machine || "Not set"), " ",
      h("span", { class: `tag ${state}` }, STATE_LABEL[state]))),
    kv("What happened", firstUser?.text || null),
    kv("Parts", spareA ? h("span", {}, spareA.detail || "", " ",
      h("span", { class: spareA.status === "reserved" ? "ok" : "bad" },
        spareA.status === "reserved" ? "Reserved" : "Out of stock")) : null),
    kv("Assigned to", notifyA?.detail || null),
    kv("How it was resolved", c.wo_id ? h("span", {}, c.wo_id, cites ? ` · from ${cites}` : "")
      : (cites || null)),
    kv("Escalated", c.escalations?.length ? `Yes · ${c.escalations.join(", ")}` : "No"),
    kv("Outcome", (c.outcome || (c.status === "live" ? "in progress" : "")).replaceAll("_", " ") || null));

  const conversation = h("details", { class: "convo-wrap" },
    h("summary", {}, "Show conversation"), convo);

  box.replaceChildren(head, banner || "", summary,
    h("div", { class: "cols" },
      h("section", { class: "section" },
        h("h3", {}, "Sources cited"), sources,
        stock ? h("h3", {}, "Stock") : null, stock || "",
        h("h3", {}, "Actions taken"), actionList),
      h("section", { class: "section" }, conversation)));
}

// ---------------------------------------------------------------- approvals
async function refreshApprovalCount() {
  try {
    const list = await api("/api/approvals");
    $("approvalCount").textContent = list.length ? String(list.length) : "";
  } catch { /* ignore */ }
}

async function loadNotes() {
  notes = await api("/api/approvals");
  $("approvalCount").textContent = notes.length ? String(notes.length) : "";
  selectedNote = Math.min(selectedNote, Math.max(0, notes.length - 1));
  renderNotes();
}

function renderNotes() {
  const list = $("noteList");
  const detail = $("noteDetail");
  if (!notes.length) {
    list.replaceChildren(h("p", { class: "empty", style: "padding:16px" }, "Inbox is empty."));
    detail.replaceChildren(h("p", { class: "empty" }, "No notes waiting for review."));
    return;
  }
  list.replaceChildren(...notes.map((n, i) =>
    h("button", { class: `item${i === selectedNote ? " sel" : ""}`, onclick: () => { selectedNote = i; renderNotes(); } },
      h("div", { class: "l1" }, h("span", { class: "t" }, n.machine || "Unknown machine"),
        h("span", { class: "r" }, fmtTime(n.created_at))),
      h("div", { class: "l2" }, n.draft_text))));

  const n = notes[selectedNote];
  const text = h("textarea", { id: "noteText", "aria-label": "Note text" });
  text.value = n.draft_text;
  const status = h("p", { class: "meta", role: "status" });
  const decide = async (decision) => {
    try {
      await api(`/api/approvals/${n.id}/${decision}`, { json: { draft_text: text.value } });
      notes.splice(selectedNote, 1);
      $("approvalCount").textContent = notes.length ? String(notes.length) : "";
      renderNotes();
    } catch (e) { status.textContent = e.message; }
  };
  detail.replaceChildren(
    h("div", { class: "dhead" }, h("h2", {}, n.machine || "Unknown machine"),
      n.work_order?.id ? h("span", { class: "meta" }, `${n.work_order.id} · ${n.work_order.priority}`) : null),
    n.work_order?.description ? h("p", { class: "meta" }, `Fault: ${n.work_order.description}`) : null,
    h("h3", {}, "What the operator said worked"),
    text,
    h("div", { class: "row", style: "margin-top:16px" },
      h("button", { class: "primary", onclick: () => decide("approve") }, "Approve and add to knowledge"),
      h("button", { class: "danger", onclick: () => decide("reject") }, "Reject")),
    status,
    h("p", { class: "keys" }, h("kbd", {}, "J"), " / ", h("kbd", {}, "K"), " move · ",
      h("kbd", {}, "E"), " edit · ", h("kbd", {}, "A"), " approve · ", h("kbd", {}, "R"), " reject · ",
      h("kbd", {}, "Esc"), " stop editing"));
  noteActions = { approve: () => decide("approve"), reject: () => decide("reject") };
}

let noteActions = null;
document.addEventListener("keydown", (e) => {
  if (document.querySelector('[data-view="approvals"]').hidden || !notes.length) return;
  const typing = ["TEXTAREA", "INPUT"].includes(document.activeElement?.tagName);
  if (typing) {
    if (e.key === "Escape") document.activeElement.blur();
    return;
  }
  const k = e.key.toLowerCase();
  if (k === "j" || e.key === "ArrowDown") { selectedNote = Math.min(notes.length - 1, selectedNote + 1); renderNotes(); }
  else if (k === "k" || e.key === "ArrowUp") { selectedNote = Math.max(0, selectedNote - 1); renderNotes(); }
  else if (k === "e") { e.preventDefault(); $("noteText")?.focus(); }
  else if (k === "a") noteActions?.approve();
  else if (k === "r") noteActions?.reject();
});

// ---------------------------------------------------------------- help page
const HELP = [
  ["Floor", "Live machine health at a glance — green is running, amber has an open job, red needs attention. Open any card to see the latest conversation, sources, parts and actions."],
  ["Calls", "Watch calls as they happen and review past ones. Each shows what happened, the parts, who was assigned and how it was resolved — not a wall of chat."],
  ["Approvals", "When a repair finishes, the assistant drafts a short note on what worked. Approve it and it learns — the next person gets that answer."],
  ["Work orders", "Every job the assistant filed: machine, priority, technician and whether the part was reserved."],
  ["Metrics", "How fast and how often it is used: response speed, completed calls, escalations and rough cost."],
  ["Setup", "Your machines, people, spare parts, manuals and limits. Add your own manuals and past tickets under Manuals & history — the assistant reads them."],
  ["Operator sign-in", "Make a QR code. An operator scans it once on their phone to start using FixThings. No app, no password."],
];

function renderHelp() {
  $("helpGrid").replaceChildren(...HELP.map(([title, body]) =>
    h("div", { class: "help-card" }, h("h3", {}, title), h("p", {}, body))));
}

// ---------------------------------------------------------------- floor board
const STATE_LABEL = { running: "Running", job_open: "Open job", down: "Down" };
const TYPE_LABEL = {
  fdm: "FDM · Material extrusion",
  resin: "Resin · SLA / MSLA",
  dryer: "Material · Filament drying",
};

async function loadFloor() {
  const data = await api("/api/floor");
  const order = ["down", "job_open", "running"];
  $("floorCounts").replaceChildren(
    h("span", { class: "tag total" }, `${data.machines.length} machines`),
    ...order.map((s) => h("span", { class: `tag ${s}` }, `${STATE_LABEL[s]} ${data.counts[s] || 0}`)));
  const cards = data.machines
    .sort((a, b) => order.indexOf(a.state) - order.indexOf(b.state) || a.name.localeCompare(b.name))
    .map((m) => h("button", { class: `mcard ${m.state}`, onclick: () => openMachine(m),
        "aria-label": `${m.name}: ${STATE_LABEL[m.state]}. Open latest call` },
      h("div", { class: "mc-top" }, h("span", { class: "mc-name" }, m.name),
        h("span", { class: "mc-state" }, STATE_LABEL[m.state])),
      h("div", { class: "mc-sub" }, TYPE_LABEL[m.type] || m.type || "Production asset"),
      h("div", { class: "mc-job" }, m.open_jobs
        ? `${m.top.priority.toUpperCase()} priority · ${m.top.description || "Maintenance required"}`
        : "No active faults. Ready to run."),
      h("div", { class: "mc-foot" },
        h("strong", {}, m.open_jobs ? `${m.open_jobs} open ${m.open_jobs === 1 ? "job" : "jobs"}` : "All clear"),
        h("span", {}, m.assignee || "View activity →"))));
  $("floorGrid").replaceChildren(...cards);
}

function openMachine(m) {
  // Jump to the newest call for this machine if there is one; otherwise just highlight.
  const call = [...calls.values()].sort((a, b) => (b.started_at || "").localeCompare(a.started_at || ""))
    .find((c) => c.machine_id === m.machine_id);
  if (call) { location.hash = "calls"; selectCall(call.id); }
}

// ---------------------------------------------------------------- work orders
async function loadOrders() {
  const list = await api("/api/work-orders");
  const t = $("orderTable");
  t.replaceChildren(
    h("thead", {}, h("tr", {}, ...["Order", "Machine", "Priority", "Technician", "Spare", "Notified", "Status", "Created"].map((x) => h("th", {}, x)))),
    h("tbody", {}, ...(list.length ? list.map((w) => h("tr", {},
      h("td", { class: "num" }, w.id), h("td", {}, w.machine_id), h("td", {}, w.priority),
      h("td", {}, w.assignee), h("td", {}, w.spare_part_id ? `${w.spare_part_id}${w.spare_reserved ? " (reserved)" : ""}` : "–"),
      h("td", { class: w.technician_notified ? "ok" : "bad" }, w.technician_notified ? "Yes" : "No"),
      h("td", {}, w.status.replaceAll("_", " ")), h("td", {}, fmtTime(w.created_at))))
      : [h("tr", {}, h("td", { colspan: 8, class: "empty" }, "No work orders yet."))])));
}

// ---------------------------------------------------------------- metrics
async function loadMetrics() {
  const m = await api("/api/metrics");
  const stat = (label, value) => h("div", {}, h("dt", {}, label), h("dd", {}, value));
  $("stats").replaceChildren(
    stat("Calls", m.sessions),
    stat("First audio p50", ms(m.ttfa_p50_ms)),
    stat("First audio p95", ms(m.ttfa_p95_ms)),
    stat("Completed", pct(m.completion_rate)),
    stat("Source found", pct(m.source_hit_rate)),
    stat("Escalations", m.escalations),
    stat("Cost per call", m.cost_configured ? `₹${m.avg_cost_inr.toFixed(2)}` : "Not configured"),
    stat("Avg call length", m.avg_duration_s == null ? "–" : `${Math.round(m.avg_duration_s)} s`));
  $("trend").replaceChildren(sparkline(m.ttfa_trend_ms || []));
  const outs = Object.entries(m.outcomes || {});
  $("outcomes").replaceChildren(...(outs.length ? outs.map(([k, v]) => stat(k.replaceAll("_", " ") || "unknown", v))
    : [h("p", { class: "empty" }, "No finished calls yet.")]));
}

function sparkline(values) {
  if (values.length < 2) return h("p", { class: "empty" }, "Not enough calls yet.");
  const W = 640, H = 64, max = Math.max(...values), min = Math.min(...values);
  const span = max - min || 1;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * W},${H - 6 - ((v - min) / span) * (H - 12)}`).join(" ");
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Latency from ${min} to ${max} ms`);
  const line = document.createElementNS(ns, "polyline");
  line.setAttribute("points", pts);
  line.setAttribute("fill", "none");
  line.setAttribute("stroke", "#b8f35a");
  line.setAttribute("stroke-width", "2");
  svg.append(line);
  return svg;
}

// ---------------------------------------------------------------- setup
const SCHEMAS = {
  machines: [["id", "ID"], ["name", "Name"], ["type", "Type"], ["plant", "Plant"], ["aliases", "Spoken names", "list"], ["active", "Active", "bool"]],
  technicians: [["id", "ID"], ["name", "Name"], ["whatsapp_number", "WhatsApp"], ["telegram_chat_id", "Telegram chat"], ["skills", "Skills", "list"], ["on_shift", "On shift", "bool"]],
  inventory: [["id", "Part ID"], ["name", "Name"], ["qty", "Qty", "int"], ["reserved", "Reserved", "ro"], ["machine_compat", "Fits", "list"]],
};
let currentSub = "agent";

$("subtabs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-sub]");
  if (!b) return;
  currentSub = b.dataset.sub;
  document.querySelectorAll("#subtabs button").forEach((x) => x.classList.toggle("on", x === b));
  renderSetup(currentSub);
});

function renderSetup(sub) {
  if (sub === "agent") return renderAgent();
  if (SCHEMAS[sub]) return renderCollection(sub);
  if (sub === "documents") return renderDocuments();
  if (sub === "rules") return renderRules();
}

const show = (v, kind) => (kind === "list" ? (v || []).join("; ") : kind === "bool" ? (v ? "Yes" : "No") : v ?? "");

async function renderCollection(coll) {
  const body = $("setupBody");
  const schema = SCHEMAS[coll];
  const rows = await api(`/api/admin/${coll}`);
  const msg = h("p", { class: "result", role: "status" });

  const editRow = (item, isNew) => {
    const inputs = {};
    const tr = h("tr", {}, ...schema.map(([key, , kind]) => {
      if (kind === "ro" || (key === "id" && !isNew)) return h("td", {}, show(item[key], kind));
      const input = kind === "bool" ? h("input", { type: "checkbox" }) : h("input", { type: kind === "int" ? "number" : "text" });
      if (kind === "bool") input.checked = item[key] ?? true; else input.value = show(item[key], kind);
      inputs[key] = input;
      return h("td", {}, input);
    }), h("td", { class: "actions" },
      h("button", { class: "primary", onclick: async () => {
        const data = {};
        for (const [key, , kind] of schema) {
          if (!inputs[key]) continue;
          const v = inputs[key];
          data[key] = kind === "bool" ? v.checked : kind === "int" ? Number(v.value)
            : kind === "list" ? v.value.split(";").map((x) => x.trim()).filter(Boolean) : v.value.trim();
        }
        const id = isNew ? data.id : item.id;
        if (!id) { msg.textContent = "ID is required."; return; }
        try {
          await api(`/api/admin/${coll}/${encodeURIComponent(id)}`, { method: "PUT", json: { ...item, ...data } });
          renderCollection(coll);
        } catch (e) { msg.textContent = e.message; }
      } }, "Save"),
      " ", h("button", { onclick: () => renderCollection(coll) }, "Cancel")));
    return tr;
  };

  const viewRow = (item) => h("tr", {}, ...schema.map(([key, , kind]) => h("td", {}, show(item[key], kind))),
    h("td", { class: "actions" },
      h("button", { onclick: (e) => e.target.closest("tr").replaceWith(editRow(item, false)) }, "Edit"), " ",
      h("button", { class: "danger", onclick: async () => {
        if (!confirm(`Delete ${item.id}?`)) return;
        await api(`/api/admin/${coll}/${encodeURIComponent(item.id)}`, { method: "DELETE" });
        renderCollection(coll);
      } }, "Delete")));

  const tbody = h("tbody", {}, ...rows.map(viewRow));
  const file = h("input", { type: "file", accept: ".csv,text/csv" });
  body.replaceChildren(
    h("div", { class: "row" },
      h("button", { class: "primary", onclick: () => tbody.prepend(editRow({}, true)) }, "Add"),
      h("label", {}, "Import CSV", file),
      h("button", { onclick: async () => {
        if (!file.files[0]) { msg.textContent = "Choose a CSV file first."; return; }
        const fd = new FormData();
        fd.append("file", file.files[0]);
        try {
          const r = await api(`/api/admin/${coll}/import`, { method: "POST", body: fd });
          await renderCollection(coll);
          const out = $("setupBody").querySelector(".result");
          out.textContent = `Imported ${r.imported}.` + (r.errors.length
            ? ` Skipped: ${r.errors.map((x) => `row ${x.row} (${x.error})`).join("; ")}` : "");
        } catch (e) { msg.textContent = e.message; }
      } }, "Upload")),
    h("p", { class: "hint" }, `CSV columns: ${schema.filter(([, , k]) => k !== "ro").map(([k]) => k).join(", ")}. Separate list values with ";".`),
    msg,
    h("table", { class: "grid" },
      h("thead", {}, h("tr", {}, ...schema.map(([, label]) => h("th", {}, label)), h("th", {}))),
      tbody));
}

async function renderDocuments() {
  const body = $("setupBody");
  const docs = await api("/api/admin/documents/list");
  const msg = h("p", { class: "result", role: "status" });
  const file = h("input", { type: "file", accept: ".pdf,.csv,.json,.txt", required: true });
  const type = h("select", {}, h("option", { value: "manual" }, "A machine manual (PDF)"),
    h("option", { value: "ticket" }, "Past repair tickets (spreadsheet)"),
    h("option", { value: "chat" }, "Repair chat history (text file)"));
  const mtype = h("input", { placeholder: "e.g. CNC, pump, loom" });
  const title = h("input", { placeholder: "e.g. CNC machine manual" });
  const form = h("form", { onsubmit: async (e) => {
    e.preventDefault();
    const fd = new FormData();
    fd.append("file", file.files[0]);
    fd.append("source_type", type.value);
    fd.append("machine_type", mtype.value);
    fd.append("title", title.value);
    msg.textContent = "Reading the document…";
    try {
      const r = await api("/api/admin/documents/upload", { method: "POST", body: fd });
      await renderDocuments();
      $("setupBody").querySelector(".result").textContent = r.status === "indexed"
        ? `Done. The assistant can now use "${r.filename}".`
        : `Could not read it: ${r.error}`;
    } catch (err) { msg.textContent = err.message; }
  } },
    h("p", { class: "hint", style: "margin-top:0" },
      "Add your own manuals, past tickets and repair chats. The assistant reads them and uses "
      + "them to answer operators — and always says which document an answer came from."),
    h("div", { class: "row" },
      h("label", {}, "1. Choose a file", file),
      h("label", {}, "2. What is it?", type)),
    h("div", { class: "row" },
      h("label", {}, "3. Which machine? (for manuals)", mtype),
      h("label", {}, "A short name for it", title)),
    h("button", { class: "primary", type: "submit" }, "Add to the assistant"));

  body.replaceChildren(form, msg,
    h("h3", {}, docs.length ? "Documents the assistant can read" : ""),
    h("table", { class: "grid" },
    h("thead", {}, h("tr", {}, ...["Document", "Type", "Machine", "Status", "Added", ""].map((x) => h("th", {}, x)))),
    h("tbody", {}, ...(docs.length ? docs.map((d) => h("tr", {},
      h("td", {}, d.filename),
      h("td", {}, { manual: "Manual", ticket: "Tickets", chat: "Repair chats" }[d.source_type] || d.source_type),
      h("td", {}, d.machine_type || d.machine_id || "–"),
      h("td", { class: d.status === "indexed" ? "ok" : "bad" },
        d.status === "indexed" ? "Ready" : "Failed", d.error ? h("div", { class: "s" }, d.error) : null),
      h("td", {}, fmtTime(d.indexed_at || d.uploaded_at)),
      h("td", { class: "actions" },
        d.blob_ref ? h("button", { onclick: async () => {
          msg.textContent = "Re-indexing…";
          try { await api(`/api/admin/documents/${encodeURIComponent(d.id)}/reindex`, { method: "POST" }); renderDocuments(); }
          catch (e) { msg.textContent = e.message; }
        } }, "Refresh") : null, " ",
        h("button", { class: "danger", onclick: async () => {
          if (!confirm(`Remove "${d.filename}" so the assistant no longer uses it?`)) return;
          await api(`/api/admin/documents/${encodeURIComponent(d.id)}`, { method: "DELETE" });
          renderDocuments();
        } }, "Remove"))))
      : [h("tr", {}, h("td", { colspan: 6, class: "empty" }, "No documents yet. Add your first one above."))]))));
}

// Agent: how operators reach it and how it sounds. Applies to the next call.
async function renderAgent() {
  const body = $("setupBody");
  const r = await api("/api/admin/settings/runtime");
  const msg = h("p", { class: "result", role: "status" });
  const check = (key) => { const i = h("input", { type: "checkbox" }); i.checked = !!r[key]; return i; };
  const select = (key, options) => {
    const s = h("select", {}, ...options.map(([v, label]) => h("option", { value: v }, label)));
    s.value = r[key] ?? options[0][0];
    return s;
  };
  const sens = [["low", "Low"], ["high", "High"]];
  const f = {
    chat_enabled: check("chat_enabled"),
    call_enabled: check("call_enabled"),
    live_voice: select("live_voice", (r.choices?.live_voice || ["Puck"]).map((v) => [v, v])),
    live_language_hint: select("live_language_hint", [["", "Automatic (mixed Tamil and English)"],
      ["ta-IN", "Tamil"], ["en-IN", "English (India)"]]),
    greeting: h("input", { value: r.greeting || "", maxlength: 300,
      placeholder: "Empty: a short Tanglish greeting that asks which machine" }),
    vad_start_sensitivity: select("vad_start_sensitivity", sens),
    vad_end_sensitivity: select("vad_end_sensitivity", sens),
    vad_silence_ms: h("input", { type: "number", min: 200, max: 3000, step: 50, value: r.vad_silence_ms }),
  };
  const field = (label, input, hint) => h("div", { class: "row" },
    h("label", { style: "flex:1" }, label, input, hint ? h("span", { class: "hint" }, hint) : null));
  const tick = (label, input, hint) => h("div", { class: "row" },
    h("label", { class: "tick" }, input, " ", label), hint ? h("span", { class: "hint" }, hint) : null);

  body.replaceChildren(h("form", { class: "narrow", onsubmit: async (e) => {
    e.preventDefault();
    const data = {
      chat_enabled: f.chat_enabled.checked, call_enabled: f.call_enabled.checked,
      live_voice: f.live_voice.value, live_language_hint: f.live_language_hint.value,
      greeting: f.greeting.value, vad_start_sensitivity: f.vad_start_sensitivity.value,
      vad_end_sensitivity: f.vad_end_sensitivity.value, vad_silence_ms: Number(f.vad_silence_ms.value),
    };
    try { await api("/api/admin/settings/runtime", { method: "PUT", json: data }); msg.textContent = "Saved. Applies to the next call or chat."; }
    catch (err) { msg.textContent = err.message; }
  } },
    h("h3", {}, "How operators reach the agent"),
    tick("Call (speak)", f.call_enabled, "Voice through the phone or headset microphone."),
    tick("Chat (type)", f.chat_enabled, "Same agent, sources, read-back and safety rules, by text."),
    h("h3", {}, "Voice and language"),
    field("Voice", f.live_voice),
    field("Language", f.live_language_hint, "Automatic lets operators mix Tamil and English."),
    field("Greeting", f.greeting),
    h("h3", {}, "Listening in noise"),
    field("Start of speech sensitivity", f.vad_start_sensitivity, "Low ignores more background noise."),
    field("End of speech sensitivity", f.vad_end_sensitivity, "Low waits longer before replying."),
    field("Pause before replying (ms)", f.vad_silence_ms, "Longer suits slow or interrupted speech."),
    h("button", { class: "primary", type: "submit" }, "Save agent settings"), msg));
}

async function renderRules() {
  const body = $("setupBody");
  const r = await api("/api/admin/settings/runtime");
  const fields = [
    ["plant_name", "Plant name", "text"],
    ["supervisor_contact", "Supervisor WhatsApp number or Telegram chat", "text"],
    ["downtime_escalation_minutes", "Escalate when downtime exceeds (minutes)", "number"],
    ["retrieval_min_score", "Minimum source relevance (0 to 1)", "number"],
    ["max_session_seconds", "Maximum call length (seconds)", "number"],
    ["unintelligible_limit", "Offer supervisor after this many unclear turns", "number"],
  ];
  const inputs = {};
  const msg = h("p", { class: "result", role: "status" });
  body.replaceChildren(h("form", { class: "narrow", onsubmit: async (e) => {
    e.preventDefault();
    const data = {};
    for (const [k, , type] of fields) data[k] = type === "number" ? Number(inputs[k].value) : inputs[k].value;
    try { await api("/api/admin/settings/runtime", { method: "PUT", json: data }); msg.textContent = "Saved."; }
    catch (err) { msg.textContent = err.message; }
  } },
    ...fields.map(([k, label, type]) => {
      inputs[k] = h("input", { type, step: k === "retrieval_min_score" ? "0.01" : "1", value: r[k] ?? "" });
      return h("div", { class: "row" }, h("label", { style: "flex:1" }, label, inputs[k]));
    }),
    h("button", { class: "primary", type: "submit" }, "Save rules"), msg));
}

// ---------------------------------------------------------------- join link
$("joinForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const days = Math.max(1, Math.min(90, Number($("joinHours").value) || 14));
  const r = await api("/api/operator/link", { json: { label: $("joinLabel").value, hours: days * 24 } });
  const qr = h("div", {});
  qr.innerHTML = r.qr_svg; // generated by our server from our own URL
  $("joinOut").replaceChildren(h("div", { class: "qr" }, qr,
    h("div", {}, h("p", {}, h("strong", {}, r.label || "Operator phone"), ` · works for ${days} days`),
      h("p", { class: "hint" }, "Point the phone camera at this code, or copy the link and send it."),
      h("code", {}, r.url), h("p", {},
        h("button", { class: "primary", onclick: () => navigator.clipboard?.writeText(r.url) }, "Copy link")))));
});

// ---------------------------------------------------------------- boot
async function boot() {
  try {
    const me = await api("/api/auth/me");
    $("plant").textContent = me.plant;
    $("logout").hidden = !!me.open;  // no passcode in open/demo mode, so no sign-out
  } catch { return; }
  $("login").hidden = true;
  $("app").hidden = false;
  connectEvents();
  await Promise.all([loadCalls(), refreshApprovalCount()]);
  showTab(location.hash.slice(1) || "calls");
}

boot();
