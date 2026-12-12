// Presenter mode: eight captioned steps over the existing console tabs.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const STEPS = [
    { tab: "overview", target: "impactStrip", text: "A machine stops. The operator's hands are busy and the manual is far away." },
    { tab: "live", target: "liveCalls", text: "The operator speaks in their own language. The agent answers from cited sources." },
    { tab: "floor", target: "floorGrid", text: "Every machine carries its own history: tickets, work orders, repeats." },
    { tab: "calls", target: "callsList", text: "Read-back gate: no spoken read-back and answer, no write." },
    { tab: "alerts", target: "escalationsList", text: "Hazard words lock the session and page the supervisor." },
    { tab: "safety", target: "safetyBody", text: "Every blocked attempt is counted and kept as evidence." },
    { tab: "gaps", target: "gapsList", text: "Unanswered questions become gaps. Eval shows what we still miss." },
    { tab: "overview", target: "impactStrip", text: "Less downtime, and each approved fix feeds the next call." },
  ];
  let step = -1;
  let spotted = null;
  function clearSpot() {
    if (spotted) spotted.classList.remove("spot");
    spotted = null;
  }
  function show(i) {
    step = Math.max(0, Math.min(STEPS.length - 1, i));
    const s = STEPS[step];
    const nav = document.querySelector(`.nav-item[data-tab="${s.tab}"]`);
    if (nav) nav.click();
    clearSpot();
    $("presentStep").textContent = `${step + 1}/${STEPS.length}`;
    $("presentCaption").textContent = s.text;
    $("presentPrev").disabled = step === 0;
    $("presentNext").textContent = step === STEPS.length - 1 ? "Done" : "Next";
    setTimeout(() => {
      if (step < 0) return;
      const t = $(s.target);
      if (!t) return;
      clearSpot();
      spotted = t;
      t.classList.add("spot");
    }, 250);
  }
  function start() {
    $("presentBar").classList.remove("hidden");
    show(0);
  }
  function stop() {
    step = -1;
    clearSpot();
    $("presentBar").classList.add("hidden");
  }
  const running = () => step >= 0;
  $("presentBtn").addEventListener("click", start);
  $("presentClose").addEventListener("click", stop);
  $("presentPrev").addEventListener("click", () => show(step - 1));
  $("presentNext").addEventListener("click", () => (step >= STEPS.length - 1 ? stop() : show(step + 1)));
  document.addEventListener("keydown", (e) => {
    if (!running() || e.target.closest("input,textarea,select")) return;
    if (e.key === "Escape") stop();
    else if (e.key === "ArrowRight") show(step + 1);
    else if (e.key === "ArrowLeft") show(step - 1);
  });
  if (new URLSearchParams(location.search).has("present")) start();
})();
