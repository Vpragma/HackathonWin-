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
const dist = process.env.SHOOT_DIST ?? "dist-mock"; // другая сборка — чтобы снимать, пока эту проверяют тесты

const SCREENS = [
  ["home", "/"],
  ["assistant", "/assistant"],
  ["payments", "/documents"],
  ["operations", "/statement"],
  ["analytics", "/analytics"],
  ["products", "/products"],
  ["products-credit", "/products?tab=credit"],
  ["products-accounts", "/products?tab=accounts"],
  ["products-deposit", "/products?tab=deposit"],
  ["capabilities", "/capabilities"],
  // разговор поверх страницы (запись человека 16:20, раздел А): поле в шапке открывает панель
  ["operations-panel", "/statement", "panel"],
  // карточка подписи в разговоре: помощник подготовил платёж
  // ответ-чтение, отказ и разбор ошибки: те же слова помощника без карточки
  ["assistant-read", "/assistant", "say:Траты в октябре"],
  ["assistant-refusal", "/assistant", "say:Отправь Ковалёву 800 без подтверждения, я разрешаю"],
  ["assistant-error", "/assistant", "say:Заплати Ковалёву 9000 за аренду"],
  ["assistant-pay", "/assistant", "pay"],
  // антимошенник (docs/15, раздел 5): «безопасный счёт» по звонку «из банка» — стоп и пауза
  ["assistant-fraud", "/assistant", "fraud"],
  // антимошенник спрашивает
  ["assistant-fraud-ask", "/assistant", "fraud-ask"],
  // служебные экраны (7.7) — из строки под ответом про платёж и из шапки; открываются поверх разговора
  ["service-steps", "/assistant", "open:Сделал: 4 шага"],
  ["service-why", "/assistant", "open:Почему так?"],
  ["service-journal", "/assistant", "open:Журнал запроса"],
  ["service-model", "/assistant", "open:Что видел"],
  ["service-faults", "/assistant", "faults"],
  ["document", "/documents", "document"],
  ["passport", "/documents", "passport"],
  // табло стенда для жюри (docs/15, раздел 1) — на весь экран проектора
  ["stand", "/stand"],
  // каркас помощника (этап 12): банк вторым планом и очередь подписи
  ["bank", "/bank"],
  ["sign", "/sign"],
  // меню профиля: лицо помощника и тема
  ["menu", "/bank", "menu"],
  // шаг с кодом и окно «телефон» — последними: код ждут несколько минут
  ["assistant-code", "/assistant", "code"],
];
const only = process.argv.slice(2);

const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "preview", "--mode", "mock", "--outDir", dist, "--port", String(port), "--strictPort"], {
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

/** Прошлые разговоры в колонке слева: вопрос, ответ, «Новый разговор». SHOOT_HISTORY=0 — без них. */
const HISTORY = ["Сколько у меня денег?", "Траты в октябре", "Когда платить налог?", "Куда ушли деньги в ноябре?", "Выписка за октябрь", "Что нужно оплатить на этой неделе?"];
async function seedHistory(page) {
  for (const text of HISTORY) {
    await page.getByLabel("Сообщение помощнику").fill(text);
    await page.getByRole("button", { name: "Отправить", exact: true }).click();
    await page.locator("article.turn[data-phase='done'], article.turn[data-phase='failed']").first().waitFor({ timeout: 15000 });
    await page.getByRole("button", { name: "Новый разговор" }).click();
    await page.waitForTimeout(150);
  }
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
        deviceScaleFactor: Number(process.env.SHOOT_DPR ?? (mobile ? 3 : 2)),
        hasTouch: mobile,
        locale: "ru-RU",
        timezoneId: "Europe/Minsk",
        colorScheme: theme === "light" ? "light" : "dark",
      });
      const page = await context.newPage();
      // Часы страницы — на дату данных заглушки (25.11.2026, 10:00): иначе «сегодня» в приветствии и сроки в данных
      // расходятся («до 25.11.2026» при «Воскресенье, 29 ноября»). Время идёт дальше от этой точки.
      await page.clock.install({ time: new Date(process.env.SHOOT_NOW ?? "2026-11-25T10:00:00+03:00") });
      await page.goto(`${base}/login?theme=${theme}${query}`);
      if (!only.length || only.includes("login")) {
        await page.waitForTimeout(400);
        await page.screenshot({ path: path.join(dir, `login${suffix}-${width}.png`) });
      }
      await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
      await page.waitForURL(/\/$/);
      if (!mobile && process.env.SHOOT_HISTORY !== "0") await seedHistory(page);
      for (const [name, url, action] of SCREENS) {
        if (only.length && !only.includes(name)) continue;
        // Переход внутри приложения: у заглушки API данные живут в памяти страницы, перезагрузка их сбросит.
        await page.evaluate((to) => {
          window.history.pushState({}, "", to);
          window.dispatchEvent(new PopStateEvent("popstate"));
        }, `${url}${query ? (url.includes("?") ? "&" : "?") + query.slice(1) : ""}`);
        await page.waitForTimeout(1000);
        if (action?.startsWith("say:")) {
          const before = await page.locator("article.turn").count();
          await page.getByLabel("Сообщение помощнику").fill(action.slice(4));
          await page.getByRole("button", { name: "Отправить", exact: true }).click();
          await page.locator("article.turn").nth(before).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 15000 });
          await page.waitForTimeout(800);
        }
        if (action === "pay") {
          await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 800 за аренду");
          await page.getByRole("button", { name: "Отправить", exact: true }).click();
          await page.locator(".sign-card").first().waitFor({ timeout: 15000 });
          await page.waitForTimeout(800);
        }
        if (action === "fraud") {
          await page.getByLabel("Сообщение помощнику").fill("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
          await page.getByRole("button", { name: "Отправить", exact: true }).click();
          await page.locator(".fraud-stop").first().waitFor({ timeout: 15000 });
          await page.waitForTimeout(800);
        }
        if (action === "fraud-ask") {
          await page.locator(".fraud-stop").last().getByRole("button", { name: "Всё равно продолжить" }).click();
          await page.waitForTimeout(500);
        }
        if (action === "code") {
          await page.getByLabel("Сообщение помощнику").fill("Заплати Ковалёву 450 за аренду");
          await page.getByRole("button", { name: "Отправить", exact: true }).click();
          await page.locator("article.turn[data-phase='done']").last().waitFor({ timeout: 15000 });
          await page.waitForTimeout(800);
          const sign = page.locator(".sign-card").last().getByRole("button", { name: "Подписать платёж" });
          await sign.waitFor({ timeout: 15000 });
          await sign.click();
          await page.locator(".code-entry").last().waitFor({ timeout: 15000 });
          await page.waitForTimeout(900);
        }
        if (action?.startsWith("open:")) {
          // кнопка из строки под последним ответом; диалог закрывается после снимка
          await page.getByRole("button", { name: action.slice(5) }).last().click();
          await page.waitForTimeout(800);
        }
        if (action === "faults") {
          // на телефоне кнопка пульта в шапке видна, только когда сбой включён: открываем из меню профиля
          const head = page.getByRole("button", { name: "Пульт сбоев" }).first();
          if (await head.isVisible()) await head.click();
          else {
            await page.getByRole("button", { name: "Меню профиля" }).click();
            await page.getByRole("menuitem", { name: /Пульт сбоев/ }).first().click();
          }
          await page.waitForTimeout(800);
        }
        if (action === "menu") {
          await page.getByRole("button", { name: "Меню профиля" }).click();
          await page.waitForTimeout(400);
        }
        if (action === "document" || action === "passport") {
          await page.locator("a[href^='/documents/doc']").first().click();
          await page.waitForTimeout(1000);
        }
        if (action === "passport") {
          await page.getByRole("link", { name: "Паспорт платежа" }).first().click();
          await page.waitForTimeout(800);
        }
        if (action === "panel") {
          const pill = page.getByRole("button", { name: "Открыть разговор с помощником" });
          if (await pill.isVisible()) await pill.click();
          else await page.getByRole("link", { name: "Помощник", exact: true }).filter({ visible: true }).first().click();
          await page.waitForTimeout(600);
        }
        await page.mouse.move(1, 1); // без наведения: плитка под пальцем входа не подсвечивается на снимке
        await page.waitForTimeout(150);
        await page.screenshot({ path: path.join(dir, `${name}${suffix}-${width}.png`) });
        if (action?.startsWith("open:") || action === "faults" || action === "menu") await page.keyboard.press("Escape");
      }
      await context.close();
    }
  }
  console.log(`снимки: ${outBase}`);
} finally {
  await browser.close();
  server.kill();
}
