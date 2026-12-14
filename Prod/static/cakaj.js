/* cakaj.js -- the pupil's waiting page: logged in, nothing running yet (or the
 * teacher paused between parts). Follows the teacher every two seconds from
 * the first moment -- also while the consent question is open, so the page
 * moves on as soon as the teacher starts a part -- and asks for consent once. */
"use strict";

(function () {
  const $ = (id) => document.getElementById(id);
  const P = window.Pupil;
  const SUBJECT = { informatika: "Informatika", matematika: "Matematika", fyzika: "Fyzika" };
  if (!P.requireLogin()) return;

  function setOnline(on) {
    $("net").classList.toggle("off", !on);
    $("net").textContent = on ? "online" : "offline";
  }

  function render(st) {
    $("w-subject").textContent = SUBJECT[st.subject] || st.subject || "";
    $("w-topic").textContent = st.topic || "Hodina";
    $("w-class").textContent = st.className ? `Trieda ${st.className}` : "";
    $("w-class").hidden = !st.className;
  }

  async function tick() {
    try {
      const st = await P.request("/api/p/state", undefined, { noFollow: true, onOffline: () => setOnline(false), onOnline: () => setOnline(true) });
      P.state = st;
      render(st);
      P.go(st);
    } catch (_) { /* keep waiting */ }
  }

  $("consent-btn").addEventListener("click", () => P.manageConsent());
  let armed = false;
  $("logout").addEventListener("click", () => {
    if (!armed) { armed = true; $("logout").textContent = "Naozaj odhlásiť?"; setTimeout(() => { armed = false; $("logout").textContent = "Odhlásiť"; }, 3000); return; }
    P.logout();
  });

  (async () => {
    try {
      const st = await P.fetchState();
      render(st);
      if (!P.go(st)) return;
    } catch (_) { /* tick() retries */ }
    setInterval(tick, 2000);
    try { await P.ensureConsent(); } catch (_) { /* asked again on the next page */ }
  })();
})();
