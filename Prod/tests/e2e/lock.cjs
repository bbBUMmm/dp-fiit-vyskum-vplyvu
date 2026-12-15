// lock.cjs -- the screen lock in a real browser, the lesson in real full screen.
//
// Every way out locks the pupil, both screens say why in plain words, and the
// teacher's unlock always lets the pupil back, without a reload and without
// losing their work:
//
//   * Esc out of full screen: locked ("Esc"); the teacher unlocks; the pupil is
//     NOT locked again (the bug from the lesson logs of 8 Dec 2026: the page's
//     old "not in full screen" state locked them again within a second); the gate
//     says the teacher unlocked them; one click: full screen; the work goes on
//   * Alt+Tab: locked ("Alt+Tab"); the unlock: straight back, still in full screen
//   * a click outside the window: locked ("mimo okna")
//   * another tab (Ctrl+Tab): locked; the teacher unlocks while the pupil is still
//     away: locked again (right); back in the window, unlocked for good
//   * a draft answer and an activity started during the lock: after the unlock
//     the same page (no reload), the activity on the screen, the draft kept
//   * an answer sent at the moment of the lock: refused (423), sent again after
//     the unlock, saved
//   * a reload while locked: still locked; the unlock: the gate, full screen, the task
//   * the network cut while locked: the unlock reaches the page when it comes back
//   * three Esc-unlock rounds in a row; two pupils and "Odomknúť všetkých"
//   * the test page: Esc in the middle of a test, the unlock, the test goes on
//   * the teacher's panel never shows internal words
//
//   tests/stack.sh up      (or all of it: tests/e2e/run.sh)
//   PLAYWRIGHT_MODULE=/path/to/node_modules/playwright node tests/e2e/lock.cjs
"use strict";

const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const fs = require("fs");
const BASE = process.env.BASE || "http://127.0.0.1:18080";
const OUT = process.env.SHOTS || "e2e-shots";
const PW = { UCITEL: "ucitel-heslo-1" };
const GATE = ".lock-gate:not([hidden]) .lock-btn";
const LOCKED = ".lock-locked:not([hidden])";

fs.mkdirSync(OUT, { recursive: true });
const errors = [];
const steps = [];
const offline = new Set();             // pages whose network the test cut on purpose
function step(s) { steps.push(s); console.log("  ✓ " + s); }

const open = [];                       // every page: a screenshot of each when a step fails
function watch(page, name) {
  open.push([name, page]);
  if (process.env.DEBUG) {
    page.on("response", (r) => { if (/\/api\/p\//.test(r.url())) console.log(`    ${name} ${r.status()} ${r.request().method()} ${r.url().replace(BASE, "")}`); });
    page.on("console", (m) => console.log(`    ${name} console.${m.type()}: ${m.text()}`));
  }
  page.on("console", (m) => {
    if (m.type() !== "error") return;
    const t = m.text();
    if (/status of 423/.test(t)) return;                          // the lock's own answer
    if (offline.has(page) && /ERR_INTERNET_DISCONNECTED|Failed to fetch/.test(t)) return;
    errors.push(`${name} console: ${t}`);
  });
  page.on("pageerror", (e) => errors.push(`${name} exception: ${e.message}`));
  page.on("dialog", (d) => d.accept());
}

// ------------------------------------------------------------------ the teacher
async function staffLogin(browser, code) {
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 } });
  const page = await ctx.newPage();
  watch(page, code);
  await page.goto(BASE + "/");
  await page.fill("#t-code", code);
  await page.fill("#t-pass", PW[code]);
  await page.click("#teacher-go");
  await page.waitForURL("**/ucitel");
  return page;
}
async function launch(t, ...ids) {
  for (const id of ids) {
    await t.click(`#mt-list .mt-row[data-id='${id}'] button:not([disabled]):not([hidden])`);
    await t.waitForSelector(`#mt-list .mt-row.released[data-id='${id}']`, { timeout: 10000 });
  }
}
const row = (t, tag) => t.locator(".lock-row", { hasText: tag });
async function teacherReason(t, tag) {
  await row(t, tag).waitFor({ timeout: 10000 });
  return (await row(t, tag).locator(".lock-row-reason").textContent()).trim();
}
async function unlockOne(t, tag) {
  await row(t, tag).locator("button").click();
  await row(t, tag).waitFor({ state: "detached", timeout: 10000 });
}
async function noInternalWords(t) {
  const txt = await t.textContent("#g-body");
  for (const w of ["stav stránky", "kontrola", "state", "check", "undefined", "null"]) {
    if (txt.includes(w)) throw new Error(`the teacher's lock card shows "${w}": ${txt}`);
  }
}

// --------------------------------------------------------------------- a pupil
async function pupilLogin(browser, join, code, name) {
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 850 } });
  const page = await ctx.newPage();
  watch(page, name);
  await page.goto(BASE + "/");
  await page.fill("#join", join);
  await page.fill("#code", code);
  await page.click("#pupil-go");
  return page;
}
const isFs = (p) => p.evaluate(() => !!(document.fullscreenElement || document.webkitFullscreenElement));
async function enterFs(p) {
  await p.click(GATE);
  await p.waitForFunction(() => !!document.fullscreenElement, null, { timeout: 5000 });
  await p.waitForSelector("#lock-layer", { state: "hidden", timeout: 5000 });
}
async function agree(p) {
  await p.waitForSelector(".cs-card", { timeout: 10000 });
  await p.click(".cs-card >> text=Súhlasím");
  await p.waitForSelector(".cs-card", { state: "detached" });
}
async function expectLocked(p, re) {
  await p.waitForSelector(LOCKED, { timeout: 8000 });
  await p.waitForFunction((src) => new RegExp(src).test(document.querySelector(".lock-reason").textContent), re.source, { timeout: 8000 });
  return { tag: (await p.textContent(".lock-tag b")).trim(), reason: (await p.textContent(".lock-reason")).trim() };
}
// the bug: locked again right after the unlock. Watch for a while.
async function staysUnlocked(p, ms, what) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    if (await p.$(LOCKED)) throw new Error(`${what}: locked again after the unlock (${(await p.textContent(".lock-reason")).trim()})`);
    await p.waitForTimeout(400);
  }
}
async function backAtGateAfterUnlock(p) {
  await p.waitForSelector(".lock-gate:not([hidden]) .lock-ok", { timeout: 8000 });
  const ok = (await p.textContent(".lock-ok")).trim();
  if (ok !== "Učiteľ ťa odomkol. Pokračuj na celej obrazovke.") throw new Error("the gate after the unlock says: " + ok);
}
// what the browser does on Esc in full screen (headless has no browser UI to do it)
async function escOut(p) {
  await p.keyboard.press("Escape");
  await p.evaluate(() => { if (document.fullscreenElement) return document.exitFullscreen(); });
}
async function altTab(p) {
  await p.keyboard.down("Alt");
  await p.evaluate(() => window.dispatchEvent(new Event("blur")));
  await p.keyboard.up("Alt");
}
async function clickOutside(p) {
  await p.evaluate(() => {
    document.dispatchEvent(new MouseEvent("mouseout", { bubbles: true, relatedTarget: null }));
    window.dispatchEvent(new Event("blur"));
  });
}
async function setHidden(p, hidden) {
  await p.evaluate((hide) => {
    if (hide) {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
      Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
    } else {
      delete document.visibilityState;
      delete document.hidden;
    }
    document.dispatchEvent(new Event("visibilitychange"));
  }, hidden);
}
async function answerTask(p, rating) {
  await p.waitForSelector("#task-prompt:not(:empty)", { timeout: 15000 });
  await p.fill("#answer", "moja odpoveď");
  await p.click("#submit");
  await p.click(`#rate .rate-btn[data-r='${rating}']`);
  await p.waitForSelector("#feedback.good", { timeout: 15000 });
}

(async () => {
  const browser = await chromium.launch();
  try {
    // ------------------------------------------------------------- the lesson
    const t = await staffLogin(browser, "UCITEL");
    await t.click("text=Kódy a kartičky");
    await t.fill("#sheet-body input[type=number]", "3");
    await t.click("#sheet-body >> text=Vytvoriť kódy");
    await t.waitForFunction(() => document.querySelectorAll("#sheet-body .code-grid .mono").length >= 3);
    const codes = await t.$$eval("#sheet-body .code-grid .mono", (els) => els.map((e) => e.textContent));
    await t.click("#sheet-close");
    await t.selectOption(".class-card select", "I1");
    await t.click(".class-card button:has-text('Adaptívny asistent AI')");
    await t.waitForSelector(".join-code");
    const join = (await t.textContent(".join-code")).replace(/\s/g, "");
    await t.click(".part-btn:has-text('Hodina')");
    await t.waitForSelector("#d-mandatory #mt-list .mt-row", { timeout: 10000 });
    await launch(t, "U1", "U2", "U3", "U4", "U5", "U6");
    step(`the teacher runs a lesson with the browser lock (code ${join}) and launches Ú1–Ú6`);

    const p = await pupilLogin(browser, join, codes[0], "pupil-1");
    await p.waitForURL("**/hodina", { timeout: 15000 });
    await p.waitForSelector(GATE, { timeout: 10000 });
    await enterFs(p);
    await agree(p);
    await p.waitForSelector("#task-prompt:not(:empty)", { timeout: 15000 });
    if (!(await isFs(p))) throw new Error("the lesson is not in full screen");
    await p.evaluate(() => { window.__samePage = 1; });
    step("the pupil clicks the gate: the lesson runs in real full screen");

    // ---------------------------------------------------- Esc: the logged bug
    await escOut(p);
    let lk = await expectLocked(p, /Esc/);
    if (lk.reason !== "Stlačil/a si Esc a opustil/a si celú obrazovku.") throw new Error("pupil's reason: " + lk.reason);
    const tag = lk.tag;
    let why = await teacherReason(t, tag);
    if (why !== "stlačil/a Esc a opustil/a celú obrazovku") throw new Error("teacher's reason: " + why);
    await noInternalWords(t);
    // the panel refreshes every 2 s; the row (and its button) stays the same
    // element, so a click is never lost to a refresh
    const el = await row(t, tag).elementHandle();
    await t.waitForTimeout(4500);
    if (!(await el.evaluate((n) => n.isConnected))) throw new Error("the locked pupil's row was rebuilt without a change");
    await p.screenshot({ path: `${OUT}/l01-zamknute-esc.png` });
    await t.locator("section.card", { hasText: "Zámok obrazoviek" }).screenshot({ path: `${OUT}/l02-ucitel-esc.png` });
    step(`Esc out of full screen locks (${tag}); both screens say "Esc"; the teacher's row stays put across refreshes`);

    await unlockOne(t, tag);
    await backAtGateAfterUnlock(p);
    await staysUnlocked(p, 8000, "Esc");
    await t.waitForFunction((tg) => document.getElementById("g-body").textContent
      .includes(`Žiak ${tg} je odomknutý a ešte musí kliknúť na „Pokračovať na celej obrazovke“.`), tag, { timeout: 8000 });
    await p.screenshot({ path: `${OUT}/l03-odomknute-brana.png` });
    await t.locator("section.card", { hasText: "Zámok obrazoviek" }).screenshot({ path: `${OUT}/l04-ucitel-caka-na-klik.png` });
    step("the teacher unlocks: the pupil is not locked again (8 s); the gate says so; the teacher sees the pupil has to click");

    await enterFs(p);
    await staysUnlocked(p, 8000, "after the gate");
    await t.waitForFunction(() => !document.getElementById("g-body").textContent.includes("ešte musí kliknúť"), null, { timeout: 8000 });
    await answerTask(p, "sure_correct");
    if (!(await p.evaluate(() => window.__samePage === 1))) throw new Error("the page reloaded");
    step("one click: full screen again; no lock for 8 s; the pupil answers Ú1; the same page, no reload");

    // ------------------------------------------------------------ Alt+Tab
    await p.waitForSelector("#task-prompt:not(:empty)", { timeout: 15000 });
    await altTab(p);
    lk = await expectLocked(p, /Alt\+Tab/);
    why = await teacherReason(t, tag);
    if (why !== "prepol/a na iné okno klávesmi Alt+Tab") throw new Error("teacher's reason: " + why);
    await unlockOne(t, tag);
    await p.waitForSelector("#lock-layer", { state: "hidden", timeout: 8000 });
    if (!(await isFs(p))) throw new Error("full screen was lost");
    await staysUnlocked(p, 6000, "Alt+Tab");
    step("Alt+Tab locks (\"Alt+Tab\" on both screens); the unlock: straight back, still in full screen");

    // ------------------------------------------------------- a click outside
    await clickOutside(p);
    lk = await expectLocked(p, /mimo okna/);
    why = await teacherReason(t, tag);
    if (why !== "klikol/a mimo okna hodiny") throw new Error("teacher's reason: " + why);
    await unlockOne(t, tag);
    await p.waitForSelector("#lock-layer", { state: "hidden", timeout: 8000 });
    await staysUnlocked(p, 5000, "click outside");
    step("a click outside the window locks (\"mimo okna\"); the unlock lets the pupil back");

    // ---------------------------------- another tab; unlocked while still away
    await p.keyboard.down("Control");
    await p.keyboard.press("Tab");
    await p.keyboard.up("Control");
    await setHidden(p, true);
    lk = await expectLocked(p, /inú kartu/);
    why = await teacherReason(t, tag);
    if (why !== "prepol/a na inú kartu (Ctrl+Tab)") throw new Error("teacher's reason: " + why);
    await unlockOne(t, tag);                                         // the pupil is still away
    await expectLocked(p, /okno hodiny|inú kartu/);
    await row(t, tag).waitFor({ timeout: 10000 });
    await setHidden(p, false);
    await unlockOne(t, tag);
    await p.waitForSelector("#lock-layer", { state: "hidden", timeout: 8000 });
    await staysUnlocked(p, 6000, "another tab");
    step("another tab (Ctrl+Tab) locks; unlocked while still away it locks again; back in the window, unlocked for good");

    // -------------- a draft and an activity started during the lock: no reload
    await p.fill("#answer", "rozpracovaná odpoveď");
    await clickOutside(p);
    await expectLocked(p, /mimo okna/);
    await t.waitForSelector("#d-lib .lib-card");
    await t.click("#d-lib .lib-card:has-text('Aký je to typ?') button.btn-primary");
    await p.waitForTimeout(3000);                                   // the page asks for it, refused (423)
    await unlockOne(t, tag);
    await p.waitForSelector("#activity-area:not([hidden])", { timeout: 10000 });
    await p.waitForSelector("#activity-type:has-text('Rýchla otázka')", { timeout: 10000 });
    if (!(await p.evaluate(() => window.__samePage === 1))) throw new Error("the page reloaded after the unlock");
    await t.click("text=Ukončiť aktivitu");
    await p.waitForSelector("#task-area:not([hidden])", { timeout: 10000 });
    if ((await p.inputValue("#answer")) !== "rozpracovaná odpoveď") throw new Error("the draft was lost");
    step("an activity started while the pupil was locked appears right after the unlock; the same page; the draft kept");

    // ------------------------- an answer sent at the moment of the lock
    let held = 0;
    let release;
    const gateOpen = new Promise((r) => { release = r; });
    await p.route("**/api/p/lesson/attempt", async (route) => {
      if (held++ === 0) await gateOpen;                             // it reaches the server after the lock
      await route.continue();
    });
    const task = (await p.textContent("#task-prompt")).trim();
    const refused = p.waitForResponse((r) => r.url().includes("/api/p/lesson/attempt") && r.status() === 423, { timeout: 15000 });
    await p.click("#submit");
    await p.click("#rate .rate-btn[data-r='unsure']");
    await clickOutside(p);
    await row(t, tag).waitFor({ timeout: 10000 });                  // locked on the server
    release();
    await refused;
    await p.waitForTimeout(2500);                                   // waiting for the unlock, not sent again
    if (held !== 1) throw new Error(`the answer was sent ${held} times while locked`);
    const saved = p.waitForResponse((r) => r.url().includes("/api/p/lesson/attempt") && r.status() === 200, { timeout: 15000 });
    await unlockOne(t, tag);
    await saved;
    if (held !== 2) throw new Error(`the answer was sent ${held} times in all`);
    await p.waitForFunction((b) => { const q = document.getElementById("task-prompt"); return q && q.textContent.trim() && q.textContent.trim() !== b; }, task, { timeout: 15000 });
    await p.unroute("**/api/p/lesson/attempt");
    step("an answer sent just as the pupil was locked: refused (423), sent again by itself after the unlock, saved; the next task follows");

    // ------------------------------------------------------ reload while locked
    await p.waitForSelector("#task-prompt:not(:empty)", { timeout: 15000 });
    const before = (await p.textContent("#task-prompt")).trim();
    await escOut(p);
    await expectLocked(p, /Esc/);
    await p.reload();
    await p.waitForSelector(LOCKED, { timeout: 10000 });
    await p.screenshot({ path: `${OUT}/l05-po-obnoveni-zamknute.png` });
    await unlockOne(t, tag);
    await backAtGateAfterUnlock(p);
    await staysUnlocked(p, 5000, "reload");
    await enterFs(p);
    await p.waitForFunction((b) => { const q = document.getElementById("task-prompt"); return q && q.textContent.trim() === b; }, before, { timeout: 15000 });
    step("a reload while locked: still locked; the unlock: the gate, full screen, the same task");

    // ---------------------------------------------- the network cut while locked
    await p.evaluate(() => { window.__samePage = 2; });
    await clickOutside(p);
    await expectLocked(p, /mimo okna/);
    offline.add(p);
    await p.context().setOffline(true);
    await unlockOne(t, tag);
    await p.waitForTimeout(4000);
    if (!(await p.$(LOCKED))) throw new Error("the page unlocked without the network");
    await p.context().setOffline(false);
    await p.waitForSelector("#lock-layer", { state: "hidden", timeout: 10000 });
    offline.delete(p);
    await staysUnlocked(p, 5000, "network");
    step("the network cut while locked: the unlock reaches the page as soon as it is back");

    // ------------------------------------- a heartbeat the network holds
    await clickOutside(p);
    await expectLocked(p, /mimo okna/);
    let stalled = 0;
    await p.route("**/api/p/guard", async (route) => {
      if (stalled++ === 0) { await new Promise((r) => setTimeout(r, 15000)); return route.abort().catch(() => {}); }
      return route.continue().catch(() => {});
    });
    await p.waitForTimeout(2500);                                   // the page's heartbeat now hangs
    await unlockOne(t, tag);
    const t0 = Date.now();
    await p.waitForSelector("#lock-layer", { state: "hidden", timeout: 15000 });
    const took = Math.round((Date.now() - t0) / 1000);
    await p.unroute("**/api/p/guard");
    await staysUnlocked(p, 3000, "a stuck heartbeat");
    step(`a heartbeat stuck in the network: the page gives up on it after 8 s and hears the unlock (${took} s)`);

    // ------------------------------------------------- three Esc rounds in a row
    for (let i = 1; i <= 3; i++) {
      await escOut(p);
      await expectLocked(p, /Esc/);
      await unlockOne(t, tag);
      await backAtGateAfterUnlock(p);
      await staysUnlocked(p, 4000, `round ${i}`);
      await enterFs(p);
      await staysUnlocked(p, 3000, `round ${i} in full screen`);
    }
    if (!(await p.evaluate(() => window.__samePage === 2))) throw new Error("the page reloaded");
    step("three rounds of Esc and unlock in a row: each unlock holds");

    // --------------------------------------- two pupils, "Odomknúť všetkých"
    const q = await pupilLogin(browser, join, codes[1], "pupil-2");
    await q.waitForURL("**/hodina", { timeout: 15000 });
    await q.waitForSelector(GATE, { timeout: 10000 });
    await enterFs(q);
    await agree(q);
    await q.waitForSelector("#task-prompt:not(:empty)", { timeout: 15000 });
    await altTab(p);
    await escOut(q);
    const lq = await expectLocked(q, /Esc/);
    await expectLocked(p, /Alt\+Tab/);
    await row(t, lq.tag).waitFor({ timeout: 10000 });
    await row(t, tag).waitFor({ timeout: 10000 });
    await t.click("#g-all");
    await p.waitForSelector("#lock-layer", { state: "hidden", timeout: 8000 });
    await backAtGateAfterUnlock(q);
    await enterFs(q);
    await staysUnlocked(p, 5000, "unlock all, pupil 1");
    await staysUnlocked(q, 1000, "unlock all, pupil 2");
    step("two pupils locked (Alt+Tab, Esc): \"Odomknúť všetkých\" lets both back");

    // ------------------------------------------------------------ the test page
    await t.click(".part-btn:has-text('Test na konci hodiny')");
    await p.waitForURL("**/test", { timeout: 15000 });
    await p.waitForSelector(GATE, { timeout: 10000 });
    await enterFs(p);
    await p.waitForSelector("#card button", { timeout: 15000 });
    const go = await p.$("#card button.btn-block");
    if (go) await go.click();
    await p.waitForSelector("#card #next, #card #skip", { timeout: 15000 });
    await escOut(p);
    await expectLocked(p, /Esc/);
    await unlockOne(t, tag);
    await backAtGateAfterUnlock(p);
    await enterFs(p);
    const sent = p.waitForResponse((r) => r.url().includes("/api/p/test/answer") && r.status() === 200, { timeout: 15000 });
    const skip = await p.$("#card #skip");
    if (skip) await skip.click(); else await p.click("#card #next");
    await sent;
    await staysUnlocked(p, 4000, "test page");
    step("the test page: Esc in the middle of the test locks; after the unlock the test goes on");

    await noInternalWords(t);
    await t.click("#s-close");
    await t.waitForSelector("text=Hodina je ukončená");
    await p.waitForURL("**/?koniec=1", { timeout: 15000 });
    step("the teacher closes the lesson; the pupils' pages end");
  } catch (e) {
    errors.push("step failed: " + (e && e.message));
    for (const [name, page] of open) await page.screenshot({ path: `${OUT}/fail-${name}.png` }).catch(() => {});
  } finally {
    await browser.close();
  }
  if (errors.length) {
    console.error("FAILED:\n  " + errors.join("\n  "));
    process.exit(1);
  }
  console.log(`OK: ${steps.length} steps, no console errors`);
})();
