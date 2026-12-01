// Снимки вида v7 с заглушки (vite dev, режим mock — сборка не нужна). Сервер поднимается и гасится здесь же.
// Тяжёлое — только через очередь. Из apps/web:  node tools/shoot-v7.mjs <маска> …   → work/screens/v7/build/<экран>-<окно>-<тема>[-b].png
// Окна: phone 390×844, p360 360×740, tg 390×664, p430, desk 1440×900, d1280 1280×800, d1920. SHOOT_PORT — свой порт, SHOOT_OUT — каталог.
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const out = process.env.SHOOT_OUT ?? fileURLToPath(new URL("../../../work/screens/v7/build/", import.meta.url));
const port = Number(process.env.SHOOT_PORT ?? 8315);
const base = `http://127.0.0.1:${port}`;
const masks = process.argv.slice(2).map((m) => new RegExp(m));
const VIEW = { phone: [390, 844, 2], p360: [360, 740, 1], tg: [390, 664, 1], p430: [430, 932, 1], desk: [1440, 900, 1], d1280: [1280, 800, 1], lap: [1366, 640, 1], d1920: [1920, 1080, 1] };

const say = async (p, text) => {
  const before = await p.locator("article.turn").count();
  await p.getByLabel("Сообщение помощнику").fill(text);
  await p.getByRole("button", { name: "Отправить", exact: true }).click();
  await p.locator("article.turn").nth(before).and(p.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 20000 });
  await p.waitForTimeout(700);
};
const press = async (p, name) => {
  await p.getByRole("button", { name }).filter({ visible: true }).last().click();
  await p.waitForTimeout(500);
};
/** Экран: адрес, что сделать. Действие оставляет страницу на снимке. */
const SCREENS = {
  home: ["/"],
  card: ["/", (p) => say(p, "Заплати Ковалёву 800 за аренду")],
  question: ["/", (p) => say(p, "Переведи деньги")],
  read: ["/", (p) => say(p, "Траты в октябре")],
  words: ["/", (p) => say(p, "Сколько у меня денег?")],
  error: ["/", (p) => say(p, "Заплати Ковалёву 9000 за аренду")],
  stop: ["/", (p) => say(p, "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт")],
  sign: ["/sign"],
  code: ["/sign", (p) => press(p, "Подписать платёж")],
  bank: ["/bank"],
  payments: ["/documents"],
  operations: ["/statement"],
  analytics: ["/analytics"],
  products: ["/products"],
  caps: ["/capabilities"],
  menu: ["/", (p) => press(p, "Меню профиля")],
  login: ["/login"],
  twobanks: ["/two-banks"],
  admin: ["/admin"],
  // пульт изнутри: администратор, раздел меню по имени
  ...Object.fromEntries(
    ["Обзор", "Разговоры и журнал", "Обращения", "Оценки ответов", "Операции", "Правила и пределы", "Модель", "Экзамен", "Безопасность", "Клиенты", "Тексты", "Стенд и показ", "Стоп-кран", "Отчёты"].map((name, i) => [
      `pult${i + 10}`,
      ["/admin", async (p) => {
        await p.getByRole("button", { name: "Войти" }).last().click();
        await p.locator(".adm-nav, .adm-top").first().waitFor();
        if (!(await p.locator(".adm-nav").isVisible())) await p.getByRole("button", { name: "Разделы" }).click();
        await p.locator(".adm-nav button", { hasText: name }).first().click({ timeout: 3000 }).catch(() => console.log(`нет раздела «${name}»`));
        await p.waitForTimeout(800);
      }],
    ]),
  ),
  why: ["/", async (p) => { await say(p, "Траты в октябре"); await press(p, "Почему так?"); }],
  journal: ["/", async (p) => { await say(p, "Траты в октябре"); await press(p, "Журнал"); }],
  doc: ["/documents", async (p) => { await p.locator("a[href^='/documents/doc']").first().click(); await p.waitForTimeout(700); }],
  passport: ["/documents", async (p) => {
    await p.locator("a[href^='/documents/doc']").first().click();
    await p.getByRole("link", { name: "Паспорт платежа" }).first().click();
    await p.locator(".passport__row").first().waitFor();
    await p.waitForTimeout(500);
  }],
  stand: ["/stand"],
  both: ["/two-banks", async (p) => { await p.getByRole("button", { name: "Заплати 800 за аренду" }).click(); await p.waitForTimeout(2500); }],
  diff: ["/two-banks", async (p) => { await p.getByText("Отличия", { exact: true }).first().click(); await p.waitForTimeout(900); }],
  // ступени числа на настоящем листе: до 999, до 9 999, до 999 999, до 99 999 999; в выводе — запас справа до края листа
  ...Object.fromEntries(
    [["n1", 1, "9 999,99"], ["n2", 2, "999 999,99"], ["n3", 3, "12 900 000,00"], ["n4", 3, "99 999 999,99"]].map(([n, step, text]) => [
      n,
      ["/", (p) => p.evaluate(([step, text]) => {
        const a = document.querySelector(".p7-amount");
        const [r, k] = text.split(",");
        const span = (cls, t) => Object.assign(document.createElement("span"), { className: cls, textContent: t });
        a.dataset.step = step;
        a.querySelector(".p7-amount__n").replaceChildren(...r.split(" ").map((x, i) => span("p7-amount__g", (i ? String.fromCharCode(160) : "") + x)), span("p7-amount__k", `,${k}`), span("p7-amount__c", `${String.fromCharCode(160)}BYN`));
        setTimeout(() => { // не раньше: при «меньше движения» кегль меняется через переход 0,01 мс
          document.title = `запас ${Math.round(a.getBoundingClientRect().right - a.querySelector(".p7-amount__c").getBoundingClientRect().right)}`; }, 350);
      }, [step, text])],
    ]),
  ),
};

const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "--mode", "mock", "--port", String(port), "--strictPort"], { cwd: root, stdio: "ignore" });
for (let i = 0; i < 120; i++) {
  try {
    if ((await fetch(base)).ok) break;
  } catch {
    await new Promise((r) => setTimeout(r, 400));
  }
}
const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
let shots = 0;
try {
  mkdirSync(out, { recursive: true });
  for (const bank of ["a", "b"])
    for (const theme of ["dark", "light"])
      for (const [vn, [width, height, dpr]] of Object.entries(VIEW)) {
        const names = Object.keys(SCREENS).map((s) => [s, `${s}-${vn}-${theme}${bank === "b" ? "-b" : ""}`]).filter(([, n]) => masks.some((m) => m.test(n)));
        if (!names.length) continue;
        const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: dpr, isMobile: width < 1024, hasTouch: width < 1024, locale: "ru-RU", timezoneId: "Europe/Minsk", reducedMotion: "reduce" });
        ctx.setDefaultTimeout(40_000);
        await ctx.addInitScript((b) => b === "b" && sessionStorage.setItem("hw.bank.v1", "b"), bank);
        for (const [s, name] of names) {
          const page = await ctx.newPage();
          page.on("pageerror", (e) => console.log(`  ${name}: ${e.message}`));
          await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
          const [url, act] = SCREENS[s];
          await page.goto(`${base}/login?theme=${theme}`);
          if (s !== "login") {
            await page.getByRole("button", { name: /^Войти как демо/ }).first().click();
            await page.waitForURL(/\/$/);
            await page.evaluate(([u, t]) => { history.pushState({}, "", u); localStorage.setItem("veza.theme", t); dispatchEvent(new PopStateEvent("popstate")); }, [url, theme]);
          }
          await page.waitForTimeout(700);
          try {
            if (act) await act(page);
          } catch (e) {
            console.log(`  ${name}: ${String(e).split("\n")[0]}`);
          }
          await page.waitForTimeout(/^n[1-4]$/.test(s) ? 600 : 150);
          const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
          await page.screenshot({ path: path.join(out, `${name}.png`) });
          shots++;
          console.log(name + (/^n[1-4]$/.test(s) ? `  ${await page.title()}` : "") + (wide > 0 ? `  ШИРЕ ЭКРАНА на ${wide}` : ""));
          await page.close();
        }
        await ctx.close();
      }
} finally {
  await browser.close();
  server.kill();
}
console.log(`снимков ${shots}`);
