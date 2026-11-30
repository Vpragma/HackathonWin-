// Снимки сайта по ссылке (docs/21, часть 1) на заглушке: вход гостем, клиентом, сотрудником и шапка гостя.
// Запуск из apps/web после `npm run build:mock`:  node tools/shoot-site.mjs  → work/screens/site/{dark,light}/…
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const outBase = process.env.SHOOT_OUT ?? fileURLToPath(new URL("../../../work/screens/site/", import.meta.url));
const port = Number(process.env.SHOOT_PORT ?? 8208);
const base = `http://127.0.0.1:${port}`;
const themes = ["dark", "light"];
const widths = [390, 1440];

const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "preview", "--mode", "mock", "--outDir", "dist-mock", "--port", String(port), "--strictPort"], { cwd: root, stdio: "ignore" });
for (let i = 0; i < 60; i++) {
  try {
    if ((await fetch(base)).ok) break;
  } catch {
    await new Promise((r) => setTimeout(r, 250));
  }
}
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
try {
  for (const theme of themes) {
    for (const width of widths) {
      const ctx = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 900 }, colorScheme: theme, deviceScaleFactor: 2, locale: "ru-RU" });
      const page = await ctx.newPage();
      const dir = path.join(outBase, theme);
      mkdirSync(dir, { recursive: true });
      const shot = (name) => page.screenshot({ path: path.join(dir, `${name}-${width}.png`) });
      await page.addInitScript((value) => localStorage.setItem("veza.theme", value), theme);
      await page.goto(`${base}/login?site=1`);
      await page.getByRole("button", { name: "Попробовать как гость" }).waitFor();
      await shot("login");
      await page.getByRole("button", { name: "Войти клиентом банка" }).click();
      await shot("login-client");
      await page.getByRole("button", { name: "Другой вход" }).click();
      await page.getByRole("button", { name: "Попробовать как гость" }).click();
      await page.getByText("Учебный банк. Деньги и люди вымышлены.").first().waitFor();
      await page.waitForTimeout(600);
      await shot("guest-home");
      await page.goto(`${base}/admin`);
      await page.waitForTimeout(500);
      const staff = page.getByRole("button", { name: /Войти/ }).first();
      if (await staff.count()) await staff.click();
      await page.waitForTimeout(300);
      await shot("staff");
      await ctx.close();
    }
  }
} finally {
  await browser.close();
  server.kill();
}
console.log("снимки:", outBase);
