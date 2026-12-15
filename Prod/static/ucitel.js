/* ucitel.js -- the staff portal: teachers, the supervisor (read-only) and the
 * researcher (admin). The header names the view: "Učiteľské zobrazenie" for a
 * teacher.
 *
 *   #triedy            my classes: codes, a new class session, delayed tests due
 *   #hodina/<id>       one class session: the code of the lesson, what kind of
 *                      lesson it is (without, with the generic, with the
 *                      adaptive assistant), the parts in the order they run
 *                      (entry questionnaire, entry test, lesson, end test; the
 *                      delayed test shown but switched off for now), the pupils,
 *                      the kit's lesson dashboard (the mandatory tasks U1-U8 the
 *                      teacher launches one by one and whose worked solution the
 *                      teacher shows the class, live activities, library, a
 *                      quick activity), the data check. No metrics: the app
 *                      computes them itself (RUNS, the researcher's export)
 *   #vyskum/<tab>      the researcher: the test-run switch and an overview, all
 *                      sessions, consent lists, the runs with export and data
 *                      check, deleting a pupil's data, audit, paper tests
 *
 * What it never shows: a pupil's prompt, a pupil's name (the app has none),
 * and who agreed to be recorded.
 */
"use strict";

const $ = (id) => document.getElementById(id);
const { h } = window.Activity;
const TYPE_LABELS = window.Activity.TYPE_LABELS;
const SUBJECT = { informatika: "Informatika", matematika: "Matematika", fyzika: "Fyzika" };
const COND = { K: "bez asistenta AI", G: "generický asistent AI", A: "adaptívny asistent AI" };
// the kind of the lesson under its title, the word that tells the three apart highlighted
const KIND = {
  K: ["Hodina ", "bez asistenta", " umelej inteligencie"],
  G: ["Hodina s ", "generickým", " asistentom umelej inteligencie"],
  A: ["Hodina s ", "adaptívnym", " asistentom umelej inteligencie"],
};
const PACK_LABELS = { informatika: "Informatika", matematika: "Matematika", fyzika: "Fyzika", vseobecne: "Všeobecné",
                      vlastne: "Vytvorené počas hodiny", skola: "Aktivity školy" };
// the header's title: which view this is
const VIEW_TITLE = { teacher: "Učiteľské zobrazenie", admin: "Zobrazenie výskumníka", viewer: "Zobrazenie len na čítanie" };

const U = { token: null, me: null, timer: null, sid: null, st: null, library: null, tab: null, kind: "poll", built: false, seq: 0 };
// every navigation gets a number; a view whose data arrive after a newer
// navigation started is dropped instead of overwriting the newer one
const current = (seq) => seq === undefined || seq === U.seq;
try { U.token = sessionStorage.getItem("t.token"); } catch (_) {}

// --------------------------------------------------------------- network
class ApiError extends Error { constructor(m, status, data) { super(m); this.status = status; this.data = data || {}; } }

async function api(path, body) {
  const opts = { method: body === undefined ? "GET" : "POST", headers: { "Content-Type": "application/json" } };
  if (U.token) opts.headers["X-Auth"] = U.token;
  if (body !== undefined) opts.body = JSON.stringify(body);
  let r;
  try { r = await fetch(path, opts); }
  catch (_) { throw new ApiError("Server nie je dostupný. Skontrolujte pripojenie.", 0); }
  let data = {};
  try { data = await r.json(); } catch (_) {}
  if (r.status === 401) { showLogin(); throw new ApiError(data.error || "Prihlásenie vypršalo.", 401, data); }
  if (!r.ok) throw new ApiError(data.error || `Chyba ${r.status}`, r.status, data);
  return data;
}

async function download(path, filename) {
  const r = await fetch(path, { headers: { "X-Auth": U.token } });
  if (!r.ok) {
    let msg = `Chyba ${r.status}`;
    try { msg = (await r.json()).error || msg; } catch (_) {}
    throw new Error(msg);
  }
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a"); a.href = url; a.download = filename; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}

let toastTimer;
function toast(msg, bad) {
  const t = $("toast"); t.textContent = msg; t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.className = "toast"), 3500);
}

const fmtTime = (ts) => ts ? new Date(ts * 1000).toLocaleString("sk-SK", { day: "numeric", month: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";
const fmtDay = (ts) => ts ? new Date(ts * 1000).toLocaleDateString("sk-SK", { day: "numeric", month: "numeric", year: "numeric" }) : "—";
const fmtJoin = (c) => c ? `${c.slice(0, 3)} ${c.slice(3)}` : "";
const can = (k) => !!(U.me && U.me.can && U.me.can[k]);
const topicTitle = (id) => { const t = (U.me.topics || []).find((x) => x.id === id); return t ? t.title : id; };
const baseUrl = () => (U.me && U.me.publicUrl) || location.origin;

function clearView() {
  if (U.timer) { clearInterval(U.timer); U.timer = null; }
  U.built = false; U.st = null; U.library = null;
  $("view").replaceChildren();
}

function card(...kids) { return h("section", { class: "card card-pad" }, ...kids); }
function head(title, ...right) { return h("div", { class: "card-head" }, h("h2", { text: title }), h("span", { class: "spacer" }), ...right); }

// ------------------------------------------------------------------- sheet
function openSheet(title, chip, ...content) {
  $("sheet-title").textContent = title;
  $("sheet-chip").textContent = chip || "";
  $("sheet-chip").hidden = !chip;
  $("sheet-body").replaceChildren(...content);
  $("sheet-layer").hidden = false;
}
function closeSheet() { $("sheet-layer").hidden = true; $("sheet-body").replaceChildren(); }
$("sheet-close").addEventListener("click", closeSheet);
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("sheet-layer").hidden) closeSheet(); });

// ------------------------------------------------------------------- login
function showLogin() {
  clearView();
  try { sessionStorage.removeItem("t.token"); } catch (_) {}
  U.token = null;
  $("app").hidden = true; $("login").hidden = false; $("l-code").focus();
}
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("l-error").textContent = "";
  try {
    const r = await fetch("/api/t/login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: $("l-code").value.trim(), password: $("l-pass").value }) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "Prihlásenie zlyhalo.");
    U.token = data.token;
    try { sessionStorage.setItem("t.token", U.token); } catch (_) {}
    $("l-pass").value = "";
    await boot();
  } catch (err) { $("l-error").textContent = err.message; }
});
$("logout").addEventListener("click", async () => {
  try { await api("/api/t/logout", {}); } catch (_) {}
  showLogin();
  location.hash = "";
});

// ------------------------------------------------------------------ routing
function renderNav(view) {
  const items = [["triedy", "Triedy"]];
  if (U.sid) items.push([`hodina/${U.sid}`, "Hodina"]);
  if (can("admin") || can("viewer")) items.push(["vyskum", "Výskum"]);
  $("nav").replaceChildren(...items.map(([k, label]) => h("button", {
    type: "button", "aria-selected": (view === k.split("/")[0]) ? "true" : "false",
    onclick: () => { location.hash = k; } }, label)));
}

async function route() {
  const seq = ++U.seq;
  const hash = location.hash.slice(1) || "triedy";
  const [view, arg] = hash.split("/");
  clearView();
  if (view === "hodina" && arg) U.sid = arg;
  renderNav(view);
  try {
    if (view === "hodina" && arg) return await showSession(arg, seq);
    if (view === "vyskum" && (can("admin") || can("viewer"))) return await showAdmin(arg || "prehlad", seq);
    return await showClasses(seq);
  } catch (e) {
    if (e.status !== 401 && current(seq)) $("view").replaceChildren(card(h("p", { class: "field-error", text: e.message })));
  }
}
window.addEventListener("hashchange", route);

async function boot() {
  U.me = await api("/api/t/me");
  $("login").hidden = true; $("app").hidden = false;
  $("u-name").textContent = `Class Lab · ${U.me.user.name} (${U.me.user.code})`;
  $("u-view").textContent = VIEW_TITLE[U.me.user.role] || "Učiteľské zobrazenie";
  await route();
}

// =================================================================== classes
async function showClasses(seq) {
  const data = await api("/api/t/classes");
  if (!current(seq)) return;
  const view = $("view");
  view.replaceChildren(h("div", { class: "page-title" }, h("h1", { text: "Triedy" }), h("span", { class: "spacer" }),
    h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: route }, "Obnoviť")));
  if (!data.classes.length) {
    view.appendChild(card(h("p", { class: "empty", text: "Nemáte priradenú žiadnu triedu. Napíšte výskumníkovi." })));
    return;
  }
  const grid = h("div", { class: "grid-cards" });
  data.classes.forEach((c) => grid.appendChild(classCard(c)));
  view.appendChild(grid);
}

function classCard(c) {
  const kids = [];
  kids.push(h("div", { class: "card-head" },
    h("div", {}, h("h2", { text: `Trieda ${c.label}` }), h("div", { class: "muted small", text: c.schoolName })),
    h("span", { class: "spacer" }),
    c.testRun ? h("span", { class: "chip chip-warn", title: "Nové hodiny tejto triedy idú do testovacieho behu (zapína ho výskumník)", text: "testovací beh" }) : null));
  kids.push(h("div", { class: "meta" },
    h("span", { class: "chip chip-soft", text: `Kódy žiakov: ${c.codes}` })));
  kids.push(h("div", { class: "row" },
    h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: () => openCodes(c) }, "Kódy a kartičky")));

  c.open.forEach((s) => kids.push(h("div", { class: "open-session" },
    h("div", { class: "row" }, h("strong", { text: `Hodina beží: ${s.topic}` }), h("span", { class: "spacer" }),
      h("span", { class: "chip chip-soft mono", text: fmtJoin(s.joinCode) })),
    h("div", { class: "small muted", text: `${SUBJECT[s.subject] || s.subject}${s.condition ? " · spôsob " + s.condition + " (" + COND[s.condition] + ")" : ""} · ${s.part ? "beží: " + partLabel(s.part) : "žiaci čakajú"}` }),
    h("div", {}, h("button", { class: "btn btn-primary btn-sm", type: "button", onclick: () => { location.hash = `hodina/${s.id}`; } }, "Otvoriť hodinu")))));

  if (can("write") && !c.open.length) kids.push(newSessionForm(c));

  if (c.t4Due && c.t4Due.length) {
    kids.push(h("div", {}, h("h3", { text: "Záverečné testy (asi 3 týždne po teste na konci hodiny)" }),
      h("ul", { class: "list" }, c.t4Due.map((d) => h("li", {},
        h("strong", { text: topicTitle(d.topicId) }),
        h("span", { class: "spacer" }),
        h("span", { class: "chip " + (Date.now() / 1000 >= d.dueAt ? "chip-good" : "chip-soft"),
                    text: Date.now() / 1000 >= d.dueAt ? `dá sa písať (od ${fmtDay(d.dueAt)})` : `od ${fmtDay(d.dueAt)}` }))))));
  }
  if (c.recent && c.recent.length) {
    kids.push(h("details", {}, h("summary", { text: `Predchádzajúce hodiny (${c.recent.length})` }),
      h("ul", { class: "list" }, c.recent.map((s) => h("li", {},
        h("span", { text: fmtTime(s.createdAt) }), h("strong", { text: topicTitle(s.topicId) }),
        s.condition ? h("span", { class: "chip chip-soft", text: s.condition }) : null,
        h("span", { class: "spacer" }),
        s.closedAt ? h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => openClosed(s.id) }, "Detail")
                   : h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => { location.hash = `hodina/${s.id}`; } }, "Otvoriť"))))));
  }
  return h("section", { class: "card card-pad class-card" }, ...kids);
}

function partLabel(id) {
  if (id === "lesson") return "hodina";
  if (/-T1$/.test(id)) return `vstupný test (${id})`;
  if (/-T3$/.test(id)) return `test na konci hodiny (${id})`;
  if (/-T4$/.test(id)) return `záverečný test (${id})`;
  if (id.startsWith("BANK:")) return `pôvodný nástroj ${id.slice(5)}`;
  return `dotazník ${id}`;
}

function newSessionForm(c) {
  // the teacher picks the topic, then starts it with one button: without AI, with
  // the chatbot or with the assistant (a topic without a lesson has tests only)
  // only the topics the class's school runs (config.toml, [[schools]] topics)
  const allowed = new Set(c.topics || []);
  const topics = (U.me.topics || []).filter((t) => allowed.has(t.id));
  if (!topics.length) {
    return h("div", { class: "inline-form" }, h("h3", { text: "Nová hodina" }),
      h("p", { class: "small muted", text: "Pre túto školu zatiaľ nie sú pripravené témy." }));
  }
  const sel = h("select", { "aria-label": "Téma" }, h("option", { value: "", text: "Vyberte tému…" }),
    ...topics.map((t) => h("option", { value: t.id, text: `${SUBJECT[t.subject] || t.subject}: ${t.title}${t.hasLesson ? "" : " (len testy)"}` })));
  const err = h("p", { class: "field-error", role: "alert" });
  const buttons = h("div", { class: "row" }, h("span", { class: "small muted", text: "Najprv vyberte tému." }));
  // how the pupils' screens are locked (app/lockdown.py): in any browser, in Safe
  // Exam Browser or not at all; stored with the session. Safe Exam Browser is
  // shown switched off: the school does not use it now (the server still has it)
  const lockName = `lock-${c.id}`;
  const lockOpt = (value, label, note, checked, off) => h("label", { class: "radio-row" + (off ? " off" : ""), title: off ? "Safe Exam Browser sa teraz nepoužíva." : null },
    h("input", { type: "radio", name: lockName, value, checked: checked || null, disabled: off || null }),
    h("span", {}, h("b", { text: label }), h("span", { class: "small muted", text: " — " + note })));
  const lockBox = h("div", { class: "stack-sm" },
    lockOpt("browser", "Zámok v prehliadači", "akékoľvek zariadenie; kto opustí celú obrazovku alebo okno, zamkne sa", true),
    lockOpt("seb", "Safe Exam Browser", "teraz sa nepoužíva", false, true),
    lockOpt("none", "Bez ochrany", "hodina beží bez obmedzení; žiaci môžu prepínať okná a stránky a nikto sa nezamkne", false));
  const create = async (condition, btn) => {
    err.textContent = "";
    btn.disabled = true;
    const picked = lockBox.querySelector(`input[name="${lockName}"]:checked`);
    try {
      const st = await api("/api/t/sessions", { classId: c.id, topic: sel.value, condition, lockdown: picked ? picked.value : "browser" });
      location.hash = `hodina/${st.session.id}`;
    } catch (e) { err.textContent = e.message; }
    finally { btn.disabled = false; }
  };
  sel.addEventListener("change", () => {
    const t = topics.find((x) => x.id === sel.value);
    buttons.replaceChildren();
    if (!t) { buttons.appendChild(h("span", { class: "small muted", text: "Najprv vyberte tému." })); return; }
    const ways = t.hasLesson ? [["K", "Bez asistenta AI"], ["G", "Generický asistent AI"], ["A", "Adaptívny asistent AI"]] : [[null, "Vytvoriť hodinu (len testy)"]];
    ways.forEach(([k, label]) => {
      const b = h("button", { class: "btn btn-primary", type: "button", "data-cond": k || "" }, k ? `${label} (${k})` : label);
      b.addEventListener("click", () => create(k, b));
      buttons.appendChild(b);
    });
  });
  return h("div", { class: "inline-form" }, h("h3", { text: "Nová hodina" }),
    h("div", {}, h("label", { text: "Téma" }), sel),
    h("div", {}, h("label", { text: "Zabezpečenie obrazoviek žiakov" }), lockBox),
    h("div", {}, h("label", { text: "Spustiť hodinu" }), buttons), err);
}

// ------------------------------------------------------------- codes, cards
async function openCodes(c) {
  const d = await api(`/api/t/classes/${c.id}/codes`);
  const list = h("div", { class: "code-grid" }, d.codes.map((x) => h("div", { class: "mono", text: x.code })));
  const n = h("input", { type: "number", min: "1", max: "60", value: d.codes.length ? "3" : "30", style: "max-width:110px", "aria-label": "Počet nových kódov" });
  const err = h("p", { class: "field-error", role: "alert" });
  const gen = h("button", { class: "btn btn-primary", type: "button", disabled: !can("write") }, "Vytvoriť kódy");
  gen.addEventListener("click", async () => {
    err.textContent = "";
    gen.disabled = true;
    try { await api(`/api/t/classes/${c.id}/codes`, { count: Number(n.value) }); toast("Kódy sú vytvorené."); await openCodes(c); route(); }
    catch (e) { err.textContent = e.message; gen.disabled = false; }
  });
  const print = h("button", { class: "btn btn-secondary", type: "button", disabled: !d.codes.length }, "Vytlačiť zoznam a kartičky");
  print.addEventListener("click", () => printCards(d));
  openSheet(`Kódy žiakov · ${d.label}`, d.schoolName,
    h("p", { class: "small", text: "Každý žiak dostane jeden kód na kartičke. Kód nie je meno: zoznam, ktorý spája kód s menom, si škola vedie na papieri a nikam ho neposiela. Po hodine žiak kartičku vráti učiteľovi." }),
    d.codes.length ? list : h("p", { class: "empty", text: "Trieda zatiaľ nemá kódy." }),
    h("div", { class: "row", style: "margin-top:16px;align-items:center" }, h("span", { class: "small", style: "font-weight:600", text: "Počet nových kódov" }), n, gen, print), err);
}

function printCards(d) {
  const site = baseUrl();
  const area = $("print-area");
  area.replaceChildren(
    h("div", {}, h("h1", { text: `${d.schoolName} · trieda ${d.label} · zoznam kódov (zostáva v škole)` }),
      h("table", { class: "grid" }, h("thead", {}, h("tr", {}, h("th", { text: "Kód" }), h("th", { text: "Meno žiaka (vyplní škola)" }))),
        h("tbody", {}, d.codes.map((x) => h("tr", {}, h("td", { class: "mono", text: x.code }), h("td", { text: "" })))))),
    h("div", { style: "break-before:page" }, h("h1", { text: `${d.schoolName} · trieda ${d.label} · kartičky na rozstrihanie` }),
      h("div", { class: "cards" }, d.codes.map((x) => h("div", { class: "code-card" },
        h("div", { class: "s", text: `${d.schoolName} · ${d.label}` }),
        h("div", { class: "c", text: x.code }),
        h("div", { class: "s", text: `Na ${site} zadaj kód hodiny z tabule a tento kód. Po hodine kartičku vráť učiteľovi.` }),
        h("div", { class: "n", text: "Meno: ................................................" }))))));
  window.print();
}

// ====================================================== one class session
async function showSession(sid, seq) {
  U.sid = sid;
  await refreshSession(seq);
  if (!current(seq) || !U.st || U.st.closed) return;
  U.timer = setInterval(() => refreshSession(seq), 2000);
}

async function refreshSession(seq) {
  let st;
  const sid = U.sid;
  try { st = await api(`/api/t/sessions/${sid}`); }
  catch (e) {
    if (!current(seq)) return;
    if (e.status === 404 || e.status === 403) { clearView(); $("view").replaceChildren(card(h("p", { class: "field-error", text: e.message }))); }
    return;
  }
  if (!current(seq) || sid !== U.sid) return;
  if (st.closed) { clearView(); renderClosed(st, $("view")); return; }
  const first = !U.built;
  U.st = st;
  if (first) buildSession(st);
  updateSession(st);
}

function buildSession(st) {
  U.built = true;
  const s = st.session;
  const view = $("view");
  view.replaceChildren();
  const kind = KIND[s.condition];
  view.appendChild(card(h("div", { class: "session-head" },
    h("div", { class: "stack", style: "justify-content:center" },
      h("div", { class: "eyebrow", text: `${SUBJECT[s.subject] || s.subject} · Trieda ${s.className}` }),
      h("h1", { class: "session-title", text: s.topic }),
      kind ? h("p", { class: `lesson-kind lesson-kind-${s.condition}`, id: "s-kind", title: `Spôsob ${s.condition} (žiaci ho nevidia)` },
               kind[0], h("mark", { text: kind[1] }), kind[2])
           : h("p", { class: "lesson-kind", id: "s-kind", text: "Len testy, bez hodiny" }),
      s.run && s.run.kind === "test" ? h("div", { class: "row" }, h("span", { class: "chip chip-warn", title: `RUNS/${s.run.folder}`, text: "testovací beh" })) : null,
      h("div", { class: "row" },
        s.hasLesson ? h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: () => openLessonPreview(s.topicId) }, "Úlohy a aktivity hodiny") : null,
        h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: () => openLecture(s.topicId) }, "Text výkladu pre učiteľa"))),
    h("div", { class: "join-box" }, h("div", { class: "eyebrow", text: "Kód hodiny" }),
      h("div", { class: "join-code", id: "s-join", text: fmtJoin(s.joinCode) }),
      h("div", { class: "join-url", text: baseUrl() }),
      h("button", { class: "btn btn-ghost btn-sm join-full", type: "button", onclick: (e) => {
        const box = e.target.closest(".join-box");
        if (document.fullscreenElement) document.exitFullscreen();
        else if (box.requestFullscreen) box.requestFullscreen().catch(() => {});
      } }, "Na celú obrazovku"),
      can("qr") ? h("img", { id: "s-qr", class: "join-qr", alt: "QR kód s adresou", style: "background:#fff;border-radius:8px;margin-top:8px;max-width:160px" }) : null))));
  if (can("qr")) {
    fetch("/api/t/qr.svg?text=" + encodeURIComponent(baseUrl()), { headers: { "X-Auth": U.token } })
      .then((r) => (r.ok ? r.blob() : null)).then((b) => { if (b && $("s-qr")) $("s-qr").src = URL.createObjectURL(b); });
  }

  const pause = h("button", { class: "btn btn-secondary btn-sm", type: "button", id: "s-pause", onclick: () => setPart(null) }, "Pozastaviť (žiaci čakajú)");
  const close = h("button", { class: "btn btn-danger btn-sm", type: "button", id: "s-close", onclick: closeSession }, "Ukončiť hodinu");
  if (!can("write")) { pause.disabled = true; close.disabled = true; }
  view.appendChild(card(head("Časti hodiny", pause, close),
    h("p", { class: "small muted", id: "s-part-note" }),
    h("div", { class: "parts", id: "s-parts" })));

  view.appendChild(h("div", { class: "duo" },
    card(head("Žiaci"), h("div", { class: "tiles tiles-3", id: "s-tiles" }),
      h("p", { class: "fineprint", style: "margin-top:12px", text: "Žiaci sú len pod kódmi, bez mien. Panel nezobrazuje, čo žiaci píšu asistentovi, ani kto súhlasil so záznamom." })),
    card(head("Zámok obrazoviek", h("button", { class: "btn btn-secondary btn-sm", type: "button", id: "g-all",
        disabled: !can("write"), onclick: () => unlock(null) }, "Odomknúť všetkých")),
      h("div", { id: "g-mode" }), h("div", { id: "g-body" }))));

  view.appendChild(h("section", { class: "card card-pad", id: "s-tests", hidden: true }));

  if (s.hasLesson) {
    view.appendChild(h("div", { class: "dash" },
      h("div", { class: "dash-col" },
        h("section", { class: "card card-pad mandatory", id: "d-mandatory" },
          head("Mandatory úlohy", h("span", { class: "chip", id: "mt-count" })),
          h("p", { class: "small muted", id: "mt-note" }),
          h("ol", { class: "mt-list", id: "mt-list" })),
        card(head("Postup v úlohách"),
          h("div", { class: "tiles", id: "d-tiles" }),
          h("h3", { style: "margin:18px 0 10px", text: "Postup" }), h("div", { class: "hist", id: "d-hist" }),
          h("h3", { style: "margin:18px 0 10px" }, "Žiaci ", h("span", { class: "muted small", text: "(bez mien)" })),
          h("div", { class: "pupil-grid", id: "d-grid" })),
        card(head("Technický stav"), h("div", { class: "health", id: "d-health" }))),
      h("div", { class: "dash-col" },
        h("section", { class: "card card-pad live", id: "d-live" },
          h("div", { class: "live-head" }, h("span", { class: "chip", id: "l-type", text: "Interaktívna časť" }), h("h2", { id: "h-live", text: "Žiadna aktivita práve nebeží" })),
          h("div", { id: "l-body" })),
        card(head("Knižnica aktivít", can("write") ? h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: toggleCreate }, "+ Nová aktivita") : null),
          h("div", { class: "tabs", id: "d-tabs", role: "tablist" }), h("div", { class: "lib", id: "d-lib" })),
        h("section", { class: "card card-pad", id: "d-create", hidden: true }))));
    loadLibrary().catch((e) => toast(e.message, true));
  }

  view.appendChild(card(head("Kontrola dát",
    h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: runCheck }, "Skontrolovať teraz")),
    h("div", { id: "s-check", class: "report" }, h("p", { class: "empty", text: "Kontrola sa spustí aj sama pri ukončení hodiny." }))));
}

function updateSession(st) {
  const s = st.session;
  $("s-join").textContent = fmtJoin(s.joinCode);
  const running = s.part;
  $("s-part-note").textContent = running
    ? `Beží: ${partLabel(running)} (od ${fmtTime(s.partStartedAt)}). Žiaci ju majú na obrazovke.`
    : "Žiaci sú prihlásení a čakajú. Spustite časť hodiny.";
  $("s-pause").disabled = !running || !can("write");
  const parts = $("s-parts");
  parts.replaceChildren(...st.parts.map((p) => {
    const isOn = running === p.id;
    // the delayed test (T4) is not run now: the button stays, switched off
    const off = !isOn && p.kind === "test" && /-T4$/.test(p.id);
    const info = isOn ? "beží" : off ? "teraz sa nespúšťa"
      : p.kind === "lesson" ? "cvičenia, aktivity" + (s.condition && s.condition !== "K" ? ", asistent" : "")
      : p.kind === "test" ? `${p.items} otázok · asi ${p.minutes} min` : p.kind === "questionnaire" ? "dotazník" : "";
    return h("button", { class: "part-btn" + (isOn ? " running" : "") + (off ? " off" : ""), type: "button",
      disabled: !can("write") || isOn || off, title: off ? "Záverečný test teraz nespúšťame." : null,
      onclick: () => setPart(p.id) }, h("b", { text: p.label }), h("span", { text: info }));
  }));
  const pu = st.pupils;
  $("s-tiles").replaceChildren(
    h("div", { class: "tile" }, h("b", { text: String(pu.joined) }), h("span", { text: "prihlásení" })),
    h("div", { class: "tile" }, h("b", { text: String(pu.online) }), h("span", { text: "práve online" })),
    h("div", { class: "tile" + (pu.multiDevice ? " warn" : "") }, h("b", { text: String(pu.multiDevice) }), h("span", { text: "kód na 2+ zariadeniach" })));

  const tests = $("s-tests");
  tests.hidden = !st.tests.length;
  tests.replaceChildren(head("Testy v tejto hodine"), ...st.tests.map((t) => h("div", { style: "margin-top:12px" },
    h("div", { class: "row" }, h("strong", { text: partLabel(t.part) }), h("span", { class: "spacer" }),
      t.part === running ? h("span", { class: "chip chip-good", text: "beží" }) : null,
      h("span", { class: "chip chip-soft", text: `začali ${t.started}` }),
      h("span", { class: "chip chip-soft", text: `dokončili ${t.finished}` })),
    h("div", { class: "test-grid" }, t.grid.map((g) => h("div", { class: (g.finished ? "done" : "") + (g.online || g.finished ? "" : " off") },
      h("div", { class: "mono", text: g.id }), h("div", { text: g.finished ? "hotovo" : `${g.answered}/${g.total}` })))))));

  if (st.guard) updateGuard(st.guard);
  if (s.hasLesson && st.lesson) updateLesson(st.lesson);
  if (st.check) renderCheck(st.check);
}

// --- the screen lock (app/lockdown.py) ------------------------------------------
// The card is refreshed every 2 s. The rows of locked pupils are rebuilt only
// when they change: a row replaced between the press and the release of
// "Odomknúť" would swallow the teacher's click.
const guardUi = { rowsSig: null };
function updateGuard(g) {
  const mode = $("g-mode"), body = $("g-body");
  if (!mode || !body) return;
  if (g.mode === "none") {
    guardUi.rowsSig = null;
    mode.replaceChildren(h("p", { class: "small" }, h("b", { text: "Bez ochrany. " }),
      "Hodina beží bez obmedzení: žiaci môžu prepínať okná, karty a stránky a nikto sa nezamkne."));
    body.replaceChildren();
    $("g-all").hidden = true;
    return;
  }
  mode.replaceChildren(h("p", { class: "small" },
    g.mode === "seb"
      ? h("span", {}, h("b", { text: "Safe Exam Browser. " }), "Žiaci sa prihlásia len v SEB; iné aplikácie a stránky sú zablokované. Heslo na núdzové ukončenie SEB (len pre vás): ",
          h("b", { class: "mono", text: g.sebQuitPassword || "" }))
      : h("span", {}, h("b", { text: "Zámok v prehliadači. " }), "Žiak, ktorý opustí okno hodiny alebo celú obrazovku, sa zamkne. Odomknete ho tu.")));
  $("g-all").hidden = false;
  $("g-all").disabled = !can("write") || !g.lockedCount;
  // the reason in words: what the pupil did (Esc, Alt+Tab, a click outside the
  // window...), as app/lockdown.py describes it
  const rows = g.locked.map((x) => h("div", { class: "lock-row", "data-id": x.id },
    h("span", { class: "mono lock-row-tag", text: x.tag }),
    h("span", { class: "lock-row-why" }, h("b", { class: "lock-row-reason", text: x.reason }),
      h("span", { class: "muted small", text: ` · ${new Date(x.at * 1000).toLocaleTimeString("sk-SK", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}${x.locks > 1 ? ` · ${x.locks}. raz` : ""}` })),
    h("button", { class: "btn btn-primary btn-sm", type: "button", disabled: !can("write"), onclick: (e) => unlock([x.id], e.currentTarget) }, "Odomknúť")));
  const notes = [];
  // unlocked out of full screen: the pupil's page waits for one click
  if (g.atGate && g.atGate.length) notes.push(g.atGate.length === 1
    ? `Žiak ${g.atGate[0]} je odomknutý a ešte musí kliknúť na „Pokračovať na celej obrazovke“.`
    : `Žiaci ${g.atGate.join(", ")} sú odomknutí a ešte musia kliknúť na „Pokračovať na celej obrazovke“.`);
  if (g.quiet.length) notes.push(`Neozýva sa: ${g.quiet.map((x) => `${x.tag} (${x.seconds} s)`).join(", ")} — o chvíľu sa zamkne.`);
  if (g.noFullscreen.length) notes.push(`Prehliadač nedovolil celú obrazovku: ${g.noFullscreen.join(", ")}.`);
  if (g.loggedOut.length) notes.push(`Odhlásili sa: ${g.loggedOut.join(", ")} (ďalšie prihlásenie ich zamkne).`);
  if (!$("g-rows")) {
    body.replaceChildren(h("div", { id: "g-tiles" }), h("div", { id: "g-rows" }), h("div", { id: "g-notes" }),
      h("p", { class: "fineprint", style: "margin-top:10px", text: "Číslo pri žiakovi vidí aj žiak na svojej zamknutej obrazovke. Pred odomknutím sa ho opýtajte, čo sa stalo." }));
    guardUi.rowsSig = null;
  }
  $("g-tiles").replaceChildren(h("div", { class: "tiles tiles-3" },
    h("div", { class: "tile" + (g.lockedCount ? " warn" : "") }, h("b", { text: String(g.lockedCount) }), h("span", { text: "zamknutí" })),
    h("div", { class: "tile" }, h("b", { text: String(g.watched) }), h("span", { text: "pod zámkom" })),
    h("div", { class: "tile" }, h("b", { text: String(g.unlocks) }), h("span", { text: "už odomknutí" }))));
  const sig = JSON.stringify([g.locked, can("write")]);
  if (sig !== guardUi.rowsSig) {
    guardUi.rowsSig = sig;
    $("g-rows").replaceChildren(rows.length ? h("div", { class: "lock-rows" }, rows)
      : h("p", { class: "small muted", style: "margin-top:10px", text: "Nikto nie je zamknutý." }));
  }
  $("g-notes").replaceChildren(...notes.map((t) => h("p", { class: "small", style: "margin-top:8px", text: t })));
}

async function unlock(ids, btn) {
  if (btn) btn.disabled = true;
  try {
    const r = await api(`/api/t/sessions/${U.sid}/unlock`, ids ? { ids } : { all: true });
    toast(r.unlocked === 1 ? "Žiak je odomknutý." : r.unlocked ? `Odomknutí: ${r.unlocked}.` : "Nikto nebol zamknutý.");
    if (r.guard) updateGuard(Object.assign({}, U.st && U.st.guard, r.guard));
    await refreshSession();
  } catch (e) { toast(e.message, true); if (btn) btn.disabled = false; }
}

function unlaunchedWarning() {
  const left = unlaunched();
  return left.length ? `Nespustili ste povinné úlohy ${left.map((x) => x.label).join(", ")}; žiaci ich nedostali.` : "";
}

async function setPart(part, confirmed) {
  const s = U.st.session;
  if (!confirmed && s.part === "lesson" && part !== "lesson" && unlaunchedWarning()
      && !confirm(unlaunchedWarning() + "\n\nNaozaj ukončiť časť Hodina?")) return;
  if (!confirmed && s.part && s.part !== "lesson" && part !== s.part) {
    const t = U.st.tests.find((x) => x.part === s.part);
    if (t && t.started > t.finished && !confirm(`Test ešte píše ${t.started - t.finished} žiakov. Ukončiť ho pre všetkých a prepnúť?`)) return;
  }
  try {
    const r = await api(`/api/t/sessions/${U.sid}/part`, { part, confirm: !!confirmed });
    if (r.needConfirm) {
      if (confirm(r.warning + "\n\nNaozaj ho spustiť teraz?")) return setPart(part, true);
      return;
    }
    await refreshSession();
  } catch (e) { toast(e.message, true); }
}

async function closeSession() {
  const left = U.st && U.st.session.hasLesson ? unlaunchedWarning() : "";
  if (!confirm((left ? left + "\n\n" : "") + "Ukončiť hodinu? Žiaci sa odhlásia a spustí sa kontrola dát.")) return;
  try {
    const out = await api(`/api/t/sessions/${U.sid}/close`, {});
    U.sid = null;
    clearView();
    renderNav("hodina");
    $("view").replaceChildren(card(head("Hodina je ukončená"), h("div", { class: "report", id: "s-check" })));
    renderCheck(out);
    $("view").appendChild(h("div", {}, h("button", { class: "btn btn-primary", type: "button", onclick: () => { location.hash = "triedy"; } }, "Späť na triedy")));
  } catch (e) { toast(e.message, true); }
}

async function runCheck() {
  try { renderCheck(await api(`/api/t/sessions/${U.sid}/check`)); toast("Kontrola dát je hotová."); }
  catch (e) { toast(e.message, true); }
}

function renderCheck(chk) {
  const box = $("s-check");
  if (!box || !chk || !chk.report) return;
  const r = chk.report;
  box.replaceChildren(
    h("p", { class: chk.ok ? "" : "e" }, h("strong", { text: chk.ok ? "V poriadku" : "Treba opraviť" }),
      ` — chyby: ${r.errors.length}, upozornenia: ${r.warnings.length}` + (chk.at ? ` (${fmtTime(chk.at)})` : "")),
    ...r.errors.map((x) => h("p", { class: "e", text: "CHYBA " + x })),
    ...r.warnings.map((x) => h("p", { class: "w", text: "UPOZORNENIE " + x })),
    ...r.notes.map((x) => h("p", { class: "n", text: x })));
}

function renderClosed(st, view) {
  const s = st.session;
  view.replaceChildren(card(head(`Ukončená hodina: ${topicTitle(s.topicId)}`),
    h("p", { class: "small", text: `Trieda ${s.className} · ${SUBJECT[s.subject] || s.subject}${s.condition ? " · spôsob " + s.condition : ""} · od ${fmtTime(s.createdAt)} do ${fmtTime(s.closedAt)}` }),
    s.run ? h("p", { class: "small muted", text: `Dáta: RUNS/${s.run.folder}${s.run.kind === "test" ? " (testovací beh)" : ""}` }) : null,
    h("h3", { style: "margin-top:12px", text: "Časti" }),
    h("ul", { class: "list" }, st.parts.map((p) => h("li", {}, h("strong", { text: partLabel(p.part) }), h("span", { class: "spacer" }),
      h("span", { class: "small muted", text: `${fmtTime(p.startedAt)} – ${fmtTime(p.stoppedAt)}` })))),
    h("h3", { style: "margin-top:12px", text: "Kontrola dát" }), h("div", { class: "report", id: "s-check" })));
  if (st.check) renderCheck(st.check);
}

async function openClosed(id) {
  try {
    const st = await api(`/api/t/sessions/${id}`);
    const box = h("div");
    renderClosed(st, box);
    openSheet("Hodina", "", box);
  } catch (e) { toast(e.message, true); }
}

// ----------------------------------------------- the kit's lesson dashboard
function updateLesson(L) {
  const c = L.counts;
  $("d-tiles").replaceChildren(
    h("div", { class: "tile" }, h("b", { text: String(c.pupils) }), h("span", { text: "v hodine" })),
    h("div", { class: "tile" }, h("b", { text: String(c.finished) }), h("span", { text: "dokončili úlohy" })),
    h("div", { class: "tile" }, h("b", { text: String(c.waiting || 0) }), h("span", { text: "čakajú na úlohu" })));
  renderMandatory(L.mandatory || []);
  const hist = $("d-hist"); hist.replaceChildren();
  const max = Math.max(1, ...Object.values(L.progress));
  Object.entries(L.progress).forEach(([k, v]) => {
    if ((k === "medzikrok" || k === "čaká") && !v) return;
    hist.appendChild(h("div", { class: "hist-row" }, h("span", { text: k }),
      h("div", { class: "result-track" }, h("i", { style: `width:${100 * v / max}%` })), h("b", { text: String(v) })));
  });
  const grid = $("d-grid"); grid.replaceChildren();
  if (!L.grid.length) grid.appendChild(h("p", { class: "muted small", text: "Zatiaľ nikto nepracuje na úlohách." }));
  L.grid.forEach((p) => grid.appendChild(h("div", { class: "pupil " + (p.online ? "on" : "off"), title: p.online ? "online" : "offline" },
    h("b", { text: p.task }), h("span", { class: "mono", text: p.id }))));
  const hl = L.health;
  const rows = [["Udalosti v zázname", hl.events], ["Otázky asistentovi", hl.prompts], ["Odpovede asistenta", hl.replies],
                ["Chyby poskytovateľa", hl.provider_errors], ["Zásahy strážcu (A)", hl.guard_violations],
                ["Medián odozvy", hl.latency_ms_median === null ? "—" : `${hl.latency_ms_median} ms`],
                ["Poskytovateľ", L.lesson.provider]];
  $("d-health").replaceChildren(...rows.flatMap(([k, v]) => [h("span", { class: "muted", text: k }), h("b", { text: String(v) })]));
  renderLive(L.live);
  markRunning(L.live);
}

// --- the mandatory tasks (U1-U8): the pupils get them only after "Spustiť" -------
const unlaunched = () => ((U.st && U.st.lesson && U.st.lesson.mandatory) || []).filter((x) => !x.released);
const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString("sk-SK", { hour: "2-digit", minute: "2-digit" });

function renderMandatory(list) {
  const box = $("mt-list");
  if (!box) return;
  const running = U.st.session.part === "lesson";
  const launched = list.filter((x) => x.released).length;
  const next = list.find((x) => !x.released);
  const count = $("mt-count");
  count.textContent = `spustené ${launched} z ${list.length}`;
  count.className = "chip " + (launched === list.length ? "chip-good" : running ? "chip-warn" : "chip-soft");
  const shown = U.st.lesson && U.st.lesson.solution;
  $("mt-note").textContent = !running
    ? "Úlohy spustíte, keď beží časť Hodina. Dovtedy ich žiaci nevidia."
    : shown ? `Žiaci vidia riešenie úlohy ${shown.label} (videlo ho ${shown.seen}). Skryjete ho tlačidlom pri úlohe.`
    : !launched ? "Žiaci počúvajú výklad a čakajú. Prvú úlohu spustite, keď ju majú riešiť."
    : next ? "Žiak dostane spustené úlohy po poradí; kto ich má hotové, čaká na ďalšiu. Riešenie spustenej úlohy ukážete celej triede tlačidlom Ukázať riešenie."
    : "Všetky povinné úlohy sú spustené. Riešenie ukážete celej triede tlačidlom Ukázať riešenie.";
  // the rows are made once (an open "Celé zadanie" stays open); the state is refreshed
  if (box.childElementCount !== list.length) {
    const firstLine = (t) => (t.split("\n").find((l) => l.trim()) || "").trim();
    box.replaceChildren(...list.map((x) => h("li", { class: "mt-row", "data-id": x.id },
      h("div", { class: "mt-main" },
        h("div", { class: "mt-title" }, h("b", { class: "mt-label", text: x.label }),
          x.skill ? h("span", { class: "mt-skill", text: x.skill }) : null),
        h("details", { class: "mt-prompt" }, h("summary", { text: firstLine(x.prompt), title: "Celé zadanie" }),
          h("p", { text: x.prompt }))),
      h("div", { class: "mt-side" }, h("span", { class: "mt-state" }), h("span", { class: "small muted mt-nums" }),
        h("button", { class: "btn btn-sm mt-launch", type: "button", onclick: () => releaseTask(x.id) }, "Spustiť"),
        h("button", { class: "btn btn-sm mt-sol", type: "button", hidden: true, onclick: () => toggleSolution(x.id) }, "Ukázať riešenie")))));
  }
  list.forEach((x) => {
    const row = box.querySelector(`.mt-row[data-id="${x.id}"]`);
    if (!row) return;
    row.classList.toggle("released", x.released);
    row.classList.toggle("next", running && next && next.id === x.id);
    const st = row.querySelector(".mt-state");
    st.className = "mt-state chip " + (x.released ? "chip-good" : "chip-soft");
    st.textContent = x.released ? `spustená ${x.releasedAt ? hhmm(x.releasedAt) : ""}`.trim() : "nespustená";
    row.querySelector(".mt-nums").textContent = x.released
      ? `rieši ${x.working} · hotovo ${x.done}` + (x.skipped ? ` · preskočili ${x.skipped}` : "") : "";
    const b = row.querySelector(".mt-launch");
    b.hidden = x.released;
    b.disabled = !can("write") || !running;
    b.className = "btn btn-sm mt-launch " + (next && next.id === x.id ? "btn-primary" : "btn-secondary");
    // the worked solution: for a launched task, to the whole class, one at a time
    const sb = row.querySelector(".mt-sol");
    row.classList.toggle("showing", !!x.solutionShown);
    sb.hidden = !x.released || !running;
    sb.disabled = !can("write");
    sb.textContent = x.solutionShown ? "Skryť riešenie" : "Ukázať riešenie";
    sb.className = "btn btn-sm mt-sol " + (x.solutionShown ? "btn-primary" : "btn-secondary");
    if (x.solutionShown) {
      st.className = "mt-state chip chip-violet";
      st.textContent = "riešenie na obrazovkách";
    }
  });
}

async function toggleSolution(id) {
  const x = (U.st.lesson.mandatory || []).find((m) => m.id === id);
  try {
    if (x && x.solutionShown) {
      await api(`/api/t/sessions/${U.sid}/solution/hide`, {});
      toast("Riešenie je skryté.");
    } else {
      await api(`/api/t/sessions/${U.sid}/solution/show`, { taskId: id });
      toast(`Žiaci vidia riešenie úlohy ${x ? x.label : id}.`);
    }
    await refreshSession();
  } catch (e) { toast(e.message, true); }
}

async function releaseTask(id) {
  try {
    await api(`/api/t/sessions/${U.sid}/task/release`, { taskId: id });
    const x = (U.st.lesson.mandatory || []).find((m) => m.id === id);
    toast(`${x ? x.label : "Úloha"} je spustená, žiaci ju dostanú.`);
    await refreshSession();
  } catch (e) { toast(e.message, true); }
}

// What the teacher opened on the live card (the class's text answers, the
// correct answer) stays open while the panel refreshes every 2 s, for the same
// showing; a new showing starts closed. An unchanged activity is not redrawn.
const liveUi = { key: null, texts: false, explain: false, sig: null };

function renderLive(live) {
  const body = $("l-body");
  $("d-live").classList.toggle("on", !!live);
  const sig = JSON.stringify([live, can("write")]);
  if (sig === liveUi.sig && body.childElementCount) return;
  liveUi.sig = sig;
  const key = live ? `${live.activity.id}#${live.version}` : null;
  if (key !== liveUi.key) Object.assign(liveUi, { key, texts: false, explain: false });
  if (!live) {
    $("h-live").textContent = "Žiadna aktivita práve nebeží";
    $("l-type").textContent = "Interaktívna časť";
    body.replaceChildren(h("p", { class: "live-empty" }, "Vyberte aktivitu v knižnici a stlačte ", h("strong", { text: "Spustiť" }), ". Zobrazí sa naraz všetkým žiakom na hodine."));
    return;
  }
  const a = live.activity, r = live.results || {};
  $("h-live").textContent = a.title;
  $("l-type").textContent = TYPE_LABELS[a.type];
  body.replaceChildren();
  const stat = (big, label) => h("div", {}, h("div", { class: "live-count", text: big }), h("span", { class: "small muted", text: label }));
  body.appendChild(h("div", { class: "live-stats" },
    stat(`${r.n || 0}`, `odpovedí z ${r.viewers || 0} zobrazení`),
    r.correct_share !== undefined ? stat(`${Math.round(100 * r.correct_share)} %`, "správne") : null,
    r.confidence_mean !== undefined ? stat(`${Math.round(r.confidence_mean)} %`, "priemerná istota") : null,
    r.completed !== undefined && a.type !== "animation" ? stat(`${r.completed}`, "dokončili") : null,
    h("span", { class: "spacer" }),
    live.revealed ? h("span", { class: "chip chip-good", text: "výsledky zverejnené" }) : null));
  if (a.question) body.appendChild(h("p", { class: "act-question", style: "font-size:1rem", text: a.question }));
  if (r.counts && r.options) {
    const total = r.counts.reduce((x, y) => x + y, 0) || 1;
    body.appendChild(h("div", { class: "result-bars" }, r.options.map((o, k) => h("div", { class: "result-row" + ((a.key === k || a.answer === k) ? " correct" : "") },
      h("div", {}, h("div", { class: "result-label" }, h("strong", { text: "ABCDEFGH"[k] }), h("span", { text: o }),
          (a.key === k || a.answer === k) ? h("span", { class: "chip chip-good", text: "správne" }) : null),
        h("div", { class: "result-track" }, h("i", { style: `width:${(100 * r.counts[k] / total).toFixed(1)}%` }))),
      h("div", { class: "result-n", text: String(r.counts[k]) })))));
  } else if (r.values && r.values.length && a.type === "predict") {
    body.appendChild(h("div", { class: "kv" },
      h("div", {}, h("b", { text: String(r.median) }), h("span", { text: "medián" })),
      r.min !== undefined ? h("div", {}, h("b", { text: `${r.min} – ${r.max}` }), h("span", { text: "rozpätie" })) : null,
      a.answer !== undefined ? h("div", {}, h("b", { text: String(a.answer) }), h("span", { text: "správna hodnota" })) : null));
  } else if (r.score_mean !== undefined) {
    body.appendChild(h("p", { text: `Priemerne ${Math.round(100 * r.score_mean)} % položiek na správnom mieste.` }));
  }
  if (r.confidence_bins) {
    const max = Math.max(1, ...r.confidence_bins);
    body.appendChild(h("div", { style: "margin-top:14px" },
      h("p", { class: "results-sub", text: `${a.confidence_label || "Istota"} · priemer ${Math.round(r.confidence_mean)} %` }),
      h("div", { class: "bins" }, r.confidence_bins.map((n) => h("div", {}, h("b", { text: String(n) }), h("i", { style: `height:${Math.round(100 * n / max)}%` })))),
      h("div", { class: "bins-scale" }, ["0–19 %", "20–39 %", "40–59 %", "60–79 %", "80–100 %"].map((t) => h("span", { text: t })))));
  }
  if (r.texts && r.texts.length) {
    const label = () => (liveUi.texts ? "Skryť odpovede" : `Zobraziť odpovede (${r.texts.length}, anonymne)`);
    const box = h("div", { class: "texts", hidden: !liveUi.texts }, r.texts.map((t) => h("p", { text: t })));
    const tg = h("button", { class: "btn btn-secondary btn-sm", type: "button", id: "l-texts", "aria-expanded": String(liveUi.texts),
      onclick: () => { liveUi.texts = !liveUi.texts; box.hidden = !liveUi.texts; tg.textContent = label(); tg.setAttribute("aria-expanded", String(liveUi.texts)); } }, label());
    body.appendChild(h("div", { style: "margin-top:14px" }, tg, box));
  }
  // what the class sees with the results: the correct answer, the explanation
  const said = a.explain || r.explain;
  if (said) {
    const d = h("details", { style: "margin-top:14px", id: "l-explain", open: liveUi.explain || null },
      h("summary", { class: "small", style: "cursor:pointer;font-weight:600", text: "Správna odpoveď a vysvetlenie (žiaci ich uvidia po zverejnení)" }),
      h("p", { class: "callout callout-good small", style: "margin-top:8px;white-space:pre-wrap", text: said }));
    d.addEventListener("toggle", () => { liveUi.explain = d.open; });
    body.appendChild(d);
  }
  // an animation is only watched: nothing to publish (the server refuses it too)
  const revealable = live.revealable !== false;
  body.appendChild(h("div", { class: "actions", style: "margin-top:18px" },
    live.revealed || !can("write") || !revealable ? null : h("button", { class: "btn btn-good", type: "button", onclick: () => act("reveal") }, "Zverejniť výsledky triede"),
    h("button", { class: "btn btn-secondary", type: "button", onclick: () => preview(a) }, "Náhľad"),
    can("write") ? h("button", { class: "btn btn-danger", type: "button", onclick: () => act("close") }, "Ukončiť aktivitu") : null));
}

async function act(what, body) {
  try { await api(`/api/t/sessions/${U.sid}/activity/${what}`, body || {}); await refreshSession(); }
  catch (e) { toast(e.message, true); }
}

async function loadLibrary() {
  U.library = await api(`/api/t/sessions/${U.sid}/library`);
  const packs = U.library.packs;
  if (!U.tab || !packs.some((p) => p.pack === U.tab)) {
    const own = packs.find((p) => p.pack === U.library.subject);
    U.tab = own ? own.pack : (packs[0] && packs[0].pack);
  }
  renderTabs(); renderLibrary();
}
function renderTabs() {
  const tabs = $("d-tabs"); if (!tabs) return;
  tabs.replaceChildren(...U.library.packs.map((p) => h("button", { type: "button", role: "tab", "aria-selected": p.pack === U.tab ? "true" : "false",
    onclick: () => { U.tab = p.pack; renderTabs(); renderLibrary(); } }, `${PACK_LABELS[p.pack] || p.title} (${p.activities.length})`)));
}
function renderLibrary() {
  const lib = $("d-lib"); if (!lib) return;
  lib.replaceChildren();
  const pack = U.library.packs.find((p) => p.pack === U.tab);
  if (!pack) { lib.appendChild(h("p", { class: "muted", text: "Žiadne aktivity." })); return; }
  pack.activities.forEach((a) => lib.appendChild(h("article", { class: "lib-card", "data-id": a.id },
    h("div", { class: "row" }, h("span", { class: "chip chip-accent", text: TYPE_LABELS[a.type] })),
    h("strong", { text: a.title }),
    h("p", { class: "q", text: a.question || a.intro || "" }),
    a.note ? h("p", { class: "small", style: "color:var(--warn)", text: "⚠ " + a.note }) : null,
    h("div", { class: "row" },
      can("write") ? h("button", { class: "btn btn-primary btn-sm", type: "button", onclick: () => act("start", { id: a.id }) }, "Spustiť") : null,
      h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => preview(a) }, "Náhľad")))));
  markRunning(U.st && U.st.lesson && U.st.lesson.live);
}
function markRunning(live) {
  document.querySelectorAll(".lib-card").forEach((c) => c.classList.toggle("running", !!live && c.dataset.id === live.id));
}

let previewHandle = null;
function preview(a) {
  const body = h("div");
  const view = { activity: Object.assign({}, a, { display: a.type === "order" ? a.items.map((_, k) => k).reverse() : undefined }), version: 0, revealed: false, mine: null };
  openSheet(a.title, "Náhľad", body);
  previewHandle = window.Activity.render(body, view, {
    submit: () => Promise.resolve({ mine: null }).then((r) => { toast("Náhľad — odpoveď sa neodosiela."); return r; }),
  });
}
$("sheet-close").addEventListener("click", () => { if (previewHandle && previewHandle.destroy) previewHandle.destroy(); previewHandle = null; });

// ------------------------------------------------------- a new activity
function toggleCreate() {
  const box = $("d-create");
  box.hidden = !box.hidden;
  if (!box.hidden) { buildCreate(); box.scrollIntoView({ behavior: "smooth" }); }
}

function buildCreate() {
  const box = $("d-create");
  const kinds = [["poll", "Rýchla otázka"], ["number", "Predpoveď číslom"], ["reflect", "Reflexia"], ["json", "Vlastná (JSON)"]];
  const seg = h("div", { class: "segmented", role: "group", "aria-label": "Typ aktivity", style: "margin-bottom:16px" },
    kinds.map(([k, l]) => h("button", { type: "button", "aria-pressed": U.kind === k ? "true" : "false", onclick: () => { U.kind = k; buildCreate(); } }, l)));
  const form = h("div", { class: "stack", id: "n-form" });
  const err = h("p", { class: "field-error", id: "n-error", role: "alert" });
  const save = h("label", { class: "row", style: "font-weight:600" }, h("input", { id: "n-save-lib", type: "checkbox" }), "Uložiť aj do knižnice školy (na ďalšie hodiny)");
  box.replaceChildren(head("Nová aktivita", h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: toggleCreate }, "Zavrieť")),
    seg, form, save, err,
    h("div", { class: "actions" },
      h("button", { class: "btn btn-primary", type: "button", onclick: () => saveActivity(true) }, "Uložiť a spustiť"),
      h("button", { class: "btn btn-secondary", type: "button", onclick: () => saveActivity(false) }, "Len uložiť")));
  const field = (label, el) => h("div", {}, h("label", { text: label }), el);
  if (U.kind === "json") {
    form.appendChild(field("Definícia aktivity (JSON)", h("textarea", { id: "n-json", rows: "12", class: "mono", spellcheck: "false",
      placeholder: '{\n  "type": "poll",\n  "title": "Rýchla otázka",\n  "question": "…",\n  "options": ["A", "B"],\n  "key": 0,\n  "confidence": true\n}' })));
    form.appendChild(h("p", { class: "fineprint", text: "Typy: poll, predict, order, animation, handson, reflect. Widgety: binary-search, search-race, guess-number, interest, circuit, frames, circle-motion, orbits, code-trace." }));
    return;
  }
  form.appendChild(field("Názov (nepovinné)", h("input", { id: "n-title", type: "text", maxlength: "120", placeholder: U.kind === "reflect" ? "Výstupný lístok" : "Rýchla otázka" })));
  form.appendChild(field(U.kind === "reflect" ? "Otázka na zamyslenie" : "Otázka", h("textarea", { id: "n-q", rows: "2", placeholder: U.kind === "reflect" ? "Čo ti dnes ešte nie je jasné?" : "Napíšte otázku…" })));
  if (U.kind === "poll") {
    const list = h("div", { id: "n-opts" });
    const add = () => {
      const k = list.childElementCount;
      if (k >= 6) return;
      list.appendChild(h("div", { class: "opt-row" },
        h("input", { type: "radio", name: "n-key", value: String(k), "aria-label": "Správna možnosť" }),
        h("input", { type: "text", placeholder: `Možnosť ${"ABCDEF"[k]}`, "data-opt": "1" }),
        h("span", { class: "small muted", text: "ABCDEF"[k] })));
    };
    add(); add(); add();
    form.appendChild(h("div", {}, h("label", { text: "Možnosti (kolieskom označte správnu, ak nejaká je)" }), list,
      h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: add }, "+ možnosť")));
  }
  if (U.kind === "number") {
    form.appendChild(h("div", { class: "row" },
      field("Správna hodnota (nepovinné)", h("input", { id: "n-ans", type: "number", step: "any" })),
      field("Tolerancia", h("input", { id: "n-tol", type: "number", step: "any", value: "0", min: "0" }))));
  }
  form.appendChild(h("label", { class: "row", style: "font-weight:600" }, h("input", { id: "n-conf", type: "checkbox", checked: true }),
    U.kind === "reflect" ? "Pýtať sa aj „Nakoľko téme rozumieš?“ (0–100 %)" : "Pýtať sa na istotu (0–100 %)"));
}

function readActivity() {
  if (U.kind === "json") {
    try { return JSON.parse($("n-json").value); } catch (e) { throw new Error("JSON sa nedá prečítať: " + e.message); }
  }
  const q = ($("n-q").value || "").trim();
  const title = ($("n-title").value || "").trim();
  const conf = $("n-conf").checked;
  if (!q) throw new Error("Napíšte otázku.");
  if (U.kind === "poll") {
    const opts = Array.from(document.querySelectorAll("[data-opt]")).map((x) => x.value.trim());
    const keyEl = document.querySelector("input[name=n-key]:checked");
    const filled = opts.map((o, k) => [o, k]).filter(([o]) => o);
    if (filled.length < 2) throw new Error("Zadajte aspoň dve možnosti.");
    const def = { type: "poll", title: title || "Rýchla otázka", question: q, options: filled.map(([o]) => o), confidence: conf };
    if (keyEl) { const k = filled.findIndex(([, idx]) => idx === Number(keyEl.value)); if (k >= 0) def.key = k; }
    return def;
  }
  if (U.kind === "number") {
    const def = { type: "predict", title: title || "Predpoveď", question: q, input: { kind: "number", tolerance: Number($("n-tol").value || 0) }, confidence: conf };
    if ($("n-ans").value !== "") def.answer = Number($("n-ans").value);
    return def;
  }
  return { type: "reflect", title: title || "Reflexia", question: q, confidence: conf };
}

async function saveActivity(start) {
  $("n-error").textContent = "";
  let def;
  try { def = readActivity(); } catch (e) { $("n-error").textContent = e.message; return; }
  const saveLib = $("n-save-lib").checked;
  try {
    await api(`/api/t/sessions/${U.sid}/activity/create`, { definition: def, start, save: saveLib });
    toast(start ? "Aktivita beží." : "Aktivita je uložená.");
    U.tab = saveLib ? "skola" : "vlastne";
    $("d-create").hidden = true;
    await loadLibrary(); await refreshSession();
  } catch (e) { $("n-error").textContent = e.message; }
}

// ------------------------------------------------- lesson preview, lecture
async function openLessonPreview(tid) {
  try {
    const d = await api(`/api/t/topics/${tid}/lesson`);
    openSheet(d.title, "Úlohy hodiny",
      d.status ? h("p", { class: "callout callout-warn small", text: d.status }) : null,
      h("div", { class: "task-list" }, d.tasks.map((t) => h("article", {},
        h("div", { class: "row" }, h("strong", { text: t.id }), h("span", { class: "chip chip-soft", text: t.kind === "main" ? "úloha" : t.kind === "scaffold" ? "medzikrok (len A)" : "náročnejšia varianta (len A)" }),
          h("span", { class: "small muted", text: t.skill })),
        h("p", { style: "white-space:pre-wrap", text: t.prompt }),
        h("p", { class: "small muted", style: "white-space:pre-wrap", text: "Odpoveď: " + (t.answer || "—") }),
        t.solution ? h("details", {}, h("summary", { text: "Vzorové riešenie" }), h("p", { class: "small", style: "white-space:pre-wrap", text: t.solution })) : null))),
      h("h3", { style: "margin-top:16px", text: "Aktivity" }),
      h("ul", { class: "list" }, d.activities.map((a) => h("li", {}, h("span", { class: "chip chip-accent", text: TYPE_LABELS[a.type] || a.type }), h("span", { text: a.title }),
        a.note ? h("span", { class: "small", style: "color:var(--warn)", text: "⚠ " + a.note }) : null))));
  } catch (e) { toast(e.message, true); }
}

async function openLecture(tid) {
  try {
    const r = await fetch(`/api/t/topics/${tid}/lecture`, { headers: { "X-Auth": U.token } });
    const text = await r.text();
    if (!r.ok) throw new Error("Text výkladu sa nepodarilo načítať.");
    openSheet("Text výkladu pre učiteľa", "výklad", h("pre", { class: "text", text }));
  } catch (e) { toast(e.message, true); }
}

// ===================================================================== admin
const ADMIN_TABS = [["prehlad", "Prehľad"], ["hodiny", "Všetky hodiny"], ["suhlasy", "Súhlasy"], ["export", "Behy a export"],
                    ["vymazanie", "Vymazanie údajov"], ["audit", "Audit"], ["tlac", "Testy na tlač"]];

async function showAdmin(tab, seq) {
  const view = $("view");
  view.replaceChildren(h("div", { class: "page-title" }, h("h1", { text: "Výskum" })),
    h("div", { class: "tabs-row" }, ADMIN_TABS.map(([k, l]) => h("button", { type: "button", "aria-selected": k === tab ? "true" : "false",
      onclick: () => { location.hash = `vyskum/${k}`; } }, l))));
  const box = h("div", { class: "stack" });
  view.appendChild(box);
  const fn = { prehlad: adminOverview, hodiny: adminSessions, suhlasy: adminConsent, export: adminExport,
               vymazanie: adminWithdraw, audit: adminAudit, tlac: adminPrint }[tab] || adminOverview;
  await fn(box);
}

function table(cols, rows) {
  return h("div", { class: "table-wrap" }, h("table", { class: "grid" },
    h("thead", {}, h("tr", {}, cols.map(([, l]) => h("th", { text: l })))),
    h("tbody", {}, rows.map((r) => h("tr", {}, cols.map(([k]) => h("td", { text: r[k] === null || r[k] === undefined ? "—" : String(r[k]) })))))));
}

// the switch for a trial: everything recorded in new lessons of the school (or of
// one class) goes to RUNS/test_run_<school>_<date>_<time> instead of the production run
async function testRunCard() {
  const d = await api("/api/a/runs");
  const title = h("h2");
  const school = h("select", { "aria-label": "Škola" }, d.schools.map((s) => h("option", { value: s.id, text: `${s.name} (${s.id})` })));
  const klass = h("select", { "aria-label": "Trieda" });
  const sw = h("input", { type: "checkbox", role: "switch", id: "test-run-switch", disabled: !can("admin") });
  const state = h("p", { class: "small", id: "test-run-state" });
  const err = h("p", { class: "field-error", role: "alert" });
  const others = h("ul", { class: "list" });
  const activeOf = (sid) => d.runs.find((r) => r.on && r.school === sid);
  const fill = () => {
    const s = d.schools.find((x) => x.id === school.value);
    const on = activeOf(school.value);
    title.textContent = `Testovací beh pre školu ${s ? s.name : ""}`;
    klass.replaceChildren(h("option", { value: "", text: "celá škola" }), ...(s ? s.classes : []).map((k) => h("option", { value: k.id, text: k.label })));
    klass.value = on && on.classId ? on.classId : "";
    klass.disabled = !!on || !can("admin");
    sw.checked = !!on;
    state.textContent = on
      ? `Zapnutý od ${fmtTime(on.startedAt)} pre ${on.className ? "triedu " + on.className : "celú školu"}. Nové hodiny idú do RUNS/${on.folder}. Hodiny, ktoré už bežia, ostávajú v behu, v ktorom začali.`
      : "Vypnutý: hodiny tejto školy idú do jej produkčného behu.";
    const act = d.runs.filter((r) => r.on);
    others.replaceChildren(...act.map((r) => h("li", {}, h("strong", { text: r.schoolName }),
      h("span", { class: "small muted", text: `${r.className ? "trieda " + r.className : "celá škola"} · od ${fmtTime(r.startedAt)}` }),
      h("span", { class: "spacer" }), h("span", { class: "chip chip-warn mono chip-path", text: r.folder }))));
    others.hidden = !act.length;
  };
  school.addEventListener("change", () => { err.textContent = ""; fill(); });
  sw.addEventListener("change", async () => {
    err.textContent = "";
    const on = sw.checked;
    sw.disabled = true;
    try {
      await api("/api/a/test-run", { school: school.value, classId: on ? (klass.value || null) : null, on });
      d.runs = (await api("/api/a/runs")).runs;
      toast(on ? "Testovací beh je zapnutý." : "Testovací beh je vypnutý.");
    } catch (e) { err.textContent = e.message; }
    finally { sw.disabled = !can("admin"); fill(); }
  });
  fill();
  return h("section", { class: "card card-pad", id: "test-run" },
    h("div", { class: "card-head" }, title),
    h("div", { class: "row test-run-row" },
      h("label", { class: "field-inline" }, h("span", { text: "Škola" }), school),
      h("label", { class: "field-inline" }, h("span", { text: "Trieda (nepovinné)" }), klass),
      h("label", { class: "switch", for: "test-run-switch" }, sw, h("span", { class: "switch-track", "aria-hidden": "true" }), h("span", { text: "Zapnutý" }))),
    state, err, others,
    h("p", { class: "fineprint", text: "Kým je zapnutý, všetko, čo sa zaznamená v nových hodinách tejto školy (alebo len zvolenej triedy), ide do priečinka RUNS/test_run_<škola>_<dátum>_<čas>, nie do produkčného behu. Test v testovacom behu nebráni žiakovi napísať ho potom naostro." }));
}

async function adminOverview(box) {
  const o = await api("/api/a/overview");
  const a = o.assistant, app = o.app;
  box.append(await testRunCard());
  box.append(
    card(head("Aplikácia"), h("div", { class: "kv" },
      h("div", {}, h("b", { text: app.version }), h("span", { text: "verzia aplikácie" })),
      h("div", {}, h("b", { text: app.content }), h("span", { text: "verzia obsahu" })),
      h("div", {}, h("b", { text: String(app.openSessions) }), h("span", { text: "otvorené hodiny" })),
      h("div", {}, h("b", { text: `${Math.round(app.uptimeS / 60)} min` }), h("span", { text: "beží" })),
      h("div", {}, h("b", { text: app.logAnswerText ? "áno" : "nie" }), h("span", { text: "ukladá sa text odpovedí" })))),
    card(head("Asistent"), h("div", { class: "kv" },
      h("div", {}, h("b", { text: a.provider }), h("span", { text: "poskytovateľ" })),
      h("div", {}, h("b", { text: a.model }), h("span", { text: "model (pevná verzia)" })),
      h("div", {}, h("b", { text: a.keySet ? "nastavený" : "chýba" }), h("span", { text: "API kľúč" })),
      h("div", {}, h("b", { text: `${a.calls}${a.monthlyLimit ? " / " + a.monthlyLimit : ""}` }), h("span", { text: `volania v ${a.month}` })),
      h("div", {}, h("b", { text: a.perPupilSessionLimit || "bez limitu" }), h("span", { text: "limit na žiaka a hodinu" })))),
    usageCard(a),
    card(head("Školy"), table([["id", "Kód"], ["name", "Názov"], ["networks", "Siete"]],
      o.schools.map((s) => Object.assign({}, s, { networks: s.networks.join(", ") || "ľubovoľná" })))),
    card(head("Triedy"), table([["id", "Trieda"], ["school", "Škola"], ["label", "Označenie"], ["codes", "Kódy"], ["paperList", "Zoznam súhlasov"], ["roster", "Zoznam mien"]],
      o.classes.map((c) => Object.assign({}, c, { paperList: c.paperList ? "áno" : "nie", roster: c.roster ? "áno" : "nie",
      })))),
    card(head("Používatelia"), table([["code", "Kód"], ["name", "Meno"], ["role", "Rola"], ["school", "Škola"], ["classes", "Triedy"], ["subjects", "Predmety"]],
      o.users.map((u) => Object.assign({}, u, { classes: u.classes.join(", "), subjects: u.subjects.join(", ") })))),
    h("p", { class: "fineprint", text: "Školy, triedy a používateľov mení konfiguračný súbor (config.toml) a reštart aplikácie." }));
}

// the assistant's counter (app/budget.py): per month, model and condition
function usageCard(a) {
  const u = a.usage;
  if (!u) return h("div");
  const num = (n) => Number(n || 0).toLocaleString("sk-SK");
  const usd = (x) => (x === null || x === undefined ? "—" : "$" + x.toFixed(x < 1 ? 4 : 2));
  const t = u.total, m = u.thisMonth;
  const rows = u.rows.map((r) => ({
    month: r.month, model: r.model, condition: r.condition, questions: num(r.questions), calls: num(r.calls),
    blocked: num(r.blocked), failed: num(r.failed), limited: num(r.limited),
    tokens: r.input_tokens + r.output_tokens + r.cache_read_tokens + r.cache_write_tokens
      ? `${num(r.input_tokens + r.cache_write_tokens)} / ${num(r.cache_read_tokens)} / ${num(r.output_tokens)}` : "—",
    price: usd(r.priceUsd),
  }));
  return card(head("Počítadlo asistenta"),
    h("div", { class: "kv" },
      h("div", {}, h("b", { text: num(t.calls) }), h("span", { text: "volaní modelu spolu" })),
      h("div", {}, h("b", { text: `${num(m.calls)}${a.monthlyLimit ? " / " + num(a.monthlyLimit) : ""}` }), h("span", { text: `volaní v ${u.month}` })),
      h("div", {}, h("b", { text: num(t.questions) }), h("span", { text: "otázok žiakov spolu" })),
      h("div", {}, h("b", { text: num(t.blocked) }), h("span", { text: "zastavil filter (bez volania)" })),
      h("div", {}, h("b", { text: num(t.failed + t.limited) }), h("span", { text: "bez odpovede (chyba alebo limit)" })),
      h("div", {}, h("b", { text: `${usd(m.priceUsd)} / ${usd(t.priceUsd)}` }), h("span", { text: "odhad ceny: tento mesiac / spolu" }))),
    rows.length
      ? table([["month", "Mesiac"], ["model", "Model"], ["condition", "Spôsob"], ["questions", "Otázky"], ["calls", "Volania"],
          ["blocked", "Filter"], ["failed", "Chyby"], ["limited", "Nad limit"], ["tokens", "Tokeny: vstup / z cache / výstup"], ["price", "Odhad (USD)"]], rows)
      : h("p", { class: "small muted", style: "margin-top:10px", text: "Asistent zatiaľ nedostal žiadnu otázku." }),
    h("p", { class: "fineprint", style: "margin-top:10px", text: "Volanie = otázka, na ktorú model odpovedal; mesačný limit počíta volania. Otázky = volania + zastavené filtrom + chyby + nad limit. Odhad ceny podľa cenníka Claude; skutočný účet je v Claude Console (Billing). Model „stub“ sú skúšobné odpovede bez modelu, „?“ staršie súčty bez rozdelenia." }));
}

async function adminSessions(box) {
  const d = await api("/api/a/sessions");
  box.append(card(head(`Všetky hodiny (${d.sessions.length})`), table(
    [["created", "Vytvorená"], ["classId", "Trieda"], ["topicId", "Téma"], ["condition", "Spôsob"], ["period", "Perióda"], ["state", "Stav"], ["check", "Kontrola"], ["run", "Beh (priečinok v RUNS)"]],
    d.sessions.map((s) => Object.assign({}, s, { created: fmtTime(s.createdAt), state: s.closedAt ? `ukončená ${fmtTime(s.closedAt)}` : (s.part ? `beží: ${s.part}` : "otvorená"),
      check: s.checkOk === null ? "—" : (s.checkOk ? "v poriadku" : "treba opraviť") })))));
}

async function adminConsent(box) {
  const o = await api("/api/a/overview");
  box.append(h("p", { class: "small", text: "Zoznam kódov žiakov, ktorí majú podpísaný súhlas zákonného zástupcu AJ žiaka. Kód, ktorý v zozname nie je, sa nikdy nezaznamená. Bez zoznamu rozhoduje len voľba žiaka na obrazovke. Učiteľ zoznam nevidí." }));
  for (const c of o.classes) {
    const d = await api(`/api/a/classes/${c.id}/consent`);
    const en = h("input", { type: "checkbox", checked: d.enabled, disabled: !can("admin") });
    const ta = h("textarea", { rows: "4", class: "mono", placeholder: "jeden kód na riadok", disabled: !can("admin") });
    ta.value = d.codes.join("\n");
    const err = h("p", { class: "field-error", role: "alert" });
    const save = h("button", { class: "btn btn-primary btn-sm", type: "button", disabled: !can("admin") }, "Uložiť");
    save.addEventListener("click", async () => {
      err.textContent = "";
      try { const r = await api(`/api/a/classes/${c.id}/consent`, { enabled: en.checked, codes: ta.value }); toast(`Uložené: ${r.count} kódov.`); }
      catch (e) { err.textContent = e.message; }
    });
    box.append(card(head(`Trieda ${c.label} (${c.id})`),
      h("label", { class: "row", style: "font-weight:600" }, en, "Používať zoznam podpísaných súhlasov"), ta, err, h("div", {}, save)));
  }
}

const RUN_KIND = { prod: "produkčný", test: "testovací" };

async function adminExport(box) {
  const d = await api("/api/a/runs");
  const out = h("div", { class: "stack" });
  const sel = h("select", { "aria-label": "Čo exportovať" },
    h("option", { value: "prod", text: "Všetky produkčné behy (štúdia)" }),
    h("option", { value: "all", text: "Všetky behy (aj testovacie)" }),
    ...d.runs.map((r) => h("option", { value: String(r.id), text: `${RUN_KIND[r.kind]}: ${r.folder}` })));
  const go = h("button", { class: "btn btn-primary", type: "button", disabled: !can("admin"),
    onclick: () => download(`/api/a/export.zip?run=${encodeURIComponent(sel.value)}`, `vyskum-${sel.value}.zip`).then(() => toast("Export je stiahnutý.")).catch((e) => toast(e.message, true)) }, "Stiahnuť ZIP");
  box.append(
    card(head(`Behy (${d.runs.length})`),
      h("p", { class: "small", text: `Priečinok RUNS: ${d.root}. Produkčný beh školy vznikne s jej prvou hodinou; testovací beh zapína výskumník v Prehľade. V každom: CLASS_<trieda> / predmet / časť hodiny / súbor <kód žiaka>.json za každého žiaka.` }),
      d.runs.length ? table([["kindText", "Beh"], ["schoolName", "Škola"], ["classText", "Trieda"], ["folder", "Priečinok"], ["from", "Od"], ["to", "Do"], ["sessions", "Hodiny"]],
        d.runs.map((r) => Object.assign({}, r, { kindText: RUN_KIND[r.kind] + (r.on ? " (zapnutý)" : ""), classText: r.className || "celá škola",
          from: fmtTime(r.startedAt), to: r.kind === "prod" ? "—" : (r.endedAt ? fmtTime(r.endedAt) : "beží") })))
        : h("p", { class: "empty", text: "Zatiaľ žiadny beh: vznikne s prvou hodinou." })),
    card(head("Export pre analýzu"),
      h("p", { class: "small", text: "ZIP bez mien: priečinok behu presne ako v RUNS a vedľa neho _ANALYSIS so záznamami v tvare, ktorý číta analýza, s vydanými kódmi, zoznamami súhlasov, metrikami hodín, skórovanými testami a kontrolou dát." }),
      h("div", { class: "row" }, sel, go)),
    card(head("Kontrola dát po behoch", h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: async () => {
      try {
        const c = await api("/api/a/check");
        out.replaceChildren(...(c.runs.length ? c.runs.map((chk) => h("div", { class: "report" },
          h("h3", { text: `${chk.folder}: ${chk.ok ? "v poriadku" : "treba opraviť"}` }),
          ...chk.errors.map((x) => h("p", { class: "e", text: "CHYBA " + x })),
          ...chk.warnings.map((x) => h("p", { class: "w", text: "UPOZORNENIE " + x })),
          ...chk.notes.map((x) => h("p", { class: "n", text: x })))) : [h("p", { class: "empty", text: "Zatiaľ žiadny beh." })]));
      } catch (e) { toast(e.message, true); }
    } }, "Skontrolovať")), out));
}

async function adminWithdraw(box) {
  const code = h("input", { type: "text", class: "code-input", placeholder: "GY-XXXXX-X", maxlength: "20", disabled: !can("admin") });
  const err = h("p", { class: "field-error", role: "alert" });
  const res = h("p", { class: "small" });
  const go = h("button", { class: "btn btn-danger", type: "button", disabled: !can("admin") }, "Vymazať všetky údaje žiaka");
  go.addEventListener("click", async () => {
    err.textContent = ""; res.textContent = "";
    if (!code.value.trim()) { err.textContent = "Zadajte kód."; return; }
    if (!confirm("Vymazať všetky záznamy žiaka s týmto kódom zo všetkých hodín a testov? Ostane len značka o odvolaní (pseudonym a čas). Nedá sa to vrátiť.")) return;
    try {
      const r = await api("/api/a/withdraw", { code: code.value.trim() });
      res.textContent = `Hotovo: upravených súborov ${r.files}, vymazaných záznamov ${r.removedRecords}, vymazaných súborov žiaka v RUNS ${r.pupilFiles}.`;
      code.value = "";
    } catch (e) { err.textContent = e.message; }
  });
  box.append(card(head("Odvolanie súhlasu: vymazanie údajov žiaka"),
    h("p", { class: "small", text: "Kontaktná osoba školy oznámi kód žiaka, ktorý (alebo ktorého zákonný zástupca) súhlas odvolal. Do 30. 6. 2027 sa údaje nájdu podľa kódu a vymažú. Kód sa nikam nezapisuje, ani do auditu." }),
    code, err, h("div", {}, go), res));
}

async function adminAudit(box) {
  const d = await api("/api/a/audit?limit=300");
  box.append(card(head(`Audit (posledných ${d.audit.length})`), table(
    [["when", "Čas"], ["actor", "Kto"], ["role", "Rola"], ["action", "Čo"], ["target", "Cieľ"], ["detailText", "Podrobnosti"], ["ip", "Adresa"]],
    d.audit.map((x) => Object.assign({}, x, { when: fmtTime(x.at), detailText: JSON.stringify(x.detail) === "{}" ? "" : JSON.stringify(x.detail) })))));
}

async function adminPrint(box) {
  const topics = U.me.topics || [];
  const forms = [];
  topics.forEach((t) => Object.values(t.forms).forEach((f) => forms.push(f)));
  ["D0", "D1", "D3", "D4"].forEach((f) => forms.push(f));
  const sel = h("select", {}, forms.map((f) => h("option", { value: f, text: f })));
  const go = h("button", { class: "btn btn-primary btn-sm", type: "button", onclick: () => download(`/api/a/print/${sel.value}`, `${sel.value}.txt`).catch((e) => toast(e.message, true)) }, "Stiahnuť na tlač");
  box.append(card(head("Papierová záloha testov"),
    h("p", { class: "small", text: "Verzia pre žiakov, bez kľúča. Učiteľ testy pred hodinou neotvára: test, ktorý učiteľ pozná vopred, prestáva merať, čo sa žiaci naučili." }),
    h("div", { class: "row" }, sel, go)));
}

// ------------------------------------------------------------------- boot
(async () => {
  if (U.token) { try { await boot(); return; } catch (_) { /* fall through */ } }
  showLogin();
})();
