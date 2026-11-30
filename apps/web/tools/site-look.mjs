// Снимки живого сайта без входа: экран входа гостя/клиента и вход сотрудника.  node tools/site-look.mjs https://адрес
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const base = (process.argv[2] ?? "").replace(/\/$/, "");
const out = fileURLToPath(new URL("../../../work/screens/site-live/", import.meta.url));
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
try {
  for (const [name, width, height] of [["phone", 390, 844], ["desk", 1440, 900]]) {
    const page = await (await browser.newContext({ viewport: { width, height }, locale: "ru-RU", deviceScaleFactor: 2 })).newPage();
    await page.goto(`${base}/login`, { waitUntil: "domcontentloaded" });
    await page.getByText(/Тестирование закрыто|Попробовать как гость/).first().waitFor({ timeout: 30_000 });
    await page.waitForTimeout(600);
    await page.screenshot({ path: path.join(out, `look-login-${name}.png`) });
    console.log(name, (await page.getByText("Тестирование закрыто").count()) ? "Тестирование закрыто" : "гости открыты");
    await page.goto(`${base}/admin`);
    await page.waitForTimeout(1200);
    await page.screenshot({ path: path.join(out, `look-admin-${name}.png`) });
  }
} finally {
  await browser.close();
}
