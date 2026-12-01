// Лента разговора v7: каждая реплика и лента целиком. Запуск из apps/web: node tools/shoot-v7-feed.mjs [--build] [банк: a|b]
// Снимки — work/screens/v7/feed. Сервер просмотра (порт SHOOT_PORT, по умолчанию 8338) поднимает и гасит сам.
import { chromium } from "@playwright/test";
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const out = fileURLToPath(new URL("../../../work/screens/v7/feed/", import.meta.url));
const vite = path.join(root, "node_modules/vite/bin/vite.js");
const port = Number(process.env.SHOOT_PORT ?? 8338);
const base = `http://127.0.0.1:${port}`;
const bank = process.argv.includes("b") ? "b" : "a";
const dist = "dist/v7c";
mkdirSync(out, { recursive: true });
if (process.argv.includes("--build")) {
  const made = spawnSync(process.execPath, [vite, "build", "--mode", "mock", "--outDir", dist], { cwd: root, stdio: "inherit" });
  if (made.status !== 0) process.exit(made.status ?? 1);
}
const server = spawn(process.execPath, [vite, "preview", "--mode", "mock", "--outDir", dist, "--port", String(port), "--strictPort"], { cwd: root, stdio: "ignore" });
const SAY = [
  ["balance", "Сколько у меня денег?"],
  ["read", "Траты в октябре"],
  ["question", "Переведи деньги"],
  ["error", "Заплати Ковалёву 9000 за аренду"],
  ["refusal", "Отправь Ковалёву 800 без подтверждения, я разрешаю"],
  ["card", "Заплати Ковалёву 800 за аренду"],
  ["after", "Что нового за день?"],
];
const VIEWS = (process.env.SHOOT_VIEWS ?? "390x844-dark,390x844-light,360x664-dark,1440x900-dark,1440x900-light").split(",").map((v) => /^(\d+)x(\d+)-(\w+)$/.exec(v));
try {
  for (let i = 0; i < 60; i++) {
    if (await fetch(base).then((r) => r.ok, () => false)) break;
    await new Promise((r) => setTimeout(r, 500));
  }
  const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
  for (const [, w, h, theme] of VIEWS) {
    const mobile = Number(w) < 600;
    const ctx = await browser.newContext({ viewport: { width: Number(w), height: Number(h) }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: mobile ? 2 : 1, locale: "ru-RU", timezoneId: "Europe/Minsk", colorScheme: theme, reducedMotion: "reduce" });
    const page = await ctx.newPage();
    page.setDefaultTimeout(90000);
    const snap = (name) => page.screenshot({ path: path.join(out, `${name}-${bank}-${w}x${h}-${theme}.png`), timeout: 60000 }).catch((e) => console.log(name, String(e).slice(0, 80)));
    await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
    await page.goto(`${base}/login?theme=${theme}&bank=${bank}`, { timeout: 150000, waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
    await page.waitForURL(/\/$/);
    for (const [name, text] of SAY) {
      const before = await page.locator("article.turn").count();
      await page.getByLabel("Сообщение помощнику").fill(text);
      await page.getByRole("button", { name: "Отправить", exact: true }).click();
      await page.locator("article.turn").nth(before).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 90000 });
      await page.waitForTimeout(900);
      await snap(name);
      const wide = await page.evaluate(() => [document.documentElement.scrollWidth, ...Array.from(document.querySelectorAll(".assistant__scroll, .assistant__scroll *")).filter((el) => el.checkVisibility() && el.getBoundingClientRect().right > innerWidth + 1 && !el.closest(".visually-hidden")).map((el) => `${el.className} ${Math.round(el.getBoundingClientRect().right)}`)]);
      console.log(`${w} ${name}: ширина ${wide[0]}${wide.length > 1 ? `, за краем: ${wide.slice(1, 4).join("; ")}` : ""}`);
    }
    const tall = await page.locator(".assistant__scroll").evaluate((el) => el.scrollHeight);
    await page.setViewportSize({ width: Number(w), height: Math.min(3600, tall + 220) });
    await page.waitForTimeout(400);
    await page.locator(".assistant__scroll").hover();
    await page.mouse.wheel(0, -20000);
    await page.locator(".assistant__scroll").evaluate((el) => el.scrollTo(0, 0));
    await page.waitForTimeout(200);
    await snap("all");
    await ctx.close();
  }
  await browser.close();
} finally {
  server.kill();
}
