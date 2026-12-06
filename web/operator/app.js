import { Mic, Player } from "/audio.js";

const T = {
  ta: {
    hello: "வணக்கம். என்ன பிரச்சனை? பேசலாம் அல்லது எழுதலாம்.",
    voicePlaceholder: "பேசும்போதே எழுதலாம்…",
    idle: "", connecting: "இணைக்கிறேன்…", listening: "கேட்கிறேன்", thinking: "யோசிக்கிறேன்…",
    speaking: "பேசுகிறேன்", reconnecting: "மீண்டும் இணைக்கிறேன்…", ended: "முடிந்தது",
    you: "நீங்கள்", agent: "FixThings", speak: "கேளுங்கள்",
    rbQ: "இது சரியா?", yes: "ஆமாம்", change: "மாற்று",
    machine: "இயந்திரம்", priority: "முன்னுரிமை", technician: "டெக்னீஷியன்", spare: "உதிரி பாகம்",
    outOfStock: "கையிருப்பில் இல்லை",
    details: "விவரம்", sources: "ஆதாரம்", stock: "கையிருப்பு", actions: "நடவடிக்கை",
    openJobs: "திறந்த வேலை", lastRepair: "கடைசி பழுது", status: "நிலை", noOpen: "திறந்த வேலை இல்லை",
    hzTitle: "இயந்திரத்தை நிறுத்துங்கள்",
    hzSub: "பாதுகாப்பாக நிறுத்தி, விலகி நில்லுங்கள். மேற்பார்வையாளருக்கு தெரிவிக்கப்படுகிறது.",
    hzOk: "சரி, நான் பாதுகாப்பாக இருக்கிறேன்", ticket: "எச்சரிக்கை",
    notified: "மேற்பார்வையாளருக்கு தெரிவிக்கப்பட்டது", notNotified: "செய்தி போகவில்லை. நேரில் சொல்லுங்கள்.",
    micDenied: "மைக் அனுமதி தேவை.", needLink: "QR இணைப்பைத் திறக்கவும்.",
    failed: "இணைக்க முடியவில்லை.", busy: "பிறகு முயலுங்கள்.", handoff: "சத்தம் அதிகம். மேற்பார்வையாளரை அழைக்கலாமா?",
    done: "முடிந்தது", noVoice: "உதவியாளர் இப்போது இணைப்பில் இல்லை. மேற்பார்வையாளரிடம் சொல்லுங்கள்.", langBtn: "EN",
    cStatus: "நிலை என்ன?", cStock: "கையிருப்பு", cHistory: "சர்வீஸ் வரலாறு", cList: "இயந்திரங்கள்",
  },
  en: {
    hello: "Hello. What is the problem? You can speak or type.",
    voicePlaceholder: "Type while you talk…",
    idle: "", connecting: "Connecting…", listening: "Listening", thinking: "Thinking…",
    speaking: "Speaking", reconnecting: "Reconnecting…", ended: "Ended",
    you: "You", agent: "FixThings", speak: "Listen",
    rbQ: "Is this right?", yes: "Yes", change: "Change",
    machine: "Machine", priority: "Priority", technician: "Technician", spare: "Spare",
    outOfStock: "out of stock",
    details: "Details", sources: "Sources", stock: "Stock", actions: "Actions",
    openJobs: "Open jobs", lastRepair: "Last repair", status: "Status", noOpen: "No open jobs",
    hzTitle: "Stop the machine",
    hzSub: "Stop it safely and step away. The supervisor is being told.",
    hzOk: "OK, I am safe", ticket: "Alert",
    notified: "Supervisor informed", notNotified: "Message failed. Tell the supervisor in person.",
    micDenied: "Microphone permission is needed.", needLink: "Open the QR link from your supervisor.",
    failed: "Could not connect.", busy: "Try again shortly.", handoff: "Too noisy. Shall I call the supervisor?",
    done: "Done", noVoice: "The assistant is offline right now. Please tell your supervisor.", langBtn: "த",
    cStatus: "Status?", cStock: "Stock", cHistory: "Service history", cList: "Machines", stop: "Stop",
  },
};
T.ta.stop = "நிறுத்து";

// Voice-mode state line, always shown bilingually (Tamil / English).
const VSTATE = {
  listening: "கேட்கிறேன் / Listening", speaking: "பேசுகிறேன் / Speaking",
  thinking: "யோசிக்கிறேன் / Thinking", connecting: "இணைக்கிறேன் / Connecting",
  reconnecting: "இணைக்கிறேன் / Connecting", idle: "", ended: "",
};

const $ = (id) => document.getElementById(id);
const el = {};
for (const id of ["app", "dot", "machine", "status", "speakerToggle", "infoBtn", "lang",
  "thread", "empty", "orb", "hello", "readback", "rbQuestion", "rbFields",
  "btnYes", "btnChange", "notice", "composer", "chips", "form", "text", "mic", "send",
  "voicestage", "vorb", "vstate", "vsub", "vstop",
  "drawer", "drawerTitle", "drawerClose", "drawerBody", "scrim",
  "hazard", "hzTitle", "hzSub", "hzTicket", "hzOk"]) el[id] = $(id);

const params = new URLSearchParams(location.search);
if (params.get("t")) {
  localStorage.setItem("ft_pair", params.get("t"));
  history.replaceState(null, "", location.pathname);
}
let lang = localStorage.getItem("ft_lang") || "ta";
let autoSpeak = localStorage.getItem("ft_speak") !== "0";
let modes = { chat: true, call: true };
let uiState = "idle";
let connected = false;
let micOn = false;
let ws = null;
let sid = null;
let mic = null;
let player = null;
let wakeLock = null;
let agentBubbleEl = null;
let agentOpen = false;
let lastReadback = null;
let reconnects = 0;
let ended = false;
const detail = { status: null, sources: [], stock: [], actions: [], machineList: null, history: null };

const t = (k) => T[lang][k] ?? k;
const buzz = (p) => navigator.vibrate?.(p);

// ---------------------------------------------------------------- text to speech
let voices = [];
const loadVoices = () => { voices = speechSynthesis.getVoices(); };
if ("speechSynthesis" in window) { loadVoices(); speechSynthesis.onvoiceschanged = loadVoices; }
const ttsSupported = "speechSynthesis" in window;

function pickVoice() {
  const want = lang === "ta" ? ["ta-IN", "ta"] : ["en-IN", "en-GB", "en"];
  for (const w of want) { const v = voices.find((x) => x.lang?.toLowerCase().startsWith(w)); if (v) return v; }
  return voices[0] || null;
}
function speak(text, markEl) {
  if (!ttsSupported || !text) return;
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  const v = pickVoice();
  if (v) u.voice = v;
  u.lang = v?.lang || (lang === "ta" ? "ta-IN" : "en-IN");
  if (markEl) {
    markEl.closest(".msg")?.classList.add("speaking");
    u.onend = u.onerror = () => markEl.closest(".msg")?.classList.remove("speaking");
  }
  speechSynthesis.speak(u);
}

// ---------------------------------------------------------------- rendering
function render() {
  document.documentElement.lang = lang;
  el.app.dataset.state = uiState;
  el.hello.textContent = t("hello");
  el.status.textContent = t(uiState);
  el.lang.textContent = t("langBtn");
  el.speakerToggle.setAttribute("aria-pressed", String(autoSpeak));
  el.btnYes.textContent = t("yes");
  el.btnChange.textContent = t("change");
  el.rbQuestion.textContent = t("rbQ");
  el.hzTitle.textContent = t("hzTitle");
  el.hzSub.textContent = t("hzSub");
  el.hzOk.textContent = t("hzOk");
  el.vstop.textContent = t("stop");
  el.vstate.textContent = VSTATE[uiState] ?? "";
  if (lastReadback) renderReadback(lastReadback);
  renderChips();
  syncTextMode();
}

function syncTextMode() {
  el.mic.hidden = !modes.call;
  el.text.hidden = el.send.hidden = !modes.chat;
  el.text.placeholder = micOn ? t("voicePlaceholder") : t("hello").split(".")[0];
  el.composer.hidden = micOn && !modes.chat;
}

function renderChips() {
  const defs = [["cStatus", "status enna?"], ["cStock", "stock irukka?"],
                ["cHistory", "service history sollunga"], ["cList", "enna machines irukku?"]];
  el.chips.replaceChildren(...defs.map(([label, msg]) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "chip"; b.textContent = t(label);
    b.addEventListener("click", () => sendText(msg));
    return b;
  }));
}

function setState(s) {
  if (s === uiState) return;
  if (s === "listening" && micOn) buzz(12);
  uiState = s;
  el.app.dataset.state = s;
  el.status.textContent = t(s);
  el.vstate.textContent = VSTATE[s] ?? "";
}

function notice(msg) { el.notice.textContent = msg || ""; }

function addMessage(role, text) {
  el.empty.hidden = true;
  const li = document.createElement("div");
  li.className = `msg ${role}`;
  const who = document.createElement("span");
  who.className = "who";
  who.textContent = role === "user" ? t("you") : role === "agent" ? t("agent") : "";
  const bubble = document.createElement("div");
  bubble.className = "bubble";
  bubble.textContent = text;
  li.append(who, bubble);
  // Replay button only in text chat; in a voice call Gemini already speaks, so no clutter.
  if (role === "agent" && ttsSupported && !micOn) {
    const sp = document.createElement("button");
    sp.type = "button"; sp.className = "speak";
    sp.setAttribute("aria-label", t("speak"));
    sp.innerHTML = '<svg class="gi" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9H4z"/><path d="M16 9a4 4 0 0 1 0 6"/></svg>';
    sp.addEventListener("click", () => speak(bubble.textContent, sp));
    li.append(sp);
  }
  el.thread.append(li);
  li.scrollIntoView({ block: "end", behavior: "smooth" });
  return bubble;
}

function renderReadback(fields) {
  el.rbFields.replaceChildren();
  const rows = [["machine", fields.machine], ["priority", fields.priority], ["technician", fields.technician]];
  if (fields.spare) rows.push(["spare", fields.spare + (fields.spare_in_stock === false ? ` (${t("outOfStock")})` : "")]);
  for (const [k, v] of rows) {
    const dt = document.createElement("dt"); dt.textContent = t(k);
    const dd = document.createElement("dd"); dd.textContent = v;
    el.rbFields.append(dt, dd);
  }
}

// ---------------------------------------------------------------- detail drawer
function openDrawer() {
  renderDrawer();
  el.drawer.hidden = el.scrim.hidden = false;
}
function closeDrawer() { el.drawer.hidden = el.scrim.hidden = true; }

function sec(title, nodes) {
  if (!nodes.length) return null;
  const s = document.createElement("div"); s.className = "d-sec";
  const h = document.createElement("h3"); h.textContent = title;
  const ul = document.createElement("ul");
  ul.append(...nodes);
  s.append(h, ul);
  return s;
}
function li(main, subText, cls) {
  const li = document.createElement("li");
  const k = document.createElement("span"); k.className = "k"; k.textContent = main;
  if (cls) { const p = document.createElement("span"); p.className = `pill ${cls}`; p.textContent = cls.replace("_", " "); li.append(p, " "); }
  li.append(k);
  if (subText) { const s = document.createElement("div"); s.className = "s"; s.textContent = subText; li.append(s); }
  return li;
}
function renderDrawer() {
  el.drawerTitle.textContent = el.machine.textContent || t("details");
  const body = el.drawerBody;
  body.replaceChildren();
  const st = detail.status;
  if (st) {
    const jobs = (st.open_jobs || []).map((j) => li(`${j.wo_id} · ${j.priority}`, `${j.description} — ${j.assignee}`));
    body.append(sec(t("status"), [li(st.name, "", st.state)]) || "");
    body.append(sec(t("openJobs"), jobs.length ? jobs : [li(t("noOpen"), "")]) || "");
    if (st.last_repair) body.append(sec(t("lastRepair"), [li(st.last_repair.date, `${st.last_repair.what} ${st.last_repair.who ? "— " + st.last_repair.who : ""}`)]) || "");
  }
  body.append(sec(t("sources"), detail.sources.map((s) => li(s.citation, s.snippet))) || "");
  body.append(sec(t("stock"), detail.stock.map((s) => li(s.name, `${s.remaining}`, s.remaining > 0 ? null : null))) || "");
  const acts = detail.actions.map((a) => { const n = li(a.tool.replace(/_/g, " "), a.detail || ""); n.firstChild?.classList; return n; });
  body.append(sec(t("actions"), acts) || "");
  if (!body.children.length) { const p = document.createElement("p"); p.className = "s"; p.textContent = "—"; body.append(p); }
}
function bumpInfo() { if (!el.drawer.hidden) renderDrawer(); }

// ---------------------------------------------------------------- server events
function onCaption(ev) {
  if (ev.role === "agent") {
    if (micOn) {
      // Voice mode: show the assistant's words as subtitles, one sentence per turn.
      el.vsub.textContent = (agentOpen ? el.vsub.textContent : "") + ev.text;
    } else if (agentOpen && agentBubbleEl) {
      agentBubbleEl.textContent += ev.text;
    } else {
      agentBubbleEl = addMessage("agent", ev.text);
    }
    agentOpen = true;
  } else {
    // The operator's own words are not echoed on their screen (they asked for only the
    // assistant's replies in a voice call). Typed messages are shown by sendText instead.
    // Just end the current agent turn so the next reply starts a fresh bubble.
    agentOpen = false;
  }
}

function onEvent(ev) {
  switch (ev.type) {
    case "ready": sid = ev.sid; reconnects = 0; break;
    case "state": setState(ev.state); break;
    case "reconnecting": setState("reconnecting"); break;
    case "caption": onCaption(ev); break;
    case "turn_end":
      // In a voice call Gemini already speaks, so do NOT also read it with browser TTS
      // (that was the double voice). Browser TTS is only for text chat, where there is no audio.
      if (agentOpen && autoSpeak && !micOn && agentBubbleEl) {
        speak(agentBubbleEl.textContent, agentBubbleEl.closest(".msg")?.querySelector(".speak"));
      }
      agentOpen = false;
      break;
    case "interrupted": player?.flush(); if (ttsSupported) speechSynthesis.cancel(); agentOpen = false; break;
    case "machine": el.machine.textContent = ev.machine; break;
    case "machine_status":
      detail.status = ev; el.machine.textContent = ev.name; bumpInfo(); break;
    case "service_history":
      detail.history = ev; bumpInfo(); break;
    case "machine_list":
      detail.machineList = ev; break;
    case "sources":
      if (ev.status === "ok") {
        for (const s of ev.sources || []) if (!detail.sources.some((x) => x.citation === s.citation)) detail.sources.push(s);
        detail.stock = ev.stock || detail.stock;
        if (agentBubbleEl) attachCites(ev.sources);
      }
      bumpInfo(); break;
    case "readback": lastReadback = ev.fields; renderReadback(ev.fields); el.readback.hidden = false; buzz([30, 60, 30]); break;
    case "readback_confirmed": el.readback.hidden = true; lastReadback = null; buzz(40); break;
    case "action":
      detail.actions.push({ tool: ev.tool, status: ev.status, detail: ev.detail });
      if (ev.tool === "notify_technician" && ev.status === "sent") notice(t("done"));
      bumpInfo(); break;
    case "hazard":
      el.readback.hidden = true; el.hzTicket.textContent = ""; el.hazard.hidden = false; el.hzOk.focus();
      buzz([400, 150, 400, 150, 400]); if (ttsSupported) speechSynthesis.cancel(); break;
    case "escalation_status":
      if (!el.hazard.hidden) el.hzTicket.textContent = `${t("ticket")} ${ev.ticket} · ${ev.notified ? t("notified") : t("notNotified")}`;
      break;
    case "handoff": notice(t("handoff")); break;
    case "error": notice(ev.code === "session_cap" ? t("ended") : (ev.message || t("failed"))); break;
    case "call_ended": ended = true; teardown(ev.reason === "live_unavailable" ? "" : ""); break;
  }
}

function attachCites(sources) {
  const msg = agentBubbleEl.closest(".msg");
  if (!msg || msg.querySelector(".chip-cites")) return;
  const wrap = document.createElement("div");
  wrap.className = "chip-cites";
  for (const s of (sources || []).slice(0, 3)) {
    const c = document.createElement("span"); c.className = "cite"; c.textContent = s.citation;
    wrap.append(c);
  }
  if (wrap.children.length) msg.append(wrap);
}

// ---------------------------------------------------------------- session
async function connect() {
  const body = { pair: localStorage.getItem("ft_pair") || undefined };
  const r = await fetch("/api/session", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (r.status === 401) throw new Error("needLink");
  if (!r.ok) throw new Error("failed");
  const s = await r.json();
  el.machine.textContent = s.plant || "FixThings";
  if (s.voice !== "live") notice(t("noVoice"));
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/call?token=${encodeURIComponent(s.token)}`);
  ws.binaryType = "arraybuffer";
  ws.onmessage = (m) => { if (typeof m.data === "string") onEvent(JSON.parse(m.data)); else player?.play(m.data); };
  ws.onclose = (e) => onClose(e);
  await new Promise((res, rej) => {
    const timer = setTimeout(() => rej(new Error("failed")), 8000);
    const prev = ws.onmessage;
    ws.onmessage = (m) => { prev(m); if (typeof m.data === "string" && JSON.parse(m.data).type === "ready") { clearTimeout(timer); res(); } };
  });
  connected = true;
}

async function ensureConnected() {
  if (connected) return true;
  setState("connecting");
  try { await connect(); return true; }
  catch (err) { setState("idle"); notice(t(err.message === "needLink" ? "needLink" : "failed")); return false; }
}

async function onClose(e) {
  ws = null; connected = false;
  if (ended) return;
  if (e.code === 4401) return teardown(t("needLink"));
  if (e.code === 1013) return teardown(t("busy"));
  if (reconnects >= 3) return teardown(t("failed"));
  reconnects += 1; setState("reconnecting"); player?.flush();
  await new Promise((res) => setTimeout(res, 800 * reconnects));
  try { await connect(); } catch { onClose({ code: 0 }); }
}

async function sendText(text) {
  text = (text || "").trim();
  if (!text) return;
  if (!modes.chat) return;
  if (!(await ensureConnected())) return;
  addMessage("user", text);
  ws.send(JSON.stringify({ type: "text", text }));
}

async function toggleMic() {
  if (!modes.call) return;
  if (micOn) { await stopMic(); return; }
  if (ttsSupported) speechSynthesis.cancel(); // only Gemini's voice during a call
  el.vsub.textContent = "";
  if (!(await ensureConnected())) return;
  try {
    player = new Player(); await player.start();
    mic = new Mic((frame) => { if (ws?.readyState === WebSocket.OPEN) ws.send(frame); });
    await mic.start();
  } catch (err) {
    await stopMic();
    notice(err?.name === "NotAllowedError" ? t("micDenied") : t("failed"));
    return;
  }
  micOn = true;
  el.mic.setAttribute("aria-pressed", "true");
  el.app.dataset.call = "1";
  syncTextMode();
  try { wakeLock = await navigator.wakeLock?.request("screen"); } catch { /* ignore */ }
}

async function stopMic() {
  micOn = false;
  el.mic.setAttribute("aria-pressed", "false");
  delete el.app.dataset.call;
  syncTextMode();
  await mic?.stop(); await player?.stop(); mic = player = null;
  try { await wakeLock?.release(); } catch { /* ignore */ }
  wakeLock = null;
}

async function teardown(msg) {
  const sock = ws; ws = null; connected = false;
  sock?.close(); await stopMic();
  if (ttsSupported) speechSynthesis.cancel();
  setState("idle");
  if (msg) notice(msg);
}

// ---------------------------------------------------------------- indicator loop
function tick() {
  let level = 0;
  if (micOn && uiState === "listening") level = mic?.level() ?? 0;
  else if (uiState === "speaking") level = player?.level() ?? 0;
  const lv = level.toFixed(3);
  el.orb.style.setProperty("--level", lv);
  el.vorb.style.setProperty("--level", lv);
  requestAnimationFrame(tick);
}

// ---------------------------------------------------------------- controls
el.form.addEventListener("submit", (e) => { e.preventDefault(); const v = el.text.value; el.text.value = ""; sendText(v); });
el.mic.addEventListener("click", toggleMic);
el.vstop.addEventListener("click", () => {
  // End the whole voice call: tell the server, then tear down (returns to the chat surface).
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "end" }));
  else teardown("");
});
el.send.addEventListener("click", (e) => { e.preventDefault(); const v = el.text.value; el.text.value = ""; sendText(v); });
el.btnYes.addEventListener("click", () => ws?.send(JSON.stringify({ type: "confirm" })));
el.btnChange.addEventListener("click", () => ws?.send(JSON.stringify({ type: "correct" })));
el.hzOk.addEventListener("click", () => { el.hazard.hidden = true; ws?.send(JSON.stringify({ type: "hazard_ack" })); });
el.infoBtn.addEventListener("click", openDrawer);
el.drawerClose.addEventListener("click", closeDrawer);
el.scrim.addEventListener("click", closeDrawer);
el.speakerToggle.addEventListener("click", () => {
  autoSpeak = !autoSpeak; localStorage.setItem("ft_speak", autoSpeak ? "1" : "0");
  el.speakerToggle.setAttribute("aria-pressed", String(autoSpeak));
  if (!autoSpeak && ttsSupported) speechSynthesis.cancel();
});
el.lang.addEventListener("click", () => { lang = lang === "ta" ? "en" : "ta"; localStorage.setItem("ft_lang", lang); render(); });
document.addEventListener("visibilitychange", async () => {
  if (document.visibilityState === "visible" && micOn && !wakeLock) {
    try { wakeLock = await navigator.wakeLock?.request("screen"); } catch { /* ignore */ }
  }
});

fetch("/api/modes").then((r) => r.json()).then((m) => {
  modes = { chat: m.chat, call: m.call };
  el.machine.textContent = m.plant || "FixThings";
  render();
}).catch(render);

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
render();
requestAnimationFrame(tick);
