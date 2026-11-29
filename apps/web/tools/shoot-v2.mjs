// Снимки второго вида (docs/12-design-v2.md, раздел 3): каждый экран × тёмная и светлая × 390, 1440, 1920.
// Запуск из apps/web после `npm run build:mock`:
//   node tools/shoot-v2.mjs                 → work/screens/v2/{dark,light}/<экран>-<ширина>.png
//   node tools/shoot-v2.mjs home assistant  → только эти экраны
//   SHOOT_QUERY="home=b" node tools/shoot-v2.mjs home   → вариант раскладки
// Сервер просмотра на заглушке API поднимается и гасится этим же скриптом (порт базы lead + 8).
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const outBase = process.env.SHOOT_OUT ?? fileURLToPath(new URL("../../../work/screens/v2/", import.meta.url));
const port = Number(process.env.SHOOT_PORT ?? 8208);
const base = `http://127.0.0.1:${port}`;
const query = process.env.SHOOT_QUERY ? `&${process.env.SHOOT_QUERY}` : "";
const themes = (process.env.SHOOT_THEMES ?? "dark,light").split(",");
const widths = (process.env.SHOOT_WIDTHS ?? "390,1440,1920").split(",").map(Number);
const suffix = process.env.SHOOT_SUFFIX ?? "";

const SCREENS = [
  ["home", "/"],
  ["assistant", "/assistant"],
  ["payments", "/documents"],
  ["operations", "/statement"],
  ["analytics", "/analytics"],
  ["products", "/products"],
  ["products-credit", "/products?tab=credit"],
  ["capabilities", "/capabilities"],
];
const only = process.argv.slice(2);

const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "preview", "--mode", "mock", "--outDir", "dist-mock", "--port", String(port), "--strictPort"], {
  cwd: root,
  stdio: "ignore",
});

async function waitUp() {
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(base);
      if (r.ok) return;
    } catch {
      /* ещё поднимается */
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error("сервер просмотра не поднялся");
}

const browser = await (async () => {
  await waitUp();
  return chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
})();

try {
  for (const theme of themes) {
    const dir = path.join(outBase, theme);
    mkdirSync(dir, { recursive: true });
    for (const width of widths) {
      const mobile = width < 600;
      const context = await browser.newContext({
        viewport: { width, height: mobile ? 844 : width >= 1900 ? 1080 : 900 },
        isMobile: mobile,
        hasTouch: mobile,
        locale: "ru-RU",
        timezoneId: "Europe/Minsk",
        colorScheme: theme === "light" ? "light" : "dark",
      });
      const page = await context.newPage();
      await page.goto(`${base}/login?theme=${theme}${query}`);
      if (!only.length || only.includes("login")) {
        await page.waitForTimeout(400);
        await page.screenshot({ path: path.join(dir, `login${suffix}-${width}.png`) });
      }
      await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
      await page.waitForURL(/\/$/);
      for (const [name, url] of SCREENS) {
        if (only.length && !only.includes(name)) continue;
        // Переход внутри приложения: у заглушки API данные живут в памяти страницы, перезагрузка их сбросит.
        await page.evaluate((to) => {
          window.history.pushState({}, "", to);
          window.dispatchEvent(new PopStateEvent("popstate"));
        }, `${url}${query ? (url.includes("?") ? "&" : "?") + query.slice(1) : ""}`);
        await page.waitForTimeout(1000);
        await page.screenshot({ path: path.join(dir, `${name}${suffix}-${width}.png`) });
      }
      await context.close();
    }
  }
  console.log(`снимки: ${outBase}`);
} finally {
  await browser.close();
  server.kill();
}
