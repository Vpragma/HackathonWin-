// Снимки «было» с сайта до выкладки нового вида помощника (запись 02.12 01:15, пункт 6). Один раз, руками:
//   node tools/shoot-before.mjs
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const SITE = "https://pomoshnik-production.up.railway.app";
const OUT = path.resolve(fileURLToPath(new URL(".", import.meta.url)), "../../../work/screens/tz-app/v2");
mkdirSync(OUT, { recursive: true });
const browser = await chromium.launch({ channel: "msedge" });
const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
const shot = (name) => page.screenshot({ path: path.join(OUT, name) });
async function say(text) {
  await page.getByLabel("Сообщение помощнику").fill(text);
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.waitForFunction(() => !document.body.innerText.includes("Думаю…"), null, { timeout: 40_000 });
}
await page.goto(`${SITE}/tz`);
await page.getByRole("button", { name: /Васин/ }).first().click();
await page.getByRole("navigation", { name: "Разделы" }).waitFor();
await page.waitForTimeout(1500);
await shot("before-01-home.png");
await page.getByRole("button", { name: "Чат с помощником" }).click();
await shot("before-02-assistant-empty.png");
await say("Сколько у меня денег?");
await shot("before-03-money.png");
await say("Найди платежи Бете");
await shot("before-04-found.png");
await say("Повтори последний платёж Бете");
await shot("before-05-draft.png");
await page.getByRole("button", { name: "Почему ты так решил?" }).last().click();
await page.waitForFunction(() => !document.body.innerText.includes("Думаю…"), null, { timeout: 40_000 });
await shot("before-06-why.png");
await say("нет");
await page.setViewportSize({ width: 1440, height: 900 });
await page.goto(`${SITE}/tz`);
await page.waitForTimeout(1500);
await shot("before-08-desktop.png");
await browser.close();
console.log("ok");
