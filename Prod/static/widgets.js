/* widgets.js -- the interactive part of the lesson, as the pupil sees it.
 *
 * Two layers:
 *   Widgets   self-contained simulations and animations (uniform circular
 *             motion, the planets around the Sun, a Python program step by
 *             step, binary search, linear vs binary race, guess-the-number,
 *             compound interest, series/parallel circuit, generic frames);
 *   Activity  the six activity types (poll, predict, order, animation,
 *             handson, reflect) built from those widgets and plain inputs.
 *
 * Shared by the pupil app and the teacher's preview, so what the teacher
 * previews is exactly what thirty screens will show.
 *
 * Nothing here reads the experimental condition. Every piece of text that comes
 * from an activity definition is inserted as text, never as HTML; the one
 * exception, inline SVG in a frame animation, passes a sanitiser first (and the
 * page's Content-Security-Policy forbids inline scripts in any case).
 */
"use strict";

(function (global) {
  // ------------------------------------------------------------------ DOM
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === null || v === undefined || v === false) continue;
        if (k === "class") el.className = v;
        else if (k === "text") el.textContent = v;
        else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
        else if (k === "style") el.setAttribute("style", v);
        else el.setAttribute(k, v === true ? "" : v);
      }
    }
    for (const k of kids.flat()) {
      if (k === null || k === undefined || k === false) continue;
      el.appendChild(typeof k === "string" || typeof k === "number" ? document.createTextNode(String(k)) : k);
    }
    return el;
  }
  const SVGNS = "http://www.w3.org/2000/svg";
  function s(tag, attrs, ...kids) {
    const el = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined) continue;
      if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v);
    }
    for (const k of kids.flat()) if (k) el.appendChild(k);
    return el;
  }
  const fmt = (x, d = 0) => Number(x).toLocaleString("sk-SK", { minimumFractionDigits: d, maximumFractionDigits: d });
  const LETTERS = "ABCDEFGH";

  function sanitizeSvg(markup) {
    const doc = new DOMParser().parseFromString(String(markup || ""), "image/svg+xml");
    const root = doc.documentElement;
    if (!root || root.nodeName.toLowerCase() !== "svg") return null;
    const bad = ["script", "foreignobject", "iframe", "object", "embed", "use"];
    const walk = (node) => {
      for (const child of Array.from(node.children)) {
        if (bad.includes(child.nodeName.toLowerCase())) { child.remove(); continue; }
        for (const at of Array.from(child.attributes)) {
          const n = at.name.toLowerCase();
          if (n.startsWith("on") || /javascript:/i.test(at.value) || n === "href" || n === "xlink:href") child.removeAttribute(at.name);
        }
        walk(child);
      }
    };
    for (const at of Array.from(root.attributes)) if (at.name.toLowerCase().startsWith("on")) root.removeAttribute(at.name);
    walk(root);
    return document.importNode(root, true);
  }

  // A small stats object every widget keeps; the app sends it with the
  // engagement event when the activity closes.
  function newStats() { return { steps: 0, plays: 0, predictions: 0, predictionsCorrect: 0 }; }

  function controls(buttons) {
    return h("div", { class: "w-controls" }, buttons);
  }

  // ============================================================ widgets
  // Every widget: (params, ctx) -> { el, stats, destroy }
  // ctx.onComplete(result) is called when the pupil has done what the widget asks.

  // ---------------------------------------------------- binary search
  function bsSteps(arr, target, mode) {
    const steps = [];
    if (mode === "linear") {
      steps.push({ lo: 0, hi: arr.length - 1, mid: null, cmp: null, n: 0,
        text: `Hľadáme ${target}. Lineárne vyhľadávanie porovnáva prvky jeden po druhom zľava.` });
      for (let i = 0; i < arr.length; i++) {
        const eq = arr[i] === target;
        steps.push({ lo: i, hi: arr.length - 1, mid: i, cmp: eq ? "eq" : "ne", n: i + 1,
          text: eq ? `A[${i}] = ${arr[i]} = ${target} → nájdené po ${i + 1} porovnaniach.`
                   : `A[${i}] = ${arr[i]} ≠ ${target} → pokračujeme ďalším prvkom.` });
        if (eq) return { steps, found: i };
      }
      steps.push({ lo: arr.length, hi: arr.length - 1, mid: null, cmp: "empty", n: arr.length,
        text: `Prešli sme celé pole (${arr.length} porovnaní) — ${target} v poli nie je.` });
      return { steps, found: -1 };
    }
    let lo = 0, hi = arr.length - 1, n = 0;
    steps.push({ lo, hi, mid: null, cmp: null, n,
      text: `Hľadáme ${target}. Na začiatku je interval celé pole: lavy = 0, pravy = ${hi}.` });
    while (lo <= hi) {
      const mid = Math.floor((lo + hi) / 2);
      const v = arr[mid];
      n += 1;
      if (v === target) {
        steps.push({ lo, hi, mid, cmp: "eq", n,
          text: `stred = ⌊(${lo} + ${hi}) / 2⌋ = ${mid}. A[${mid}] = ${v} = ${target} → nájdené po ${n} porovnaniach.` });
        return { steps, found: mid };
      }
      if (v < target) {
        steps.push({ lo, hi, mid, cmp: "lt", n,
          text: `stred = ⌊(${lo} + ${hi}) / 2⌋ = ${mid}. A[${mid}] = ${v} < ${target} → hľadaný prvok môže byť len vpravo: lavy = ${mid + 1}.` });
        lo = mid + 1;
      } else {
        steps.push({ lo, hi, mid, cmp: "gt", n,
          text: `stred = ⌊(${lo} + ${hi}) / 2⌋ = ${mid}. A[${mid}] = ${v} > ${target} → hľadaný prvok môže byť len vľavo: pravy = ${mid - 1}.` });
        hi = mid - 1;
      }
    }
    steps.push({ lo, hi, mid: null, cmp: "empty", n,
      text: `lavy = ${lo} > pravy = ${hi} → interval je prázdny, ${target} v poli nie je (${n} porovnaní).` });
    return { steps, found: -1 };
  }

  function binarySearch(params, ctx) {
    const arr = params.array, target = params.target, mode = params.mode || "binary";
    const predict = !!params.predict;
    const { steps, found } = bsSteps(arr, target, mode);
    const stats = newStats();
    let i = 0, timer = null, awaiting = false, completed = false;

    const cells = arr.map((v, k) => h("div", { class: "cell", "data-k": k },
      h("span", { class: "idx", text: String(k) }), h("span", { text: String(v) })));
    const ptrs = arr.map(() => h("span"));
    const caption = h("p", { class: "w-caption", "aria-live": "polite" });
    const counter = h("span", { class: "w-stat" });
    const btnBack = h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: () => go(i - 1) }, "◀ Späť");
    const btnNext = h("button", { class: "btn btn-primary btn-sm", type: "button", onclick: () => next() }, "Ďalej ▶");
    const btnPlay = h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: () => toggle() }, "▶ Prehrať");
    const btnShow = h("button", { class: "btn btn-ghost btn-sm", type: "button", hidden: true, onclick: () => { awaiting = false; go(i + 1); } }, "Neviem, ukáž");
    const btnReset = h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => { stop(); go(0); } }, "↺ Znova");

    cells.forEach((c, k) => c.addEventListener("click", () => pick(k)));

    const el = h("div", { class: "widget" },
      h("div", { class: "row", style: "justify-content:space-between;margin-bottom:10px" },
        h("span", { class: "chip chip-soft", text: (mode === "linear" ? "Lineárne" : "Binárne") + ` vyhľadávanie · hľadáme ${target}` }),
        h("span", { class: "small muted" }, "Porovnaní: ", counter)),
      h("div", { class: "cells", role: "list" }, cells),
      h("div", { class: "ptrs", "aria-hidden": "true" }, ptrs),
      caption,
      controls([btnBack, btnNext, btnShow, btnPlay, btnReset]));

    function paint() {
      const st = steps[i];
      cells.forEach((c, k) => {
        c.className = "cell";
        const inRange = k >= st.lo && k <= st.hi;
        if (mode === "linear") { if (st.mid !== null && k < st.mid) c.classList.add("out"); }
        else if (!inRange || st.cmp === "empty") c.classList.add("out");
        if (st.mid === k) c.classList.add(st.cmp === "eq" ? "found" : "mid");
      });
      ptrs.forEach((p, k) => {
        const tags = [];
        if (mode !== "linear" && st.cmp !== "empty") {
          if (k === st.lo) tags.push("L");
          if (k === st.mid) tags.push("S");
          if (k === st.hi) tags.push("P");
        } else if (k === st.mid) tags.push("↑");
        p.textContent = tags.join(" ");
      });
      caption.textContent = st.text;
      counter.textContent = String(st.n);
      btnBack.disabled = i === 0;
      btnNext.disabled = i >= steps.length - 1;
      if (i >= steps.length - 1 && !completed) {
        completed = true;
        ctx.onComplete && ctx.onComplete({ completed: true, value: st.n, found: found >= 0,
          predictions: stats.predictions, predictionsCorrect: stats.predictionsCorrect });
      }
    }
    function go(k) {
      i = Math.max(0, Math.min(steps.length - 1, k));
      awaiting = false; btnShow.hidden = true;
      paint();
    }
    function next() {
      if (i >= steps.length - 1) return;
      stats.steps++;
      const nxt = steps[i + 1];
      if (predict && nxt.mid !== null && !awaiting) {
        // ask before revealing: which element is compared now?
        awaiting = true;
        btnShow.hidden = false;
        stop();
        caption.textContent = "Ktorý prvok sa porovná teraz? Klikni naň.";
        cells.forEach((c, k) => { if (k >= nxt.lo && k <= nxt.hi) c.classList.add("pickable"); });
        return;
      }
      go(i + 1);
    }
    function pick(k) {
      if (!awaiting) return;
      const nxt = steps[i + 1];
      stats.predictions++;
      if (k === nxt.mid) {
        stats.predictionsCorrect++;
        go(i + 1);
        caption.textContent = "✓ Správne! " + caption.textContent;
      } else {
        cells[k].classList.add("wrong");
        caption.textContent = `Nie, porovná sa A[${nxt.mid}] = ${arr[nxt.mid]}. ` +
          (mode === "linear" ? "Lineárne vyhľadávanie ide po poradí." : `Stred intervalu ⟨${nxt.lo}, ${nxt.hi}⟩ je ⌊(${nxt.lo}+${nxt.hi})/2⌋ = ${nxt.mid}.`);
        awaiting = false; btnShow.hidden = true;
        setTimeout(() => { i = i + 1; paint(); caption.textContent = `Nie, porovná sa A[${nxt.mid}]. ` + steps[i].text; }, 900);
      }
    }
    function toggle() { if (timer) stop(); else play(); }
    function play() {
      stats.plays++;
      if (i >= steps.length - 1) go(0);
      btnPlay.textContent = "❚❚ Pauza";
      timer = setInterval(() => { if (i >= steps.length - 1 || awaiting) stop(); else next(); }, 1600);
    }
    function stop() { if (timer) clearInterval(timer); timer = null; btnPlay.textContent = "▶ Prehrať"; }
    paint();
    return { el, stats, destroy: stop };
  }

  // ------------------------------------------------------- search race
  function searchRace(params, ctx) {
    const stats = newStats();
    let n = params.start || 16;
    const tried = new Set();
    const input = h("input", { type: "number", min: "1", max: "1000000000", value: String(n), style: "max-width:200px", "aria-label": "Veľkosť poľa n" });
    const linBar = h("i"), binBar = h("i");
    const linVal = h("b"), binVal = h("b");
    const note = h("p", { class: "w-caption", "aria-live": "polite" });
    const el = h("div", { class: "widget" },
      h("label", { text: "Veľkosť poľa n" }),
      h("div", { class: "row" }, input,
        ...[["÷10", 0.1], ["÷2", 0.5], ["×2", 2], ["×10", 10]].map(([t, f]) =>
          h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: () => set(Math.round(n * f), t) }, t))),
      h("div", { class: "race" },
        h("div", { class: "race-row" }, h("div", { class: "race-label" }, h("span", { text: "Lineárne vyhľadávanie (najhorší prípad)" }), linVal), h("div", { class: "race-track" }, linBar)),
        h("div", { class: "race-row bin" }, h("div", { class: "race-label" }, h("span", { text: "Binárne vyhľadávanie (najhorší prípad)" }), binVal), h("div", { class: "race-track" }, binBar))),
      note);
    input.addEventListener("change", () => set(parseInt(input.value, 10) || 1, "input"));
    const lin = (x) => x, bin = (x) => Math.floor(Math.log2(x)) + 1;
    function set(x, how) {
      const prev = n;
      n = Math.max(1, Math.min(1e9, x));
      input.value = String(n);
      stats.steps++;
      tried.add(n);
      paint();
      // data only, no interpretation: drawing the conclusion is the pupil's job
      // (and the delayed test asks for it in words)
      if (prev !== n) note.textContent = `n: ${fmt(prev)} → ${fmt(n)}   ·   lineárne: ${fmt(lin(prev))} → ${fmt(lin(n))}   ·   binárne: ${bin(prev)} → ${bin(n)}`;
      if (tried.size >= 3 && ctx.onComplete) ctx.onComplete({ completed: true, value: n });
    }
    function paint() {
      linVal.textContent = fmt(lin(n));
      binVal.textContent = fmt(bin(n));
      linBar.style.width = "100%";
      binBar.style.width = Math.max(0.6, 100 * bin(n) / lin(n)) + "%";
      if (!note.textContent) note.textContent = "Skús n zdvojnásobiť alebo zväčšiť desaťkrát a sleduj, ako sa mení počet porovnaní.";
    }
    paint();
    return { el, stats, destroy() {} };
  }

  // ------------------------------------------------------ guess number
  function guessNumber(params, ctx) {
    const max = params.max || 100;
    const optimal = Math.ceil(Math.log2(max + 1));
    const stats = newStats();
    let secret, lo, hi, guesses;
    const input = h("input", { type: "number", min: "1", max: String(max), inputmode: "numeric", style: "max-width:160px", "aria-label": "Tvoj tip" });
    const btn = h("button", { class: "btn btn-primary", type: "button" }, "Tipni");
    const msg = h("p", { class: "w-caption", "aria-live": "polite" });
    const range = h("i");
    const log = h("div", { class: "guess-log" });
    const again = h("button", { class: "btn btn-secondary btn-sm", type: "button", hidden: true }, "Hrať znova");
    const el = h("div", { class: "widget" },
      h("p", { text: `Počítač si myslí číslo od 1 do ${max}. Po každom tipe ti povie, či je hľadané číslo väčšie alebo menšie.` }),
      h("div", { class: "range-bar", "aria-hidden": "true" }, range),
      h("div", { class: "row small muted", style: "justify-content:space-between" }, h("span", { text: "1" }), h("span", { text: String(max) })),
      h("div", { class: "row", style: "margin-top:10px" }, input, btn, again),
      msg, log);
    function reset() {
      secret = 1 + Math.floor(Math.random() * max);
      lo = 1; hi = max; guesses = 0; log.innerHTML = "";
      msg.textContent = "Zadaj prvý tip."; again.hidden = true; btn.disabled = false; input.disabled = false;
      input.value = ""; paint();
    }
    function paint() {
      range.style.left = (100 * (lo - 1) / max) + "%";
      range.style.width = (100 * (hi - lo + 1) / max) + "%";
    }
    function guess() {
      const g = parseInt(input.value, 10);
      if (!(g >= 1 && g <= max)) { msg.textContent = `Zadaj celé číslo od 1 do ${max}.`; return; }
      guesses++; stats.steps++;
      let chip;
      if (g === secret) {
        msg.textContent = `Uhádol/a si na ${guesses} ${guesses === 1 ? "pokus" : guesses < 5 ? "pokusy" : "pokusov"}! ` +
          `Ak vždy tipneš stred zostávajúceho intervalu, stačí najviac ${optimal} pokusov — to je binárne vyhľadávanie.`;
        chip = h("span", { class: "chip chip-good", text: `${g} ✓` });
        lo = hi = g; btn.disabled = true; input.disabled = true; again.hidden = false;
        ctx.onComplete && ctx.onComplete({ completed: true, value: guesses, optimal });
      } else if (g < secret) {
        msg.textContent = `Hľadané číslo je VÄČŠIE ako ${g}.`; lo = Math.max(lo, g + 1);
        chip = h("span", { class: "chip chip-soft", text: `${g} ↑` });
      } else {
        msg.textContent = `Hľadané číslo je MENŠIE ako ${g}.`; hi = Math.min(hi, g - 1);
        chip = h("span", { class: "chip chip-soft", text: `${g} ↓` });
      }
      log.appendChild(chip); paint(); input.value = ""; input.focus();
    }
    btn.addEventListener("click", guess);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") guess(); });
    again.addEventListener("click", () => { stats.plays++; reset(); });
    reset();
    return { el, stats, destroy() {} };
  }

  // ---------------------------------------------------------- interest
  function interest(params, ctx) {
    const stats = newStats();
    let K0 = params.principal || 1000, p = params.rate || 5, years = params.years || 20;
    let shown = years, timer = null, done = false;
    const chart = s("svg", { class: "chart", viewBox: "0 0 640 260", role: "img", "aria-label": "Graf rastu sumy" });
    const kv = h("div", { class: "kv" });
    const rateOut = h("output", { class: "value" }), yearsOut = h("output", { class: "value" });
    const rate = h("input", { type: "range", min: "1", max: "20", step: "0.5", value: String(p), "aria-label": "Úroková miera" });
    const yrs = h("input", { type: "range", min: "1", max: "40", step: "1", value: String(years), "aria-label": "Počet rokov" });
    const k0 = h("input", { type: "number", min: "1", value: String(K0), style: "max-width:160px", "aria-label": "Počiatočný vklad" });
    const btnPlay = h("button", { class: "btn btn-primary btn-sm", type: "button" }, "▶ Prehrať rok po roku");
    const note = h("p", { class: "w-caption", "aria-live": "polite" });
    const el = h("div", { class: "widget" },
      h("div", { class: "sliders" },
        h("div", {}, h("label", {}, "Vklad K₀ (€)"), k0),
        h("div", {}, h("label", {}, "Úroková miera p: ", rateOut, " %"), rate),
        h("div", {}, h("label", {}, "Počet rokov n: ", yearsOut), yrs)),
      chart,
      h("div", { class: "legend" },
        h("span", {}, h("i", { style: "background:var(--warn)" }), "jednoduché úročenie  K₀·(1 + n·p)"),
        h("span", {}, h("i", { style: "background:var(--primary)" }), "zložené úročenie  K₀·(1 + p)ⁿ")),
      kv, note, controls([btnPlay]));
    const simple = (n) => K0 * (1 + n * p / 100);
    const comp = (n) => K0 * Math.pow(1 + p / 100, n);
    function paint() {
      rateOut.textContent = fmt(p, p % 1 ? 1 : 0); yearsOut.textContent = String(years);
      while (chart.firstChild) chart.removeChild(chart.firstChild);
      const W = 640, H = 260, L = 56, B = 28, T = 12, R = 10;
      const maxV = comp(years) * 1.05;
      const bw = (W - L - R) / years;
      chart.appendChild(s("line", { class: "axis", x1: L, y1: H - B, x2: W - R, y2: H - B }));
      chart.appendChild(s("line", { class: "axis", x1: L, y1: T, x2: L, y2: H - B }));
      for (let t = 0; t <= 4; t++) {
        const v = maxV * t / 4, y = H - B - (H - B - T) * t / 4;
        chart.appendChild(s("text", { x: L - 6, y: y + 4, "text-anchor": "end", text: fmt(v) }));
      }
      for (let n = 1; n <= years; n++) {
        const x = L + (n - 1) * bw;
        const hs = (H - B - T) * simple(n) / maxV, hc = (H - B - T) * comp(n) / maxV;
        const vis = n <= shown ? 1 : 0.08;
        chart.appendChild(s("rect", { class: "simple", x: x + bw * 0.12, y: H - B - hs, width: bw * 0.36, height: hs, rx: 2, opacity: vis }));
        chart.appendChild(s("rect", { class: "compound", x: x + bw * 0.52, y: H - B - hc, width: bw * 0.36, height: hc, rx: 2, opacity: vis }));
        if (years <= 20 || n % 5 === 0) chart.appendChild(s("text", { x: x + bw / 2, y: H - 10, "text-anchor": "middle", text: String(n) }));
      }
      const n = Math.max(1, shown);
      const dbl = Math.log(2) / Math.log(1 + p / 100);
      kv.innerHTML = "";
      [[fmt(simple(n), 2) + " €", `jednoduché po ${n} r.`], [fmt(comp(n), 2) + " €", `zložené po ${n} r.`],
       [fmt(comp(n) - simple(n), 2) + " €", "rozdiel"], [`≈ ${fmt(72 / p, 1)} r.`, "zdvojnásobenie podľa pravidla 72"],
       [`${fmt(dbl, 1)} r.`, "zdvojnásobenie presne"]].forEach(([b, t]) => kv.appendChild(h("div", {}, h("b", { text: b }), h("span", { text: t }))));
    }
    function changed() {
      K0 = Math.max(1, parseFloat(k0.value) || 1); p = parseFloat(rate.value); years = parseInt(yrs.value, 10);
      shown = years; stats.steps++; paint(); maybeDone();
    }
    function maybeDone() {
      if (!done && stats.steps + stats.plays >= 3) { done = true; ctx.onComplete && ctx.onComplete({ completed: true, value: Math.round(comp(years)) }); }
    }
    [rate, yrs, k0].forEach((x) => x.addEventListener("input", changed));
    btnPlay.addEventListener("click", () => {
      if (timer) { clearInterval(timer); timer = null; btnPlay.textContent = "▶ Prehrať rok po roku"; return; }
      stats.plays++; shown = 0; paint(); btnPlay.textContent = "❚❚ Pauza";
      timer = setInterval(() => {
        shown++; paint();
        const d = comp(shown) - simple(shown);
        note.textContent = `Rok ${shown}: zložené úročenie je o ${fmt(d, 2)} € vyššie — úrok sa počíta aj z minuloročných úrokov.`;
        if (shown >= years) { clearInterval(timer); timer = null; btnPlay.textContent = "▶ Prehrať znova"; maybeDone(); }
      }, Math.max(120, 2400 / years));
    });
    paint();
    note.textContent = "Posuň úrokovú mieru alebo počet rokov, alebo prehraj rast rok po roku.";
    return { el, stats, destroy() { if (timer) clearInterval(timer); } };
  }

  // ------------------------------------------------------------ circuit
  function circuit(params, ctx) {
    const stats = newStats();
    const U = params.voltage || 12, R = params.resistance || 6;
    const mode = params.mode || "compare";
    let n = params.bulbs || 2;
    const broken = { series: new Set(), parallel: new Set() };
    let done = false;
    const holder = h("div", { class: "row", style: "align-items:stretch;gap:14px" });
    const minus = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "− žiarovka");
    const plus = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "+ žiarovka");
    const fix = h("button", { class: "btn btn-ghost btn-sm", type: "button" }, "Opraviť všetky");
    const note = h("p", { class: "w-caption", "aria-live": "polite" });
    const el = h("div", { class: "widget circuit" },
      h("p", { class: "small muted", text: `Zdroj ${U} V, každá žiarovka má odpor ${R} Ω. Kliknutím na žiarovku ju „vyskrutkuješ“ (vyhorí).` }),
      holder, note, controls([minus, plus, fix]));
    function solve(kind) {
      const ok = []; for (let k = 0; k < n; k++) ok.push(!broken[kind].has(k));
      if (kind === "series") {
        const closed = ok.every(Boolean);
        const I = closed ? U / (n * R) : 0;
        return { I, P: ok.map(() => I * I * R) };
      }
      const P = ok.map((o) => (o ? U * U / R : 0));
      const I = ok.filter(Boolean).length * U / R;
      return { I, P };
    }
    function draw(kind) {
      const W = 340, H = 230, x0 = 58, x1 = W - 20, y0 = 50, y1 = H - 30;
      const sol = solve(kind);
      const Pmax = U * U / R;
      const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": kind === "series" ? "Sériové zapojenie" : "Paralelné zapojenie" });
      const live = sol.I > 0;
      const wire = (d) => svg.appendChild(s("path", { class: "wire" + (live ? " live" : ""), d }));
      // battery on the left side
      const by = (y0 + y1) / 2;
      wire(`M${x0} ${y0} V${by - 14} M${x0} ${by + 14} V${y1}`);
      svg.appendChild(s("line", { class: "battery", x1: x0 - 14, y1: by - 8, x2: x0 + 14, y2: by - 8 }));
      svg.appendChild(s("line", { class: "battery", x1: x0 - 7, y1: by + 8, x2: x0 + 7, y2: by + 8 }));
      svg.appendChild(s("text", { x: x0 - 20, y: by + 4, "text-anchor": "end", text: `${U} V` }));
      const bulbAt = (k, cx, cy) => {
        const g = s("g", {});
        const glow = Math.sqrt(sol.P[k] / Pmax);
        if (glow > 0) g.appendChild(s("circle", { class: "bulb-glow", cx, cy, r: 14 + 16 * glow, opacity: 0.18 + 0.6 * glow }));
        const glass = s("circle", { class: "bulb-glass", cx, cy, r: 14, tabindex: "0", role: "button",
          "aria-label": `Žiarovka ${k + 1}${broken[kind].has(k) ? " (vyhorená)" : ""}` });
        const toggle = () => { if (broken[kind].has(k)) broken[kind].delete(k); else broken[kind].add(k); stats.steps++; repaint(`${kind === "series" ? "Sériovo" : "Paralelne"}: žiarovka ${k + 1} ${broken[kind].has(k) ? "vyhorela" : "znova svieti"}.`); };
        glass.addEventListener("click", toggle);
        glass.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
        g.appendChild(glass);
        if (broken[kind].has(k)) {
          g.appendChild(s("path", { class: "bulb-broken", d: `M${cx - 8} ${cy - 8} L${cx + 8} ${cy + 8} M${cx + 8} ${cy - 8} L${cx - 8} ${cy + 8}` }));
        } else {
          g.appendChild(s("path", { class: "wire", d: `M${cx - 6} ${cy + 4} q3 -10 6 0 q3 10 6 0`, style: "stroke-width:1.6" }));
        }
        const pct = `${Math.round(100 * sol.P[k] / Pmax)} %`;
        // under the bulb on the series rail, beside it on a vertical branch
        if (kind === "series") g.appendChild(s("text", { x: cx, y: cy + 34, "text-anchor": "middle", text: pct }));
        else g.appendChild(s("text", { x: cx + 19, y: cy + 4, "text-anchor": "start", text: pct }));
        svg.appendChild(g);
      };
      if (kind === "series") {
        const xs = []; for (let k = 0; k < n; k++) xs.push(x0 + 50 + (x1 - x0 - 80) * (n === 1 ? 0.5 : k / (n - 1)));
        let d = `M${x0} ${y0}`;
        xs.forEach((x) => { d += ` H${x - 14} M${x + 14} ${y0}`; });
        d += ` H${x1} V${y1} H${x0}`;
        wire(d);
        if (live) svg.appendChild(s("path", { class: "flow", d: `M${x0} ${y1} V${y0} H${x1} V${y1} Z` }));
        xs.forEach((x, k) => bulbAt(k, x, y0));
      } else {
        wire(`M${x0} ${y0} H${x1} M${x0} ${y1} H${x1}`);
        for (let k = 0; k < n; k++) {
          const x = x0 + 40 + (x1 - x0 - 100) * (n === 1 ? 0.5 : k / (n - 1));
          const cy = (y0 + y1) / 2;
          wire(`M${x} ${y0} V${cy - 14} M${x} ${cy + 14} V${y1}`);
          if (!broken.parallel.has(k)) svg.appendChild(s("path", { class: "flow", d: `M${x} ${y0} V${y1}` }));
          bulbAt(k, x, cy);
        }
      }
      svg.appendChild(s("text", { x: W - 20, y: 24, "text-anchor": "end", text: `I = ${fmt(sol.I, 2)} A` }));
      return h("div", { class: "card card-pad", style: "flex:1;min-width:250px;padding:12px" },
        h("div", { class: "row", style: "justify-content:space-between" },
          h("strong", { text: kind === "series" ? "Sériové zapojenie" : "Paralelné zapojenie" }),
          h("span", { class: "small muted", text: kind === "series" ? `R = ${n}·${R} = ${n * R} Ω` : `R = ${R}/${n} = ${fmt(R / n, 2)} Ω` })),
        svg);
    }
    function repaint(msg) {
      holder.innerHTML = "";
      if (mode !== "parallel") holder.appendChild(draw("series"));
      if (mode !== "series") holder.appendChild(draw("parallel"));
      minus.disabled = n <= 1; plus.disabled = n >= 4;
      if (msg) note.textContent = msg;
      if (!done && stats.steps >= 2) { done = true; ctx.onComplete && ctx.onComplete({ completed: true, value: n }); }
    }
    minus.addEventListener("click", () => { n--; broken.series.clear(); broken.parallel.clear(); stats.steps++; repaint(`Počet žiaroviek: ${n}.`); });
    plus.addEventListener("click", () => { n++; broken.series.clear(); broken.parallel.clear(); stats.steps++; repaint(`Počet žiaroviek: ${n}. Sleduj jas a celkový prúd.`); });
    fix.addEventListener("click", () => { broken.series.clear(); broken.parallel.clear(); stats.steps++; repaint("Všetky žiarovky svietia."); });
    repaint("Pridaj žiarovku alebo jednu vyskrutkuj a porovnaj obe zapojenia.");
    return { el, stats, destroy() {} };
  }

  // ------------------------------------------------------------- frames
  function frames(params, ctx) {
    const list = params.frames || [];
    const stats = newStats();
    let i = 0, timer = null, completed = false;
    const stage = h("div", { class: "frames-stage", "aria-live": "polite" });
    const dots = h("div", { class: "frames-dots", "aria-hidden": "true" }, list.map(() => h("i")));
    const back = h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: () => go(i - 1) }, "◀ Späť");
    const fwd = h("button", { class: "btn btn-primary btn-sm", type: "button", onclick: () => { stats.steps++; go(i + 1); } }, "Ďalej ▶");
    const play = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "▶ Prehrať");
    const el = h("div", { class: "widget" }, stage, dots, controls([back, fwd, play]));
    function go(k) {
      i = Math.max(0, Math.min(list.length - 1, k));
      const f = list[i];
      stage.innerHTML = "";
      if (f.title) stage.appendChild(h("h3", { text: f.title }));
      if (f.svg) { const node = sanitizeSvg(f.svg); if (node) stage.appendChild(node); }
      if (f.text) stage.appendChild(h("p", { text: f.text }));
      Array.from(dots.children).forEach((d, k2) => d.classList.toggle("on", k2 === i));
      back.disabled = i === 0; fwd.disabled = i === list.length - 1;
      if (i === list.length - 1 && !completed) { completed = true; ctx.onComplete && ctx.onComplete({ completed: true, value: list.length }); }
    }
    play.addEventListener("click", () => {
      if (timer) { clearInterval(timer); timer = null; play.textContent = "▶ Prehrať"; return; }
      stats.plays++; if (i >= list.length - 1) go(0);
      play.textContent = "❚❚ Pauza";
      timer = setInterval(() => { if (i >= list.length - 1) { clearInterval(timer); timer = null; play.textContent = "▶ Prehrať"; } else { stats.steps++; go(i + 1); } }, params.interval || 2600);
    });
    go(0);
    return { el, stats, destroy() { if (timer) clearInterval(timer); } };
  }

  // ------------------------------------------------------ circle-motion
  // A body on a circle at constant speed: the velocity is a tangent, the
  // acceleration points to the centre. The pupil changes r and T and sees v, ω,
  // f and a change; "Pustiť teleso" cuts the string and the body flies off along
  // the tangent; "Ukáž Δv" draws the change of velocity between two positions.
  function circleMotion(params, ctx) {
    const stats = newStats();
    const unit = params.unit || "m";
    let r = params.radius || 2, T = params.period || 4;
    const rMax = params.rMax || Math.max(10, r * 2), tMax = params.tMax || Math.max(10, T * 2);
    const rStep = params.rStep || (rMax <= 20 ? 0.5 : rMax / 40), tStep = params.tStep || (tMax <= 20 ? 0.1 : tMax / 50);
    const W = 640, H = 340, CX = 200, CY = 170, RP = 125;
    let phi = 0, last = null, raf = null, running = true, released = null, showDv = false, done = false;
    const v0 = 2 * Math.PI * r / T, a0 = v0 * v0 / r;
    const svg = s("svg", { class: "cm-svg", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Teleso na kružnici so šípkami rýchlosti a zrýchlenia" });
    const defs = s("defs", {},
      s("marker", { id: "cm-av", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "7", markerHeight: "7", orient: "auto-start-reverse" }, s("path", { d: "M0 0 L10 5 L0 10 z", class: "cm-v-fill" })),
      s("marker", { id: "cm-aa", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "7", markerHeight: "7", orient: "auto-start-reverse" }, s("path", { d: "M0 0 L10 5 L0 10 z", class: "cm-a-fill" })),
      s("marker", { id: "cm-ad", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "7", markerHeight: "7", orient: "auto-start-reverse" }, s("path", { d: "M0 0 L10 5 L0 10 z", class: "cm-d-fill" })));
    svg.appendChild(defs);
    const layer = s("g", {});
    svg.appendChild(layer);
    const kv = h("div", { class: "kv" });
    const rOut = h("output", { class: "value" }), tOut = h("output", { class: "value" });
    const rIn = h("input", { type: "range", min: String(rStep), max: String(rMax), step: String(rStep), value: String(r), "aria-label": "Polomer kružnice" });
    const tIn = h("input", { type: "range", min: String(tStep), max: String(tMax), step: String(tStep), value: String(T), "aria-label": "Perióda" });
    const bPlay = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "❚❚ Pauza");
    const bRel = h("button", { class: "btn btn-primary btn-sm", type: "button" }, "✂ Pustiť teleso");
    const bDv = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "Ukáž Δv");
    const note = h("p", { class: "w-caption", "aria-live": "polite" });
    const sliders = params.fixed ? null : h("div", { class: "sliders" },
      h("div", {}, h("label", {}, "Polomer r: ", rOut, ` ${unit}`), rIn),
      h("div", {}, h("label", {}, "Perióda T: ", tOut, " s"), tIn));
    const el = h("div", { class: "widget circle-motion" }, svg,
      h("div", { class: "legend" },
        h("span", {}, h("i", { style: "background:var(--accent)" }), "rýchlosť v (dotyčnica)"),
        h("span", {}, h("i", { style: "background:var(--bad)" }), "dostredivé zrýchlenie a (do stredu)")),
      sliders, kv, note, controls([bPlay, bRel, bDv]));
    const dec = (x) => (Math.abs(x) >= 100 ? 0 : Math.abs(x) >= 10 ? 1 : 2);
    const f2 = (x) => fmt(x, dec(x));
    function values() {
      const f = 1 / T, w = 2 * Math.PI / T, v = w * r, a = v * v / r;
      return { f, w, v, a };
    }
    function readouts() {
      const { f, w, v, a } = values();
      rOut.textContent = fmt(r, r % 1 ? 1 : 0); tOut.textContent = fmt(T, T % 1 ? (T < 1 ? 2 : 1) : 0);
      kv.replaceChildren(...[[`${f2(f)} Hz`, "frekvencia f = 1 / T"], [`${f2(w)} rad/s`, "uhlová rýchlosť ω = 2π / T"],
        [`${f2(v)} ${unit}/s`, "rýchlosť v = ω · r"], [`${f2(a)} ${unit}/s²`, "dostredivé zrýchlenie a = v² / r"]]
        .map(([b, t]) => h("div", {}, h("b", { text: b }), h("span", { text: t }))));
    }
    const visT = () => Math.min(8, Math.max(1.2, T));          // seconds per lap on screen
    function arrow(x1, y1, x2, y2, cls, mk) {
      return s("line", { x1, y1, x2, y2, class: cls, "marker-end": `url(#${mk})` });
    }
    function paint() {
      while (layer.firstChild) layer.removeChild(layer.firstChild);
      layer.appendChild(s("circle", { cx: CX, cy: CY, r: RP, class: "cm-path" }));
      layer.appendChild(s("circle", { cx: CX, cy: CY, r: 4, class: "cm-centre" }));
      layer.appendChild(s("text", { x: CX + 8, y: CY - 8, class: "cm-label", text: "S" }));
      const { v, a } = values();
      // the arrows grow with v and a against the starting values, within the drawing
      const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
      const lv = clamp(60 * Math.sqrt(v / v0), 24, 110), la = clamp(52 * Math.sqrt(a / a0), 18, 110);
      if (released) {
        const px = released.x + released.dx * released.t, py = released.y + released.dy * released.t;
        layer.appendChild(s("line", { x1: released.x, y1: released.y, x2: px, y2: py, class: "cm-trail" }));
        layer.appendChild(s("circle", { cx: px, cy: py, r: 10, class: "cm-body" }));
        layer.appendChild(arrow(px, py, px + released.dx / Math.hypot(released.dx, released.dy) * lv, py + released.dy / Math.hypot(released.dx, released.dy) * lv, "cm-v", "cm-av"));
        layer.appendChild(s("text", { x: W - 16, y: 26, "text-anchor": "end", class: "cm-label", text: "Bez sily do stredu teleso letí rovno — po dotyčnici." }));
        return;
      }
      const x = CX + RP * Math.cos(phi), y = CY - RP * Math.sin(phi);
      const tx = -Math.sin(phi), ty = -Math.cos(phi);          // counter-clockwise tangent (screen y down)
      layer.appendChild(s("line", { x1: CX, y1: CY, x2: x, y2: y, class: "cm-radius" }));
      layer.appendChild(s("text", { x: (CX + x) / 2 + 6, y: (CY + y) / 2 - 6, class: "cm-label", text: "r" }));
      if (showDv) {
        const dphi = Math.PI / 4.5;
        const x2 = CX + RP * Math.cos(phi + dphi), y2 = CY - RP * Math.sin(phi + dphi);
        const t2x = -Math.sin(phi + dphi), t2y = -Math.cos(phi + dphi);
        const L = 80;
        layer.appendChild(s("circle", { cx: x2, cy: y2, r: 7, class: "cm-ghost" }));
        layer.appendChild(arrow(x, y, x + tx * L, y + ty * L, "cm-v", "cm-av"));
        layer.appendChild(arrow(x2, y2, x2 + t2x * L, y2 + t2y * L, "cm-v cm-v2", "cm-av"));
        // v2 moved to the start of v1, and Δv from the tip of v1 to the tip of the moved v2
        layer.appendChild(arrow(x, y, x + t2x * L, y + t2y * L, "cm-v cm-v2 cm-moved", "cm-av"));
        layer.appendChild(arrow(x + tx * L, y + ty * L, x + t2x * L, y + t2y * L, "cm-dv", "cm-ad"));
        layer.appendChild(s("text", { x: x + (tx + t2x) * L / 2 + 8, y: y + (ty + t2y) * L / 2 + 16, class: "cm-label cm-dv-text", text: "Δv" }));
        layer.appendChild(s("text", { x: x + tx * L + 6, y: y + ty * L - 4, class: "cm-label", text: "v₁" }));
        layer.appendChild(s("text", { x: x2 + t2x * L + 6, y: y2 + t2y * L - 4, class: "cm-label", text: "v₂" }));
        layer.appendChild(s("circle", { cx: x, cy: y, r: 10, class: "cm-body" }));
        layer.appendChild(s("text", { x: W - 16, y: 26, "text-anchor": "end", class: "cm-label", text: "v₁ a v₂ majú rovnakú veľkosť, iný smer." }));
        layer.appendChild(s("text", { x: W - 16, y: 46, "text-anchor": "end", class: "cm-label", text: "Δv = v₂ − v₁ mieri k stredu S." }));
        return;
      }
      layer.appendChild(arrow(x, y, x + tx * lv, y + ty * lv, "cm-v", "cm-av"));
      layer.appendChild(arrow(x, y, x + (CX - x) / RP * la, y + (CY - y) / RP * la, "cm-a", "cm-aa"));
      layer.appendChild(s("circle", { cx: x, cy: y, r: 10, class: "cm-body" }));
      layer.appendChild(s("text", { x: x + tx * lv + 6, y: y + ty * lv - 4, class: "cm-label cm-v-text", text: "v" }));
      layer.appendChild(s("text", { x: x + (CX - x) / RP * la + 6, y: y + (CY - y) / RP * la + 14, class: "cm-label cm-a-text", text: "a" }));
      const lap = visT() !== T ? `animácia je ${T < visT() ? "spomalená" : "zrýchlená"}: jeden obeh trvá na obrazovke ${fmt(visT(), 1)} s` : "jeden obeh trvá na obrazovke naozaj T";
      layer.appendChild(s("text", { x: W - 16, y: H - 14, "text-anchor": "end", class: "cm-label cm-small", text: lap }));
    }
    function frame(ts) {
      if (last === null) last = ts;
      const dt = Math.min(0.1, (ts - last) / 1000); last = ts;
      if (running) {
        if (released) { released.t += dt * 60; if (released.t > 900) released.t = 900; }
        else if (!showDv) phi = (phi + 2 * Math.PI * dt / visT()) % (2 * Math.PI);
      }
      paint();
      raf = requestAnimationFrame(frame);
    }
    function progress() {
      if (!done && stats.steps + stats.plays >= 3) { done = true; ctx.onComplete && ctx.onComplete({ completed: true, value: Math.round(values().v * 100) / 100 }); }
    }
    function changed() {
      r = parseFloat(rIn.value); T = parseFloat(tIn.value); stats.steps++; readouts(); progress();
      const { v, a } = values();
      note.textContent = `r = ${fmt(r, r % 1 ? 1 : 0)} ${unit}, T = ${fmt(T, 2)} s → v = ${f2(v)} ${unit}/s, a = ${f2(a)} ${unit}/s². ` +
        "Kratšia perióda alebo väčší polomer znamená väčšiu rýchlosť.";
    }
    rIn.addEventListener("input", changed); tIn.addEventListener("input", changed);
    bPlay.addEventListener("click", () => { running = !running; bPlay.textContent = running ? "❚❚ Pauza" : "▶ Pokračovať"; });
    bRel.addEventListener("click", () => {
      stats.plays++;
      if (released) { released = null; bRel.textContent = "✂ Pustiť teleso"; note.textContent = "Teleso je znova na kružnici."; }
      else {
        showDv = false; bDv.textContent = "Ukáž Δv";
        const x = CX + RP * Math.cos(phi), y = CY - RP * Math.sin(phi);
        released = { x, y, dx: -Math.sin(phi), dy: -Math.cos(phi), t: 0 };
        bRel.textContent = "↺ Späť na kružnicu";
        note.textContent = "Niť sa pretrhla: na teleso už nepôsobí sila do stredu, preto sa pohybuje rovnomerne priamočiaro v smere dotyčnice — v smere, ktorý mala rýchlosť v tej chvíli.";
      }
      progress();
    });
    bDv.addEventListener("click", () => {
      stats.plays++;
      showDv = !showDv; released = null; bRel.textContent = "✂ Pustiť teleso";
      bDv.textContent = showDv ? "Skryť Δv" : "Ukáž Δv";
      note.textContent = showDv ? "Rýchlosti v dvoch blízkych polohách majú rovnakú veľkosť, ale iný smer. Ich rozdiel Δv mieri do stredu — tam mieri aj zrýchlenie." : "";
      progress();
    });
    readouts(); paint();
    note.textContent = params.caption || "Zmeň polomer alebo periódu a sleduj, ako sa menia rýchlosť a zrýchlenie. Potom teleso pusti.";
    raf = requestAnimationFrame(frame);
    return { el, stats, destroy() { if (raf) cancelAnimationFrame(raf); } };
  }

  // ------------------------------------------------------------- orbits
  // The planets around the Sun at their real periods (distances are not to
  // scale, or the inner planets would be a dot). A click on a planet shows its
  // distance, period and orbital speed; the table shows T²/a³ (Kepler's third law),
  // or, with params.kepler === false (a lesson without Kepler's laws), distances and
  // periods. params.speeds === false hides the orbital speeds, for a lesson whose
  // pupils compute them (the widget would show the answers).
  const ORBIT_DATA = {
    "Merkúr": { a: 0.387, T: 0.241, c: "#9ca3af" }, "Venuša": { a: 0.723, T: 0.615, c: "#e5b567" },
    "Zem": { a: 1.0, T: 1.0, c: "#3b82f6" }, "Mars": { a: 1.524, T: 1.881, c: "#dc5b3a" },
    "Jupiter": { a: 5.203, T: 11.86, c: "#d4a373" }, "Saturn": { a: 9.537, T: 29.46, c: "#e9c46a" },
    "Urán": { a: 19.19, T: 84.0, c: "#7dd3c0" }, "Neptún": { a: 30.07, T: 164.8, c: "#4f6fd8" } };
  const AU_KM = 149.6e6, YEAR_S = 365.25 * 86400;
  function orbits(params, ctx) {
    const stats = newStats();
    const names = (params.bodies || ["Merkúr", "Venuša", "Zem", "Mars", "Jupiter", "Saturn"]).filter((n) => ORBIT_DATA[n]);
    const W = 640, H = 400, CX = 320, CY = 200;
    const aMax = Math.max(...names.map((n) => ORBIT_DATA[n].a), params.comet ? 4 : 0);
    const rpx = (a) => 22 + 168 * Math.sqrt(a / aMax);          // not to scale, on purpose
    let t = 0, last = null, raf = null, running = true, sel = params.select || "Zem", done = false, seen = new Set();
    let speed = params.speed || 60;                              // days per second
    const kepler = params.kepler !== false, speeds = params.speeds !== false;
    const svg = s("svg", { class: "orb-svg", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Planéty obiehajúce okolo Slnka" });
    const kv = h("div", { class: "kv" });
    const sOut = h("output", { class: "value" });
    const sIn = h("input", { type: "range", min: "2", max: "2000", step: "1", value: String(speed), "aria-label": "Rýchlosť času" });
    const pick = h("select", { "aria-label": "Planéta" }, names.map((n) => h("option", { value: n, text: n })));
    const bPlay = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "❚❚ Pauza");
    const bTab = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, kepler ? "Tabuľka T² / a³" : "Tabuľka planét");
    const table = h("div", { class: "orb-table", hidden: true });
    const clock = h("p", { class: "w-caption", "aria-live": "off" });
    const el = h("div", { class: "widget orbits" }, svg,
      h("div", { class: "sliders" },
        h("div", {}, h("label", {}, "Rýchlosť času: ", sOut, " dní za sekundu"), sIn),
        h("div", {}, h("label", { text: "Vybraná planéta" }), pick)),
      kv, clock, table, controls([bPlay, bTab]));
    function comet(tt) {
      // an eccentric orbit, e = 0.7, a = 3.2 AU: Kepler's equation by Newton's method
      const e = 0.7, a = 3.2, P = Math.pow(a, 1.5);
      const M = 2 * Math.PI * ((tt / 365.25) / P % 1);
      let E = M;
      for (let k = 0; k < 8; k++) E -= (E - e * Math.sin(E) - M) / (1 - e * Math.cos(E));
      const x = a * (Math.cos(E) - e), y = a * Math.sqrt(1 - e * e) * Math.sin(E);
      const d = Math.hypot(x, y), ang = Math.atan2(y, x);
      return { d, ang, P, a, e };
    }
    function paint() {
      while (svg.firstChild) svg.removeChild(svg.firstChild);
      svg.appendChild(s("circle", { cx: CX, cy: CY, r: 13, class: "orb-sun" }));
      svg.appendChild(s("text", { x: CX, y: CY + 30, "text-anchor": "middle", class: "orb-label", text: "Slnko" }));
      for (const n of names) {
        const d = ORBIT_DATA[n], R = rpx(d.a), ang = 2 * Math.PI * (t / 365.25) / d.T;
        svg.appendChild(s("circle", { cx: CX, cy: CY, r: R, class: n === sel ? "orb-path on" : "orb-path" }));
        const x = CX + R * Math.cos(ang), y = CY - R * Math.sin(ang);
        const dot = s("circle", { cx: x, cy: y, r: n === sel ? 8 : 6, fill: d.c, class: "orb-planet", tabindex: "0", role: "button", "aria-label": n });
        dot.addEventListener("click", () => choose(n));
        svg.appendChild(dot);
        if (n === sel || names.length <= 4) svg.appendChild(s("text", { x: x + 10, y: y - 8, class: "orb-label", text: n }));
      }
      if (params.comet) {
        const c = comet(t);
        const pts = [];
        for (let k = 0; k <= 72; k++) {
          const E = 2 * Math.PI * k / 72;
          const x = c.a * (Math.cos(E) - c.e), y = c.a * Math.sqrt(1 - c.e * c.e) * Math.sin(E);
          const dd = Math.hypot(x, y), aa = Math.atan2(y, x);
          pts.push(`${(CX + rpx(dd) * Math.cos(aa)).toFixed(1)},${(CY - rpx(dd) * Math.sin(aa)).toFixed(1)}`);
        }
        svg.appendChild(s("polyline", { points: pts.join(" "), class: "orb-comet-path" }));
        const x = CX + rpx(c.d) * Math.cos(c.ang), y = CY - rpx(c.d) * Math.sin(c.ang);
        svg.appendChild(s("circle", { cx: x, cy: y, r: 5, class: "orb-comet" }));
        svg.appendChild(s("text", { x: x + 8, y: y + 14, class: "orb-label", text: "kométa" }));
      }
      svg.appendChild(s("text", { x: 12, y: H - 12, class: "orb-label orb-small", text: "Vzdialenosti nie sú v mierke, obežné doby áno." }));
    }
    function readouts() {
      const d = ORBIT_DATA[sel];
      const v = 2 * Math.PI * d.a * AU_KM / (d.T * YEAR_S);
      kv.replaceChildren(...[[`${fmt(d.a, d.a < 10 ? 2 : 1)} AU`, `vzdialenosť od Slnka (${fmt(d.a * 149.6, 0)} mil. km)`],
        [d.T < 2 ? `${fmt(d.T * 365.25, 0)} dní` : `${fmt(d.T, 1)} roka`, "obežná doba T"],
        ...(speeds ? [[`${fmt(v, 1)} km/s`, "obežná rýchlosť v = 2πa / T"]] : []),
        ...(kepler ? [[fmt(d.T * d.T / (d.a * d.a * d.a), 2), "T² / a³ (roky² / AU³)"]] : [])].map(([b, x]) => h("div", {}, h("b", { text: b }), h("span", { text: x }))));
      sOut.textContent = String(speed);
    }
    function fillTable() {
      if (!kepler) {
        const speedOf = (d) => 2 * Math.PI * d.a * AU_KM / (d.T * YEAR_S);
        const rows = names.map((n) => { const d = ORBIT_DATA[n]; return h("tr", {}, h("td", { text: n }), h("td", { text: fmt(d.a * 149.6, 0) }), h("td", { text: fmt(d.T, 2) }), speeds ? h("td", { text: fmt(speedOf(d), 1) }) : null); });
        table.replaceChildren(h("table", { class: "data" },
          h("thead", {}, h("tr", {}, h("th", { text: "planéta" }), h("th", { text: "vzdialenosť (mil. km)" }), h("th", { text: "T (roky)" }), speeds ? h("th", { text: "v (km/s)" }) : null)),
          h("tbody", {}, rows)),
          h("p", { class: "small muted", text: "Čím je planéta ďalej od Slnka, tým dlhšie jej trvá jeden obeh." }));
        return;
      }
      const rows = names.map((n) => { const d = ORBIT_DATA[n]; return h("tr", {}, h("td", { text: n }), h("td", { text: fmt(d.a, 2) }), h("td", { text: fmt(d.T, 2) }), h("td", { text: fmt(d.T * d.T / Math.pow(d.a, 3), 2) })); });
      table.replaceChildren(h("table", { class: "data" },
        h("thead", {}, h("tr", {}, h("th", { text: "planéta" }), h("th", { text: "a (AU)" }), h("th", { text: "T (roky)" }), h("th", { text: "T² / a³" }))),
        h("tbody", {}, rows)),
        h("p", { class: "small muted", text: "Pre všetky planéty vychádza T² / a³ takmer rovnako — to je tretí Keplerov zákon." }));
    }
    function choose(n) {
      sel = n; pick.value = n; seen.add(n); stats.steps++; readouts(); paint(); progress();
    }
    function progress() {
      if (!done && seen.size + stats.plays >= 3) { done = true; ctx.onComplete && ctx.onComplete({ completed: true, value: seen.size }); }
    }
    function frame(ts) {
      if (last === null) last = ts;
      const dt = Math.min(0.1, (ts - last) / 1000); last = ts;
      if (running) t += speed * dt;
      const yrs = t / 365.25;
      clock.textContent = `Na Zemi uplynulo ${fmt(Math.floor(t), 0)} dní (${fmt(yrs, 1)} roka).`;
      paint();
      raf = requestAnimationFrame(frame);
    }
    pick.addEventListener("change", () => choose(pick.value));
    sIn.addEventListener("input", () => { speed = parseInt(sIn.value, 10); sOut.textContent = String(speed); });
    bPlay.addEventListener("click", () => { running = !running; bPlay.textContent = running ? "❚❚ Pauza" : "▶ Pokračovať"; });
    bTab.addEventListener("click", () => { stats.plays++; table.hidden = !table.hidden; if (!table.hidden) fillTable(); progress(); });
    if (!names.includes(sel)) sel = names[0];
    pick.value = sel; seen.add(sel);
    readouts(); paint();
    raf = requestAnimationFrame(frame);
    return { el, stats, destroy() { if (raf) cancelAnimationFrame(raf); } };
  }

  // --------------------------------------------------------- code-trace
  // A short Python program run line by line: the line being run, the variables
  // with their values and types, and what the program printed. The steps are
  // written in the activity (no Python in the browser), so they are exactly
  // what the teacher checked.
  function codeTrace(params, ctx) {
    const stats = newStats();
    const code = params.code || [], steps = params.steps || [];
    let i = 0, timer = null, completed = false;
    const lines = code.map((c, k) => h("div", { class: "ct-line" }, h("span", { class: "ct-no", text: String(k + 1) }), h("code", { text: c || " " })));
    const codeBox = h("div", { class: "ct-code", "aria-label": "Program" }, lines);
    const varsBox = h("table", { class: "ct-vars" });
    const outBox = h("pre", { class: "ct-out", "aria-label": "Výstup programu" });
    const note = h("p", { class: "w-caption", "aria-live": "polite" });
    const back = h("button", { class: "btn btn-secondary btn-sm", type: "button", onclick: () => go(i - 1) }, "◀ Späť");
    const fwd = h("button", { class: "btn btn-primary btn-sm", type: "button", onclick: () => { stats.steps++; go(i + 1); } }, "Ďalší krok ▶");
    const play = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "▶ Prehrať");
    const again = h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => go(0) }, "↺ Od začiatku");
    const el = h("div", { class: "widget code-trace" },
      h("div", { class: "ct-grid" }, codeBox,
        h("div", {}, h("div", { class: "eyebrow", text: "Premenné" }), varsBox,
          h("div", { class: "eyebrow", style: "margin-top:12px", text: "Výstup (obrazovka)" }), outBox)),
      note, controls([back, fwd, play, again]));
    function go(k) {
      i = Math.max(0, Math.min(steps.length - 1, k));
      const st = steps[i];
      lines.forEach((ln, n) => ln.classList.toggle("on", n + 1 === st.line));
      if (st.line) lines[st.line - 1].scrollIntoView && lines[st.line - 1].scrollIntoView({ block: "nearest" });
      // the screen is everything printed and typed up to and including this step
      outBox.replaceChildren();
      for (let n = 0; n <= i; n++) {
        const x = steps[n];
        if (x.out !== undefined && x.out !== null) outBox.appendChild(document.createTextNode(String(x.out)));
        if (x.input !== undefined && x.input !== null) outBox.appendChild(h("span", { class: "ct-typed", text: String(x.input) + "\n" }));
      }
      const vars = st.vars || {};
      const names = Object.keys(vars);
      varsBox.replaceChildren(h("tr", {}, h("th", { text: "názov" }), h("th", { text: "hodnota" }), h("th", { text: "typ" })),
        ...(names.length ? names.map((n) => {
          const v = vars[n], val = Array.isArray(v) ? v[0] : v, typ = Array.isArray(v) ? v[1] : "";
          const changed = i > 0 && JSON.stringify((steps[i - 1].vars || {})[n]) !== JSON.stringify(v);
          return h("tr", { class: changed ? "ct-changed" : "" }, h("td", { class: "mono", text: n }), h("td", { class: "mono", text: String(val) }), h("td", { class: "mono muted", text: typ }));
        }) : [h("tr", {}, h("td", { colspan: "3", class: "muted", text: "zatiaľ žiadne" }))]));
      note.textContent = st.note || "";
      back.disabled = i === 0; fwd.disabled = i === steps.length - 1;
      if (i === steps.length - 1 && !completed) { completed = true; ctx.onComplete && ctx.onComplete({ completed: true, value: steps.length }); }
    }
    play.addEventListener("click", () => {
      if (timer) { clearInterval(timer); timer = null; play.textContent = "▶ Prehrať"; return; }
      stats.plays++; if (i >= steps.length - 1) go(0);
      play.textContent = "❚❚ Pauza";
      timer = setInterval(() => { if (i >= steps.length - 1) { clearInterval(timer); timer = null; play.textContent = "▶ Prehrať"; } else { stats.steps++; go(i + 1); } }, params.interval || 2200);
    });
    go(0);
    return { el, stats, destroy() { if (timer) clearInterval(timer); } };
  }

  const WIDGETS = { "binary-search": binarySearch, "search-race": searchRace, "guess-number": guessNumber,
                    "interest": interest, "circuit": circuit, "frames": frames,
                    "circle-motion": circleMotion, "orbits": orbits, "code-trace": codeTrace };

  function mountWidget(a, ctx) {
    const make = WIDGETS[a.widget];
    if (!make) return { el: h("p", { class: "muted", text: `Neznámy widget: ${a.widget}` }), stats: newStats(), destroy() {} };
    return make(a.params || {}, ctx);
  }

  // =========================================================== activities
  // One answer per pupil and showing: what is sent stays (the server refuses a
  // second one). After sending, the inputs are locked and show what was sent;
  // the one addition is the optional "why" under a prediction, sent once.
  // When the teacher publishes the results, every type shows the class's real
  // results -- counts, the correct answer and its explanation, the class's
  // confidence -- and the pupil's own answer, marked neutrally as theirs.
  // Never another pupil's text.
  const TYPE_LABELS = { poll: "Rýchla otázka", predict: "Predpoveď", order: "Zoraď kroky",
                        animation: "Animácia", handson: "Praktická úloha", reflect: "Reflexia" };
  const SENT = "Odoslané ✓";

  function confidenceBlock(label) {
    const out = h("output", { class: "value", text: "—" });
    const range = h("input", { type: "range", min: "0", max: "100", step: "5", value: "50", class: "unset", "aria-label": label });
    let touched = false;
    const mark = () => { touched = true; range.classList.remove("unset"); out.textContent = range.value + " %"; };
    range.addEventListener("input", mark);
    range.addEventListener("change", mark);
    const el = h("div", { style: "margin-top:18px" },
      h("label", {}, label + " ", out), range,
      h("div", { class: "slider-scale" }, h("span", { text: "0 %" }), h("span", { text: "100 %" })));
    return { el, value: () => (touched ? parseInt(range.value, 10) : null), set(v) { if (v !== null && v !== undefined) { range.value = String(v); mark(); } }, disable() { range.disabled = true; } };
  }

  // bars of the class's answers; the correct one and the pupil's own marked
  function resultBars(labels, counts, key, mine) {
    const total = counts.reduce((a, b) => a + b, 0) || 1;
    return h("div", { class: "result-bars" }, labels.map((lab, k) =>
      h("div", { class: "result-row" + (k === key ? " correct" : "") },
        h("div", {},
          h("div", { class: "result-label" }, h("strong", { text: LETTERS[k] }), h("span", { text: lab }),
            k === key ? h("span", { class: "chip chip-good", text: "správne" }) : null,
            k === mine ? h("span", { class: "mine-tag", text: "tvoja odpoveď" }) : null),
          h("div", { class: "result-track" }, h("i", { style: `width:${(100 * (counts[k] || 0) / total).toFixed(1)}%` }))),
        h("div", { class: "result-n", text: String(counts[k] || 0) }))));
  }

  // the frame of the class's results: how many answered, then what the type has
  function classResults(view, ...kids) {
    const r = view.results || {};
    return h("section", { class: "class-results", "aria-label": "Výsledky triedy" },
      h("div", { class: "class-results-head" },
        h("span", { class: "eyebrow", text: "Výsledky triedy" }),
        h("span", { class: "n", text: `Odpovede: ${r.n || 0} z ${r.viewers || 0}` })),
      ...kids);
  }

  // the correct answer or the explanation, as the activity defines it
  function answerBox(text, label) {
    if (!text) return null;
    return h("div", { class: "answer-callout explain-box" }, h("span", { class: "eyebrow", text: label }), h("p", { text }));
  }

  // the class's confidence in five bands, with the mean
  function confidenceResults(r, label) {
    if (!r.confidence_bins) return null;
    const max = Math.max(1, ...r.confidence_bins);
    return h("div", {},
      h("p", { class: "results-sub", text: `${label} · priemer ${Math.round(r.confidence_mean)} %` }),
      h("div", { class: "bins", role: "img", "aria-label": `${label}: ${r.confidence_bins.join(", ")} žiakov v pásmach po 20 %` },
        r.confidence_bins.map((n) => h("div", {}, h("b", { text: String(n) }), h("i", { style: `height:${Math.round(100 * n / max)}%` })))),
      h("div", { class: "bins-scale" }, ["0–19 %", "20–39 %", "40–59 %", "60–79 %", "80–100 %"].map((t) => h("span", { text: t }))));
  }

  function footer(btnLabel) {
    const status = h("span", { class: "act-status", role: "status" });
    const btn = h("button", { class: "btn btn-primary", type: "button" }, btnLabel);
    return { el: h("div", { class: "act-footer" }, btn, status), btn, status };
  }
  // sent: the button goes, the status says so
  function sent(f, text) {
    f.btn.hidden = true;
    f.status.className = "act-status good";
    f.status.textContent = text || SENT;
  }

  async function doSubmit(io, f, payload, okText) {
    f.btn.disabled = true;
    f.status.className = "act-status";
    f.status.textContent = "Odosielam…";
    try {
      const res = await io.submit(payload);
      sent(f, okText);
      return res;
    } catch (e) {
      f.status.className = "act-status";
      f.status.textContent = e.message || "Nepodarilo sa odoslať.";
      f.btn.disabled = false;
      throw e;
    }
  }

  function optionButtons(opts, onPick) {
    let chosen = null;
    const btns = opts.map((o, k) => h("button", { class: "option", type: "button", "aria-pressed": "false",
      onclick: () => { chosen = k; btns.forEach((b, j) => b.setAttribute("aria-pressed", j === k ? "true" : "false")); onPick && onPick(k); } },
      h("span", { class: "letter", text: LETTERS[k] }), h("span", { class: "bar", text: o })));
    return { el: h("div", { class: "options", role: "group" }, btns), get: () => chosen,
             set(k) { if (k !== null && k !== undefined && btns[k]) btns[k].click(); },
             disable() { btns.forEach((b) => (b.disabled = true)); } };
  }

  // --------------------------------------------------------------- poll
  function renderPoll(root, view, io) {
    const a = view.activity;
    root.appendChild(h("p", { class: "act-question", text: a.question }));
    if (view.revealed) {
      const r = view.results || {};
      root.appendChild(classResults(view,
        resultBars(a.options, r.counts || a.options.map(() => 0), a.key, view.mine ? view.mine.choice : null),
        answerBox(a.explain, "Vysvetlenie"),
        confidenceResults(r, "Istota triedy")));
      return {};
    }
    const opts = optionButtons(a.options);
    root.appendChild(opts.el);
    const conf = a.confidence ? confidenceBlock("Nakoľko si si istý/á svojou odpoveďou?") : null;
    if (conf) root.appendChild(conf.el);
    const f = footer("Odoslať odpoveď");
    root.appendChild(f.el);
    const lock = () => { opts.disable(); if (conf) conf.disable(); };
    if (view.mine) { opts.set(view.mine.choice); if (conf) conf.set(view.mine.confidence); lock(); sent(f); }
    f.btn.addEventListener("click", () => {
      if (opts.get() === null) { f.status.textContent = "Najprv vyber jednu možnosť."; return; }
      if (conf && conf.value() === null) { f.status.textContent = "Posuň posuvník istoty."; return; }
      doSubmit(io, f, { choice: opts.get(), confidence: conf ? conf.value() : undefined }).then(lock).catch(() => {});
    });
    return {};
  }

  // ------------------------------------------------------------ predict
  function renderPredict(root, view, io) {
    const a = view.activity;
    const kind = a.input.kind;
    root.appendChild(h("p", { class: "act-question", text: a.question }));
    let widget = null;
    const observe = h("div", { style: "margin-top:20px" });
    const showObserve = () => {
      if (!a.widget || widget) return;
      observe.appendChild(h("h3", { style: "margin-bottom:10px", text: "Pozri sa, čo sa naozaj stane:" }));
      widget = mountWidget(a, { onComplete: () => {} });
      observe.appendChild(widget.el);
    };
    const handle = { stats: () => (widget ? widget.stats : null), destroy: () => widget && widget.destroy() };
    if (view.revealed) {
      const r = view.results || {};
      const mine = view.mine;
      let main;
      if (kind === "choice") main = resultBars(a.input.options, r.counts || a.input.options.map(() => 0), a.answer, mine ? mine.choice : null);
      else {
        const unit = a.input.unit ? ` ${a.input.unit}` : "";
        const num = (x) => fmt(x, x % 1 ? 2 : 0) + unit;
        main = h("div", { class: "kv" },
          a.answer !== undefined ? h("div", {}, h("b", { text: num(a.answer) }), h("span", { text: "správna hodnota" })) : null,
          r.median !== undefined ? h("div", {}, h("b", { text: num(r.median) }), h("span", { text: "medián triedy" })) : null,
          r.min !== undefined ? h("div", {}, h("b", { text: r.min === r.max ? num(r.min) : `${fmt(r.min, r.min % 1 ? 2 : 0)} – ${num(r.max)}` }), h("span", { text: "rozpätie triedy" })) : null,
          mine ? h("div", {}, h("b", { text: num(mine.value) }), h("span", { text: "tvoja predpoveď" })) : null);
      }
      root.appendChild(classResults(view, main, answerBox(a.explain, "Vysvetlenie"), confidenceResults(r, "Istota triedy")));
      root.appendChild(observe); showObserve();
      return handle;
    }
    let opts = null, num = null;
    if (kind === "choice") { opts = optionButtons(a.input.options); root.appendChild(opts.el); }
    else {
      num = h("input", { type: "number", step: "any", inputmode: "decimal", style: "max-width:240px", "aria-label": "Tvoja predpoveď" });
      root.appendChild(h("div", {}, h("label", { text: "Tvoja predpoveď" + (a.input.unit ? ` (${a.input.unit})` : "") }), num));
    }
    const conf = a.confidence ? confidenceBlock("Nakoľko si si istý/á predpoveďou?") : null;
    if (conf) root.appendChild(conf.el);
    const f = footer("Odoslať predpoveď");
    root.appendChild(f.el);
    const why = h("textarea", { rows: "3", maxlength: "1000", placeholder: "Prečo to tak je? Napíš jednou-dvoma vetami (nepovinné)." });
    const whyBtn = h("button", { class: "btn btn-secondary btn-sm", type: "button" }, "Odoslať vysvetlenie");
    const whyStatus = h("span", { class: "act-status", role: "status" });
    const whyBox = h("div", { class: "explain-box", hidden: true }, h("label", { text: a.explain_prompt || "Vysvetli, čo si videl/a" }), why,
      h("div", { class: "actions" }, whyBtn, whyStatus));
    root.appendChild(observe); root.appendChild(whyBox);
    const payload = () => kind === "choice"
      ? { choice: opts.get(), confidence: conf ? conf.value() : undefined }
      : { value: num.value === "" ? null : Number(num.value), confidence: conf ? conf.value() : undefined };
    const lock = () => { if (opts) opts.disable(); else num.disabled = true; if (conf) conf.disable(); };
    const whySent = (text) => { why.value = text; why.disabled = true; whyBtn.hidden = true; whyStatus.className = "act-status good"; whyStatus.textContent = "Vysvetlenie odoslané ✓"; };
    if (view.mine) {
      if (opts) opts.set(view.mine.choice); else num.value = String(view.mine.value);
      if (conf) conf.set(view.mine.confidence);
      lock(); sent(f, "Predpoveď odoslaná ✓");
      showObserve(); whyBox.hidden = false;
      if (view.mine.text) whySent(view.mine.text);
    }
    f.btn.addEventListener("click", () => {
      const p = payload();
      if (kind === "choice" && p.choice === null) { f.status.textContent = "Najprv vyber svoju predpoveď."; return; }
      if (kind === "number" && (p.value === null || !isFinite(p.value))) { f.status.textContent = "Zadaj číslo."; return; }
      if (conf && conf.value() === null) { f.status.textContent = "Posuň posuvník istoty."; return; }
      doSubmit(io, f, p, "Predpoveď odoslaná ✓").then(() => { lock(); showObserve(); whyBox.hidden = false; }).catch(() => {});
    });
    whyBtn.addEventListener("click", () => {
      const p = payload(); p.text = why.value.trim();
      if (!p.text) { whyStatus.className = "act-status"; whyStatus.textContent = "Najprv napíš vysvetlenie."; return; }
      whyBtn.disabled = true;
      io.submit(p).then(() => whySent(p.text))
        .catch((e) => { whyStatus.className = "act-status"; whyStatus.textContent = e.message || "Nepodarilo sa odoslať."; whyBtn.disabled = false; });
    });
    return handle;
  }

  // -------------------------------------------------------------- order
  function renderOrder(root, view, io) {
    const a = view.activity;
    root.appendChild(h("p", { class: "act-question", text: a.question }));
    let order = (view.mine && view.mine.order) ? view.mine.order.slice() : (a.display || a.items.map((_, k) => k)).slice();
    const list = h("ol", { class: "order-list" });
    root.appendChild(list);
    const revealed = !!view.revealed;
    let fixed = revealed || !!view.mine;          // sent or published: no more moving
    let dragFrom = null;
    function paint() {
      list.innerHTML = "";
      list.classList.toggle("fixed", fixed);
      order.forEach((item, pos) => {
        const li = h("li", { class: "order-item", draggable: fixed ? "false" : "true", "data-pos": pos },
          h("span", { class: "pos", text: String(pos + 1) }),
          h("span", { class: "txt", text: a.items[item] }),
          fixed ? null : h("span", { class: "mv" },
            h("button", { type: "button", "aria-label": "Posunúť vyššie", disabled: pos === 0, onclick: () => move(pos, pos - 1) }, "↑"),
            h("button", { type: "button", "aria-label": "Posunúť nižšie", disabled: pos === order.length - 1, onclick: () => move(pos, pos + 1) }, "↓")));
        if (revealed && view.mine) li.classList.add(item === pos ? "ok" : "no");
        if (!fixed) {
          li.addEventListener("dragstart", () => { dragFrom = pos; li.classList.add("dragging"); });
          li.addEventListener("dragend", () => li.classList.remove("dragging"));
          li.addEventListener("dragover", (e) => e.preventDefault());
          li.addEventListener("drop", (e) => { e.preventDefault(); if (dragFrom !== null) move(dragFrom, pos); dragFrom = null; });
        }
        list.appendChild(li);
      });
    }
    function move(from, to) {
      if (fixed || to < 0 || to >= order.length || from === to) return;
      const [x] = order.splice(from, 1); order.splice(to, 0, x); paint();
    }
    paint();
    if (revealed) {
      if (view.mine) list.before(h("p", { class: "results-sub", style: "margin-top:0", text: "Tvoje poradie" }));
      else list.hidden = true;
      const r = view.results || {};
      root.appendChild(classResults(view,
        h("h3", { style: "margin:0 0 10px", text: "Správne poradie" }),
        h("ol", { class: "order-list fixed" }, a.items.map((t, k) => h("li", { class: "order-item ok" }, h("span", { class: "pos", text: String(k + 1) }), h("span", { class: "txt", text: t })))),
        r.score_mean !== undefined ? h("p", { class: "small muted", style: "margin-top:12px", text: `Trieda mala v priemere ${Math.round(100 * r.score_mean)} % položiek na správnom mieste.` }) : null,
        answerBox(a.explain, "Vysvetlenie")));
      return {};
    }
    const f = footer("Odoslať poradie");
    root.appendChild(f.el);
    if (view.mine) sent(f);
    f.btn.addEventListener("click", () => doSubmit(io, f, { order: order.slice() }).then(() => { fixed = true; paint(); }).catch(() => {}));
    return {};
  }

  // ------------------------------------------------- animation / handson
  function renderWidgetActivity(root, view, io) {
    const a = view.activity;
    if (a.intro || a.question) root.appendChild(h("p", { class: "act-intro", text: a.intro || a.question }));
    let result = view.mine ? view.mine.result : null;
    const f = footer(a.type === "animation" ? "Hotovo" : "Odoslať výsledok");
    const answer = a.ask ? h("textarea", { rows: "2", maxlength: "1000", placeholder: a.ask }) : null;
    const mine = view.mine;
    let isSent = !!mine;
    const widget = mountWidget(a, { onComplete: (r) => {
      result = Object.assign({}, r);
      if (isSent || view.revealed) return;        // the widget may finish again after sending
      f.btn.disabled = false; f.status.className = "act-status"; f.status.textContent = "Môžeš odoslať.";
    } });
    root.appendChild(widget.el);
    const answerWrap = answer ? h("div", { style: "margin-top:16px" }, h("label", { text: a.ask }), answer) : null;
    if (answerWrap) root.appendChild(answerWrap);
    const lock = () => { isSent = true; if (answer) answer.disabled = true; };
    if (mine) {
      if (answer) answer.value = mine.text || "";
      lock();
    }
    const handle = { stats: () => widget.stats, destroy: () => widget.destroy() };
    if (view.revealed) {
      if (answer) { answer.disabled = true; answerWrap.hidden = !(mine && mine.text); }
      const r = view.results || {};
      root.appendChild(classResults(view,
        h("div", { class: "kv" },
          h("div", {}, h("b", { text: `${r.completed || 0} z ${r.viewers || 0}` }), h("span", { text: "dokončili úlohu" })),
          a.ask ? h("div", {}, h("b", { text: String(r.n_text || 0) }), h("span", { text: "napísali odpoveď" })) : null),
        answerBox(a.explain, a.ask ? "Správna odpoveď" : "Vysvetlenie"),
        confidenceResults(r, "Istota triedy")));
      return handle;
    }
    root.appendChild(f.el);
    if (mine) sent(f);
    else { f.btn.disabled = true; f.status.textContent = a.type === "animation" ? "Prejdi animáciu až do konca." : "Vyskúšaj si úlohu."; }
    f.btn.addEventListener("click", () => {
      const r = Object.assign({ completed: true }, result || {}, widget.stats ? { steps: widget.stats.steps } : {});
      const p = { result: r };
      if (answer && answer.value.trim()) p.text = answer.value.trim();
      doSubmit(io, f, p).then(lock).catch(() => {});
    });
    return handle;
  }

  // ------------------------------------------------------------ reflect
  function renderReflect(root, view, io) {
    const a = view.activity;
    root.appendChild(h("p", { class: "act-question", text: a.question }));
    const ta = h("textarea", { rows: "4", maxlength: "1000", placeholder: a.placeholder || "Napíš svoju odpoveď…" });
    const conf = a.confidence ? confidenceBlock(a.confidence_label || "Nakoľko dnešnej téme rozumieš?") : null;
    const mine = view.mine;
    const lock = () => { ta.disabled = true; if (conf) conf.disable(); };
    if (mine) { ta.value = mine.text || ""; if (conf) conf.set(mine.confidence); lock(); }
    if (view.revealed) {
      if (mine && mine.text) root.appendChild(h("div", {}, h("p", { class: "results-sub", style: "margin-top:0", text: "Tvoja odpoveď" }), ta));
      const r = view.results || {};
      root.appendChild(classResults(view,
        answerBox(a.explain, "Vzorová odpoveď"),
        confidenceResults(r, a.confidence_label || "Istota triedy"),
        !a.explain && !r.confidence_bins ? h("p", { class: "small muted", text: "Odpovede triedy si prečíta učiteľ, bez mien." }) : null));
      return {};
    }
    root.appendChild(ta);
    if (conf) root.appendChild(conf.el);
    const f = footer("Odoslať");
    root.appendChild(f.el);
    if (mine) sent(f);
    f.btn.addEventListener("click", () => {
      if (!ta.value.trim() && !(conf && conf.value() !== null)) { f.status.textContent = "Napíš aspoň krátku odpoveď."; return; }
      if (conf && conf.value() === null) { f.status.textContent = "Posuň posuvník."; return; }
      doSubmit(io, f, { text: ta.value.trim(), confidence: conf ? conf.value() : undefined }).then(lock).catch(() => {});
    });
    return {};
  }

  const RENDERERS = { poll: renderPoll, predict: renderPredict, order: renderOrder,
                      animation: renderWidgetActivity, handson: renderWidgetActivity, reflect: renderReflect };

  function render(root, view, io) {
    root.innerHTML = "";
    const fn = RENDERERS[view.activity.type];
    if (!fn) { root.appendChild(h("p", { text: "Neznámy typ aktivity." })); return {}; }
    return fn(root, view, io) || {};
  }

  global.Activity = { render, TYPE_LABELS, h };
  global.Widgets = WIDGETS;
})(window);
