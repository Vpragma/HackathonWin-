// «Ничего не сливается, не обрезано и не перекрыто» — быстрый прогон на заглушке API без остальных сервисов.
//   node tools/legible.mjs                       → все экраны, обе темы, 390 и 1440
//   node tools/legible.mjs light 1440 обзор      → тема, ширина, экран (по части имени)
// Те же проверки в наборе: e2e/mock/legible.spec.ts. Перед запуском: npm run build:mock.
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { clipped, eachWindow, login, lowContrast, openScreen, SCREENS } from "../e2e/lib/legible.ts";

const root = fileURLToPath(new URL("..", import.meta.url));
const port = Number(process.env.SHOOT_PORT ?? 8209);
const base = `http://127.0.0.1:${port}`;
const args = process.argv.slice(2);
const themes = args.some((a) => ["dark", "light"].includes(a)) ? args.filter((a) => ["dark", "light"].includes(a)) : ["light", "dark"];
const widths = args.some((a) => /^\d+$/.test(a)) ? args.filter((a) => /^\d+$/.test(a)).map(Number) : [390, 1440];
const names = args.filter((a) => !["dark", "light"].includes(a) && !/^\d+$/.test(a));

const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "preview", "--mode", "mock", "--outDir", "dist-mock", "--port", String(port), "--strictPort"], { cwd: root, stdio: "ignore" });
for (let i = 0; i < 60; i++) {
  try {
    if ((await fetch(base)).ok) break;
  } catch {
    await new Promise((r) => setTimeout(r, 400));
  }
}
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
let total = 0;
try {
  for (const theme of themes) {
    for (const width of widths) {
      const mobile = width < 600;
      const context = await browser.newContext({ viewport: { width, height: mobile ? 844 : 900 }, isMobile: mobile, hasTouch: mobile, locale: "ru-RU", timezoneId: "Europe/Minsk" });
      const page = await context.newPage();
      await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
      await page.goto(`${base}/login?theme=${theme}`);
      await page.waitForTimeout(400);
      const first = { name: "вход", list: [...(await lowContrast(page)), ...(await clipped(page))] };
      await login(page, theme, base);
      const found = names.length ? [] : [first];
      for (const s of SCREENS) {
        if (names.length && !names.some((n) => s.name.includes(n))) continue;
        try {
          if (!(await openScreen(page, s))) continue;
          const list = [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))];
          found.push({ name: s.name, list });
        } catch (e) {
          found.push({ name: s.name, list: [`не открылся: ${String(e).slice(0, 160)}`] });
        }
      }
      for (const { name, list } of found) {
        total += list.length;
        console.log(`\n== ${theme} ${width} · ${name}: ${list.length ? list.length : "чисто"}`);
        for (const x of list) console.log(`   ${x}`);
      }
      await context.close();
    }
  }
} finally {
  await browser.close();
  server.kill();
}
console.log(`\nLEGIBLE=${total ? "FAIL" : "OK"} замечаний ${total}`);
process.exit(total ? 1 : 0);
