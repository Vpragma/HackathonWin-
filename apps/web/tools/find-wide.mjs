// Отладка вёрстки: какие элементы выходят за правый край окна на узком экране (пункт 7.10).
//   node tools/find-wide.mjs 390 / /statement
// Сервер просмотра заглушки поднимается и гасится этим же скриптом (порт базы lead + 9).
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const port = 8209;
const base = `http://127.0.0.1:${port}`;
const [width = "390", ...routes] = process.argv.slice(2);
const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "preview", "--mode", "mock", "--outDir", "dist-mock", "--port", String(port), "--strictPort"], { cwd: root, stdio: "ignore" });

async function waitUp() {
  for (let i = 0; i < 60; i++) {
    try {
      if ((await fetch(base)).ok) return;
    } catch {
      /* поднимается */
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error("сервер не поднялся");
}

try {
  await waitUp();
  const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
  const page = await browser.newPage({ viewport: { width: Number(width), height: 844 } });
  await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
  await page.goto(`${base}/login`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.waitForURL(/\/$/);
  for (const route of routes.length ? routes : ["/"]) {
    await page.evaluate((to) => {
      window.history.pushState({}, "", to);
      window.dispatchEvent(new PopStateEvent("popstate"));
    }, route);
    await page.waitForTimeout(800);
    const wide = await page.evaluate(() => {
      const vw = window.innerWidth;
      const out = [];
      for (const el of document.querySelectorAll(".app__main *")) {
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.right > vw + 1) {
          const cls = typeof el.className === "string" ? el.className : "";
          out.push(`${el.tagName.toLowerCase()}.${cls.split(" ").join(".")}${el.getAttribute("aria-label") ? "[" + el.getAttribute("aria-label") + "]" : ""} right=${Math.round(r.right)} w=${Math.round(r.width)} text=${(el.textContent || "").slice(0, 60)}`);
        }
      }
      return out.slice(0, 25);
    });
    console.log(`== ${route} @ ${width}`);
    for (const line of wide) console.log("  ", line);
  }
  await browser.close();
} finally {
  server.kill();
}
