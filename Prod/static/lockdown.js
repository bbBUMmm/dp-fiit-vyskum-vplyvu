/* lockdown.js -- the screen lock on every pupil page after the login
 * (the rules and the reasons are in app/lockdown.py).
 *
 *   gate     after every page load the page asks for full screen with one click
 *            (a browser allows full screen only after a click); content hidden
 *   watch    leaving the page in any way is reported at once: another tab, window
 *            or app (visibility, focus), leaving full screen, closing or leaving
 *            the page, coming back from history, an extension's frame or element
 *   locked   the server answers "locked": the page shows who to call; the server
 *            refuses the pupil's work (423) until the teacher unlocks
 *   released the teacher ended the session: full screen off; in Safe Exam Browser
 *            the quit address closes SEB
 *
 * Reports are queued with a sequence number and sent with every heartbeat (5 s)
 * until the server acknowledges them, so cutting the network for a moment only
 * delays the lock. In Safe Exam Browser there is no gate: SEB is full screen and
 * locked down by itself; the watch runs all the same.
 *
 * Without protection (the teacher chose "Bez ochrany", mode "none"): no gate, no
 * watch, no blocked keys; the heartbeat only brings the end of the session. The
 * mode comes from the login (pupil.js) and every heartbeat confirms it.
 */
(function () {
  "use strict";
  const P = window.Pupil;
  if (!P || !P.token) return;

  const BEAT_MS = 5000, BEAT_LOCKED_MS = 2000;
  const inSeb = P.inSeb();
  const page = Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
  const navEntry = (performance.getEntriesByType && performance.getEntriesByType("navigation")[0]) || null;
  const nav = navEntry ? navEntry.type : "navigate";
  const root = document.documentElement;
  const fsSupported = !inSeb && !!(document.fullscreenEnabled || document.webkitFullscreenEnabled);

  let armed = inSeb, fsFailed = false, locked = false, released = false, gone = false;
  let seq = 0, queue = [], timer = null, sending = false, wake = null;
  let refused = false;                      // the page's own work got a 423 while locked
  let off = P.lockMode() === "none";        // a session without protection
  let tag = "", layer = null;

  // its own styles: the test page does not load style.css (as consent.js)
  const CSS = `
.lock-layer{position:fixed;inset:0;z-index:2147483000;display:grid;place-items:center;padding:20px;overflow:auto;
  background:var(--bg,#ededf1);font:16px/1.55 var(--font,system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif);color:var(--ink,#0c0c14)}
.lock-layer[hidden]{display:none!important}
.lock-card{position:relative;overflow:hidden;max-width:560px;width:100%;background:var(--surface,#fff);border:1px solid var(--line,#dfdfe6);border-radius:18px;
  box-shadow:var(--shadow,0 10px 28px rgba(12,12,20,.07));padding:32px 32px 28px;text-align:left}
.lock-card::before{content:"";position:absolute;left:0;right:0;top:0;height:4px;background:var(--brand,linear-gradient(135deg,#10348c,#1450b0 52%,#701888))}
.lock-eyebrow{font-family:var(--mono,ui-monospace,monospace);font-size:.68rem;font-weight:500;letter-spacing:.14em;text-transform:uppercase;color:var(--muted,#5f6075);margin:0 0 8px}
.lock-card h1{font-family:var(--display,Georgia,serif);font-weight:400;font-size:2.1rem;line-height:1.08;letter-spacing:-.01em;margin:0 0 14px}
.lock-card p{margin:0 0 10px}
.lock-card ul{margin:6px 0 14px 1.2em;padding:0}
.lock-card li{margin:4px 0}
.lock-card li::marker{color:var(--primary,#1450b0)}
.lock-btn{display:inline-flex;align-items:center;justify-content:center;margin-top:12px;min-height:48px;padding:12px 22px;border:0;border-radius:10px;cursor:pointer;text-decoration:none;
  font:600 1rem/1.2 var(--font,system-ui,sans-serif);background:var(--primary,#1450b0);color:var(--primary-ink,#fff)}
.lock-btn:hover{background:var(--primary-hover,#0f3f8f)}
.lock-btn:focus-visible{outline:none;box-shadow:var(--focus,0 0 0 3px rgba(20,80,176,.28))}
.lock-warn{padding:10px 12px;border-radius:10px;background:var(--warn-soft,#fbefd9);color:var(--warn,#985a00);font-weight:600;font-size:.94rem}
.lock-locked .lock-card{text-align:center}
.lock-locked .lock-card::before{background:var(--bad,#b42318)}
.lock-locked h1{color:var(--bad,#b42318)}
.lock-icon{display:inline-grid;place-items:center;width:60px;height:60px;border-radius:50%;margin-bottom:14px;background:var(--bad-soft,#fbe7e5);color:var(--bad,#b42318)}
.lock-reason{font-weight:600}
.lock-tag{font-size:1.05rem;margin-top:14px!important}
.lock-tag b{display:inline-block;margin-left:6px;padding:4px 12px;border-radius:8px;background:var(--surface-2,#f4f4f7);border:1px solid var(--line,#dfdfe6);
  font-size:1.35rem;letter-spacing:.08em;font-family:var(--mono,ui-monospace,Consolas,monospace)}`;

  const isFs = () => !!(document.fullscreenElement || document.webkitFullscreenElement);
  // after pagehide the page is going away: what it still fires (hidden, blur,
  // full screen off) is the unload itself; the server's rule decides (reload or leave)
  const leaving = () => P.navigating || released || gone;

  // ------------------------------------------------------------------ the layer
  function el(tagName, attrs, ...kids) {
    const e = document.createElement(tagName);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "text") e.textContent = v; else if (k === "class") e.className = v;
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
    }
    kids.flat().forEach((c) => c && e.appendChild(typeof c === "string" ? document.createTextNode(c) : c));
    return e;
  }

  function setInert(on) {
    for (const c of Array.from(document.body.children)) {
      if (c === layer) continue;
      if (on) c.setAttribute("inert", ""); else c.removeAttribute("inert");
    }
  }

  function show(kind, build) {
    if (!layer) {
      document.head.appendChild(el("style", { text: CSS }));
      layer = el("div", { id: "lock-layer", class: "lock-layer", role: "alertdialog", "aria-modal": "true", "data-own": "1" });
      document.body.appendChild(layer);
    }
    layer.className = "lock-layer lock-" + kind;
    layer.replaceChildren(el("div", { class: "lock-card" }, build()));
    layer.hidden = false;
    setInert(true);
    const b = layer.querySelector("button");
    if (b) b.focus();
  }

  function hide() {
    if (layer) layer.hidden = true;
    setInert(false);
  }

  function showGate() {
    show("gate", () => [
      el("p", { class: "lock-eyebrow", text: "Class Lab" }),
      el("h1", { text: "Hodina je na celú obrazovku" }),
      el("p", { text: "Kým učiteľ hodinu neukončí, zostaň na tejto stránke:" }),
      el("ul", {},
        el("li", { text: "nezatváraj okno ani kartu a neprepínaj na iné okno či aplikáciu," }),
        el("li", { text: "nestláčaj Esc a neopúšťaj celú obrazovku," }),
        el("li", { text: "neodchádzaj na inú stránku a nepoužívaj iné zariadenie." })),
      el("p", { class: "lock-warn", text: "Ak to urobíš, hodina sa ti zamkne a odomknúť ťa môže len učiteľ." }),
      el("button", { class: "lock-btn", type: "button", onclick: enter },
        fsSupported ? "Pokračovať na celej obrazovke" : "Rozumiem, pokračovať"),
    ]);
  }

  // a padlock, drawn (the page has no images)
  function lockIcon() {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    const attrs = { viewBox: "0 0 24 24", width: "28", height: "28", fill: "none", stroke: "currentColor",
                    "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round" };
    for (const [k, v] of Object.entries(attrs)) svg.setAttribute(k, v);
    const body = document.createElementNS(NS, "rect");
    for (const [k, v] of Object.entries({ x: "4.5", y: "10.5", width: "15", height: "10", rx: "2" })) body.setAttribute(k, v);
    const arc = document.createElementNS(NS, "path");
    arc.setAttribute("d", "M8 10.5V7.5a4 4 0 0 1 8 0v3");
    svg.append(body, arc);
    return svg;
  }

  function showLocked(reason) {
    show("locked", () => [
      el("div", { class: "lock-icon", "aria-hidden": "true" }, lockIcon()),
      el("h1", { text: "Hodina je zamknutá" }),
      el("p", { class: "lock-reason", text: reason || "Odišiel/odišla si z okna hodiny." }),
      tag ? el("p", { class: "lock-tag" }, "Tvoje číslo: ", el("b", { text: tag })) : null,
      el("p", { text: "Zavolaj učiteľa — odomkne ťa na svojej obrazovke. Potom pokračuješ tam, kde si skončil/a." }),
    ]);
  }

  function showSeb(data) {
    show("seb", () => [
      el("h1", { text: "Táto hodina beží v Safe Exam Browseri" }),
      el("p", { text: inSeb
        ? "Safe Exam Browser má inú konfiguráciu, než táto hodina čaká. Zavolaj učiteľa."
        : "Otvor ju v aplikácii Safe Exam Browser. Ak sa po kliknutí nič nestane, na tomto počítači nie je nainštalovaná — zavolaj učiteľa." }),
      !inSeb && data && data.sebUrl ? el("a", { class: "lock-btn", href: data.sebUrl, text: "Otvoriť v Safe Exam Browseri" }) : null,
    ]);
  }

  // ------------------------------------------------------------- full screen, gate
  async function enter() {
    if (fsSupported && !isFs()) {
      try {
        if (root.requestFullscreen) await root.requestFullscreen({ navigationUI: "hide" });
        else if (root.webkitRequestFullscreen) await root.webkitRequestFullscreen();
      } catch (_) {
        fsFailed = true;
        report("fs_failed");
      }
      // Chrome: Esc, Alt+Tab, Ctrl+W ... go to the page; leaving needs a long Esc
      try { if (navigator.keyboard && navigator.keyboard.lock) await navigator.keyboard.lock(); } catch (_) {}
    }
    keepAwake();
    armed = true;
    if (!locked) hide();
    beat();
  }

  async function keepAwake() {
    try {
      if ("wakeLock" in navigator && !wake && document.visibilityState === "visible") {
        wake = await navigator.wakeLock.request("screen");
        wake.addEventListener("release", () => { wake = null; });
      }
    } catch (_) { /* a phone in power saving: the screen may sleep (that locks) */ }
  }

  // ------------------------------------------------------------------- reports
  const LOCKING = new Set(["hidden", "blur", "fullscreen", "extension", "restored"]);
  const REASON = {
    hidden: "Opustil/a si okno hodiny (iná karta, okno alebo aplikácia).",
    blur: "Klikol/a si mimo okna hodiny.",
    fullscreen: "Opustil/a si režim celej obrazovky.",
    extension: "Do stránky vstúpilo rozšírenie prehliadača.",
    restored: "Vrátil/a si sa na stránku hodiny z inej stránky.",
  };

  function report(kind, detail) {
    if (released || off) return;
    queue.push({ seq: ++seq, kind, detail: detail || "" });
    if (LOCKING.has(kind) && !locked) { locked = true; showLocked(REASON[kind]); }
    beat();
  }

  function state() {
    return { vis: document.visibilityState, fs: fsSupported ? isFs() : null, armed: armed && !fsFailed };
  }

  async function beat() {
    if (released || sending) return;
    sending = true;
    try {
      const out = await P.request("/api/p/guard", { page, nav, events: queue, state: state() }, { noFollow: true });
      queue = queue.filter((e) => e.seq > (out.ack || 0));
      if (out.tag) tag = out.tag;
      if (out.released) { release(); return; }
      if (out.mode) setMode(out.mode);
      if (out.locked) { if (!locked || !layer || layer.hidden || !layer.classList.contains("lock-locked")) { locked = true; showLocked(out.reason); } }
      else if (locked) { locked = false; unlocked(); }
    } catch (e) {
      if (e && e.data && e.data.seb) showSeb(e.data);
      /* offline: the queue waits for the next beat */
    } finally {
      sending = false;
      schedule();
    }
  }

  // a second look besides the events (a script can swallow an event): the page
  // must have the focus and be visible at every heartbeat
  function poll() {
    if (off || leaving() || locked || !armed) return;
    if (document.visibilityState !== "visible") report("hidden", "kontrola");
    else if (typeof document.hasFocus === "function" && !document.hasFocus()) report("blur", "kontrola");
  }

  function schedule() {
    clearTimeout(timer);
    if (!released) timer = setTimeout(() => { poll(); beat(); }, locked ? BEAT_LOCKED_MS : BEAT_MS);
  }

  function unlocked() {
    if (refused) {
      // the page could not start or save while locked: start it again where the
      // server has the pupil (a reload, not leaving)
      P.navigating = true;
      location.reload();
      return;
    }
    if (inSeb || !fsSupported || isFs()) { hide(); return; }
    armed = false;                          // full screen again needs a click
    showGate();
  }

  // the server's word on the protection (the stored mode may be from another session)
  function setMode(m) {
    P.setLockMode(m);
    const nowOff = m === "none";
    if (nowOff === off) return;
    off = nowOff;
    if (off) {
      queue = [];
      if (!locked) hide();
      return;
    }
    scan();
    if (!armed && !locked) showGate();
  }

  function release() {
    released = true;
    clearTimeout(timer);
    hide();
    try { if (navigator.keyboard && navigator.keyboard.unlock) navigator.keyboard.unlock(); } catch (_) {}
    try { if (isFs()) (document.exitFullscreen || document.webkitExitFullscreen).call(document); } catch (_) {}
    try { if (wake) wake.release(); } catch (_) {}
    P.end();
  }

  // --------------------------------------------------------------------- watch
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") { if (!leaving()) report("hidden"); }
    else keepAwake();
  });
  window.addEventListener("blur", () => { if (!leaving()) report("blur"); });
  const onFs = () => { if (!off && armed && fsSupported && !fsFailed && !isFs() && !leaving()) report("fullscreen"); };
  document.addEventListener("fullscreenchange", onFs);
  document.addEventListener("webkitfullscreenchange", onFs);
  window.addEventListener("pagehide", () => {
    if (off || leaving()) return;
    gone = true;
    // the page is going away without the application sending it: a reload says
    // so from the new page; anything else is leaving (lockdown.py)
    queue.push({ seq: ++seq, kind: "pagehide" });
    try { P.request("/api/p/guard", { page, events: queue }, { noFollow: true, noRelogin: true, keepalive: true }).catch(() => {}); } catch (_) {}
  });
  window.addEventListener("pageshow", (e) => { if (e.persisted) { gone = false; report("restored"); } });
  window.addEventListener("beforeunload", (e) => {
    if (off || leaving() || !armed) return;
    e.preventDefault();
    e.returnValue = "";
  });
  document.addEventListener("contextmenu", (e) => { if (!off) e.preventDefault(); });
  document.addEventListener("keydown", (e) => {
    if (off) return;
    const k = (e.key || "").toLowerCase(), mod = e.ctrlKey || e.metaKey;
    if (k === "f12" || (mod && e.shiftKey && ["i", "j", "c", "k"].includes(k)) || (mod && ["u", "p", "s", "o"].includes(k))) {
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);
  document.addEventListener("drop", (e) => { if (!off) e.preventDefault(); }, true);

  // extensions: the application never creates a frame or a custom element
  const foreign = (n) => n.nodeType === 1 && (n.tagName === "IFRAME" || n.tagName.indexOf("-") > 0) && !(n.closest && n.closest("[data-own]"));
  const seen = new Set();
  function flag(n) {
    if (off) return;
    const t = n.tagName.toLowerCase();
    if (seen.has(t)) return;
    seen.add(t);
    report("extension", t);
  }
  new MutationObserver((recs) => {
    for (const r of recs) for (const n of r.addedNodes) if (foreign(n)) flag(n);
  }).observe(root, { childList: true, subtree: true });

  // ---------------------------------------------------------------------- start
  function scan() {
    for (const n of document.querySelectorAll("iframe, *")) if (foreign(n)) flag(n);
  }

  function start() {
    scan();
    if (!off && !armed && !locked) showGate();
    beat();
  }
  if (document.body) start(); else document.addEventListener("DOMContentLoaded", start);

  window.Lockdown = {
    locked(data) {
      const g = (data && data.guard) || {};
      if (g.tag) tag = g.tag;
      refused = true;
      if (!locked) { locked = true; showLocked(g.reason); }
      schedule();
    },
    seb(data) { showSeb(data); },
    get armed() { return armed; },
    get off() { return off; },
  };
})();
