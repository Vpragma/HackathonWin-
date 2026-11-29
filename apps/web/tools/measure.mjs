// Отладка вёрстки: открыть экран на заглушке и напечатать ширины элементов (кто распирает страницу).
// Запуск из apps/web после `npm run build:mock`: node tools/measure.mjs / 390 ".assistant__start,.hello__title"
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const port = 8209;
const base = `http://127.0.0.1:${port}`;
const [url = "/", width = "390", selectors = ".assistant__start"] = process.argv.slice(2);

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
  throw new Error("сервер не поднялся");
}

try {
  await waitUp();
  const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
  const w = Number(width);
  const context = await browser.newContext({ viewport: { width: w, height: w < 600 ? 844 : 900 }, isMobile: w < 600, hasTouch: w < 600, locale: "ru-RU" });
  const page = await context.newPage();
  await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
  await page.goto(`${base}/login?theme=dark`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.waitForURL(/\/$/);
  if (url !== "/") {
    await page.evaluate((to) => {
      window.history.pushState({}, "", to);
      window.dispatchEvent(new PopStateEvent("popstate"));
    }, url);
  }
  await page.waitForTimeout(1000);
  const out = await page.evaluate((sel) => {
    const rows = [];
    for (const s of sel.split(",")) {
      for (const el of Array.from(document.querySelectorAll(s)).slice(0, 3)) {
        const r = el.getBoundingClientRect();
        const cs = getComputedStyle(el);
        rows.push(`${s}: x=${Math.round(r.x)} w=${Math.round(r.width)} display=${cs.display} fill=${cs.fill} stroke=${cs.stroke} color=${cs.color} arc=${cs.getPropertyValue("--arc")}`);
      }
    }
    // кто шире окна
    const wide = [];
    for (const el of Array.from(document.querySelectorAll("body *"))) {
      const r = el.getBoundingClientRect();
      if (r.right > window.innerWidth + 1 && r.width > 0) wide.push(`${el.tagName.toLowerCase()}.${String(el.className).split(" ").join(".")} w=${Math.round(r.width)} right=${Math.round(r.right)}`);
    }
    return [...rows, "--- шире окна:", ...wide.slice(0, 25)];
  }, selectors);
  console.log(out.join("\n"));
  await browser.close();
} finally {
  server.kill();
}
