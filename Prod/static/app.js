/* app.js -- the pupil's lesson (the kit's exercise client, in the class session).
 *
 * Several things here matter for the research rather than for the user:
 *
 *   1. The first keystroke on a task is reported to the server. Without it,
 *      "time to first prompt" cannot distinguish a pupil who read the task for
 *      ninety seconds from one who never looked at it.
 *   2. The assistant panel is hidden in condition K, but that is cosmetic --
 *      the server refuses the endpoint as well, and a request from a pupil who
 *      found it anyway is logged as a protocol deviation.
 *   3. Copying out of the assistant panel and pasting into the answer are
 *      reported (counts and lengths only), because "does the pupil just copy the
 *      tool's answer" is one of the questions chapter 5 asks.
 *   4. Interaction counters -- clicks, keystrokes, focus losses, and whether the
 *      time was active, idle or spent in another window -- are sent every 30 s.
 *      They are the raw material of the engagement measures. No content.
 *   5. The self-assessment asks for a confidence, and the slider has no default:
 *      a pre-set 50 % would be recorded as a judgement nobody made.
 *   6. Consent is asked once per class session (pupil.js), before the first task.
 *      The server writes nothing about the pupil until the answer is yes; the
 *      app answers both choices with the same message and runs the same way.
 *
 * New in the merged application: the login is the class session's (pupil.js),
 * and when the teacher switches the class to a test, the page goes there (the
 * assistant is off for the whole class during a test).
 *
 * The teacher launches the tasks (U1-U8) one by one from the dashboard. Until
 * the first one, and whenever the pupil has done every launched one, the page
 * shows that the lesson goes on and fetches the next task by itself when the
 * teacher launches it (the pulse says how many are launched).
 *
 * The teacher's live activity takes the place of the task in the main panel
 * while it runs, with the same assistant panel (G, A): a conversation of its own
 * per showing; the task and its conversation come back when the activity ends.
 * During an animation the assistant is off.
 *
 * The worked solution of a task reaches the pupil only when the teacher shows
 * it to the whole class (the pulse says which one): a box above everything in
 * the main panel until the teacher hides it. The pupil has no button for it.
 *
 * The page follows the teacher every two seconds from the start -- also while
 * the consent question is open -- so a switch to a test needs no reload.
 */
"use strict";

const $ = (id) => document.getElementById(id);
const { h } = window.Activity;
const P = window.Pupil;

const S = {
  config: null,
  task: null,
  typed: false,
  pastedFromAssistant: false,
  self: { choice: null },
  asking: false,
  waiting: false,            // no launched task left for now: the page shows the lesson goes on
  done: false,               // every task launched and done
  composerFor: "task",       // whose draft the assistant's text box holds: the task's or the activity's
  drafts: { task: "", activity: "" },
  released: 0,               // how many tasks the teacher had launched at the last fetch
  activity: { id: null, version: null, revealed: null, view: null, handle: null, shownAt: 0, msVisible: 0, open: false },
  solution: null,            // the solution the teacher shows: "taskId/version", as on the screen
  ready: false,              // consent answered and the first task fetched: the pulse may show things
  online: true,
  leaving: false,
};

// ------------------------------------------------------------------ network
function api(path, body, opts = {}) {
  const full = path.startsWith("/api/p/") ? path : path.replace(/^\/api\//, "/api/p/lesson/");
  return P.request(full, body, Object.assign({ onOffline: () => setOnline(false), onOnline: () => setOnline(true) }, opts));
}

function setOnline(on) {
  if (S.online === on) return;
  S.online = on;
  $("net").classList.toggle("off", !on);
  $("net").textContent = on ? "online" : "offline";
  if (!on) toast("Spojenie sa prerušilo — pokúšam sa znova…", true);
}

let toastTimer = null;
function toast(msg, bad) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = "toast"; }, 3200);
}

$("consent-btn").addEventListener("click", () => P.manageConsent());

async function startApp() {
  S.config = await api("/api/config");
  if (S.config.part !== "lesson") { await P.follow(); return; }
  $("topic").textContent = S.config.topic;
  $("subject").textContent = ({ informatika: "Informatika", matematika: "Matematika", fyzika: "Fyzika" })[S.config.subject] || S.config.subject || "";
  document.title = `${S.config.topic} — hodina`;
  const hasAssistant = S.config.assistantEnabled;
  $("panel-assistant").hidden = !hasAssistant;
  $("workspace").classList.toggle("solo", !hasAssistant);
  $("tabbar").classList.toggle("enabled", hasAssistant);
  $("workspace").classList.toggle("tabbed", hasAssistant);
  $("app").hidden = false;
  startLoops();                                  // follows the teacher while consent is asked, too
  await P.ensureConsent();                       // before the first task is shown
  await loadNext();
  S.ready = true;
  pulse();
}

let logoutArmed = false;
$("logout").addEventListener("click", async () => {
  if (!logoutArmed) {
    logoutArmed = true; $("logout").textContent = "Naozaj odhlásiť?";
    setTimeout(() => { logoutArmed = false; $("logout").textContent = "Odhlásiť"; }, 3000);
    return;
  }
  await flushTelemetry();
  P.logout();
});

// leave for the part the teacher started, after the last counters are sent;
// a lesson that ended takes the pupil straight to the end page
async function leave(closed) {
  if (S.leaving) return;
  S.leaving = true;
  if (closed) { P.end(); return; }
  await sendEngagement();
  await flushTelemetry(true);
  await P.follow();
  S.leaving = false;
}

// ---------------------------------------------------------------- tasks
function setProgress(done, total) {
  const pct = total ? Math.round(100 * done / total) : 0;
  $("progress-bar").style.width = pct + "%";
  $("progress").setAttribute("aria-valuenow", String(done));
  $("progress").setAttribute("aria-valuemax", String(total));
  $("progress-text").textContent = `${done} / ${total} úloh`;
}

// one fetch of the next task at a time: the pulse and the pupil's own answer may
// both ask for it, and every handing out is an episode in the record
let nextBusy = null;
function loadNext() {
  if (!nextBusy) nextBusy = fetchNext().finally(() => { nextBusy = null; });
  return nextBusy;
}

const WAIT_FIRST = "Počúvajte prednášajúceho. Úlohy sa zobrazia automaticky, keď ich učiteľ spustí.";
const WAIT_MORE = "Všetky doteraz spustené úlohy sú hotové. Počúvajte prednášajúceho — ďalšia úloha sa zobrazí automaticky, keď ju učiteľ spustí.";

async function fetchNext() {
  await flushTelemetry();
  const t = await api("/api/next", {});
  hideSelfcheck();
  $("feedback").textContent = ""; $("feedback").className = "feedback";
  S.released = t.released || 0;
  S.waiting = !!t.waiting;
  S.done = !!t.done;
  if (t.waiting) {
    S.task = null;
    setProgress(t.completed, t.total);
    $("waiting-text").textContent = t.released ? WAIT_MORE : WAIT_FIRST;
    $("chat").replaceChildren(h("p", { class: "chat-empty", id: "chat-empty", text: "Asistent ti pomôže s úlohou, keď ju učiteľ spustí." }));
    S.drafts.task = "";
    showView();
    return;
  }
  if (t.done) {
    S.task = null;
    setProgress(t.completed, t.total);
    $("done-text").textContent = t.skipped
      ? `Prešiel/prešla si všetky úlohy (${t.skipped} preskočených). Počkaj na pokyn učiteľa.`
      : "Prešiel/prešla si všetky úlohy. Počkaj na pokyn učiteľa.";
    showView();
    return;
  }
  S.task = t;
  S.typed = false;
  S.pastedFromAssistant = false;
  setProgress(t.completed, t.total);
  $("task-title").textContent = `Úloha ${t.index} z ${t.total}`;
  $("task-kind").hidden = !t.kind;
  $("task-kind").textContent = t.kind === "scaffold" ? "Medzikrok" : t.kind === "harder" ? "Náročnejšia varianta" : "";
  $("task-skill").textContent = t.skillLabel || "";
  $("task-prompt").textContent = t.prompt;
  $("answer").value = "";
  $("answer").classList.toggle("code", /naprogramuj|program|pseudok/i.test(t.prompt));
  $("chat").replaceChildren(h("p", { class: "chat-empty", id: "chat-empty", text: "Sem môžeš napísať otázku k úlohe, na ktorej práve pracuješ." }));
  S.drafts.task = "";
  ["submit", "skip", "answer"].forEach((id) => { const el = $(id); if (el) el.disabled = false; });
  showView();
  if (!S.activity.open) {                     // a running activity keeps the screen
    showTab("panel-task");
    $("answer").focus({ preventScroll: true });
  }
}

// What the main panel shows: the teacher's live activity while it runs, otherwise
// the task, the waiting text or the end. The assistant panel follows it: the
// activity's conversation or the task's, off during an animation.
function showView() {
  const A = S.activity;
  const act = !!A.id;
  A.open = act;
  $("activity-area").hidden = !act;
  $("task-area").hidden = act || !S.task;
  $("waiting").hidden = act || !S.waiting || !!S.task;
  $("done").hidden = act || !S.done || !!S.task;
  $("chat").hidden = act;
  $("act-chat").hidden = !act;
  const mode = act ? "activity" : "task";
  if (S.composerFor !== mode) {               // each keeps its own unsent text
    S.drafts[S.composerFor] = $("prompt").value;
    $("prompt").value = S.drafts[mode] || "";
    S.composerFor = mode;
    autosize($("prompt"));
  }
  const off = animationOn();
  $("assistant-off").hidden = !off;
  $("assistant-off").textContent = !off ? ""
    : S.config.condition === "A" ? "Adaptívny asistent nie je aktívny počas animácií."
    : "Asistent nie je aktívny počas animácií.";
  composerState();
}
function animationOn() {
  const A = S.activity;
  return !!(A.id && A.view && A.view.activity && A.view.activity.type === "animation");
}
// the text box and its button: for the activity on the screen (not an
// animation), else for the task; never while a reply is on its way
function composerState() {
  const canAsk = S.activity.open ? !animationOn() : !!S.task;
  $("prompt").disabled = !canAsk;
  $("send").disabled = !canAsk || S.asking;
  $("prompt").placeholder = animationOn() ? "Asistent je vypnutý" : "Napíš asistentovi…";
}

// the first keystroke is a measurement, not a UI event
$("answer").addEventListener("input", () => {
  if (S.typed || !S.task) return;
  S.typed = true;
  api("/api/event", { kind: "first_keystroke", taskId: S.task.taskId }).catch(() => {});
});

// ------------------------------------------------------- self-assessment
// Self-assessment is deliberate: automatic marking of free-text answers would
// be unreliable, and the graded outcome comes from the test, not from here.
$("submit").addEventListener("click", () => {
  if (!S.task) return;
  if (!$("answer").value.trim()) { $("feedback").textContent = "Najprv napíš odpoveď."; $("feedback").className = "feedback warn"; return; }
  showSelfcheck();
});

function showSelfcheck() {
  S.self.choice = null;
  document.querySelectorAll("#self-choice button").forEach((b) => b.setAttribute("aria-pressed", "false"));
  const c = $("conf"); c.value = "50"; c.classList.add("unset"); c.dataset.touched = "";
  $("conf-val").textContent = "—";
  $("selfcheck-ok").disabled = true;
  $("selfcheck").hidden = false;
  $("submit").disabled = true;
  $("selfcheck").scrollIntoView({ behavior: "smooth", block: "nearest" });
}
function hideSelfcheck() { $("selfcheck").hidden = true; $("submit").disabled = false; }
function selfReady() { $("selfcheck-ok").disabled = !(S.self.choice !== null && $("conf").dataset.touched); }

document.querySelectorAll("#self-choice button").forEach((b) => b.addEventListener("click", () => {
  S.self.choice = b.dataset.v === "1";
  document.querySelectorAll("#self-choice button").forEach((x) => x.setAttribute("aria-pressed", x === b ? "true" : "false"));
  selfReady();
}));
["input", "change"].forEach((evName) => $("conf").addEventListener(evName, () => {
  const c = $("conf"); c.dataset.touched = "1"; c.classList.remove("unset");
  $("conf-val").textContent = c.value + " %";
  selfReady();
}));
$("selfcheck-cancel").addEventListener("click", hideSelfcheck);

$("selfcheck-ok").addEventListener("click", async () => {
  if (!S.task) return;
  $("selfcheck-ok").disabled = true;
  try {
    const r = await api("/api/attempt", {
      taskId: S.task.taskId, answer: $("answer").value.trim(), correct: S.self.choice,
      confidence: parseInt($("conf").value, 10), pastedFromAssistant: S.pastedFromAssistant,
    });
    hideSelfcheck();
    if (r.correct) {
      $("feedback").textContent = "Zaznamenané. Pokračuješ ďalšou úlohou…";
      $("feedback").className = "feedback good";
      setTimeout(() => loadNext().catch((e) => toast(e.message, true)), 900);
    } else {
      $("feedback").textContent = S.config.assistantEnabled
        ? "Zaznamenané. Skús to ešte raz, alebo sa spýtaj asistenta."
        : "Zaznamenané. Skús to ešte raz.";
      $("feedback").className = "feedback warn";
    }
  } catch (e) {
    toast(e.message, true);
    $("selfcheck-ok").disabled = false;
  }
});

let skipArmed = false;
$("skip").addEventListener("click", async () => {
  if (!S.task) return;
  if (!skipArmed) {
    skipArmed = true; $("skip").textContent = "Naozaj preskočiť?";
    setTimeout(() => { skipArmed = false; $("skip").textContent = "Preskočiť úlohu"; }, 3000);
    return;
  }
  skipArmed = false; $("skip").textContent = "Preskočiť úlohu";
  try { await api("/api/skip", { taskId: S.task.taskId }); await loadNext(); }
  catch (e) { toast(e.message, true); }
});

// ------------------------------------------ the teacher's worked solution
// One at a time, for the whole class: shown above the task, the waiting text or
// the activity until the teacher hides it (the pulse carries "taskId/version").
async function syncSolution(cur) {
  const key = cur ? `${cur.taskId}/${cur.version}` : null;
  if (key === S.solution) return;
  if (!key) { S.solution = null; $("teacher-solution").hidden = true; return; }
  let r;
  try { r = await api("/api/p/lesson/solution", undefined, { noFollow: true }); } catch (_) { return; }
  const sol = r.solution;
  if (!sol) { S.solution = null; $("teacher-solution").hidden = true; return; }
  S.solution = `${sol.taskId}/${sol.version}`;
  $("ts-title").textContent = `Riešenie úlohy ${sol.index}` + (sol.skillLabel ? ` · ${sol.skillLabel}` : "");
  $("ts-prompt").textContent = sol.prompt || "";
  $("ts-text").textContent = sol.text || "";
  $("teacher-solution").hidden = false;
  showTab("panel-task");                     // on a phone: the panel with the solution
  $("teacher-solution").scrollIntoView({ behavior: "smooth", block: "start" });
}

// ------------------------------------------------------------ assistant
function bubble(role, text, box) {
  const chat = $(box || "chat");
  const empty = chat.querySelector(".chat-empty");
  if (empty) empty.remove();
  const d = h("div", { class: "msg " + role, text });
  chat.appendChild(d);
  chat.scrollTop = chat.scrollHeight;
  return d;
}

// one text box for both: about the live activity while it is on the screen
// (its own conversation), otherwise about the task
$("send").addEventListener("click", async () => {
  const text = $("prompt").value.trim();
  const A = S.activity;
  const onActivity = A.open && !!A.id;
  if (!text || S.asking || (!onActivity && !S.task) || (onActivity && animationOn())) return;
  const box = onActivity ? "act-chat" : "chat";
  S.asking = true;
  composerState();
  bubble("user", text, box);
  $("prompt").value = "";
  autosize($("prompt"));
  const pending = bubble("assistant", "", box);
  pending.appendChild(h("span", { class: "typing", "aria-label": "Asistent píše" }, h("i"), h("i"), h("i")));
  // every prompt has its own id: one the network lost is kept and written later (pupil.js)
  const asked = Object.assign(onActivity ? { activityId: A.id, version: A.version } : { taskId: S.task.taskId },
                              { prompt: text, clientId: P.newId(), askedAt: Date.now() });
  try {
    const r = await api("/api/ask", onActivity
      ? { activityId: asked.activityId, version: asked.version, prompt: text, clientId: asked.clientId }
      : { taskId: asked.taskId, prompt: text, draft: $("answer").value, clientId: asked.clientId });
    pending.textContent = r.text;
    if (r.degraded) pending.classList.add("warn");
  } catch (e) {
    if (e.status === 0) P.keepUnsent(asked);
    pending.textContent = e.status === 429 ? "Počkaj chvíľu a skús to znova." : (e.message || "Asistent nie je dostupný.");
    pending.classList.add("warn");
  } finally {
    S.asking = false;
    composerState();
    $(box).scrollTop = $(box).scrollHeight;
  }
});
$("prompt").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("send").click(); }
});
function autosize(el) { el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight, 160) + "px"; }
$("prompt").addEventListener("input", () => autosize($("prompt")));

// a new showing of an activity starts a new conversation (the server's too)
function resetActivityChat() {
  $("act-chat").replaceChildren(h("p", { class: "chat-empty", text: "Sem môžeš napísať otázku k aktivite, ktorú máš na obrazovke." }));
  S.drafts.activity = "";
  if (S.composerFor === "activity") { $("prompt").value = ""; autosize($("prompt")); }
}

// ---------------------------------------------------- copy / paste signals
const norm = (s) => (s || "").toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/\s+/g, " ").trim();
function assistantText() {
  return Array.from(document.querySelectorAll("#chat .msg.assistant, #act-chat .msg.assistant")).map((m) => norm(m.textContent)).join(" \n ");
}
function sourceOf(node) {
  const el = node && (node.nodeType === 1 ? node : node.parentElement);
  if (!el) return "other";
  if (el.closest("#chat") || el.closest("#act-chat")) return el.closest(".msg.assistant") ? "assistant" : "other";
  if (el.closest("#task-prompt")) return "task";
  if (el.closest("#answer")) return "answer";
  if (el.closest("#activity-body")) return "activity";
  return "other";
}
// what a copy or a paste happened at: the activity while it is on the screen, else the task
function around() {
  return S.activity.open ? { taskId: null, activityId: S.activity.id }
    : { taskId: S.task ? S.task.taskId : null, activityId: null };
}
document.addEventListener("copy", () => {
  const sel = document.getSelection();
  const text = sel ? String(sel) : "";
  const at = around();
  if (!text.trim() || (!at.taskId && !at.activityId)) return;
  api("/api/event", Object.assign({ kind: "copy", source: sourceOf(sel.anchorNode), chars: text.length }, at)).catch(() => {});
});
function watchPaste(id, target) {
  $(id).addEventListener("paste", (e) => {
    const text = (e.clipboardData || window.clipboardData).getData("text") || "";
    const at = around();
    if (!text || (!at.taskId && !at.activityId)) return;
    const n = norm(text);
    const fromAssistant = n.length >= 8 && assistantText().includes(n.slice(0, 200));
    if (fromAssistant && target === "answer") S.pastedFromAssistant = true;
    api("/api/event", Object.assign({ kind: "paste", target, chars: text.length, fromAssistant }, at)).catch(() => {});
  });
}
watchPaste("answer", "answer");
watchPaste("prompt", "prompt");

// ---------------------------------------------------------- telemetry
const T = { clicks: 0, keys: 0, focusLoss: 0, hiddenMs: 0, activeMs: 0, idleMs: 0, lastInput: Date.now(), last: Date.now() };
const IDLE_AFTER_MS = 30000;
document.addEventListener("pointerdown", () => { T.clicks++; T.lastInput = Date.now(); }, true);
document.addEventListener("keydown", () => { T.keys++; T.lastInput = Date.now(); }, true);
document.addEventListener("scroll", () => { T.lastInput = Date.now(); }, true);
document.addEventListener("visibilitychange", () => { tick(); if (document.hidden) { T.focusLoss++; flushTelemetry(true); } });
window.addEventListener("blur", () => { if (!document.hidden) T.focusLoss++; });
window.addEventListener("pagehide", () => flushTelemetry(true));

function tick() {
  const now = Date.now();
  const dt = Math.min(now - T.last, 60000);
  T.last = now;
  if (document.hidden) T.hiddenMs += dt;
  else if (now - T.lastInput < IDLE_AFTER_MS) T.activeMs += dt;
  else T.idleMs += dt;
  if (S.activity.open && !document.hidden) S.activity.msVisible += dt;
}
async function flushTelemetry(keepalive) {
  tick();
  if (!P.token) return;
  const payload = { taskId: S.task ? S.task.taskId : null, view: currentView(),
                    clicks: T.clicks, keys: T.keys, focusLoss: T.focusLoss,
                    hiddenMs: T.hiddenMs, activeMs: T.activeMs, idleMs: T.idleMs };
  if (!payload.clicks && !payload.keys && !payload.hiddenMs && !payload.activeMs && !payload.idleMs) return;
  T.clicks = T.keys = T.focusLoss = 0; T.hiddenMs = T.activeMs = T.idleMs = 0;
  try { await api("/api/telemetry", payload, { keepalive: !!keepalive, noRelogin: !!keepalive, noFollow: true }); } catch (_) {}
}
function currentView() {
  if (S.activity.open) return "activity";
  if (S.waiting) return "waiting";
  const a = document.querySelector(".workspace .panel.active");
  return a && a.id === "panel-assistant" ? "assistant" : "task";
}

// ------------------------------------------------------- live activity
let pulsing = false;
async function pulse() {
  if (pulsing || S.leaving) return;
  pulsing = true;
  try { await pulseOnce(); } finally { pulsing = false; }
}
async function pulseOnce() {
  let p;
  try { p = await api("/api/pulse", undefined, { noFollow: true }); } catch (_) { return; }
  if (p.closed) { leave(true); return; }
  if (p.part !== "lesson") { leave(false); return; }
  if (!S.ready) return;                       // the consent question is still open
  await syncSolution(p.solution);
  // the teacher launched a task: a waiting page fetches it now
  if (S.waiting && typeof p.released === "number" && p.released !== S.released) {
    loadNext().catch((e) => toast(e.message, true));
  }
  const cur = p.activity;
  const A = S.activity;
  if (!cur) { if (A.id) closeActivity(); return; }
  if (cur.id !== A.id || cur.version !== A.version || cur.revealed !== A.revealed) {
    const fresh = cur.id !== A.id || cur.version !== A.version;
    const view = await api("/api/activity");
    if (!view.activity) return;
    if (fresh) { await sendEngagement(); A.msVisible = 0; resetActivityChat(); }
    A.id = cur.id; A.version = cur.version; A.revealed = cur.revealed; A.view = view;
    renderActivity(view);
    tick();
    showView();
    if (fresh) showTab("panel-task");          // on a phone: the activity, not the chat
  }
}

function renderActivity(view) {
  const A = S.activity;
  if (A.handle && A.handle.destroy) A.handle.destroy();
  $("activity-title").textContent = view.activity.title;
  $("activity-type").textContent = window.Activity.TYPE_LABELS[view.activity.type] || "Aktivita";
  A.handle = window.Activity.render($("activity-body"), view, {
    submit: (response) => api("/api/activity/respond", { activityId: view.activity.id, version: view.version, response })
      .then((r) => { A.view.mine = r.mine; return r; }),
  });
}
// the teacher ended it: back to the task (its text and conversation kept), the
// waiting text or the end
async function closeActivity() {
  await sendEngagement();
  const A = S.activity;
  if (A.handle && A.handle.destroy) A.handle.destroy();
  Object.assign(A, { id: null, version: null, revealed: null, view: null, handle: null, open: false, msVisible: 0 });
  $("activity-body").innerHTML = "";
  resetActivityChat();
  showView();
}
async function sendEngagement() {
  const A = S.activity;
  if (!A.id) return;
  tick();
  const st = (A.handle && typeof A.handle.stats === "function" ? A.handle.stats() : null) || {};
  try {
    await api("/api/activity/engage", { activityId: A.id, version: A.version, steps: st.steps || 0, plays: st.plays || 0,
      predictions: st.predictions || 0, predictionsCorrect: st.predictionsCorrect || 0, msVisible: Math.round(A.msVisible) },
      { noFollow: true });
  } catch (_) {}
}

// ------------------------------------------------------------ mobile tabs
function showTab(id) {
  document.querySelectorAll("#tabbar button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === id ? "true" : "false"));
  document.querySelectorAll(".workspace > .panel").forEach((p) => p.classList.toggle("active", p.id === id));
}
document.querySelectorAll("#tabbar button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

// ---------------------------------------------------------------- loops
let loopsStarted = false;
function startLoops() {
  if (loopsStarted) return;
  loopsStarted = true;
  setInterval(tick, 1000);
  setInterval(() => flushTelemetry(false), 30000);
  pulse();
  setInterval(pulse, 2000);
}

// ---------------------------------------------------------------- boot
(async function boot() {
  if (!P.requireLogin()) return;
  try { await startApp(); }
  catch (e) {
    if (e && e.status === 409) return;          // pupil.js already followed the teacher
    if (e && e.status === 423) return;          // locked: lockdown.js starts the page again after the unlock
    toast(e.message || "Hodinu sa nepodarilo načítať.", true);
    setTimeout(() => location.reload(), 4000);
  }
})();
