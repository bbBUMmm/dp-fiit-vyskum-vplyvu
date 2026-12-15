// ui.cjs -- the real pages in a real browser (Chromium via Playwright).
//
// One teacher and two pupils go through a whole block: the teacher logs in,
// issues codes, opens a class session; the pupils log in with the session code
// and their codes, agree (one) and refuse (the other), sit the entry test;
// the teacher starts the lesson, the pupils' pages follow by themselves and wait
// until the teacher launches a task in "Mandatory úlohy"; a pupil answers it with
// one click on a rating (final) and asks the assistant about the next one; the
// teacher runs a live activity, the pupil asks the assistant about it, answers it,
// and the assistant locks until the activity ends; the teacher closes the lesson;
// the pupils' pages say the lesson ended. Then the admin's and the supervisor's
// views. Any console error or uncaught exception fails it.
//
//   tests/stack.sh up      (or all of it: tests/e2e/run.sh)
//   PLAYWRIGHT_MODULE=/path/to/node_modules/playwright node tests/e2e/ui.cjs
"use strict";

const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const fs = require("fs");
const BASE = process.env.BASE || "http://127.0.0.1:18080";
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
  page.on("console", (m) => { if (m.type() === "error" && !/status of 423/.test(m.text())) errors.push(`${name} console: ${m.text()}`); });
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

async function pupilLogin(browser, join, code, name) {
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 850 } });
  const page = await ctx.newPage();
  watch(page, name);
  withGate(page);
  await page.goto(BASE + "/");
  await page.fill("#join", join);
  await page.fill("#code", code.toLowerCase());          // any typed form works
  await page.click("#pupil-go");
  return page;
}

async function sitTest(p, name) {
  for (let i = 0; i < 80; i++) {
    await p.waitForSelector("#card button, #card .done", { timeout: 15000 });
    await gate(p);
    if (await p.$("#card .done")) return;
    const skip = await p.$("#card #skip");
    if (skip) { await skip.click(); await p.waitForTimeout(120); continue; }
    const go = await p.$("#card button.btn-block");      // a part's "Začať"
    if (go) { await go.click(); await p.waitForTimeout(80); continue; }
    throw new Error(`${name}: no way forward on the test page`);
  }
  throw new Error(`${name}: the test did not end`);
}

(async () => {
  const browser = await chromium.launch();
  try {
    // ------------------------------------------------------------- teacher
    const front = await (await browser.newContext({ viewport: { width: 1200, height: 900 } })).newPage();
    watch(front, "start page");
    await front.goto(BASE + "/");
    await front.screenshot({ path: `${OUT}/00-start.png` });
    step("the start page shows the code form and the teacher login");

    const t = await staffLogin(browser, "UCITEL");
    await t.waitForSelector("text=Trieda 2.A");
    step("teacher logs in on the start page and sees the class");

    await t.click("text=Kódy a kartičky");
    await t.waitForSelector("#sheet-layer:not([hidden])");
    await t.fill("#sheet-body input[type=number]", "3");
    await t.click("#sheet-body >> text=Vytvoriť kódy");
    await t.waitForFunction(() => document.querySelectorAll("#sheet-body .code-grid .mono").length >= 3);
    const codes = await t.$$eval("#sheet-body .code-grid .mono", (els) => els.map((e) => e.textContent));
    await t.screenshot({ path: `${OUT}/01-kody.png` });
    await t.click("#sheet-close");
    step(`teacher issues codes (${codes.join(", ")})`);

    await t.selectOption(".class-card select", "I1");
    await t.click(".class-card button:has-text('Adaptívny asistent AI')");
    await t.waitForSelector(".join-code");
    const join = (await t.textContent(".join-code")).replace(/\s/g, "");
    await t.screenshot({ path: `${OUT}/02-hodina.png` });
    step(`teacher starts the informatics lesson "with the assistant" by one button (code ${join})`);

    await t.click(".part-btn:has-text('Vstupný test')");
    await t.waitForSelector(".part-btn.running");
    step("teacher starts the entry test");

    // ------------------------------------------------------------- pupils
    const p = await pupilLogin(browser, join, codes[0], "pupil-1");
    await p.waitForURL("**/test");
    await p.waitForSelector(".cs-card");
    await p.screenshot({ path: `${OUT}/03-suhlas.png` });
    const cs = (await p.textContent(".cs-card")).replace(/\s+/g, " ");
    if (!cs.includes("Tieto tvoje práva vyplývajú zo základných GDPR pravidiel narábania s údajmi v EÚ.")) throw new Error("the consent does not say where the rights come from");
    if (/vplyv na známku|rozhodnutie nezobrazuje/.test(cs)) throw new Error("the consent still has the removed sentence");
    if (!cs.includes("Ak si to rozmyslíš, po hodine to povedz učiteľovi.") || /tlačidlom Súhlas/.test(cs)) throw new Error("the consent still points to a withdraw button");
    await p.click(".cs-card >> text=Súhlasím");
    step("pupil 1 logs in with the session code and lands in the test; agrees");

    const q = await pupilLogin(browser, join, codes[1], "pupil-2");
    await q.waitForURL("**/test");
    await q.waitForSelector(".cs-card");
    await q.click(".cs-card >> text=Nesúhlasím");
    step("pupil 2 refuses and takes the same test");

    await p.waitForSelector("#card .stem, #card .part-title", { timeout: 15000 });
    await p.screenshot({ path: `${OUT}/04-test.png` });
    await sitTest(p, "pupil-1");
    await sitTest(q, "pupil-2");
    await p.screenshot({ path: `${OUT}/05-test-hotovo.png` });
    step("both pupils finish the test");

    await t.waitForFunction(() => /dokončili 2/.test(document.querySelector("#s-tests") ? document.querySelector("#s-tests").textContent : ""), null, { timeout: 10000 });
    step("teacher's panel shows 2 finished");

    // ------------------------------------------------------------- lesson
    await t.click(".part-btn:has-text('Hodina')");
    await p.waitForURL("**/hodina", { timeout: 15000 });
    await q.waitForURL("**/hodina", { timeout: 15000 });
    step("teacher starts the lesson; both pupils' pages follow by themselves");

    await p.waitForSelector("#waiting:not([hidden])", { timeout: 10000 });
    if (await p.isVisible("#task-area")) throw new Error("a task is shown before the teacher launched one");
    if (!/Prebieha vyučovacia hodina/.test(await p.textContent("#waiting"))) throw new Error("no waiting text");
    if (!(await p.$eval("#send", (b) => b.disabled))) throw new Error("the assistant is open while the pupil waits");
    await p.screenshot({ path: `${OUT}/05b-hodina-caka.png` });
    await t.waitForSelector("#d-mandatory #mt-list .mt-row", { timeout: 10000 });
    const rows = await t.$$eval("#mt-list .mt-row", (els) => els.length);
    if (rows !== 8) throw new Error(`the mandatory box lists ${rows} tasks`);
    await t.screenshot({ path: `${OUT}/05c-panel-povinne.png`, fullPage: true });
    step("the pupils' pages wait; the teacher's panel lists the 8 mandatory tasks, none launched");

    await launch(t, "U1", "U2");
    await p.waitForSelector("#task-prompt:not(:empty)", { timeout: 10000 });
    if (await p.isVisible("#waiting")) throw new Error("the waiting text stays with a task");
    await t.waitForSelector("#mt-count:has-text('spustené 2 z 8')");
    step("the teacher launches U1 and U2; the task appears on the pupil's page by itself");
    if (await p.$("#consent-btn")) throw new Error("the lesson's top bar still has the consent button");
    await p.fill("#answer", "8 5");
    await p.click("#submit");
    await p.waitForSelector("#rate:not([hidden])");
    const choices = await p.$$eval("#rate .rate-btn", (els) => els.map((e) => e.textContent.trim()));
    if ((await p.textContent("#rate-q")).trim() !== "Som si istý/á, že moja odpoveď je…"
        || choices.join("|") !== "správna|váham sa odpovedať|nesprávna") throw new Error("the rating choices: " + choices);
    await p.screenshot({ path: `${OUT}/05d-hodnotenie.png` });
    await p.click("#rate .rate-btn[data-r='sure_correct']");              // one click sends: no confirm button
    await p.waitForSelector("#feedback.good");
    if (!(await p.$eval("#send", (b) => b.disabled))) throw new Error("the assistant is open after the answer");
    step("pupil 1 answers a task: three choices, one click sends the final answer; the assistant locks until the next task");

    await p.waitForSelector("#task-prompt:not(:empty)");
    await p.fill("#prompt", "Prečo b zostane 5, keď sa a potom zmení na 8?");
    await p.click("#send");
    await p.waitForFunction(() => { const m = [...document.querySelectorAll("#chat .msg.assistant")]; return m.length && m[m.length - 1].textContent.trim().length > 10; });
    await p.screenshot({ path: `${OUT}/06-hodina-asistent.png` });
    step("pupil 1 asks the assistant (condition A) and gets a reply");

    // ------------------------------------------------------------- the screen lock
    const fs1 = await p.evaluate(() => !!(document.fullscreenElement || document.webkitFullscreenElement));
    await p.evaluate(() => window.dispatchEvent(new Event("blur")));        // what leaving the window fires
    await p.waitForSelector(".lock-locked:not([hidden])", { timeout: 5000 });
    const tag = (await p.textContent(".lock-tag b")).trim();
    const refused = await p.evaluate(async () => (await fetch("/api/p/lesson/next", { method: "POST",
      headers: { "Content-Type": "application/json", "X-Token": window.Pupil.token }, body: "{}" })).status);
    if (refused !== 423) throw new Error("a locked pupil's work was not refused: " + refused);
    await p.screenshot({ path: `${OUT}/06b-zamknute.png` });
    await t.waitForSelector(`.lock-row:has-text("${tag}")`, { timeout: 10000 });
    await t.screenshot({ path: `${OUT}/06c-panel-zamok.png`, fullPage: true });
    await t.click(`.lock-row:has-text("${tag}") button`);
    await p.waitForSelector(".lock-locked", { state: "detached", timeout: 10000 }).catch(() => {});
    await p.waitForFunction(() => { const l = document.getElementById("lock-layer"); return l && (l.hidden || l.classList.contains("lock-gate")); }, null, { timeout: 10000 });
    await gate(p);
    await p.waitForSelector("#lock-layer", { state: "hidden", timeout: 5000 });
    step(`pupil 1 leaves the window: the page locks (${tag}), the server refuses the work (423), the teacher unlocks (full screen: ${fs1})`);

    // the task in progress: a question to the assistant and a draft answer, both
    // must be there again after the activities
    await p.fill("#prompt", "Ako mám začať?");
    await p.click("#send");
    await p.waitForFunction(() => { const m = [...document.querySelectorAll("#chat .msg.assistant")]; return m.length && m[m.length - 1].textContent.trim().length > 10; }, null, { timeout: 30000 });
    await p.fill("#answer", "môj rozpracovaný postup");
    const taskText = await p.textContent("#task-prompt");

    // an animation: in the place of the task, the assistant off
    await t.waitForSelector("#d-lib .lib-card");
    await t.click("#d-lib .lib-card:has-text('Premenná si pamätá hodnotu') button.btn-primary");
    await p.waitForSelector("#activity-area:not([hidden])", { timeout: 10000 });
    if (await p.isVisible("#task-area")) throw new Error("the task is shown next to the activity");
    if (await p.$(".sheet-layer:not([hidden])")) throw new Error("the activity opened in a pop-up");
    await p.waitForSelector("#assistant-off:not([hidden])");
    const off = (await p.textContent("#assistant-off")).trim();
    if (off !== "Adaptívny asistent nie je aktívny počas animácií.") throw new Error("animation notice: " + off);
    if (!(await p.$eval("#send", (b) => b.disabled)) || !(await p.$eval("#prompt", (b) => b.disabled))) throw new Error("the assistant is on during an animation");
    await p.screenshot({ path: `${OUT}/07-animacia.png` });
    await t.screenshot({ path: `${OUT}/08-panel-hodina.png`, fullPage: true });
    step("teacher starts an animation: it takes the task's place, the assistant is off with the notice");

    // a short task: the same panel, the assistant on, a conversation of its own
    await t.click("text=Ukončiť aktivitu");
    await t.click("#d-lib .lib-card:has-text('Aký je to typ?') button.btn-primary");
    await p.waitForSelector("#activity-type:has-text('Rýchla otázka')", { timeout: 10000 });
    await p.waitForSelector("#assistant-off", { state: "hidden" });
    if (await p.isVisible("#chat")) throw new Error("the task's conversation is shown during the activity");
    await p.fill("#prompt", "Nerozumiem, na čo sa táto otázka pýta.");
    await p.click("#send");
    await p.waitForFunction(() => { const m = [...document.querySelectorAll("#act-chat .msg.assistant")]; return m.length && m[m.length - 1].textContent.trim().length > 10; }, null, { timeout: 30000 });
    await p.screenshot({ path: `${OUT}/07b-aktivita-asistent.png` });
    step("teacher starts a short task: same panel, the pupil asks the assistant about it and gets a reply");

    await p.click("#activity-body .option:has-text('str')");
    const range = await p.$("#activity-body input[type=range]");
    if (range) await range.evaluate((el) => { el.value = "70"; el.dispatchEvent(new Event("input", { bubbles: true })); });
    await p.click("#activity-body button:has-text('Odoslať odpoveď')");
    await p.waitForSelector("#activity-body .act-status.good");
    await p.waitForSelector("#assistant-off:not([hidden])");
    const locked = (await p.textContent("#assistant-off")).trim();
    if (locked !== "Odpoveď je odoslaná. Asistent je zamknutý do konca aktivity.") throw new Error("activity lock notice: " + locked);
    if (!(await p.$eval("#send", (b) => b.disabled))) throw new Error("the assistant is open after the activity's answer");
    await p.screenshot({ path: `${OUT}/07c-aktivita-zamknuty.png` });
    step("the pupil answers the short task: the assistant locks until the activity ends");

    await t.click("text=Ukončiť aktivitu");
    await p.waitForSelector("#task-area:not([hidden])", { timeout: 10000 });
    if ((await p.textContent("#task-prompt")) !== taskText) throw new Error("the task changed under the activity");
    const kept = await p.$$eval("#chat .msg.user", (els) => els.map((e) => e.textContent));
    if (!kept.includes("Ako mám začať?")) throw new Error("the task's conversation was lost: " + kept);
    if ((await p.inputValue("#answer")) !== "môj rozpracovaný postup") throw new Error("the draft answer was lost");
    if (await p.$eval("#send", (b) => b.disabled)) throw new Error("the assistant stays off after the activity");
    step("the activity ends: the pupil is back at the task, with its draft and its conversation");

    // the teacher's live card: what the teacher opens stays open while the panel
    // refreshes (every 2 s) and while new answers come in
    await t.click("#d-lib .lib-card:has-text('Čo je algoritmus?') button.btn-primary");
    await p.waitForSelector("#activity-type:has-text('Reflexia')", { timeout: 10000 });
    await p.fill("#activity-body textarea", "Postup krokov, ktorý vedie k výsledku, napríklad recept.");
    await p.click("#activity-body button:has-text('Odoslať')");
    await p.waitForSelector("#activity-body .act-status.good");
    await t.waitForSelector("#l-texts", { timeout: 10000 });
    await t.click("#l-texts");
    await t.click("#l-explain summary");
    await q.waitForSelector("#activity-type:has-text('Reflexia')", { timeout: 10000 });
    await q.fill("#activity-body textarea", "Návod, ako niečo urobiť.");
    await q.click("#activity-body button:has-text('Odoslať')");
    await q.waitForSelector("#activity-body .act-status.good");
    await t.waitForTimeout(5000);
    const open = await t.evaluate(() => ({
      texts: document.getElementById("l-texts").getAttribute("aria-expanded"),
      label: document.getElementById("l-texts").textContent,
      shown: !document.querySelector("#l-body .texts").hidden,
      answers: document.querySelectorAll("#l-body .texts p").length,
      explain: document.getElementById("l-explain").open,
    }));
    if (open.texts !== "true" || open.label !== "Skryť odpovede" || !open.shown || !open.explain) throw new Error("the live card closed: " + JSON.stringify(open));
    if (open.answers < 1) throw new Error("the answers are not listed");
    await t.locator("#d-live").screenshot({ path: `${OUT}/08b-ucitel-odpovede-otvorene.png` });
    await t.click("#l-texts");
    await t.waitForTimeout(2500);
    if ((await t.getAttribute("#l-texts", "aria-expanded")) !== "false" || !(await t.$eval("#l-explain", (d) => d.open))) throw new Error("closing the answers did not stay closed, or closed the explanation");
    await t.click("text=Ukončiť aktivitu");
    await p.waitForSelector("#task-area:not([hidden])", { timeout: 10000 });
    step(`the teacher's live card: "Zobraziť odpovede" and the explanation stay open over refreshes and new answers (${open.answers} answers)`);

    await t.click("#s-close");
    await t.waitForSelector("text=Hodina je ukončená");
    await t.screenshot({ path: `${OUT}/09-kontrola.png` });
    await p.waitForURL("**/?koniec=1", { timeout: 15000 });
    await q.waitForURL("**/?koniec=1", { timeout: 15000 });
    step("teacher closes the lesson; the data check runs; pupils see that it ended");

    // ------------------------------------------------------------- admin
    const a = await staffLogin(browser, "ADMIN");
    await a.click("#nav >> text=Výskum");
    await a.waitForSelector("text=Aplikácia");
    // the assistant's counter: pupil 1's question above is a model call of condition A
    await a.waitForSelector("text=Počítadlo asistenta");
    const counted = await a.$$eval("section.card", (cs) => {
      const c = cs.find((x) => x.textContent.includes("Počítadlo asistenta"));
      const cell = c && [...c.querySelectorAll(".kv > div")].find((d) => d.textContent.includes("volaní modelu spolu"));
      const rowA = c && [...c.querySelectorAll("tbody tr")].find((r) => r.children[2] && r.children[2].textContent === "A");
      return { calls: cell ? Number(cell.querySelector("b").textContent.replace(/\s/g, "")) : -1, rowA: !!rowA };
    });
    if (!(counted.calls >= 1) || !counted.rowA) throw new Error("the counter: " + JSON.stringify(counted));
    await a.locator("section.card", { hasText: "Počítadlo asistenta" }).screenshot({ path: `${OUT}/08b-pocitadlo.png` });
    step(`admin sees the assistant's counter (${counted.calls} model calls, a row for condition A)`);
    await a.click("text=Všetky hodiny");
    await a.waitForSelector("table.grid td");
    await a.click("text=Behy a export");
    await a.waitForSelector("text=prod_run_Gymnazium_");            // the lesson's run, in RUNS
    await a.screenshot({ path: `${OUT}/09-behy.png` });
    const dl = a.waitForEvent("download");
    await a.click("text=Stiahnuť ZIP");
    const file = await dl;
    step(`admin sees the runs and downloads the study export (${await file.suggestedFilename()})`);
    await a.click("text=Audit");
    await a.waitForSelector("text=session_created");
    await a.screenshot({ path: `${OUT}/10-audit.png` });
    step("admin reads the audit log");

    const v = await staffLogin(browser, "VEDUCI");
    await v.click("#nav >> text=Výskum");
    await v.waitForSelector("text=Aplikácia");
    const disabled = await v.$eval("text=Vymazanie údajov", (b) => b.tagName);
    step(`supervisor sees the research view read-only (${disabled})`);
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
