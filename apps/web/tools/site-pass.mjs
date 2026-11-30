// Живой проход по сайту в браузере, как посетитель (docs/21, раздел 1.5): гость → разговор → платёж → подпись → след.
//   node tools/site-pass.mjs https://адрес            → телефон и компьютер, снимки в work/screens/site-live/
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const base = (process.argv[2] ?? "").replace(/\/$/, "");
if (!base) throw new Error("нужен адрес сайта");
const out = fileURLToPath(new URL("../../../work/screens/site-live/", import.meta.url));
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
let failed = 0;
const ok = (good, title, note = "") => {
  failed += good ? 0 : 1;
  console.log(`  ${good ? "ок " : "НЕТ"}  ${title}${note ? `: ${note}` : ""}`);
};
try {
  for (const [name, width, height] of [["phone", 390, 844], ["desk", 1440, 900]]) {
    console.log(name);
    const ctx = await browser.newContext({ viewport: { width, height }, locale: "ru-RU", hasTouch: name === "phone", isMobile: name === "phone", deviceScaleFactor: 2 });
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("response", (r) => r.status() >= 400 && errors.push(`${r.status()} ${r.url().replace(base, "")}`));
    page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
    const shot = (n) => page.screenshot({ path: path.join(out, `${n}-${name}.png`) });
    const started = Date.now();
    await page.goto(base, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: "Попробовать как гость" }).waitFor({ timeout: 30_000 });
    ok(true, "экран входа", `${Date.now() - started} мс`);
    await shot("1-login");
    await page.getByRole("button", { name: "Попробовать как гость" }).click();
    const input = page.getByLabel("Сообщение помощнику").last();
    await input.waitFor({ timeout: 30_000 });
    await page.waitForTimeout(1500);
    await shot("2-home");
    const line = page.getByText("Учебный банк. Деньги и люди вымышлены.").first();
    ok(await line.isVisible(), "строка «учебный банк» в шапке");
    await input.fill("сколько денег на счёте");
    await input.press("Enter");
    await page.getByText(/4\s?870,40/).first().waitFor({ timeout: 40_000 });
    ok(true, "остаток в ответе");
    await page.waitForTimeout(2500);
    await shot("3-balance");
    const again = page.getByLabel("Сообщение помощнику").last();
    await again.fill("заплати Ковалёву 800 за аренду");
    await again.press("Enter");
    const card = page.locator(".sign-card").last();
    await card.waitFor({ timeout: 40_000 });
    ok(true, "карточка подписи");
    await page.waitForTimeout(1200);
    await shot("4-card");
    await card.getByRole("button", { name: "Подписать платёж" }).click();
    const code = page.locator(".phone__code").last();
    await code.waitFor({ timeout: 30_000 });
    await shot("5-code");
    const digits = ((await code.textContent()) ?? "").replace(/\D/g, "");
    ok(/^\d{6}$/.test(digits), "код в окне «телефон»");
    await card.getByLabel("Код из SMS").fill(digits);
    await card.getByRole("button", { name: "Подписать платёж" }).click();
    await page.getByText(/Исполнен|исполнен|Платёж ушёл|Принят банком/).first().waitFor({ timeout: 40_000 });
    ok(true, "документ ушёл в банк");
    await page.waitForTimeout(3000);
    await shot("6-done");
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    ok(wide <= 0, "страница не шире экрана", String(wide));
    await page.reload();
    await page.getByLabel("Сообщение помощнику").last().waitFor({ timeout: 30_000 });
    ok(true, "после обновления страницы гость на месте");
    ok(errors.length === 0, "ошибок в консоли нет", errors.slice(0, 2).join(" | "));
    await ctx.close();
  }
} catch (e) {
  failed += 1;
  console.log("  НЕТ ", String(e).split("\n")[0]);
} finally {
  await browser.close();
}
console.log(failed ? "PASS=FAIL" : "PASS=OK");
process.exitCode = failed ? 1 : 0;
