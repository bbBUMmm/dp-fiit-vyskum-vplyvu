/* landing.js -- the first page (vision): "Zadajte kód" for pupils and
 * "Alebo sa prihláste" for teachers. */
"use strict";

(function () {
  const $ = (id) => document.getElementById(id);
  const P = window.Pupil;

  const qs = new URLSearchParams(location.search);
  if (qs.get("koniec")) $("ended").hidden = false;

  // a pupil who still has a login in this tab goes straight back to the class
  if (P.loggedIn()) {
    P.fetchState().then((st) => {
      if (st.closed) { $("ended").hidden = false; P.forget(); return; }
      P.go(st);
    }).catch(() => P.forget());
  }

  // the lesson code is six digits; show it as "482 913" while typing
  $("join").addEventListener("input", () => {
    const d = $("join").value.replace(/\D/g, "").slice(0, 6);
    $("join").value = d.length > 3 ? d.slice(0, 3) + " " + d.slice(3) : d;
  });

  $("pupil-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const join = $("join").value.replace(/\D/g, "");
    const code = $("code").value.trim();
    $("pupil-error").textContent = "";
    if (join.length !== 6) { $("pupil-error").textContent = "Kód hodiny má 6 číslic. Je na tabuli."; $("join").focus(); return; }
    if (!code) { $("pupil-error").textContent = "Zadaj svoj kód z kartičky."; $("code").focus(); return; }
    $("pupil-go").disabled = true;
    try {
      const data = await P.login(join, code);
      P.go(data.state);
    } catch (err) {
      $("pupil-error").textContent = err.message;
      if (err.data && err.data.seb) {
        $("pupil-error").textContent = "";              // the box says it
        $("seb-box").hidden = false;
        if (err.data.sebUrl && !P.inSeb()) $("seb-open").href = err.data.sebUrl;
        $("seb-open").hidden = P.inSeb();
      }
      const field = err.data && err.data.field;
      (field === "joinCode" ? $("join") : $("code")).select();
    } finally {
      $("pupil-go").disabled = false;
    }
  });

  $("teacher-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("teacher-error").textContent = "";
    const code = $("t-code").value.trim(), password = $("t-pass").value;
    if (!code || !password) { $("teacher-error").textContent = "Zadajte kód aj heslo."; return; }
    $("teacher-go").disabled = true;
    try {
      const r = await fetch("/api/t/login", { method: "POST", headers: { "Content-Type": "application/json" },
                                              body: JSON.stringify({ code, password }) });
      let data = {};
      try { data = await r.json(); } catch (_) {}
      if (!r.ok) throw new Error(data.error || "Prihlásenie zlyhalo.");
      try { sessionStorage.setItem("t.token", data.token); } catch (_) {}
      location.href = "/ucitel";
    } catch (err) {
      $("teacher-error").textContent = err.message;
      $("t-pass").select();
    } finally {
      $("teacher-go").disabled = false;
    }
  });

  // Safe Exam Browser opens the session's address with its code (seb.py startURL)
  const preset = (qs.get("join") || "").replace(/\D/g, "").slice(0, 6);
  if (preset.length === 6 && !P.loggedIn()) {
    $("join").value = preset.slice(0, 3) + " " + preset.slice(3);
    $("code").focus();
  } else if (!P.loggedIn()) $("join").focus();
})();
