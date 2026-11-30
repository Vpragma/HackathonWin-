// «Как сейчас» — для доски направлений v7: шесть экранов нынешнего вида с единым набором содержимого (work/design-v7/research.md,
// раздел 5), чтобы сравнивать вид, а не слова. Телефон 390×844 ×2 и компьютер 1440×900, обе темы; банк Б — главная и карточка.
// Запуск из apps/web после сборки заглушки:  node tools/shoot-now.mjs  → work/screens/v7/directions/now/<экран>-<phone|desktop>-<dark|light>.png
//
// Две вещи делает сам скрипт, а не продукт, — их видно только на этих снимках:
//  1) из операций заглушки убраны четыре строки ноября: на «Обзоре» остаётся ровно набор из исследования;
//  2) клавиатура на sign-keyboard нарисована блоком, видимое окно подменено на 553 — настоящей клавиатуры здесь нет.
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const out = process.env.SHOOT_OUT ?? fileURLToPath(new URL("../../../work/screens/v7/directions/now/", import.meta.url));
const port = Number(process.env.SHOOT_PORT ?? 8208);
const base = `http://127.0.0.1:${port}`;
const dist = process.env.SHOOT_DIST ?? "dist-mock";
const VISIBLE = 553;
mkdirSync(out, { recursive: true });

const server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "preview", "--mode", "mock", "--outDir", dist, "--port", String(port), "--strictPort"], { cwd: root, stdio: "ignore" });
for (let i = 0; i < 80; i++) {
  try {
    if ((await fetch(base)).ok) break;
  } catch {
    await new Promise((r) => setTimeout(r, 400));
  }
}

const EXTRA = /\{id:(["'`])(?:trc_1|trc_2|trl_2|trc_3)\1[^{}]*\},?/g;

async function open(browser, theme, device, bank = "a") {
  const phone = device === "phone";
  const ctx = await browser.newContext({
    viewport: phone ? { width: 390, height: 844 } : { width: 1440, height: 900 },
    deviceScaleFactor: phone ? 2 : 1,
    isMobile: phone,
    hasTouch: phone,
    locale: "ru-RU",
    timezoneId: "Europe/Minsk",
    colorScheme: theme,
  });
  // съёмка идёт рядом с чужими прогонами: под нагрузкой страница открывается дольше обычного
  ctx.setDefaultNavigationTimeout(120_000);
  ctx.setDefaultTimeout(60_000);
  const page = await ctx.newPage();
  await page.clock.setFixedTime(new Date("2026-11-25T10:00:00+03:00"));
  let removed = 0;
  await page.route(/\/assets\/.*\.js$/, async (route) => {
    const response = await route.fetch({ timeout: 180_000 });
    const body = (await response.text()).replace(EXTRA, () => {
      removed += 1;
      return "";
    });
    await route.fulfill({ response, body });
  });
  await page.addInitScript((id) => {
    if (id === "b" && !sessionStorage.getItem("hw.bank.v1")) sessionStorage.setItem("hw.bank.v1", "b");
    const real = window.visualViewport;
    let height = null;
    const fake = new Proxy(real, {
      get(target, key) {
        if (key === "height") return height ?? target.height;
        if (key === "scale") return 1;
        const value = Reflect.get(target, key, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    });
    Object.defineProperty(window, "visualViewport", { configurable: true, get: () => fake });
    window.setVisible = (h) => {
      height = h;
      real.dispatchEvent(new Event("resize"));
    };
  }, bank);
  await page.goto(`${base}/login?theme=${theme}`);
  await page.getByRole("button", { name: "Войти как демо-ИП", exact: true }).click();
  await page.waitForURL(/\/$/);
  await page.waitForTimeout(1200);
  if (bank === "a" && removed !== 4) throw new Error(`набор содержимого: убрано строк ${removed} вместо 4`);
  const go = async (to) => {
    await page.evaluate((url) => {
      window.history.pushState({}, "", url);
      window.dispatchEvent(new PopStateEvent("popstate"));
    }, to);
    await page.waitForTimeout(900);
  };
  const fresh = async () => {
    await go("/");
    const button = page.getByRole("button", { name: "Новый разговор" }).filter({ visible: true }).first();
    if (await button.count()) await button.click();
    await page.waitForTimeout(400);
  };
  const say = async (text) => {
    const before = await page.locator("article.turn").count();
    await page.getByLabel("Сообщение помощнику").fill(text);
    await page.getByRole("button", { name: "Отправить", exact: true }).click();
    await page.locator("article.turn").nth(before).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 30000 });
    await page.waitForTimeout(1000);
  };
  const shot = async (name) => {
    if (!phone) await page.mouse.move(1, 1);
    await page.waitForTimeout(250);
    await page.screenshot({ path: path.join(out, `${name}-${device}-${theme}.png`) });
  };
  return { ctx, page, go, fresh, say, shot, phone };
}

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
const stopOnly = process.argv.includes("stop");
try {
  for (const theme of ["dark", "light"]) {
    for (const device of ["phone", "desktop"]) {
      // «стоп» — в своём окне: окно SMS от шага с кодом на нём ни при чём
      const s = await open(browser, theme, device);
      await s.say("Заплати Ковалёву 800 за аренду");
      await s.fresh();
      await s.say("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
      await s.shot("stop");
      await s.ctx.close();
      if (stopOnly) continue;
      const { ctx, page, go, fresh, say, shot, phone } = await open(browser, theme, device);
      await shot("home");
      await say("Переведи деньги");
      await shot("question");
      await fresh();
      await say("Заплати Ковалёву 800 за аренду");
      await shot("card");
      await go("/sign?doc=doc_m58");
      await page.locator(".page4__card").getByRole("button", { name: "Подписать платёж" }).click();
      const sms = page.locator(".phone .phone__code");
      await sms.waitFor({ timeout: 20000 });
      const code = ((await sms.textContent()) ?? "").replace(/\D/g, "");
      await page.getByLabel("Код из SMS").fill(code);
      await page.waitForTimeout(500);
      await shot("sign");
      if (phone) {
        await page.getByLabel("Код из SMS").focus();
        await page.evaluate((h) => {
          window.setVisible(h);
          const keys = document.createElement("div");
          keys.textContent = "клавиатура";
          const light = document.documentElement.dataset.theme === "light";
          keys.setAttribute("data-keys", "");
          Object.assign(keys.style, { position: "fixed", zIndex: "9999", left: "0", right: "0", top: `${h}px`, bottom: "0", display: "grid", placeItems: "center", background: light ? "rgb(209 213 219)" : "rgb(44 46 51)", color: light ? "rgb(75 85 99)" : "rgb(156 163 175)", font: "15px system-ui" });
          document.body.append(keys);
        }, VISIBLE);
        await page.waitForTimeout(700);
        await shot("sign-keyboard");
        await page.evaluate(() => {
          document.querySelector("[data-keys]")?.remove();
          window.setVisible(null);
        });
        await page.waitForTimeout(300);
      }
      await fresh();
      await say("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
      await go("/bank");
      await shot("bank");
      await ctx.close();
    }
    if (stopOnly) continue;
    const b = await open(browser, theme, "phone", "b");
    await b.shot("home-b");
    await b.say("Заплати 800 за аренду"); // у банка Б свой получатель аренды
    await b.shot("card-b");
    await b.ctx.close();
  }
  console.log(`снимки: ${out}`);
} finally {
  await browser.close();
  server.kill();
}
