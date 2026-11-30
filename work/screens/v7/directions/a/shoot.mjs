// Съёмка и проверки направления А. Запуск из apps/web: node ../../work/screens/v7/directions/a/shoot.mjs [маска] [--check]
import { createRequire } from "node:module";
import path from "node:path";
import fs from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.join(here, "../../../../../apps/web/package.json"));
const { chromium } = require("playwright-core");
const page0 = pathToFileURL(path.join(here, "index.html")).href;
const out = path.join(here, "shots");
fs.mkdirSync(out, { recursive: true });
const mask = process.argv.slice(2).find((a) => !a.startsWith("--")) || "";

const PHONE = { width: 390, height: 844 }, DESKV = { width: 1440, height: 900 }, TG = { width: 390, height: 664 };
const KB = 300; // клавиатура: окно страницы 844-300 = 544
const shots = [];
for (const theme of ["dark", "light"]) {
  for (const s of ["home", "card", "question", "sign", "stop", "bank"]) {
    shots.push({ n: `${s}-phone-${theme}`, s, theme, vp: PHONE });
    shots.push({ n: `${s}-desktop-${theme}`, s, theme, vp: DESKV });
  }
  shots.push({ n: `sign-keyboard-phone-${theme}`, s: "sign", theme, vp: { width: 390, height: 844 - KB }, kb: true, q: "&code=418206" });
  shots.push({ n: `signed-phone-${theme}`, s: "sign", theme, vp: PHONE, q: "&signed=1" });
  shots.push({ n: `signed-desktop-${theme}`, s: "sign", theme, vp: DESKV, q: "&signed=1" });
  shots.push({ n: `how-phone-${theme}`, s: "card", theme, vp: PHONE, click: ".how" });
  for (const s of ["home", "card"]) shots.push({ n: `${s}-b-phone-${theme}`, s, theme, vp: PHONE, q: "&bank=brama" });
  for (const s of ["home", "card", "question", "sign", "stop", "bank"]) shots.push({ n: `tg/${s}-664-${theme}`, s, theme, vp: TG, x1: true });
  for (const w of [360, 430]) for (const s of ["home", "card", "bank", "stop"]) shots.push({ n: `tg/${s}-w${w}-${theme}`, s, theme, vp: { width: w, height: w === 360 ? 740 : 932 }, x1: true });
}

/* Нарисованная клавиатура — только на снимке: отдельная картинка под окном страницы. */
const keyboard = (theme) => {
  const d = theme === "dark", bg = d ? "#1B1E24" : "#CFD3DA", key = d ? "#3A3F49" : "#FFFFFF", tx = d ? "#fff" : "#10151C";
  const k = (t, s) => `<div style="background:${t ? key : "transparent"};border-radius:7px;display:grid;place-items:center;font:400 25px 'Segoe UI';height:46px">${t || ""}</div>`;
  return `<body style="margin:0;background:${bg};color:${tx};height:${KB}px;box-sizing:border-box;padding:0 6px;font-family:'Segoe UI'"><div style="height:50px;display:grid;place-items:center;font-size:15px;opacity:.85">Из сообщений: 418 206</div><div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px">${"123456789".split("").map((t) => k(t)).join("")}${k("")}${k("0")}${k("⌫")}</div></body>`;
};

/* Проверки в странице. */
function audit() {
  const bad = [], W = innerWidth, H = innerHeight, seen = (e) => { const s = getComputedStyle(e), r = e.getBoundingClientRect(); return s.visibility !== "hidden" && s.display !== "none" && r.width > 0 && r.height > 0 && +s.opacity > 0; };
  if (document.documentElement.scrollWidth > W) bad.push("горизонтальная прокрутка " + document.documentElement.scrollWidth);
  const rgb = (c) => { const m = c.match(/[\d.]+/g).map(Number); if (/^color\(srgb/.test(c)) return [m[0] * 255, m[1] * 255, m[2] * 255, m[3] ?? 1]; return [m[0], m[1], m[2], m[3] ?? 1]; };
  const lum = ([r, g, b]) => [r, g, b].map((v) => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((a, v, i) => a + v * [.2126, .7152, .0722][i], 0);
  const bgOf = (e) => { for (let n = e; n; n = n.parentElement) { const c = rgb(getComputedStyle(n).backgroundColor); if (c[3] > .5) return c; } return [255, 255, 255]; };
  let words = 0; const sizes = {}; let minC = 99, minCw = "";
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t; (t = w.nextNode());) {
    const e = t.parentElement, txt = t.nodeValue.trim(); if (!txt || !seen(e) || e.closest("script,style,svg")) continue;
    const g = document.createRange(); g.selectNodeContents(t); const r = g.getBoundingClientRect(); if (!r.width || r.bottom < 0 || r.top > H) continue;
    const st = getComputedStyle(e), fs = parseFloat(st.fontSize); words += e.closest('.big') ? (e.className === 'r' ? 1 : 0) : txt.replace(/ /g, '').split(/\s+/).filter((x) => /[\p{L}\d]/u.test(x)).length; sizes[fs] = 1;
    if (r.right > W + .5 && !e.closest(".flag") || r.left < -.5) bad.push(`за краем: «${txt}»`);
    if (r.bottom > H + 1 && r.top < H) bad.push(`срезано низом: «${txt}»`);
    if (e.scrollWidth > e.clientWidth + 1 && st.display !== "inline" && getComputedStyle(e).overflow !== "visible") bad.push(`обрезано: «${txt}»`);
    for (let n = e.parentElement; n && n !== document.body; n = n.parentElement) if (getComputedStyle(n).overflow === "hidden") { const q = n.getBoundingClientRect(); if (r.right > q.right + 1 || r.bottom > q.bottom + 3) bad.push(`обрезано: «${txt}»`); }
    const hit = document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2);
    if (hit && !document.querySelector(".up") && !hit.contains(e) && !e.contains(hit) && !hit.closest("svg,.slots,label")) bad.push(`перекрыто: «${txt}» — ${hit.className}`);
    let op = 1; for (let n = e; n; n = n.parentElement) op *= +getComputedStyle(n).opacity;
    const b = bgOf(e), f = rgb(st.color).map((v, i) => i < 3 ? v * op + b[i] * (1 - op) : v), L = [lum(f), lum(b)].sort((a, c) => c - a), c = (L[0] + .05) / (L[1] + .05);
    const need = fs >= 24 || fs >= 18.66 && +st.fontWeight >= 600 ? 3 : 4.5;
    if (c < need) bad.push(`контраст ${c.toFixed(2)}: «${txt}»`); if (c < minC) { minC = c; minCw = txt; }
  }
  const taps = [...document.querySelectorAll("button,a,input")].filter((e) => seen(e) && e.getBoundingClientRect().top < H);
  for (const e of taps) { const r = e.getBoundingClientRect(); if (e.matches("input") && e.closest("label")) continue; if (e.matches(".veil")) continue; if (r.width < 44 || r.height < 43.5) bad.push(`касание ${r.width | 0}×${r.height | 0}: «${(e.textContent || e.ariaLabel).trim().slice(0, 24)}»`); }
  const main = [...document.querySelectorAll(".strip,.cancel")].filter(seen); if (main.length > 1) bad.push("главных кнопок " + main.length);
  let mid = ""; if (main[0]) { const r = main[0].getBoundingClientRect(); mid = Math.round((r.top + r.height / 2) / H * 100) + " %"; if (r.bottom > H) bad.push("главная кнопка за низом окна на " + Math.round(r.bottom - H)); if (r.height < 52) bad.push("главная ниже 52"); }
  if (document.documentElement.dataset.screen !== "stop") for (const e of document.querySelectorAll("*")) for (const p of ["color", "backgroundColor"]) { const [r, g, b, a] = rgb(getComputedStyle(e)[p]); if (a > .5 && r > 150 && g < 60 && b < 60) bad.push("красное вне «стоп»: " + e.className); }
  const ink = [...document.querySelectorAll(".strip,.flag")].filter(seen).length;
  return { bad: [...new Set(bad)], words, taps: taps.length, sizes: Object.keys(sizes).map(Number).sort((a, b) => a - b), minC: +minC.toFixed(2), minCw, mid, ink, scroll: document.documentElement.scrollHeight - H };
}

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
const report = [];
for (const s of shots) {
  if (mask && !new RegExp(mask).test(s.n)) continue;
  const phone = s.vp.width < 900;
  const ctx = await browser.newContext({ viewport: s.vp, deviceScaleFactor: phone && !s.x1 ? 2 : 1, hasTouch: phone, isMobile: phone, reducedMotion: "reduce", locale: "ru-RU" });
  const p = await ctx.newPage();
  const errs = []; p.on("pageerror", (e) => errs.push(String(e)));
  await p.goto(`${page0}?still=1&screen=${s.s}&theme=${s.theme}${s.q || ""}`);
  await p.evaluate(() => document.fonts.ready);
  if (s.click) { await p.click(s.click); await p.waitForTimeout(50); }
  const a = await p.evaluate(audit); a.bad.push(...errs);
  const file = path.join(out, s.n + ".png"); fs.mkdirSync(path.dirname(file), { recursive: true });
  if (s.kb) {
    const shot = await p.screenshot(), k = await ctx.newPage();
    await k.setViewportSize({ width: 390, height: 844 });
    await k.setContent(`<meta name="viewport" content="width=390"><body style="margin:0"><img style="display:block;width:390px;height:${844 - KB}px" src="data:image/png;base64,${shot.toString("base64")}"><iframe style="border:0;display:block;width:390px;height:${KB}px" srcdoc="<meta charset='utf-8'>${keyboard(s.theme).replace(/"/g, "&quot;")}"></iframe></body>`);
    await k.waitForTimeout(150); await k.screenshot({ path: file });
  } else await p.screenshot({ path: file });
  await ctx.close();
  report.push(`${s.n.padEnd(30)} слов ${String(a.words).padStart(2)}  нажать ${String(a.taps).padStart(2)}  чернил ${a.ink}  кнопка ${a.mid || "—"}  контраст от ${a.minC} («${a.minCw.slice(0, 18)}»)  кегли ${a.sizes.join("/")}${a.scroll > 0 ? `  листать ${a.scroll}` : ""}${a.bad.length ? "\n    ПЛОХО: " + a.bad.join("; ") : ""}`);
}
await browser.close();
console.log(report.join("\n"));
console.log(`снимков ${report.length}, с замечаниями ${report.filter((r) => r.includes("ПЛОХО")).length}`);
if (!mask) fs.writeFileSync(path.join(here, "check.txt"), report.join("\n") + "\n");
