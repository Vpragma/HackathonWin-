// Снимки пульта банка (docs/20, часть 1): каждый раздел × две темы × телефон и компьютер, на заглушке API.
// Запуск из apps/web после `npm run build:mock`:
//   node tools/shoot-admin.mjs             → work/screens/admin/{dark,light}/<раздел>-<ширина>.png
//   node tools/shoot-admin.mjs overview    → только эти разделы
// Сервер просмотра поднимается и гасится этим же скриптом.
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const outBase = process.env.SHOOT_OUT ?? fileURLToPath(new URL("../../../work/screens/admin/", import.meta.url));
const port = Number(process.env.SHOOT_PORT ?? 8209);
const base = `http://127.0.0.1:${port}`;
const themes = (process.env.SHOOT_THEMES ?? "dark,light").split(",");
const widths = (process.env.SHOOT_WIDTHS ?? "390,1440").split(",").map(Number);

// [имя, раздел, сотрудник, что сделать до снимка]
const SCREENS = [
  ["login", "", null],
  ["overview", "overview", "st_admin"],
  ["overview-week", "overview", "st_admin", async (p) => p.getByRole("button", { name: "За неделю" }).click()],
  ["journal", "journal", "st_analyst"],
  ["turn", "journal?trace=tr_51aa", "st_security"],
  ["queue", "queue?id=h1", "st_operator", async (p) => {
    await p.getByRole("button", { name: "Взять обращение" }).click();
    await p.getByLabel("Ответ клиенту").fill("Здравствуйте. Платёж в другой банк обычно приходит до конца дня.");
  }],
  ["ratings", "ratings", "st_analyst"],
  ["ratings-guests", "ratings", "st_analyst", async (p) => p.getByRole("button", { name: "Гости сайта" }).click()],
  ["stop", "stop", "st_security"],
  ["stop-pulled", "stop", "st_security", async (p) => p.getByRole("button", { name: "Остановить подготовку документов" }).click()],
  ["pending", "stop", "st_security", async (p) => {
    await p.getByRole("button", { name: "Остановить подготовку документов" }).click();
    await p.getByRole("button", { name: "Вернуть в работу" }).click();
  }],
  ["operations", "operations", "st_admin"],
  ["operations-off", "operations", "st_admin", async (p) => {
    await p.getByRole("switch", { name: /Пакет платежей/ }).click();
    await p.getByText("Кто и что менял").scrollIntoViewIfNeeded();
  }],
  ["rules", "rules", "st_security"],
  ["model", "model", "st_admin"],
  ["exam", "exam", "st_analyst"],
  ["exam-two", "exam", "st_analyst", async (p) => {
    for (const round of ["круг 5", "круг 3"]) await p.locator(".adm-results > li").filter({ hasText: round }).getByRole("checkbox").check();
    const row = p.locator(".adm-results > li").filter({ hasText: "haiku-5" });
    await row.getByRole("button", { name: /Открыть/ }).click();
    await row.getByText(/Провалы: /).click();
    await row.getByText("Весь разговор").click();
  }],
  ["security", "security", "st_security"],
  ["clients", "clients", "st_security"],
  ["texts", "texts", "st_admin", async (p) => p.getByRole("button", { name: /Править: handoff/ }).click()],
  ["stand", "stand", "st_admin"],
  ["reports", "reports", "st_analyst"],
];
const only = process.argv.slice(2);

const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "preview", "--mode", "mock", "--outDir", "dist-mock", "--port", String(port), "--strictPort"], {
  cwd: root,
  stdio: "ignore",
});

async function waitUp() {
  for (let i = 0; i < 60; i++) {
    try {
      if ((await fetch(base)).ok) return;
    } catch {
      /* ещё поднимается */
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  throw new Error("сервер просмотра не поднялся");
}

const problems = [];
let browser;
try {
  await waitUp();
  browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
  for (const theme of themes) {
    const dir = path.join(outBase, theme);
    mkdirSync(dir, { recursive: true });
    for (const width of widths) {
      for (const [name, where, staff, act] of SCREENS) {
        if (only.length && !only.includes(name)) continue;
        const context = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 900 }, deviceScaleFactor: width < 600 ? 2 : 1 });
        const page = await context.newPage();
        page.on("pageerror", (e) => problems.push(`${name} ${width} ${theme}: ${e.message}`));
        await page.addInitScript(([id]) => id && sessionStorage.setItem("hw.staff.v1", `staff_mock_${id}`), [staff]);
        await page.goto(`${base}/admin/${where}${where.includes("?") ? "&" : "?"}theme=${theme}`, { waitUntil: "networkidle" });
        await page.waitForTimeout(250);
        if (act) {
          await act(page);
          await page.waitForTimeout(300);
        }
        const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        if (wide > 1) problems.push(`${name} ${width} ${theme}: шире экрана на ${wide} px`);
        await page.screenshot({ path: path.join(dir, `${name}-${width}.png`), fullPage: width >= 600 });
        await context.close();
      }
    }
  }
} finally {
  await browser?.close();
  server.kill();
}
console.log(problems.length ? `ЗАМЕЧАНИЯ:\n${problems.join("\n")}` : "SHOOT=OK");
