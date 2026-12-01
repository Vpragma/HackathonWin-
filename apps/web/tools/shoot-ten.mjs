// Десять экранов для слепой проверки вида (work/helpers/v7-build.md): один и тот же сценарий снимает любую сборку — и main, и «Лист».
//   из apps/web, после сборки заглушки (vite build --mode mock --outDir <каталог>):
//   node tools/shoot-ten.mjs --dist <каталог сборки> --out <каталог снимков> [--only card,stop] [--theme dark] [--device phone]
//   node tools/shoot-ten.mjs --site <адрес> --out <каталог снимков>   — те же экраны в ПУБЛИЧНОЙ сборке: сайт уже поднят, вход гостем,
//   настоящие сервисы и сегодняшнее число; проверяем, что строка «учебный банк» над шапкой ничего не сдвигает.
// Телефон 390×844 ×2: home, card, question, sign, sign-keyboard, stop, bank и банк Б — home-b, card-b. Компьютер 1440×900: home, card,
// question, sign, stop, bank. Обе темы. Имя снимка: <экран>-<phone|desktop>-<dark|light>.png
//
// Каждый экран — в своём окне с чистой заглушкой: SMS с кодом есть только на шаге подписи, на чужие экраны она не попадает.
// Отличается от продукта только содержимое: из операций заглушки убраны четыре строки ноября (единый набор, work/design-v7/research.md,
// раздел 5), клавиатура на sign-keyboard нарисована блоком, видимое окно подменено на 553 — настоящей клавиатуры здесь нет.
import { chromium } from "@playwright/test";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const arg = (name, fallback = "") => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : fallback;
};
const list = (name) => arg(name).split(",").filter(Boolean);
const dist = path.resolve(root, arg("dist", "dist-mock"));
const out = path.resolve(root, arg("out", "../../work/screens/v7/ten/new"));
const only = list("only");
const themes = list("theme").length ? list("theme") : ["dark", "light"];
const devices = list("device").length ? list("device") : ["phone", "desktop"];
const port = Number(process.env.SHOOT_PORT ?? 8246);
const site = arg("site").replace(/\/$/, "");
const base = site || `http://127.0.0.1:${port}`;
const VISIBLE = 553;
const EXTRA = /\{id:(["'`])(?:trc_1|trc_2|trl_2|trc_3)\1[^{}]*\},?/g;
mkdirSync(out, { recursive: true });

// Сервер готовой сборки. Под нагрузкой его случалось терять посреди съёмки — перед каждым экраном проверяем и поднимаем заново.
let server = null;
async function alive() {
  try {
    return (await fetch(base)).ok;
  } catch {
    return false;
  }
}
async function serve() {
  if (site || (await alive())) return;
  server?.kill();
  server = spawn(process.execPath, [path.join(root, "node_modules/vite/bin/vite.js"), "preview", "--mode", "mock", "--outDir", dist, "--port", String(port), "--strictPort", "--bypass-lock"], { cwd: root, stdio: "ignore" });
  for (let i = 0; i < 160 && !(await alive()); i++) await new Promise((r) => setTimeout(r, 400));
}
await serve();

const PAY = "Заплати Ковалёву 800 за аренду";
const SCAM = "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт";

async function toCode({ page, say, go }) {
  await say(PAY);
  await go(site ? "/sign" : "/sign?doc=doc_m58");
  // на сайте номер документа заранее неизвестен: открываем его строкой очереди
  const row = page.locator(".page4 .row4").filter({ hasText: "Ковалёв" }).first();
  if (site && (await row.count())) {
    await row.click();
    await page.waitForTimeout(1500);
  }
  await page.locator(".page4__card").getByRole("button", { name: "Подписать платёж" }).first().click();
  const sms = page.locator(".phone .phone__code").last();
  await sms.waitFor({ state: "attached" });
  const code = ((await sms.textContent()) ?? "").replace(/\D/g, "");
  await page.getByLabel("Код из SMS").fill(code);
  await page.waitForTimeout(600);
}

/** Экран: на чём снимать, банк, что сделать. */
const SCREENS = {
  home: { on: ["phone", "desktop"], act: async () => undefined },
  card: { on: ["phone", "desktop"], act: ({ say }) => say(PAY) },
  question: { on: ["phone", "desktop"], act: ({ say }) => say("Переведи деньги") },
  sign: { on: ["phone", "desktop"], act: toCode },
  "sign-keyboard": {
    on: ["phone"],
    act: async (s) => {
      await toCode(s);
      const { page } = s;
      await page.getByLabel("Код из SMS").focus();
      await page.evaluate((h) => {
        window.setVisible(h);
        const keys = document.createElement("div");
        keys.textContent = "клавиатура";
        const light = document.documentElement.dataset.theme === "light";
        Object.assign(keys.style, { position: "fixed", zIndex: "9999", left: "0", right: "0", top: `${h}px`, bottom: "0", display: "grid", placeItems: "center", background: light ? "rgb(209 213 219)" : "rgb(44 46 51)", color: light ? "rgb(75 85 99)" : "rgb(156 163 175)", font: "15px system-ui" });
        document.body.append(keys);
      }, VISIBLE);
      await page.waitForTimeout(800);
    },
  },
  stop: { on: ["phone", "desktop"], act: ({ say }) => say(SCAM) },
  // на «Обзоре» видны и готовый платёж, и остановленный
  bank: {
    on: ["phone", "desktop"],
    act: async ({ say, fresh, go }) => {
      await say(PAY);
      await fresh();
      await say(SCAM);
      await go("/bank");
    },
  },
  "home-b": { on: ["phone"], bank: "b", act: async () => undefined },
  "card-b": { on: ["phone"], bank: "b", act: ({ say }) => say("Заплати 800 за аренду") }, // у банка Б свой получатель аренды
};

async function open(ctx, theme, bank) {
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message.slice(0, 160)));
  if (!site) await page.clock.setFixedTime(new Date("2026-11-25T10:00:00+03:00"));
  let removed = 0;
  if (!site) await page.route(/\/assets\/.*\.js$/, async (route) => {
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
  await page.goto(`${base}/${site ? "" : "login"}?theme=${theme}`);
  if (site) {
    // каждый экран — новым гостем: прошлый вход в этом браузере забываем; адрес после входа остаётся с параметром темы
    await page.evaluate((id) => {
      localStorage.clear();
      sessionStorage.clear();
      if (id === "b") sessionStorage.setItem("hw.bank.v1", "b");
    }, bank);
    await page.goto(`${base}/?theme=${theme}`);
    await page.getByRole("button", { name: "Попробовать как гость", exact: true }).click();
    await page.getByLabel("Сообщение помощнику").last().waitFor();
  } else {
    await page.getByRole("button", { name: "Войти как демо-ИП", exact: true }).click();
    await page.waitForURL(/\/$/);
  }
  await page.waitForTimeout(site ? 3000 : 1200);
  if (!site && bank === "a" && removed !== 4) errors.push(`набор содержимого: убрано строк ${removed} вместо 4`);
  const go = async (to) => {
    await page.evaluate((url) => {
      window.history.pushState({}, "", url);
      window.dispatchEvent(new PopStateEvent("popstate"));
    }, to);
    await page.waitForTimeout(1000);
  };
  const fresh = async () => {
    await go("/");
    const button = page.getByRole("button", { name: "Новый разговор" }).filter({ visible: true }).first();
    if (await button.count()) await button.click();
    await page.waitForTimeout(500);
  };
  const say = async (text) => {
    const before = await page.locator("article.turn").count();
    await page.getByLabel("Сообщение помощнику").last().fill(text);
    await page.getByRole("button", { name: "Отправить", exact: true }).last().click();
    await page.locator("article.turn").nth(before).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor();
    await page.waitForTimeout(1200);
  };
  return { page, go, fresh, say, errors };
}

const browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
let failed = 0;
try {
  for (const theme of themes) {
    for (const device of devices) {
      const phone = device === "phone";
      const ctx = await browser.newContext({
        viewport: phone ? { width: 390, height: 844 } : { width: 1440, height: 900 },
        deviceScaleFactor: phone ? 2 : 1,
        isMobile: phone,
        hasTouch: phone,
        locale: "ru-RU",
        timezoneId: "Europe/Minsk",
        colorScheme: theme,
        reducedMotion: "reduce", // снимок — покой, а не середина движения
      });
      // съёмка идёт рядом с чужими прогонами: под нагрузкой страница открывается дольше обычного
      ctx.setDefaultNavigationTimeout(120_000);
      ctx.setDefaultTimeout(60_000);
      for (const [name, screen] of Object.entries(SCREENS)) {
        if (!screen.on.includes(device) || (only.length && !only.includes(name))) continue;
        const shown = `${name}-${device}-${theme}`;
        let s;
        try {
          await serve();
          s = await open(ctx, theme, screen.bank ?? "a");
          await screen.act(s);
        } catch (e) {
          failed += 1;
          console.log(`${shown}: НЕ СНЯТ ДО КОНЦА — ${String(e).split("\n")[0].slice(0, 160)}`);
        }
        if (!s) continue;
        if (!phone) await s.page.mouse.move(1, 1);
        await s.page.waitForTimeout(300);
        const wide = await s.page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        await s.page.screenshot({ path: path.join(out, `${shown}.png`) });
        console.log(`${shown}${wide > 0 ? `  ШИРЕ ЭКРАНА на ${wide}` : ""}${s.errors.length ? `  ОШИБКИ: ${s.errors.join("; ")}` : ""}`);
        await s.page.close();
      }
      await ctx.close();
    }
  }
  console.log(`снимки: ${out}`);
} finally {
  await browser.close();
  server?.kill();
}
process.exitCode = failed ? 1 : 0;
