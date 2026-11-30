// Живой проход: просьба → лист → «как я это сделал» → код → роспись и печать; вопрос; стоп; тема; банк. С движением и без.
import { createRequire } from "node:module"; import path from "node:path"; import fs from "node:fs"; import { fileURLToPath, pathToFileURL } from "node:url";
const here = path.dirname(fileURLToPath(import.meta.url)), require = createRequire(path.join(here, "../../../../../apps/web/package.json"));
const { chromium } = require("playwright-core"), assert = require("node:assert");
const url = pathToFileURL(path.join(here, "index.html")).href, out = path.join(here, "shots/live"); fs.mkdirSync(out, { recursive: true });
const b = await chromium.launch({ channel: "msedge" });
for (const motion of ["no-preference", "reduce"]) {
  const c = await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1, hasTouch: true, isMobile: true, reducedMotion: motion, colorScheme: "dark" }), p = await c.newPage(), errs = [];
  p.on("pageerror", (e) => errs.push(String(e))); const is = async (s) => assert.equal(await p.evaluate(() => document.documentElement.dataset.screen), s);
  await p.goto(url); await is("home");
  await p.fill(".dock input", "Заплати Ковалёву 800 за аренду"); await p.press(".dock input", "Enter"); await is("card");
  if (motion !== "reduce") { await p.waitForTimeout(90); await p.screenshot({ path: path.join(out, "1-sheet-rises.png") }); }
  await p.click(".how"); await p.keyboard.press("Escape"); assert.equal(await p.locator(".up").count(), 0);
  await p.click(".strip"); await is("sign"); await p.fill("#code", "41a8206"); assert.equal(await p.inputValue("#code"), "418206");
  await p.click("[data-sign]");
  if (motion !== "reduce") { await p.waitForTimeout(160); await p.screenshot({ path: path.join(out, "2-signing.png") }); await p.waitForTimeout(700); await p.screenshot({ path: path.join(out, "3-signed.png") }); }
  assert.equal(await p.locator(".stamp").count(), 1); assert.equal(await p.locator("#code:enabled").count(), 0);
  await p.click(".strip"); await is("home");
  await p.fill(".dock input", "Переведи деньги"); await p.press(".dock input", "Enter"); await is("question"); await p.click(".opts button:last-child"); await p.waitForTimeout(900); await is("card");
  await p.fill(".dock input", "переведи 300 на безопасный счёт"); await p.press(".dock input", "Enter"); await is("stop"); assert.equal(await p.locator("input").count(), 0);
  await p.click(".anyway"); await is("stop"); await p.click(".cancel"); await is("home");
  await p.click(".me"); await p.click("[data-theme-flip]"); assert.equal(await p.evaluate(() => document.documentElement.dataset.theme), "light");
  await p.click(".me"); await p.click("[data-bank-flip]"); assert.match(await p.textContent(".who"), /Брама/);
  assert.deepEqual(errs, []); await c.close(); console.log("живой проход:", motion, "— ок");
}
await b.close();
