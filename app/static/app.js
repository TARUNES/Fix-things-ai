// ShopFloor Voice operator screen.
// One session carries live voice (16 kHz PCM up, 24 kHz down) and chat.
// Fallback: live call -> tap-to-talk (browser speech / Gemini clip) -> chat -> HTTP flow.
// The server enforces every rule; this file only renders.
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const LOCALES = { ta: "ta-IN", hi: "hi-IN", en: "en-IN", te: "te-IN", kn: "kn-IN", ml: "ml-IN" };
  const IDLE = { live: "Tap", ptt: "Tap", browser: "Tap", typed: "Type", scripted: "Tap" };
  const PILL = { live: "Live", call: "00:00", ptt: "Push-to-talk", browser: "Browser", typed: "Chat",
    scripted: "Offline" };

  let modes = { voice: "scripted", push_to_talk: false, chat: true, call: true };
  let catalog = [];
  let scenarios = [];
  let language = localStorage.getItem("sfv_lang") || "ta";
  let speakAloud = localStorage.getItem("sfv_speak") === "1";
  let mode = "scripted";
  let presetMachine = null;

  // WebSocket session
  let ws = null;
  let sid = null;
  let connecting = null;
  // live call
  let calling = false;
  let mic = null;
  let player = null;
  let wakeLock = null;
  let callStart = 0;
  let timer = null;
  let uiState = "idle";
  // rendering
  let agentOpen = false;
  let agentBubble = null;
  let heardBubble = null;
  let digest = null;
  let lastWoId = null;
  let pendingCorrection = null;
  // HTTP fallback
  let http = { sid: null, digest: null };

  // ------------------------------------------------------------ small helpers
  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  const label = (state) => {
    const entry = catalog.find((c) => c.code === language);
    return (entry && entry.states && entry.states[state]) || state;
  };

  function setMode(next) {
    mode = next;
    const pill = $("modePill");
    pill.dataset.mode = next;
    if (next !== "call") pill.textContent = PILL[next] || next;
    if (!calling) setState("idle");
  }

  function setState(state) {
    uiState = state;
    $("orb").dataset.state = state;
    $("stateChip").dataset.state = state;
    $("stateText").textContent = state === "idle" ? (IDLE[mode] || "Tap") : label(state);
  }

  function agentSay(text, append) {
    $("agentLine").textContent = append ? $("agentLine").textContent + text : text;
  }
  function heard(text) { $("heardLine").textContent = text; }

  function chips(id, items, cls) {
    const wrap = $(id);
    wrap.innerHTML = "";
    items.forEach((t) => wrap.append(el("span", cls || null, t)));
  }

  function speak(text, force, onEnd) {
    if (!("speechSynthesis" in window) || !text || (calling && !force)) { // never a second voice during a live call
      if (onEnd) onEnd();
      return;
    }
    const u = new SpeechSynthesisUtterance(text);
    u.lang = LOCALES[language] || "ta-IN";
    u.rate = 0.95;
    if (onEnd) { u.onend = onEnd; u.onerror = onEnd; }
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
  }

  // ------------------------------------------------------------ sheets
  const SHEETS = ["readbackSheet", "chatSheet", "moreSheet", "manualSheet"];
  function openSheet(id) {
    SHEETS.forEach((s) => $(s).classList.toggle("hidden", s !== id));
    $("scrim").classList.remove("hidden");
    if (id === "chatSheet") setTimeout(() => $("chatInput").focus(), 50);
  }
  let manualReturn = null; // sheet to reopen when the manual closes (the read-back)
  function closeSheets() {
    const back = !$("manualSheet").classList.contains("hidden") ? manualReturn : null;
    manualReturn = null;
    SHEETS.forEach((s) => $(s).classList.add("hidden"));
    $("scrim").classList.add("hidden");
    if (back) openSheet(back);
  }
  $("scrim").addEventListener("click", closeSheets);
  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", closeSheets));
  $("chatBtn").addEventListener("click", () => { $("chatBtn").removeAttribute("data-badge"); openSheet("chatSheet"); });
  $("moreBtn").addEventListener("click", () => openSheet("moreSheet"));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!$("hazardOverlay").classList.contains("hidden")) hideHazard();
      else closeSheets();
    }
  });

  // ------------------------------------------------------------ chat thread
  function msg(cls, text) {
    const li = el("li", `msg ${cls}`);
    const body = el("span", "body", text);
    li.append(body);
    if (cls === "agent") {
      const say = el("button", "say", "Play");
      say.type = "button";
      say.addEventListener("click", () => speak(body.textContent, true));
      li.append(say);
    }
    $("chatThread").append(li);
    $("chatThread").scrollTop = $("chatThread").scrollHeight;
    if (cls !== "user" && $("chatSheet").classList.contains("hidden")) {
      const n = Number($("chatBtn").dataset.badge || 0) + 1;
      $("chatBtn").dataset.badge = String(Math.min(n, 9));
    }
    return body;
  }
  const sys = (text, kind) => msg(`sys ${kind || ""}`, text);

  // ------------------------------------------------------------ maker manual
  // The real manual page for the reported fault, with the exact sentences
  // boxed, steps that jump to their pages, previous fixes, FAQ and maker links.
  const MANUAL_SRC = /^\/api\/manuals\/[a-z_]+\/page\/\d+\.png$/;
  let manual = null;
  let view = { doc: null, page: 1, zoom: false };

  function marks(id, boxes) {
    const wrap = $(id);
    wrap.innerHTML = "";
    (boxes || []).forEach((b) => {
      const i = document.createElement("i");
      i.style.left = `${b.x * 100}%`; i.style.top = `${b.y * 100}%`;
      i.style.width = `${b.w * 100}%`; i.style.height = `${b.h * 100}%`;
      wrap.append(i);
    });
  }
  function refOf(doc, page) {
    if (!manual) return null;
    return [manual.guide, manual.figure].find((r) => r && r.doc === doc && r.page === page) || null;
  }
  function docOf(id) { return ((manual && manual.docs) || []).find((d) => d.id === id) || null; }
  function labelOf(doc, page) {
    const d = docOf(doc);
    const printed = page + ((d && d.label_offset) || 0);
    return String(printed > 0 ? printed : page);
  }

  function showManual(m) {
    manual = m && (m.guide || (m.past_fixes || []).length) ? m : null;
    $("manualCard").classList.toggle("hidden", !manual);
    if (!manual) return;
    const g = manual.guide;
    $("manualKicker").textContent = g ? `${manual.model} \u00B7 p.${g.label}` : manual.model || "Fixed before";
    $("manualTitle").textContent = g ? g.title : `${manual.past_fixes.length} past fixes`;
    const step = (manual.steps || [])[0];
    $("manualMeta").textContent = step ? step.text : g ? g.doc_title : manual.past_fixes[0].fix;
    const img = $("manualThumb");
    const rbImg = $("rbManualThumb");
    const hasImg = Boolean(g && g.image && MANUAL_SRC.test(g.image));
    [img, rbImg].forEach((i) => {
      if (hasImg) i.src = `${g.image}?scale=0.6`; else i.removeAttribute("src");
      i.parentElement.classList.toggle("hidden", !hasImg);
    });
    if (hasImg) marks("manualThumbMarks", g.highlights);
    chatManual(g);
    // The read-back covers the stage, so it carries its own way into the manual.
    $("rbManualKicker").textContent = $("manualKicker").textContent;
    $("rbManualTitle").textContent = $("manualTitle").textContent;
    $("rbManual").classList.toggle("hidden", !manual);
  }

  // The same manual page, as a picture message in the chat thread (voice or typed).
  let lastChatManual = "";
  function chatManual(g) {
    if (!manual) return;
    const key = g ? `${g.doc}:${g.page}` : `fixes:${manual.machine_id}`;
    if (key === lastChatManual) return;
    lastChatManual = key;
    const li = el("li", "msg agent manual-msg");
    const b = el("button", "manual-bubble");
    b.type = "button";
    b.setAttribute("aria-label", "Open manual page");
    if (g && g.image && MANUAL_SRC.test(g.image)) {
      const fig = el("span", "mb-page");
      const img = document.createElement("img");
      img.src = `${g.image}?scale=1.0`;
      img.alt = `${g.doc_title} page ${g.label}`;
      img.loading = "lazy";
      const mk = el("span", "marks");
      (g.highlights || []).forEach((h) => {
        const i = document.createElement("i");
        i.style.left = `${h.x * 100}%`; i.style.top = `${h.y * 100}%`;
        i.style.width = `${h.w * 100}%`; i.style.height = `${h.h * 100}%`;
        mk.append(i);
      });
      // Crop to the boxed lines: shift the page so the first highlight sits near the top.
      const inner = el("span", "mb-inner");
      inner.append(img, mk);
      const first = (g.highlights || []).reduce((m, h) => Math.min(m, h.y), 1);
      if (first < 1) inner.style.transform = `translateY(-${Math.max(0, first * 100 - 6).toFixed(1)}%)`;
      fig.append(inner);
      b.append(fig);
    }
    b.append(el("strong", null, g ? g.title : "Fixed before"),
      el("span", "mb-meta", g ? `${manual.model} \u00B7 ${g.doc_title} \u00B7 p.${g.label}`
        : (manual.past_fixes[0] || {}).fix || ""));
    const steps = (manual.steps || []).slice(0, 3);
    if (steps.length) {
      const ol = el("ol", "mb-steps");
      steps.forEach((s) => ol.append(el("li", null, `${s.text} (p.${s.label})`)));
      b.append(ol);
    }
    const prev = (manual.past_fixes || [])[0];
    if (prev && g) b.append(el("span", "mb-prev", `Before: ${prev.fix} \u00B7 ${prev.source}`));
    b.addEventListener("click", openManual);
    li.append(b);
    $("chatThread").append(li);
    $("chatThread").scrollTop = $("chatThread").scrollHeight;
  }

  function goPage(doc, page) {
    const d = docOf(doc);
    if (!d) return;
    page = Math.max(1, Math.min(d.pages || page, page));
    view = { ...view, doc, page };
    const ref = refOf(doc, page);
    $("manualPageLabel").textContent = `p.${labelOf(doc, page)}`;
    $("manualSource").textContent = `${d.title} \u00B7 ${d.publisher}${ref && ref.caption ? ` \u00B7 ${ref.caption}` : ""}`;
    $("manualPrev").disabled = page <= 1;
    $("manualNext").disabled = page >= (d.pages || page);
    const ok = d.available;
    $("manualMissing").classList.toggle("hidden", ok);
    $("manualPage").parentElement.classList.toggle("hidden", !ok);
    if (ok) {
      const src = `/api/manuals/${doc}/page/${page}.png`;
      if (MANUAL_SRC.test(src)) $("manualPage").src = `${src}?scale=${view.zoom ? 2.2 : 1.6}`;
      marks("manualMarks", ref ? ref.highlights : []);
    }
    document.querySelectorAll("#manualSteps li").forEach((li) =>
      li.classList.toggle("on", li.dataset.doc === doc && Number(li.dataset.page) === page));
  }

  function openManual() {
    if (!manual) return;
    manualReturn = !$("readbackSheet").classList.contains("hidden") ? "readbackSheet" : null;
    const g = manual.guide;
    $("manualSheetTitle").textContent = g ? g.title : "Fixed before";
    const steps = $("manualSteps");
    steps.innerHTML = "";
    (manual.steps || []).forEach((s, i) => {
      const li = el("li");
      li.dataset.doc = s.doc; li.dataset.page = String(s.page);
      const b = el("button", null);
      b.type = "button";
      b.append(el("b", null, String(i + 1)), el("span", null, s.text), el("em", null, `p.${s.label}`));
      b.addEventListener("click", () => goPage(s.doc, s.page));
      li.append(b);
      steps.append(li);
    });
    const fixes = $("manualFixes");
    fixes.innerHTML = "";
    (manual.past_fixes || []).forEach((f) => {
      const li = el("li", f.same_machine ? "same" : null);
      li.append(el("strong", null, f.fix),
        el("span", null, [f.source, f.machine_id, f.technician, f.parts].filter(Boolean).join(" \u00B7 ")));
      fixes.append(li);
    });
    if (!fixes.children.length) fixes.append(el("li", "muted", "None"));
    const faq = $("manualFaq");
    faq.innerHTML = "";
    (manual.faq || []).forEach((f) => {
      const det = document.createElement("details");
      const sum = document.createElement("summary");
      sum.textContent = f.q;
      const p = el("p", null, `${f.a} `);
      const jump = el("button", "linkish", `p.${f.label}`);
      jump.type = "button";
      jump.addEventListener("click", () => goPage(f.doc, f.page));
      p.append(jump);
      det.append(sum, p);
      faq.append(det);
    });
    const links = $("manualLinks");
    links.innerHTML = "";
    (manual.links || []).filter((l) => /^https:\/\//.test(l.url)).forEach((l) => {
      const a = el("a", `btn ${l.kind === "video" ? "video" : ""}`, l.title);
      a.href = l.url; a.target = "_blank"; a.rel = "noopener noreferrer";
      links.append(a);
    });
    openSheet("manualSheet");
    if (g) goPage(g.doc, g.page);
    else { $("manualMissing").classList.add("hidden"); $("manualPage").parentElement.classList.add("hidden"); }
  }

  $("manualCard").addEventListener("click", openManual);
  $("rbManual").addEventListener("click", openManual);
  $("manualPrev").addEventListener("click", () => goPage(view.doc, view.page - 1));
  $("manualNext").addEventListener("click", () => goPage(view.doc, view.page + 1));
  $("manualZoom").addEventListener("click", () => {
    view.zoom = !view.zoom;
    $("manualZoom").setAttribute("aria-pressed", String(view.zoom));
    $("manualViewport").classList.toggle("zoom", view.zoom);
    goPage(view.doc, view.page);
  });
  $("manualSpeak").addEventListener("click", () => {
    if (!manual) return;
    const text = (manual.steps || []).map((s, i) => `${i + 1}. ${s.text}.`).join(" ");
    const u = "speechSynthesis" in window && text ? new SpeechSynthesisUtterance(text) : null;
    if (!u) return;
    u.lang = "en-IN";
    speechSynthesis.cancel();
    speechSynthesis.speak(u);
  });

  function cite(sources) {
    const names = (sources || []).slice(0, 3).map((s) => s.citation || s.source);
    chips("sourceChips", names);
    if (agentBubble && names.length) {
      const li = agentBubble.closest(".msg");
      if (li && !li.querySelector(".cites")) {
        const wrap = el("div", "cites");
        names.forEach((n) => wrap.append(el("span", null, n)));
        li.append(wrap);
      }
    }
  }

  function quickReplies() {
    const wrap = $("quickReplies");
    wrap.innerHTML = "";
    const entry = catalog.find((c) => c.code === language);
    (entry ? entry.quick_replies : []).forEach((q) => {
      const b = el("button", "quick", q.label);
      b.type = "button";
      b.addEventListener("click", () => sendText(q.text));
      wrap.append(b);
    });
  }

  // ------------------------------------------------------------ read-back
  function showReadback(fields, version, spoken) {
    const dl = $("rbFields");
    dl.innerHTML = "";
    [["Machine", fields.machine], ["Fault", fields.symptom], ["Priority", fields.priority],
     ["Tech", fields.technician || "—"], ["Part", fields.spare || "—"],
     ["Page", fields.manual_page || "—"]].forEach(([k, v]) => {
      dl.append(el("dt", null, k), el("dd", null, String(v)));
    });
    $("rbVersion").textContent = `v${version || 1}`;
    readbackReady(spoken);
    openSheet("readbackSheet");
  }
  function readbackReady(ready) {
    $("rbYes").disabled = !ready;
    $("rbYes").textContent = ready ? "Yes, file" : "Wait";
  }

  function filed(woId, actions) {
    lastWoId = woId;
    closeSheets();
    const wrap = $("resultChips");
    wrap.innerHTML = "";
    (actions || []).forEach((a) => {
      const ok = a.status === "done";
      wrap.append(el("span", ok ? "ok" : "skip", a.short || a.label || a.detail));
    });
    const log = el("button", null, "Log fix");
    log.type = "button";
    log.addEventListener("click", () => {
      openSheet("chatSheet");
      $("chatInput").value = `close WO ${lastWoId} `;
      $("chatInput").focus();
    });
    wrap.append(log);
  }

  // ------------------------------------------------------------ hazard
  function showHazard(reasons, line) {
    closeSheets();
    $("hazardReasons").innerHTML = "";
    (reasons || ["Hazard"]).forEach((r) => $("hazardReasons").append(el("li", null, r)));
    $("hazardMessage").textContent = line || "Stop the machine. Step away.";
    $("hazardOverlay").classList.remove("hidden");
    $("orb").dataset.state = "hazard";
    $("hazardAck").focus();
    if (navigator.vibrate) navigator.vibrate([400, 150, 400]);
    if ("speechSynthesis" in window) speechSynthesis.cancel();
  }
  function hideHazard() { $("hazardOverlay").classList.add("hidden"); }
  $("hazardAck").addEventListener("click", () => {
    hideHazard();
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "hazard_ack" }));
  });

  // ------------------------------------------------------------ server events
  function onCaption(ev) {
    if (ev.role === "agent") {
      agentSay(ev.text, agentOpen);
      if (agentOpen && agentBubble) agentBubble.textContent += ev.text;
      else agentBubble = msg("agent", ev.text);
      agentOpen = true;
      heardBubble = null;
      return;
    }
    agentOpen = false;
    if (ev.whole) return; // typed: already shown
    heard(heardBubble ? $("heardLine").textContent + ev.text : ev.text);
    if (heardBubble) heardBubble.textContent += ev.text;
    else heardBubble = msg("heard", ev.text);
  }

  function onEvent(ev) {
    switch (ev.type) {
      case "ready": sid = ev.sid; break;
      case "state": setState(ev.state); break;
      case "reconnecting": setState("reconnecting"); break;
      case "caption": onCaption(ev); break;
      case "turn_end":
        if (sample) sampleTurnEnd(agentOpen ? $("agentLine").textContent : "");
        else if (agentOpen && speakAloud && !calling) speak($("agentLine").textContent);
        agentOpen = false;
        heardBubble = null;
        break;
      case "interrupted":
        if (player) player.flush();
        if ("speechSynthesis" in window) speechSynthesis.cancel();
        agentOpen = false;
        break;
      case "machine": if (ev.machine_id) $("machineName").textContent = ev.machine_id; break;
      case "sources":
        if (ev.status === "ok") cite(ev.sources);
        else { showManual(null); chips("sourceChips", ["No verified fix"]); sys("No verified fix", "warn"); }
        break;
      case "manual": showManual(ev.manual); break;
      case "readback":
        digest = ev.digest;
        showReadback(ev.fields || {}, ev.version, false);
        break;
      case "readback_spoken":
        readbackReady(true);
        if (sample) sample.readback = true;
        else if (pendingCorrection) {
          const c = pendingCorrection;
          pendingCorrection = null;
          setTimeout(() => sendText(c), 900);
        }
        break;
      case "readback_confirmed": closeSheets(); break;
      case "action":
        if (ev.status === "rejected") sys(`Blocked: ${ev.detail}`, "warn");
        else if (ev.tool === "work_order" && ev.wo_id) {
          filedActions.push({ status: "done", short: `WO #${ev.wo_id}` });
          lastWoId = ev.wo_id;
        } else if (ev.tool === "reservation") filedActions.push({ status: ev.status, short: ev.status === "done" ? "Part reserved" : "No part" });
        else if (ev.tool === "notification") {
          filedActions.push({ status: ev.status, short: ev.status === "done" ? "Tech notified" : "Not notified" });
          filed(lastWoId, filedActions);
          filedActions = [];
          sys(`WO #${lastWoId} filed`, "ok");
          if (sample) sample.filed = true;
        }
        break;
      case "hazard":
        if (sample) sample.hazard = true;
        showHazard(ev.hazards, ev.message);
        sys("Hazard · writes blocked", "danger");
        break;
      case "escalation_status": if (ev.ticket) sys(`Escalation #${ev.ticket}`, "danger"); break;
      case "approval_pending": sys("Fix sent for approval", "ok"); break;
      case "handoff": sys("Too noisy · supervisor offered", "warn"); break;
      case "notice": sys(ev.message || ev.code, "warn"); break;
      case "error":
        if (ev.code === "live_unavailable") {
          stopCall();
          setMode(modes.push_to_talk ? "ptt" : "browser");
          sys("Live off · tap to talk", "warn");
        } else if (ev.code === "session_cap") sys("Time limit", "warn");
        else sys(ev.message || "Error", "warn");
        break;
      case "call_ended": teardown(); break;
      default: break;
    }
  }
  let filedActions = [];

  // ------------------------------------------------------------ session
  async function connect() {
    const r = await fetch("/api/session", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ language, machine_id: presetMachine }),
    });
    if (!r.ok) throw new Error("session");
    const s = await r.json();
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws/call?token=${encodeURIComponent(s.token)}`);
    ws.binaryType = "arraybuffer";
    await new Promise((resolve, reject) => {
      const t = setTimeout(() => reject(new Error("timeout")), 8000);
      ws.onmessage = (m) => {
        if (typeof m.data !== "string") {
          if (player) player.play(m.data);
          if (sample) sample.audio = true;
          return;
        }
        const ev = JSON.parse(m.data);
        if (ev.type === "ready") { clearTimeout(t); resolve(); }
        onEvent(ev);
      };
      ws.onerror = () => { clearTimeout(t); reject(new Error("ws")); };
      ws.onclose = () => { clearTimeout(t); ws = null; if (calling) stopCall(); setState("idle"); };
    });
  }

  async function ensureSession() {
    if (ws && ws.readyState === WebSocket.OPEN) return true;
    if (!connecting) {
      connecting = connect().then(() => true).catch(() => { ws = null; return false; })
        .finally(() => { connecting = null; });
    }
    return connecting;
  }

  async function sendText(text) {
    text = (text || "").trim();
    if (!text) return;
    lastHttpText = text;
    msg("user", text);
    heard(text);
    $("resultChips").innerHTML = "";
    if (await ensureSession()) {
      ws.send(JSON.stringify({ type: "text", text }));
      return;
    }
    setMode("typed");
    await httpTurn(text);
  }

  $("chatForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const v = $("chatInput").value;
    $("chatInput").value = "";
    sendText(v);
  });

  // ------------------------------------------------------------ HTTP fallback
  async function post(path, body) {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const d = data.detail || {};
      const e = new Error(typeof d === "string" ? d : (d.instruction || d.error || "Error"));
      e.code = d.error;
      throw e;
    }
    return data;
  }

  async function httpTurn(text, confidence) {
    try {
      const close = text.match(/^close\s+(?:wo|work\s*order)?\s*#?\s*(\d+)\s*(.+)$/i);
      if (close) {
        await post(`/workorders/${close[1]}/close`, { what_worked: close[2] });
        agentSay("Sent for approval.");
        sys("Fix sent for approval", "ok");
        return;
      }
      if (http.sid && http.digest) {
        if (readbackAnswer(text)) return httpConfirm(text);
        const r = await post("/correct", { session_id: http.sid, correction: text });
        if (r.action === "escalate") return httpHazard(r);
        http.digest = r.digest;
        agentSay(r.read_back);
        msg("agent", r.read_back);
        showReadback(fieldsOf(r.draft), r.version, true);
        return promptYesNo(r.read_back);
      }
      const r = await post("/diagnose", { transcript: text, confidence: confidence ?? 0.95,
        session_id: http.sid, machine_id: presetMachine, language });
      renderHttp(r);
    } catch (err) {
      if (err.code === "hazard_active") return showHazard(["Hazard active"]);
      agentSay(err.message);
      sys(err.message, "warn");
    }
  }

  // Exact one-word answers only: "illa, medium priority" is a correction, not a no.
  const YES = /^(yes|yeah|yep|yup|ok|okay|correct|right|confirm|file it|file|aamaam|aam|aama|sari|file pannunga|haan|han|ha|theek hai|thik hai|ho|avunu|sheri|houdu|athe|ശരി|ஆம்|ஆமாம்|சரி|हाँ|हां)$/i;
  const NO = /^(no|nope|nah|illa|illai|illa illa|nahi|nahin|nako|kadu|beda|alla|ഇല്ല|இல்லை|இல்ல|नहीं|नही)$/i;
  function readbackAnswer(text) {
    const w = String(text).trim().replace(/[.!?,।]+$/g, "").replace(/\s+/g, " ");
    return YES.test(w) ? "yes" : NO.test(w) ? "no" : null;
  }
  function promptYesNo(readBack) {
    $("stateText").textContent = "Say yes / no";
    if (readBack && (speakAloud || mode === "browser" || mode === "ptt")) speak(readBack);
  }
  function fieldsOf(d) {
    return { machine: d.machine_id, symptom: d.symptom, priority: d.priority,
      technician: d.technician, spare: d.part_name, manual_page: d.manual_page };
  }

  function httpHazard(r) {
    http = { sid: null, digest: null };
    agentSay(r.reply);
    showHazard(r.reasons, r.reply);
  }

  async function renderHttp(r) {
    $("clarifyChips").innerHTML = "";
    if (r.intent && r.intent.machine_id) $("machineName").textContent = r.intent.machine_id;
    if (r.action === "escalate") return httpHazard(r);
    agentSay(r.reply || r.question || "");
    agentBubble = msg("agent", r.reply || r.question || "");
    if (speakAloud) speak(r.reply || r.question);
    if (r.action === "clarify") {
      (r.candidates || []).forEach((c) => {
        const b = el("button", null, c.id);
        b.type = "button";
        b.addEventListener("click", async () => {
          $("clarifyChips").innerHTML = "";
          renderHttp(await post("/diagnose", { transcript: lastHttpText, confidence: 1,
            machine_id: c.id, language }));
        });
        $("clarifyChips").append(b);
      });
      return;
    }
    if (r.action === "none") { showManual(null); chips("sourceChips", ["No verified fix"]); return; }
    if (r.action === "diagnose") {
      cite(r.sources);
      showManual(r.manual);
      http.sid = r.session_id;
      const d = await post("/draft", { session_id: r.session_id });
      http.digest = d.digest;
      showReadback(fieldsOf(d.draft), d.version, true);
      promptYesNo(d.read_back || r.reply);
    }
  }
  let lastHttpText = "";

  async function httpConfirm(words) {
    try {
      const body = { session_id: http.sid, digest: http.digest };
      if (words) { body.via = "voice"; body.operator_words = words; }
      const r = await post("/confirm", body);
      http = { sid: null, digest: null };
      agentSay(r.reply);
      msg("agent", r.reply);
      filed(r.work_order.id, r.actions.map((a) => ({ status: a.status,
        short: a.step === "work_order" ? `WO #${r.work_order.id}`
          : a.step === "reservation" ? (a.status === "done" ? "Part reserved" : "No part")
          : (a.status === "done" ? "Tech notified" : "Not notified") })));
    } catch (err) {
      if (err.code === "hazard_active") return showHazard(["Hazard active"]);
      if (err.code === "operator_did_not_agree") {
        agentSay("What should change?");
        msg("agent", "What should change?");
        $("stateText").textContent = "What should change?";
        $("rbYes").disabled = false;
        openSheet("chatSheet");
        $("chatInput").placeholder = "Medium priority";
        return;
      }
      sys(err.message, "warn");
    }
  }

  // ------------------------------------------------------------ Yes / Change
  $("rbYes").addEventListener("click", async () => {
    $("rbYes").disabled = true;
    if (http.sid && http.digest) return httpConfirm();
    if (await ensureSession()) ws.send(JSON.stringify({ type: "confirm" }));
  });
  $("rbChange").addEventListener("click", async () => {
    if (!http.digest && (await ensureSession())) ws.send(JSON.stringify({ type: "correct" }));
    openSheet("chatSheet");
    $("chatInput").placeholder = "Medium priority";
  });

  // ------------------------------------------------------------ live call
  async function startCall() {
    if (!window.ShopFloorAudio || !navigator.mediaDevices) { setMode("typed"); openSheet("chatSheet"); return; }
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    if (!(await ensureSession())) { setMode(modes.push_to_talk ? "ptt" : "browser"); return; }
    try {
      player = new window.ShopFloorAudio.Player();
      await player.start();
      mic = new window.ShopFloorAudio.Mic((frame) => {
        if (ws && ws.readyState === WebSocket.OPEN) ws.send(frame);
      });
      await mic.start();
    } catch (err) {
      await stopCall();
      setMode(err && err.name === "NotAllowedError" ? "typed" : "browser");
      sys(err && err.name === "NotAllowedError" ? "Mic blocked" : "Mic error", "warn");
      return;
    }
    calling = true;
    callStart = Date.now();
    $("callBtn").setAttribute("aria-pressed", "true");
    $("callBtn").setAttribute("aria-label", "End call");
    $("modePill").dataset.mode = "call";
    tickTimer();
    timer = setInterval(tickTimer, 1000);
    try { wakeLock = await navigator.wakeLock?.request("screen"); } catch (_) { wakeLock = null; }
  }

  function tickTimer() {
    const s = Math.floor((Date.now() - callStart) / 1000);
    $("modePill").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }

  async function stopCall() {
    if (sample) { clearTimeout(sample.cap); sample = null; }
    calling = false;
    clearInterval(timer);
    $("callBtn").setAttribute("aria-pressed", "false");
    $("callBtn").setAttribute("aria-label", "Start call");
    if (mic) await mic.stop();
    if (player) await player.stop();
    mic = player = null;
    try { if (wakeLock) await wakeLock.release(); } catch (_) { /* ignore */ }
    wakeLock = null;
    setMode(mode === "call" ? "live" : mode);
  }

  async function teardown() {
    const s = ws;
    ws = null;
    if (s) { try { s.close(); } catch (_) { /* ignore */ } }
    await stopCall();
    setState("idle");
  }

  // ------------------------------------------------------------ tap-to-talk
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recog = null;
  let holding = false;
  let recorder = null;
  let chunks = [];

  function startHold() {
    holding = true;
    $("callBtn").classList.add("holding");
    setState("listening");
    if (SR) {
      recog = new SR();
      recog.lang = LOCALES[language] || "ta-IN";
      recog.interimResults = true;
      recog.onresult = (ev) => {
        let t = "";
        for (const r of ev.results) t += r[0].transcript;
        heard(t);
      };
      recog.onend = () => { const t = $("heardLine").textContent; endHoldUi(); if (t) sendText(t); };
      try { recog.start(); } catch (_) { endHoldUi(); }
      return;
    }
    if (modes.push_to_talk && navigator.mediaDevices && window.MediaRecorder) {
      navigator.mediaDevices.getUserMedia({ audio: true }).then((stream) => {
        if (!holding) { stream.getTracks().forEach((t) => t.stop()); endHoldUi(); return; }
        chunks = [];
        recorder = new MediaRecorder(stream);
        recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
        recorder.onstop = () => { stream.getTracks().forEach((t) => t.stop()); sendClip(new Blob(chunks, { type: recorder.mimeType || "audio/webm" })); };
        recorder.start();
      }).catch(() => { endHoldUi(); setMode("typed"); openSheet("chatSheet"); });
      return;
    }
    endHoldUi();
    setMode("typed");
    openSheet("chatSheet");
  }

  function stopHold() {
    if (!holding) return;
    holding = false;
    if (recog) { try { recog.stop(); } catch (_) { /* ignore */ } recog = null; return; }
    if (recorder && recorder.state === "recording") recorder.stop();
    else endHoldUi();
  }
  function endHoldUi() { holding = false; $("callBtn").classList.remove("holding"); setState("idle"); }

  async function sendClip(blob) {
    endHoldUi();
    if (blob.size < 200) return;
    setState("thinking");
    const form = new FormData();
    form.append("file", blob, "fault.webm");
    form.append("language", language);
    if (presetMachine) form.append("machine_id", presetMachine);
    try {
      const r = await fetch("/diagnose/audio", { method: "POST", body: form });
      const data = await r.json();
      setState("idle");
      if (!r.ok) throw new Error("clip");
      if (data.transcript) { heard(data.transcript); msg("user", data.transcript); lastHttpText = data.transcript; }
      renderHttp(data);
    } catch (_) {
      setState("idle");
      setMode("browser");
      sys("Clip failed", "warn");
    }
  }

  // main button: tap to start, tap again to stop, in every mode. Live mode runs a
  // call; the fallbacks record one report (browser speech also stops on silence).
  // Click also fires for Enter/Space, so the keyboard works the same way.
  const live = () => modes.voice === "live" && mode !== "ptt" && mode !== "browser" && mode !== "typed";
  $("callBtn").addEventListener("click", () => {
    if (calling) { // a live call or a sample call: hang up
      if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "end" }));
      else teardown();
      return;
    }
    if (!live()) {
      if (holding) stopHold();
      else startHold();
      return;
    }
    startCall();
  });

  function level() {
    let v = 0;
    if (calling && uiState === "listening" && mic) v = mic.level();
    else if (uiState === "speaking" && player) v = player.level();
    $("orb").style.setProperty("--level", v.toFixed(3));
    requestAnimationFrame(level);
  }

  // ------------------------------------------------------------ options
  function renderLanguages() {
    const sel = $("langSelect");
    sel.innerHTML = "";
    catalog.forEach((c) => {
      const o = el("option", null, `${c.native} · ${c.name}`);
      o.value = c.code;
      o.selected = c.code === language;
      sel.append(o);
    });
  }
  $("langSelect").addEventListener("change", (e) => {
    language = e.target.value;
    localStorage.setItem("sfv_lang", language);
    quickReplies();
    setState(uiState);
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "language", language }));
  });
  $("speakToggle").checked = speakAloud;
  $("speakToggle").addEventListener("change", (e) => {
    speakAloud = e.target.checked;
    localStorage.setItem("sfv_speak", speakAloud ? "1" : "0");
    if (!speakAloud && "speechSynthesis" in window) speechSynthesis.cancel();
  });
  $("exportBtn").addEventListener("click", () => {
    const id = sid || http.sid;
    if (id) window.open(`/api/calls/${encodeURIComponent(id)}/summary?format=md`, "_blank", "noopener");
    else sys("No call yet", "warn");
  });

  function renderScenarios() {
    const wrap = $("scenarioList");
    wrap.innerHTML = "";
    scenarios.forEach((s) => {
      const b = el("button", "btn");
      b.type = "button";
      b.append(el("b", null, s.lang.toUpperCase()), document.createTextNode(` ${s.label.split("·").pop().trim()}`));
      b.addEventListener("click", () => runScenario(s));
      wrap.append(b);
    });
  }
  // ------------------------------------------------------------ sample calls
  // A sample call runs like a phone call: the call opens and the agent greets,
  // then each operator line is sent only after the agent has finished speaking.
  // After the read-back the script applies its correction (if any) and taps Yes.
  // The call hangs up once the work order is filed, a hazard is raised, or the
  // agent has answered and nothing is left to say. No mic is used.
  const FILE_IT = { ta: "Sari, work order podunga", hi: "Theek hai, work order bana do",
    en: "Okay, please file the work order", te: "Sare, work order veyyandi",
    kn: "Sari, work order haaki", ml: "Sheri, work order idu" };
  let sample = null;

  function sampleTurnEnd(text) {
    const s = sample;
    if (!s) return;
    if (!s.audio && !text) return; // a tool-only turn: wait for the agent to speak
    const spokeAudio = s.audio;
    s.audio = false;
    const next = () => setTimeout(() => sampleStep(s), 700);
    if (spokeAudio) setTimeout(next, (player ? player.remaining() : 0) * 1000);
    else speak(text, true, next); // offline voice: read the reply aloud first
  }

  function sampleSay(s, text) { s.idle = 0; sendText(text); }

  function sampleStep(s) {
    if (s !== sample || !ws) return;
    if (s.filed || s.hazard) return endSampleCall();
    if (!s.started) { s.started = true; return sampleSay(s, s.transcript); }
    if (s.readback) {
      s.readback = false;
      if (s.correction) { const c = s.correction; s.correction = null; return sampleSay(s, c); }
      s.idle = 0;
      msg("user", "✓ Yes");
      $("rbYes").disabled = true;
      ws.send(JSON.stringify({ type: "confirm" }));
      return;
    }
    if (s.reply) { const r = s.reply; s.reply = null; return sampleSay(s, r); }
    // The agent answered without a read-back: ask once to file, then hang up.
    if (s.fileIt && s.idle === 0) { s.idle = 1; sendText(FILE_IT[language] || FILE_IT.en); return; }
    endSampleCall();
  }

  function endSampleCall() {
    setTimeout(() => {
      if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "end" }));
      else teardown();
    }, 900);
  }

  async function runScenario(s) {
    closeSheets();
    hideHazard();
    if (calling || ws) await teardown();
    if (s.lang && s.lang !== language) { $("langSelect").value = s.lang; $("langSelect").dispatchEvent(new Event("change")); }
    pendingCorrection = null;
    http = { sid: null, digest: null };
    digest = null;
    lastHttpText = s.transcript;
    $("chatThread").innerHTML = "";
    $("resultChips").innerHTML = "";
    showManual(null);
    // Create the speaker inside the tap so the browser allows audio.
    if (window.ShopFloorAudio) {
      try { player = new window.ShopFloorAudio.Player(); await player.start(); } catch (_) { player = null; }
    }
    if (!(await ensureSession())) {
      if (player) { await player.stop(); player = null; }
      return runScenarioHttp(s);
    }
    sample = { transcript: s.transcript, correction: s.correction || null, reply: s.reply || null,
      fileIt: s.expect === "fix", started: false, audio: false, readback: false, filed: false,
      hazard: false, idle: 0, cap: setTimeout(endSampleCall, 120000) };
    const me = sample;
    // Normally the greeting's turn end sends the first line; don't wait forever.
    setTimeout(() => { if (sample === me && !me.started) sampleStep(me); }, 8000);
    calling = true;
    callStart = Date.now();
    $("callBtn").setAttribute("aria-pressed", "true");
    $("callBtn").setAttribute("aria-label", "End call");
    $("modePill").dataset.mode = "call";
    tickTimer();
    timer = setInterval(tickTimer, 1000);
    sys(`Sample call · ${s.label}`, "ok");
  }

  // No session at all (server unreachable over WebSocket): plain HTTP, read aloud.
  async function runScenarioHttp(s) {
    msg("user", s.transcript);
    heard(s.transcript);
    await httpTurn(s.transcript, s.confidence);
    if (s.correction && http.digest) setTimeout(() => httpTurn(s.correction), 900);
  }

  // ------------------------------------------------------------ boot
  (async function boot() {
    const host = location.hostname;
    if (!window.isSecureContext && host !== "localhost" && host !== "127.0.0.1" && host !== "[::1]") {
      $("secureWarn").classList.remove("hidden");
    }
    const m = location.pathname.match(/^\/m\/([A-Za-z0-9-]+)\/?$/);
    if (m) { presetMachine = m[1].toUpperCase(); $("machineName").textContent = presetMachine; }
    try {
      const [md, langs, sc, health] = await Promise.all([
        fetch("/api/modes").then((r) => r.json()),
        fetch("/api/languages").then((r) => r.json()),
        fetch("/demo/scenarios").then((r) => r.json()),
        fetch("/health").then((r) => r.json()),
      ]);
      modes = md;
      catalog = langs;
      scenarios = sc;
      $("plantName").textContent = health.plant_name || "Voice";
    } catch (_) {
      setMode("typed");
    }
    if (!catalog.some((c) => c.code === language)) language = "ta";
    renderLanguages();
    renderScenarios();
    quickReplies();
    setMode(modes.voice === "live" ? "live" : (window.SpeechRecognition || window.webkitSpeechRecognition) ? "browser"
      : modes.push_to_talk ? "ptt" : "scripted");
    requestAnimationFrame(level);
    // ?say=<report> sends one typed report on load (same path as the chat box);
    // &manual opens the manual viewer once it arrives. Used for demos and screenshots.
    const qp = new URLSearchParams(location.search);
    const say = (qp.get("say") || "").slice(0, 300);
    if (say) {
      await sendText(say);
      if (qp.has("manual")) {
        for (let i = 0; i < 40 && !manual; i++) await new Promise((r) => setTimeout(r, 200));
        openManual();
      }
    }
  })();
})();
