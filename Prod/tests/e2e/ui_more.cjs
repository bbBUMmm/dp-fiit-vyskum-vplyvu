// ui_more.cjs -- the screen flows ui.cjs does not touch, in a real browser.
//
//   * the teacher shows the worked solution of a launched task on the pupils'
//     screens and hides it again; the pupil's page has no button for it
//   * the teacher switches the questionnaire to the entry test: the pupil's page
//     follows in place, without a reload
//   * the teacher pauses: pupils' pages go to the waiting page and come back
//   * no consent button on the pupil's pages (a pupil who changes their mind
//     tells the teacher after the lesson)
//   * a pupil reloads in the middle of a test and continues where they were
//   * printing the code cards (print media)
//   * the delayed test's button is there but switched off
//   * condition K: no assistant on the pupil's page
//   * the supervisor's session view is read-only
//   * the researcher sets a consent list and deletes a pupil's data
//   * the researcher switches on a test run: the next lesson's data go to
//     RUNS/test_run_..., the pupil's JSON file appears there; switched off again
//   * a lesson in Safe Exam Browser (made through the API: the teacher's form shows
//     the choice switched off): an ordinary browser is sent to SEB; "SEB" (its
//     JavaScript API emulated with the key of the session's real .seb file)
//     gets in without the full-screen gate; the end of the lesson quits SEB
//   * without protection ("Bez ochrany"): no gate, nothing the pupil does locks
//
// Needs a fresh stack (tests/e2e/run.sh starts one).
"use strict";

const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const fs = require("fs");
const crypto = require("crypto");
const { execFileSync } = require("child_process");
const BASE = process.env.BASE || "http://127.0.0.1:18080";
const RUNS = process.env.RUNS_DIR || "";
const OUT = process.env.SHOTS || "e2e-shots";
const PW = { UCITEL: "ucitel-heslo-1", ADMIN: "admin-heslo-1", VEDUCI: "veduci-heslo-1" };
fs.mkdirSync(OUT, { recursive: true });

const errors = [];
const steps = [];
function step(s) { steps.push(s); console.log("  ✓ " + s); }

// The screen lock (static/lockdown.js) covers every pupil page after a load until
// the pupil clicks "continue in full screen". Actions through a selector meet it
// by the handler; element handles call gate() first.
const GATE = ".lock-gate:not([hidden]) .lock-btn";
function withGate(page) {
  page.addLocatorHandler(page.locator(GATE), async (b) => { await b.click({ timeout: 3000 }).catch(() => {}); }, { noWaitAfter: true });
}
async function gate(p) {
  const b = await p.$(GATE);
  if (b) { await b.click({ timeout: 3000 }).catch(() => {}); await p.waitForTimeout(50); }
}
function watch(page, name) {
  // a 423 is the screen lock's answer to a locked pupil (expected in the lock steps)
  // and a 403 is how a lesson in Safe Exam Browser turns an ordinary browser away
  const expected = name === "pupil-no-seb" ? /status of (423|403)/ : /status of 423/;
  page.on("console", (m) => { if (m.type() === "error" && !expected.test(m.text())) errors.push(`${name} console: ${m.text()}`); });
  page.on("pageerror", (e) => errors.push(`${name} exception: ${e.message}`));
  page.on("dialog", (d) => d.accept());
}
// The teacher launches mandatory tasks in the box "Mandatory úlohy": until then
// the pupils' lesson pages wait ("Prebieha vyučovacia hodina").
async function launch(t, ...ids) {
  for (const id of ids) {
    const btn = `#mt-list .mt-row[data-id='${id}'] button:not([disabled]):not([hidden])`;
    await t.waitForSelector(btn, { timeout: 10000 });
    await t.click(btn);
    await t.waitForSelector(`#mt-list .mt-row.released[data-id='${id}']`, { timeout: 10000 });
  }
}

async function newPage(browser, name, w = 1280) {
  const page = await (await browser.newContext({ viewport: { width: w, height: 900 } })).newPage();
  watch(page, name);
  return page;
}
async function staff(browser, code) {
  const p = await newPage(browser, code, 1400);
  await p.goto(BASE + "/");
  await p.fill("#t-code", code);
  await p.fill("#t-pass", PW[code]);
  await p.click("#teacher-go");
  await p.waitForURL("**/ucitel");
  return p;
}
async function pupil(browser, join, code, name) {
  const p = await newPage(browser, name);
  withGate(p);
  await p.goto(BASE + "/");
  await p.fill("#join", join);
  await p.fill("#code", code);
  await p.click("#pupil-go");
  return p;
}
async function agree(p) {
  await p.waitForSelector(".cs-card");
  await p.click(".cs-card >> text=Súhlasím");
  await p.waitForSelector(".cs-card", { state: "detached" });
}
const WAY = { K: "Bez asistenta AI", G: "Generický asistent AI", A: "Adaptívny asistent AI" };
async function newLesson(t, topic, way, lock) {
  await t.goto(BASE + "/ucitel#triedy");
  await t.waitForSelector(".class-card select");
  await t.selectOption(".class-card select", topic);
  if (lock) await t.check(`.class-card input[value=${lock}]`);
  await t.click(`.class-card button:has-text('${WAY[way]}')`);
  await t.waitForSelector(".join-code");
  return (await t.textContent(".join-code")).replace(/\s/g, "");
}
// Safe Exam Browser stays in the server; the form shows it switched off: the
// lesson is made through the API, then opened in the portal
async function newLessonApi(t, topic, way, lock) {
  await t.goto(BASE + "/ucitel#triedy");
  await t.waitForSelector(".class-card select");
  const choice = await t.$(`.class-card input[value=${lock}]`);
  if (!choice || !(await choice.isDisabled())) throw new Error(`the form's choice "${lock}" must be there, switched off`);
  await t.locator(".class-card").first().screenshot({ path: `${OUT}/m08a-seb-vypnute.png` });
  const id = await t.evaluate(async ({ topic, way, lock }) => {
    const headers = { "Content-Type": "application/json", "X-Auth": sessionStorage.getItem("t.token") };
    const classes = (await (await fetch("/api/t/classes", { headers })).json()).classes;
    const r = await fetch("/api/t/sessions", { method: "POST", headers,
      body: JSON.stringify({ classId: classes[0].id, topic, condition: way, lockdown: lock }) });
    const st = await r.json();
    if (!r.ok) throw new Error(st.error || String(r.status));
    return st.session.id;
  }, { topic, way, lock });
  await t.evaluate((id) => { location.hash = `hodina/${id}`; }, id);
  await t.waitForSelector(".join-code");
  return (await t.textContent(".join-code")).replace(/\s/g, "");
}
async function closeLesson(t) {
  await t.click("#s-close");
  await t.waitForSelector("text=Hodina je ukončená");
}

(async () => {
  const browser = await chromium.launch();
  try {
    const t = await staff(browser, "UCITEL");
    await t.click("text=Kódy a kartičky");
    await t.fill("#sheet-body input[type=number]", "4");
    await t.click("#sheet-body >> text=Vytvoriť kódy");
    await t.waitForFunction(() => document.querySelectorAll("#sheet-body .code-grid .mono").length >= 4);
    const codes = await t.$$eval("#sheet-body .code-grid .mono", (els) => els.map((e) => e.textContent));
    await t.click("#sheet-body >> text=Vytlačiť zoznam a kartičky");
    await t.emulateMedia({ media: "print" });
    await t.screenshot({ path: `${OUT}/m01-tlac-karticky.png`, fullPage: true });
    const cards = await t.$$eval(".print-area .code-card", (els) => els.length);
    if (cards !== codes.length) throw new Error(`print shows ${cards} cards, expected ${codes.length}`);
    await t.emulateMedia({ media: "screen" });
    await t.click("#sheet-close");
    step(`the print view shows the class list and ${cards} cards`);

    // -------------------------------------------------- the teacher shows a solution
    const join = await newLesson(t, "I1", "A");
    await t.click(".part-btn:has-text('Hodina')");
    await t.waitForSelector(".part-btn.running");
    const p = await pupil(browser, join, codes[0], "pupil-A");
    await p.waitForURL("**/hodina");
    await agree(p);
    await p.waitForSelector("#waiting:not([hidden])", { timeout: 10000 });
    await launch(t, "U1");
    await p.waitForSelector("#task-prompt:not(:empty)", { timeout: 10000 });
    if (await p.$("#solution, #gate-explain, #explanation")) throw new Error("the pupil's page still offers the solution");
    await t.click("#mt-list .mt-row[data-id='U1'] .mt-sol");
    await t.waitForSelector("#mt-list .mt-row.showing[data-id='U1']", { timeout: 10000 });
    await p.waitForSelector("#teacher-solution:not([hidden])", { timeout: 10000 });
    if (!(await p.textContent("#ts-text")).trim()) throw new Error("the shown solution is empty");
    if (!/Riešenie úlohy 1/.test(await p.textContent("#ts-title"))) throw new Error("the solution box names another task");
    await p.screenshot({ path: `${OUT}/m02-riesenie.png` });
    await t.waitForFunction(() => /videlo ho 1\b/.test(document.getElementById("mt-note").textContent), null, { timeout: 10000 });
    await t.click("#mt-list .mt-row[data-id='U1'] .mt-sol");
    await p.waitForSelector("#teacher-solution", { state: "hidden", timeout: 10000 });
    await t.waitForSelector("#mt-list .mt-row[data-id='U1']:not(.showing)", { timeout: 10000 });
    step("the teacher shows the worked solution of Ú1 on the pupil's screen (seen by 1) and hides it; the pupil has no button for it");

    // -------------------------------------------------- pause and come back
    await t.click("#s-pause");
    await p.waitForURL("**/cakaj", { timeout: 15000 });
    await p.screenshot({ path: `${OUT}/m03-cakanie.png` });
    await t.click(".part-btn:has-text('Hodina')");
    await p.waitForURL("**/hodina", { timeout: 15000 });
    step("pause: the pupil's page goes to the waiting page and comes back to the lesson");

    // -------------------------------------------------- no consent button
    if (await p.$("#consent-btn, button:has-text('Súhlas')")) throw new Error("the lesson's page offers a consent button");
    step("the pupil's page has no consent button (withdrawal goes through the teacher after the lesson)");

    // -------------------------------------------------- questionnaire -> entry test, in place
    await t.click(".part-btn:has-text('Dotazník D0')");
    await p.waitForURL("**/test", { timeout: 15000 });
    await p.waitForSelector("#card button.btn-block", { timeout: 15000 });
    await gate(p);
    await p.click("#card button.btn-block");                               // Začať: the questionnaire runs
    await p.waitForSelector("#card .stem, #card .opt, #card textarea, #card input", { timeout: 15000 });
    const d0 = (await p.textContent("#title")).trim();
    await p.evaluate(() => { window.__samePage = true; });
    await t.click(".part-btn:has-text('Vstupný test')");
    await p.waitForFunction((d0) => document.getElementById("title").textContent.trim() !== d0
      && document.querySelector("#card button.btn-block"), d0, { timeout: 15000 });
    if (!(await p.evaluate(() => window.__samePage === true))) throw new Error("the test page reloaded instead of switching in place");
    await p.screenshot({ path: `${OUT}/m04b-prepnutie.png` });
    step("the teacher switches from the questionnaire D0 to the entry test: the pupil's page follows in place, without a reload");

    // -------------------------------------------------- reload in the middle of a test
    await p.waitForURL("**/test", { timeout: 15000 });
    const q = await pupil(browser, join, codes[1], "pupil-B");
    await q.waitForURL("**/test");
    await agree(q);
    await q.waitForSelector("#card button.btn-block", { timeout: 15000 });
    for (let i = 0; i < 6; i++) {
      await q.waitForSelector("#card button");
      await gate(q);
      const skip = await q.$("#card #skip");
      if (skip) await skip.click(); else await q.click("#card button.btn-block");
      await q.waitForTimeout(150);
    }
    await q.reload();
    await q.waitForSelector("#banner.show");
    const banner = await q.textContent("#banner");
    if (!/Pokračuješ tam, kde si skončil/.test(banner)) throw new Error("no resume banner: " + banner);
    await q.waitForTimeout(6000);                                          // a heartbeat after the reload
    if (await q.$(".lock-locked:not([hidden])")) throw new Error("a reload locked the pupil");
    step(`a reload in the middle of the test continues where the pupil was (${banner.trim()})`);

    // -------------------------------------------------- the delayed test: switched off for now
    if (await q.$("#consent-btn, button:has-text('Súhlas')")) throw new Error("the test page offers a consent button");
    const t4 = t.locator(".part-btn:has-text('Záverečný test')");
    if (!(await t4.isDisabled())) throw new Error("the delayed test can be started");
    if (!/teraz sa nespúšťa/.test(await t4.textContent())) throw new Error("the delayed test does not say it is off");
    const order = await t.$$eval("#s-parts .part-btn b", (els) => els.map((e) => e.textContent));
    if (!/^Dotazník D0/.test(order[0]) || !/^Vstupný test/.test(order[1])) throw new Error("the parts' order: " + order);
    await t.screenshot({ path: `${OUT}/m06b-casti.png` });
    step("the parts run left to right from the questionnaire D0; the delayed test is there but switched off");
    await closeLesson(t);

    // -------------------------------------------------- condition K
    const joinK = await newLesson(t, "F1", "K");
    await t.click(".part-btn:has-text('Hodina')");
    await launch(t, "U1");
    const k = await pupil(browser, joinK, codes[2], "pupil-K");
    await k.waitForURL("**/hodina");
    await agree(k);
    await k.waitForSelector("#task-prompt:not(:empty)");
    if (await k.isVisible("#panel-assistant")) throw new Error("condition K shows the assistant");
    await k.screenshot({ path: `${OUT}/m05-podmienka-K.png` });
    step("condition K: the lesson has no assistant panel");

    // -------------------------------------------------- the supervisor
    const sid = (await t.evaluate(() => location.hash)).split("/")[1];
    const v = await staff(browser, "VEDUCI");
    await v.goto(`${BASE}/ucitel#hodina/${sid}`);
    await v.waitForSelector(".part-btn");
    const enabled = await v.$$eval(".part-btn", (els) => els.filter((e) => !e.disabled).length);
    if (enabled) throw new Error(`the supervisor can press ${enabled} part buttons`);
    if (!(await v.$eval("#s-close", (b) => b.disabled))) throw new Error("the supervisor can close the lesson");
    step("the supervisor sees the running lesson read-only");
    await closeLesson(t);

    // -------------------------------------------------- the researcher
    const a = await staff(browser, "ADMIN");
    await a.goto(`${BASE}/ucitel#vyskum/suhlasy`);
    await a.waitForSelector("textarea");
    await a.check("label:has-text('Používať zoznam podpísaných súhlasov') input");
    await a.fill("textarea", codes.slice(0, 2).join("\n"));
    await a.click("text=Uložiť");
    await a.waitForSelector(".toast.show:has-text('Uložené: 2 kódov')");
    step("the researcher sets the class's list of signed consents");

    await a.goto(`${BASE}/ucitel#vyskum/vymazanie`);
    await a.fill(".code-input", codes[1]);
    await a.click("text=Vymazať všetky údaje žiaka");
    await a.waitForSelector("text=Hotovo:");
    await a.screenshot({ path: `${OUT}/m06-vymazanie.png` });
    step("the researcher deletes a pupil's data by code");

    // -------------------------------------------------- a test run
    await a.goto(`${BASE}/ucitel#vyskum/prehlad`);
    await a.waitForSelector("#test-run h2:has-text('Testovací beh pre školu')");
    await a.click("#test-run .switch");
    await a.waitForSelector("#test-run-state:has-text('Zapnutý od')");
    const state = await a.textContent("#test-run-state");
    const folder = (state.match(/RUNS\/(test_run_\S+?)\.(?:\s|$)/) || [])[1] || "";
    if (!/^test_run_Gymnazium_\d\d-\d\d-\d{4}_\d\d-\d\d-\d\d$/.test(folder)) throw new Error("test run folder: " + state);
    await a.screenshot({ path: `${OUT}/m07-testovaci-beh.png` });
    const joinT = await newLesson(t, "I1", "G");
    await t.waitForSelector(".session-head .chip-warn:has-text('testovací beh')");
    await t.click(".part-btn:has-text('Hodina')");
    await launch(t, "U1");
    // a code on the class's list of signed consents (set above): it is recorded
    const tp = await pupil(browser, joinT, codes[0], "pupil-test-run");
    await tp.waitForURL("**/hodina");
    await agree(tp);
    await tp.waitForSelector("#task-prompt:not(:empty)");
    await closeLesson(t);                                  // writes the files at once
    if (RUNS) {
      const lessonDirs = fs.readdirSync(`${RUNS}/${folder}/CLASS_2.A/INFORMATICS`);
      const lesson = lessonDirs.find((x) => /^LESSON_G_/.test(x));
      if (!lesson) throw new Error("no LESSON_G_ folder in the test run: " + lessonDirs);
      const files = fs.readdirSync(`${RUNS}/${folder}/CLASS_2.A/INFORMATICS/${lesson}`);
      const pupils = files.filter((x) => /^GY-[0-9A-Z]{5}-[0-9A-Z]\.json$/.test(x));
      if (pupils.length !== 1 || pupils[0] !== `${codes[0]}.json` || !files.includes("_PART.json")) throw new Error("test run files: " + files);
      const doc = JSON.parse(fs.readFileSync(`${RUNS}/${folder}/CLASS_2.A/INFORMATICS/${lesson}/${pupils[0]}`, "utf-8"));
      if (doc.code !== codes[0] || doc.run.kind !== "test" || doc.assistant !== "generative" || !doc.measures) throw new Error("pupil file: " + JSON.stringify(doc).slice(0, 300));
    }
    await a.reload();
    await a.waitForSelector("#test-run-state:has-text('Zapnutý od')");
    await a.click("#test-run .switch");
    await a.waitForSelector("#test-run-state:has-text('Vypnutý')");
    step(`a test run: switched on, the next lesson went to RUNS/${folder} with the pupil's file, switched off`);

    // -------------------------------------------------- Safe Exam Browser
    const joinS = await newLessonApi(t, "I1", "A", "seb");
    await t.waitForSelector("#g-mode b.mono");                        // the quit password
    await t.click(".part-btn:has-text('Hodina')");
    await launch(t, "U1");
    const plain = await pupil(browser, joinS, codes[3], "pupil-no-seb");
    await plain.waitForSelector("#seb-box:not([hidden])");
    const sebUrl = await plain.getAttribute("#seb-open", "href");
    if (!/^seb:\/\/127\.0\.0\.1:\d+\/seb\/\d{6}\.seb$/.test(sebUrl)) throw new Error("SEB link: " + sebUrl);
    await plain.screenshot({ path: `${OUT}/m08-seb-odmietnutie.png` });
    const file = Buffer.from(await (await fetch(`${BASE}/seb/${joinS}.seb`)).arrayBuffer());
    const ck = execFileSync("python3", ["-c", "import sys; sys.path.insert(0, '.'); from app import seb; "
      + "print(seb.config_key(seb.read_file(sys.stdin.buffer.read())))"], { input: file }).toString().trim();
    const keys = {};
    for (const path of ["/", `/?join=${joinS}`, "/hodina", "/test", "/cakaj", "/seb/koniec"]) {
      keys[BASE + path] = crypto.createHash("sha256").update(BASE + path + ck).digest("hex");
    }
    const sctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
    await sctx.addInitScript((keys) => {
      window.SafeExamBrowser = { version: "e2e", security: { configKey: keys[location.href.split("#")[0]] || "", updateKeys(cb) { if (cb) cb(); } } };
    }, keys);
    const sp = await sctx.newPage();
    watch(sp, "pupil-seb");
    await sp.goto(`${BASE}/?join=${joinS}`);                          // SEB's start address
    if ((await sp.inputValue("#join")).replace(/\s/g, "") !== joinS) throw new Error("the start address did not fill the code");
    await sp.fill("#code", codes[3]);
    await sp.click("#pupil-go");
    await sp.waitForURL("**/hodina");
    // not on the class's consent list set above: the page only says nothing is recorded
    await sp.click(".cs-card >> text=Pokračovať");
    await sp.waitForSelector("#task-prompt:not(:empty)");
    if (await sp.$(".lock-gate:not([hidden])")) throw new Error("SEB pupil got the full-screen gate");
    await sp.waitForTimeout(5500);
    if (await sp.$(".lock-locked:not([hidden])")) throw new Error("SEB pupil was locked");
    await closeLesson(t);
    await sp.waitForURL("**/seb/koniec", { timeout: 15000 });
    step("Safe Exam Browser: a browser is sent to SEB, SEB gets in with the session's key, the end quits SEB");

    // -------------------------------------------------- without protection
    const joinN = await newLesson(t, "I1", "A", "none");
    await t.waitForSelector("#g-mode:has-text('Bez ochrany')");
    if (await t.isVisible("#g-all")) throw new Error("no protection: the unlock button is shown");
    await t.click(".part-btn:has-text('Hodina')");
    await launch(t, "U1");
    const np = await newPage(browser, "pupil-none");              // no gate handler: a gate would block
    await np.goto(BASE + "/");
    await np.fill("#join", joinN);
    await np.fill("#code", codes[3]);
    await np.click("#pupil-go");
    await np.waitForURL("**/hodina");
    await np.click(".cs-card >> text=Pokračovať");
    await np.waitForSelector("#task-prompt:not(:empty)");
    if (await np.$(".lock-gate:not([hidden])")) throw new Error("no protection: the full-screen gate was shown");
    const free = await np.evaluate(() => {
      window.dispatchEvent(new Event("blur"));
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
      document.dispatchEvent(new Event("visibilitychange"));
      const menu = document.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
      const key = document.dispatchEvent(new KeyboardEvent("keydown", { key: "u", ctrlKey: true, bubbles: true, cancelable: true }));
      delete document.visibilityState;
      return { menu, key, off: window.Lockdown && window.Lockdown.off };
    });
    if (!free.menu || !free.key || !free.off) throw new Error("no protection: the page still restricts " + JSON.stringify(free));
    await np.waitForTimeout(5500);                                // one heartbeat
    if (await np.$(".lock-locked:not([hidden])")) throw new Error("no protection: the pupil was locked");
    await t.waitForSelector("#g-mode:has-text('Bez ochrany')");
    await np.screenshot({ path: `${OUT}/m09-bez-ochrany.png` });
    await closeLesson(t);
    await np.waitForURL("**/?koniec=1", { timeout: 15000 });
    step("without protection: no full-screen gate, leaving the window, the menu and the keys lock nothing; the end still reaches the page");
  } catch (e) {
    errors.push("step failed: " + (e && e.message));
  } finally {
    await browser.close();
  }
  if (errors.length) {
    console.log("\nFAILED");
    errors.forEach((e) => console.log("  ✗ " + e));
    process.exit(1);
  }
  console.log(`\nOK: ${steps.length} steps, no console errors`);
})();
