// Осмотр образцов глазами (docs/11-design-reset.md, раздел 3): снимки публичных страниц продуктов.
// Только смотрим: ничего не отправляем и не скачиваем, чужие картинки и знаки в проект не берём.
// Запуск из apps/web:  node tools/shoot-refs.mjs   → work/screens/refs/*.png (в git не идут)
import { chromium } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import path from "node:path";

const out = fileURLToPath(new URL("../../../work/screens/refs/", import.meta.url));
mkdirSync(out, { recursive: true });

const PAGES = [
  ["mercury", "https://mercury.com/"],
  ["mercury-demo", "https://demo.mercury.com/dashboard"],
  ["mercury-demo-tx", "https://demo.mercury.com/transactions"],
  ["mercury-demo-insights", "https://demo.mercury.com/insights"],
  ["revolut-business", "https://www.revolut.com/business/"],
  ["wise-business", "https://wise.com/gb/business/"],
  ["qonto", "https://qonto.com/en"],
  ["monzo-business", "https://monzo.com/business-banking"],
  ["ramp", "https://ramp.com/"],
  ["brex", "https://www.brex.com/"],
  ["stripe", "https://stripe.com/payments"],
  ["copilot-money", "https://copilot.money/"],
  ["monarch", "https://www.monarchmoney.com/"],
  ["linear", "https://linear.app/"],
  ["vercel", "https://vercel.com/"],
  ["raycast", "https://www.raycast.com/"],
  ["perplexity", "https://www.perplexity.ai/"],
  ["sber-by", "https://www.sber-bank.by/business"],
  ["alfa-by", "https://www.alfabank.by/business/"],
  ["prior-by", "https://www.priorbank.by/business"],
];

const only = process.argv.slice(2);
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "en-GB" });
for (const [name, url] of PAGES) {
  if (only.length && !only.includes(name)) continue;
  const page = await context.newPage();
  try {
    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 20_000 });
    await page.waitForTimeout(2500);
    await page.screenshot({ path: path.join(out, `${name}-1.png`) });
    // второй и третий экраны: там обычно показан сам продукт
    for (const n of [2, 3]) {
      await page.mouse.wheel(0, 900);
      await page.waitForTimeout(900);
      await page.screenshot({ path: path.join(out, `${name}-${n}.png`) });
    }
    console.log(`ok ${name}`);
  } catch (err) {
    console.log(`skip ${name}: ${String(err).split("\n")[0].slice(0, 120)}`);
  } finally {
    await page.close();
  }
}
await browser.close();
