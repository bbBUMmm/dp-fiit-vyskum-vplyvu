/* pupil.js -- what every pupil page shares: the login, the consent, and
 * following the teacher.
 *
 * The pupil logs in ONCE per class session, with the code of the lesson (on
 * the board) and their own code (on the card). The teacher then switches the
 * class between the parts -- waiting, a test, the lesson -- and every pupil
 * page checks which part is on and goes there. A pupil never chooses a test.
 *
 * The codes are kept in sessionStorage for this tab only: after a restart of
 * the server the page logs in again with them, exactly as the kit's pages did.
 * They are gone when the tab is closed, and the card goes back to the teacher.
 *
 * The screen lock (lockdown.js, app/lockdown.py): a 423 answer means the pupil is
 * locked; in Safe Exam Browser every request carries the proof of the session's
 * configuration (X-Seb-Url, X-Seb-Ck: SEB's JavaScript key for this page).
 * The session's protection ("browser", "seb" or "none") is kept with the codes,
 * so the next page knows it before its first heartbeat.
 */
(function () {
  "use strict";

  const ss = {
    get(k) { try { return sessionStorage.getItem(k); } catch (_) { return null; } },
    set(k, v) { try { sessionStorage.setItem(k, v); } catch (_) {} },
    del(k) { try { sessionStorage.removeItem(k); } catch (_) {} },
  };
  const OUTBOX = "p.outbox";             // prompts the lesson page could not send

  function deviceId() {
    try {
      let d = localStorage.getItem("device");
      if (!d) { d = Math.random().toString(36).slice(2, 10) + Math.random().toString(36).slice(2, 6); localStorage.setItem("device", d); }
      return d;
    } catch (_) { return "nostorage"; }
  }

  class ApiError extends Error {
    constructor(msg, status, data) { super(msg); this.status = status; this.data = data || {}; }
  }

  const P = {
    token: ss.get("p.token"),
    join: ss.get("p.join"),
    code: ss.get("p.code"),
    consent: null,
    state: null,
    ApiError,
  };

  P.loggedIn = () => !!P.token;
  P.lockMode = () => ss.get("p.lock") || "";
  P.setLockMode = (m) => { if (m) ss.set("p.lock", String(m)); };

  // --- Safe Exam Browser -----------------------------------------------------------
  const SEB = window.SafeExamBrowser;
  P.inSeb = () => !!(SEB && SEB.security);
  let sebKey = null;
  function readSebKey() { try { sebKey = SEB.security.configKey || null; } catch (_) { sebKey = null; } }
  if (P.inSeb()) {
    readSebKey();
    // SEB 3.0 for macOS/iPadOS fills the keys only after updateKeys()
    try { if (typeof SEB.security.updateKeys === "function") SEB.security.updateKeys(readSebKey); } catch (_) {}
  }
  P.sebHeaders = function () {
    if (!P.inSeb()) return {};
    if (!sebKey) readSebKey();
    return sebKey ? { "X-Seb-Url": location.href.split("#")[0], "X-Seb-Ck": sebKey } : {};
  };

  // One navigation per page: when the lesson ends while several requests are in
  // flight, the first one decides where the page goes and the rest stay quiet.
  P.navigating = false;
  P.navigate = function (url) {
    if (P.navigating) return;
    P.navigating = true;
    location.replace(url);
  };
  // the end of the session: in Safe Exam Browser the quit address closes SEB
  P.end = function () { P.forget(); P.navigate(P.inSeb() ? "/seb/koniec" : "/?koniec=1"); };

  P.login = async function (join, code) {
    const r = await fetch("/api/p/login", {
      method: "POST", headers: Object.assign({ "Content-Type": "application/json" }, P.sebHeaders()),
      body: JSON.stringify({ joinCode: join, code, device: deviceId() }),
    });
    let data = {};
    try { data = await r.json(); } catch (_) {}
    if (!r.ok) throw new ApiError(data.error || "Prihlásenie zlyhalo.", r.status, data);
    P.token = data.token; P.join = join; P.code = code;
    P.consent = data.consent || null;
    P.state = data.state || null;
    ss.set("p.token", P.token); ss.set("p.join", join); ss.set("p.code", code);
    P.setLockMode(P.state && P.state.lockdown);
    return data;
  };

  P.forget = function () {
    ["p.token", "p.join", "p.code", "p.consentSeen", "p.lock"].forEach(ss.del);
    P.token = P.join = P.code = null; P.consent = P.state = null;
  };

  // Every request. A 401 means the server restarted or the login expired: log in
  // again with the same codes, once. A 409 with `part` means the teacher moved
  // the class on: follow. A 409 with `closed` means the lesson ended.
  P.request = async function (path, body, opts = {}) {
    if (P.navigating) throw new ApiError("Stránka sa prepína…", -1);
    const method = opts.method || (body === undefined ? "GET" : "POST");
    const headers = Object.assign({ "Content-Type": "application/json" }, P.sebHeaders());
    if (P.token) headers["X-Token"] = P.token;
    let r;
    // opts.timeout: a request the network holds longer counts as offline (the
    // screen lock's heartbeat must not hang on a stalled connection)
    const ctl = opts.timeout && window.AbortController ? new AbortController() : null;
    const stop = ctl ? setTimeout(() => ctl.abort(), opts.timeout) : null;
    try {
      r = await fetch(path, { method, headers, body: method === "POST" ? JSON.stringify(body || {}) : undefined,
        keepalive: !!opts.keepalive, signal: ctl ? ctl.signal : undefined });
    } catch (e) {
      if (opts.onOffline) opts.onOffline();
      throw new ApiError("Spojenie so serverom sa prerušilo. Skús to o chvíľu znova.", 0);
    } finally {
      if (stop) clearTimeout(stop);
    }
    if (opts.onOnline) opts.onOnline();
    let data = {};
    try { data = await r.json(); } catch (_) { /* not JSON */ }
    if (r.status === 401 && !opts.noRelogin && P.join && P.code) {
      try { await P.login(P.join, P.code); }
      catch (e) {
        if (e.data && e.data.field === "joinCode") { P.end(); throw e; }    // the lesson ended meanwhile
        P.forget(); P.navigate("/"); throw e;
      }
      return P.request(path, body, Object.assign({}, opts, { noRelogin: true }));
    }
    if (r.status === 401) { P.forget(); P.navigate("/"); throw new ApiError(data.error || "Prihlásenie vypršalo.", 401, data); }
    if (r.status === 409 && data.closed) { P.end(); throw new ApiError(data.error, 409, data); }
    if (r.status === 423 && window.Lockdown) {
      // locked: the screen shows it; the request waits for the teacher's unlock
      // and goes again, so the pupil's work is not lost and the page needs no
      // reload (a request with noWait fails with the 423 instead)
      window.Lockdown.locked(data);
      if (!opts.noWait && window.Lockdown.waitUnlocked) {
        await window.Lockdown.waitUnlocked();
        return P.request(path, body, opts);
      }
    }
    if (r.status === 403 && data.seb && window.Lockdown) window.Lockdown.seb(data);
    if (r.status === 409 && "part" in data && !opts.noFollow) { await P.follow(); throw new ApiError(data.error || "Učiteľ spustil inú časť.", 409, data); }
    if (!r.ok) throw new ApiError(data.error || `Chyba servera (${r.status})`, r.status, data);
    if (!opts.noOutbox && ss.get(OUTBOX)) P.deliverUnsent();
    return data;
  };

  // Prompts the lesson page could not send (the network failed under them,
  // app.js): kept for this tab and this pupil, and delivered from whichever pupil
  // page is open once the server answers again -- only to be written (lesson.py
  // `late`), never answered. `keepalive`: a delivery survives the page moving on;
  // the server writes each prompt once, by its id.
  const owner = () => `${P.join}|${P.code}`;
  P.newId = function () {
    try { if (window.crypto && crypto.randomUUID) return crypto.randomUUID(); } catch (_) {}
    return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 12);
  };
  P.unsent = function () {
    try { return (JSON.parse(ss.get(OUTBOX) || "[]") || []).filter((x) => x && x.who === owner()); }
    catch (_) { return []; }
  };
  function saveUnsent(list) { if (list.length) ss.set(OUTBOX, JSON.stringify(list)); else ss.del(OUTBOX); }
  P.keepUnsent = function (item) { saveUnsent(P.unsent().concat([Object.assign({ who: owner() }, item)])); };
  let delivering = false;
  P.deliverUnsent = async function () {
    if (delivering || P.navigating || !P.token) return;
    delivering = true;
    try {
      for (const it of P.unsent()) {
        try {
          // a prompt about a live activity carries the activity instead of the task
          await P.request("/api/p/lesson/ask", { taskId: it.taskId, activityId: it.activityId, version: it.version,
            prompt: it.prompt, clientId: it.clientId, askedAt: it.askedAt, undelivered: true },
            { noFollow: true, noOutbox: true, keepalive: true });
        } catch (e) {
          if (e.status === 0 || e.status === -1) break;      // still offline, or the page is leaving
        }
        saveUnsent(P.unsent().filter((x) => x.clientId !== it.clientId));
      }
      if (!P.unsent().length) ss.del(OUTBOX);               // another pupil's leftovers in this tab
    } finally { delivering = false; }
  };

  P.fetchState = async function () {
    P.state = await P.request("/api/p/state", undefined, { noFollow: true });
    return P.state;
  };

  P.pageFor = function (st) {
    if (!st || st.closed) return "/?koniec=1";
    return st.kind === "lesson" ? "/hodina" : st.kind === "test" ? "/test" : "/cakaj";
  };

  // The part the open page shows (the test page sets it: the questionnaire D0
  // and the entry test are both /test), and how the page switches to another
  // part in place -- without a reload, so a locked screen stays in full screen.
  P.showing = null;
  P.switchTo = null;

  // Go to the page for the current part, unless already there. The same page
  // with another part of the teacher's: the page switches itself (P.switchTo),
  // or loads again.
  P.go = function (st) {
    if (st && st.closed) { P.end(); return false; }      // the lesson ended
    st = st || P.state;
    const target = P.pageFor(st);
    if (location.pathname !== target.split("?")[0]) { P.navigate(target); return false; }
    if (P.showing && st && st.part && st.part !== P.showing) {
      if (P.switchTo) P.switchTo(st); else P.navigate(target);
      return false;
    }
    return true;
  };

  P.follow = async function () {
    let st;
    try { st = await P.fetchState(); } catch (_) { return; }
    P.go(st);
  };

  // --- consent: once per class session ------------------------------------------
  P.consentState = async function (choice) {
    P.consent = await P.request("/api/p/consent", choice ? { choice } : {}, { noFollow: true });
    return P.consent;
  };

  let asking = null;
  P.ensureConsent = function () {
    if (asking) return asking;
    asking = (async () => {
      const v = P.consent || await P.consentState();
      const ask = v.state === "pending" || (v.state === "none" && !ss.get("p.consentSeen"));
      if (!ask) return;
      await window.Consent.ask({ view: v, send: P.consentState });
      ss.set("p.consentSeen", "1");
    })().finally(() => { asking = null; });
    return asking;
  };

  P.logout = async function () {
    try { await P.request("/api/p/logout", {}, { noRelogin: true, noFollow: true }); } catch (_) {}
    P.forget();
    P.navigate("/");
  };

  // A page without a login goes to the start page.
  P.requireLogin = function () {
    if (!P.token) { P.navigate("/"); return false; }
    return true;
  };

  P.deviceId = deviceId;
  window.Pupil = P;
})();
