// Проверка: сервер разработки отдаёт Content-Security-Policy без unsafe-inline, и страница при этом работает
// (встроенные скрипты и стили Vite помечены nonce). Сервер поднимается и гасится этим же скриптом.
//   node tools/check-dev-csp.mjs        (браузер — установленный Edge; PW_CHANNEL=chrome — Chrome)
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { chromium } from "@playwright/test";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const port = Number(process.env.HW_PORT_BASE ?? 8230) + 8;
const url = `http://127.0.0.1:${port}/`;

const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "--mode", "mock", "--port", String(port), "--strictPort"], {
  cwd: root,
  stdio: "ignore",
});

async function waitForServer() {
  for (let i = 0; i < 100; i++) {
    try {
      const res = await fetch(url);
      if (res.ok) return res;
    } catch {
      // ещё не поднялся
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error("сервер разработки не поднялся");
}

let failed = false;
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" }).catch((e) => {
  server.kill();
  throw e;
});
try {
  const res = await waitForServer();
  const csp = res.headers.get("content-security-policy") ?? "";
  console.log(`CSP: ${csp}`);
  if (!csp.includes("script-src 'self'") || csp.includes("unsafe-inline") || csp.includes("unsafe-eval")) {
    console.error("Политика не та");
    failed = true;
  }
  const page = await browser.newPage();
  const violations = [];
  page.on("console", (m) => {
    if (m.type() === "error" && /Content Security Policy|CSP/i.test(m.text())) violations.push(m.text());
  });
  await page.goto(url);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.getByRole("heading", { name: "Счета" }).waitFor({ timeout: 15000 });
  if (violations.length) {
    console.error(`Нарушения CSP:\n${violations.join("\n")}`);
    failed = true;
  } else {
    console.log("Страница работает, нарушений CSP нет");
  }
} catch (e) {
  console.error(e);
  failed = true;
} finally {
  await browser.close();
  server.kill();
}
process.exit(failed ? 1 : 0);
