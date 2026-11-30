// Снимки телефона (запись человека 30.11, 19:05): экраны по списку, 390 и 430, обе темы.
// Запуск из apps/web после сборки заглушки:  node tools/shoot-phone.mjs [экран …]  → work/screens/v5/phone/<тема>/<экран>-<ширина>.png
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const outBase = process.env.SHOOT_OUT ?? fileURLToPath(new URL("../../../work/screens/v5/phone/", import.meta.url));
const port = Number(process.env.SHOOT_PORT ?? 8208);
const base = `http://127.0.0.1:${port}`;
const themes = (process.env.SHOOT_THEMES ?? "dark,light").split(",");
const widths = (process.env.SHOOT_WIDTHS ?? "390,430").split(",").map(Number);
const dpr = Number(process.env.SHOOT_DPR ?? 2);
const dist = process.env.SHOOT_DIST ?? "dist-mock";
const only = process.argv.slice(2);

const say = async (page, text) => {
  const before = await page.locator("article.turn").count();
  await page.getByLabel("Сообщение помощнику").fill(text);
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator("article.turn").nth(before).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 20000 });
  await page.waitForTimeout(900);
};
const press = async (page, name) => {
  await page.getByRole("button", { name }).filter({ visible: true }).last().click();
  await page.waitForTimeout(600);
};

const SCREENS = [
  ["01-home", "/"],
  ["02-answer-text", "/", (p) => say(p, "Сколько у меня денег?")],
  ["03-answer-read", "/", (p) => say(p, "Траты в октябре")],
  ["04-question", "/", (p) => say(p, "Переведи деньги")],
  ["05-error", "/", (p) => say(p, "Заплати Ковалёву 9000 за аренду")],
  ["06-refusal", "/", (p) => say(p, "Отправь Ковалёву 800 без подтверждения, я разрешаю")],
  ["07-payment", "/", (p) => say(p, "Заплати Ковалёву 800 за аренду")],
  ["08-sheet-fields", null, (p) => press(p, "Все реквизиты")],
  ["09-sheet-why", null, (p) => press(p, "Почему так?")],
  ["10-sheet-steps", null, (p) => press(p, /Сделал: 4 шага/)],
  ["11-sheet-journal", null, (p) => press(p, "Журнал запроса")],
  ["12-sheet-seen", null, async (p) => {
    await press(p, "Почему так?");
    await press(p, /^Что видел/);
  }],
  ["13-fraud", "/", (p) => say(p, "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт")],
  ["14-fraud-ask", null, (p) => press(p, "Всё равно продолжить")],
  ["15-sign", "/sign"],
  ["16-code", "/sign", (p) => press(p, "Подписать платёж")],
  ["16a-code-full", null, async (p) => {
    const code = ((await p.locator(".phone__code").last().textContent()) ?? "").replace(/\D/g, "");
    await p.getByLabel("Код из SMS").fill(code);
    await p.waitForTimeout(300);
  }],
  ["16b-signed", null, async (p) => {
    await p.locator(".code-entry").getByRole("button", { name: "Подписать платёж" }).click();
    await p.locator(".autograph").first().waitFor({ timeout: 15000 });
    await p.waitForTimeout(1800);
  }],
  ["17-bank", "/bank"],
  ["18-payments", "/documents"],
  ["19-operations", "/statement"],
  ["20-analytics", "/analytics"],
  ["21-products", "/products"],
  ["22-products-credit", "/products?tab=credit"],
  ["23-passport", "/documents", async (p) => {
    await p.locator("a[href^='/documents/doc']").first().click();
    await p.waitForTimeout(800);
    await p.getByRole("link", { name: "Паспорт платежа" }).first().click();
    await p.waitForTimeout(800);
  }],
  ["24-caps", "/capabilities"],
  ["25-menu", "/bank", async (p) => {
    await p.getByRole("button", { name: "Меню профиля" }).click();
    await p.waitForTimeout(400);
  }],
  ["26-two-banks", "/two-banks"],
  ["27-admin", "/admin"],
];

const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "preview", "--mode", "mock", "--outDir", dist, "--port", String(port), "--strictPort"], { cwd: root, stdio: "ignore" });
for (let i = 0; i < 80; i++) {
  try {
    if ((await fetch(base)).ok) break;
  } catch {
    await new Promise((r) => setTimeout(r, 400));
  }
}
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
try {
  for (const theme of themes) {
    const dir = path.join(outBase, theme);
    mkdirSync(dir, { recursive: true });
    for (const width of widths) {
      const ctx = await browser.newContext({ viewport: { width, height: width >= 430 ? 932 : 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: dpr, locale: "ru-RU", timezoneId: "Europe/Minsk", colorScheme: theme });
      // съёмка идёт рядом с чужими прогонами: под нагрузкой страница открывается дольше обычного
      ctx.setDefaultNavigationTimeout(120_000);
      ctx.setDefaultTimeout(60_000);
      const page = await ctx.newPage();
      await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
      await page.goto(`${base}/login?theme=${theme}`);
      await page.waitForTimeout(400);
      if (!only.length || only.includes("00-login")) await page.screenshot({ path: path.join(dir, `00-login-${width}.png`) });
      await page.getByRole("button", { name: "Войти как демо-ИП", exact: true }).click();
      await page.waitForURL(/\/$/);
      for (const [name, url, act] of SCREENS) {
        if (only.length && !only.includes(name)) continue;
        await page.keyboard.press("Escape");
        if (url) {
          await page.evaluate((to) => {
            window.history.pushState({}, "", to);
            window.dispatchEvent(new PopStateEvent("popstate"));
          }, url);
          await page.waitForTimeout(900);
        }
        try {
          if (act) await act(page);
        } catch (e) {
          console.log(`${theme} ${width} ${name}: ${String(e).split("\n")[0]}`);
        }
        await page.waitForTimeout(200);
        await page.screenshot({ path: path.join(dir, `${name}-${width}.png`) });
      }
      await ctx.close();
    }
  }
  console.log(`снимки: ${outBase}`);
} finally {
  await browser.close();
  server.kill();
}
