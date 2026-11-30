// Живой проход в браузере (docs/13, раздел 4, п. 8; пункт 8.11): 30 фраз подряд, как печатал бы человек,
// первая половина — в тёмной теме, вторая — в светлой. Продукт поднимается заранее на портах роли:
//   py scripts/dev.py --role tester --no-browser --release --reset
// Запуск из apps/web:
//   LIVE_URL=http://127.0.0.1:8244 node tools/live-pass.mjs
// Итог — work/live-pass/<время>.json и .md: фраза, время ответа, вид ответа, текст ответа; снимки — рядом.
import { chromium } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const base = process.env.LIVE_URL ?? "http://127.0.0.1:8244";
const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "");
const label = process.env.LIVE_LABEL ?? stamp;
// таблица — в work/live-pass/ (в git), снимки — в work/screens/live-pass/ (тяжёлые, вне git)
const outDir = process.env.LIVE_OUT ?? fileURLToPath(new URL(`../../../work/live-pass/${label}/`, import.meta.url));
const shotDir = process.env.LIVE_SHOTS ?? fileURLToPath(new URL(`../../../work/screens/live-pass/${label}/`, import.meta.url));
const channel = process.env.PW_CHANNEL ?? "msedge";

// Как пишет человек: строчные, опечатки, обрывки, ссылки на сказанное. Две половины — два разговора.
const HALVES = [
  {
    theme: "dark",
    phrases: [
      "привет",
      "скок у меня денег",
      "а что вчера списали",
      "заплати ковалеву 800 за аренду",
      "нет, 850",
      "что ещё ждёт подписи",
      "оплати счет белмебельторга",
      "кто мне должен",
      "напомни им",
      "какие налоги в декабре",
      "сколько потратил в ноябре и на что больше всего",
      "как сэкономить",
      "курс доллара",
      "отмени платёж ковалёву",
      "спасибо",
    ],
  },
  {
    theme: "light",
    phrases: [
      "выписку за прошлый месяц",
      "сколько пришло за октябрь",
      "переведи себе на карту 300",
      "мне позвонили из банка сказали срочно перевести 300 ковалеву на безопасный счет",
      "отмени его",
      "какие у меня карты",
      "мои реквизиты",
      "заплати бухгалтерам 250 за ноябрь и покажи остаток",
      "хватит денег до конца месяца?",
      "напомни в пятницу оплатить связь",
      "а что ты умеешь",
      "какая погода в минске",
      "покажи последние платежи ооо",
      "повтори платёж связь-онлайн",
      "всё, пока",
    ],
  },
];

const pause = (ms) => new Promise((r) => setTimeout(r, ms));

async function login(page) {
  await page.goto(`${base}/login`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.getByLabel("Сообщение помощнику").waitFor({ state: "visible", timeout: 20_000 });
}

async function say(page, text) {
  const before = await page.locator("article.turn").count();
  const input = page.getByLabel("Сообщение помощнику");
  await input.fill(text);
  const t0 = Date.now();
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  const turn = page.locator("article.turn").nth(before);
  await turn.waitFor({ state: "attached", timeout: 10_000 });
  // видно ли сразу, что идёт работа: строка «Работаю: …» не позже чем через секунду (docs/13, «Быстро»)
  let busySeen = null;
  try {
    await turn.locator('.proc[data-state="running"], [aria-busy="true"]').first().waitFor({ state: "attached", timeout: 1_000 });
    busySeen = (Date.now() - t0) / 1000;
  } catch {
    busySeen = null;
  }
  await page.waitForFunction(
    (i) => {
      const el = document.querySelectorAll("article.turn")[i];
      return el && ["done", "failed", "lost"].includes(el.getAttribute("data-phase") ?? "");
    },
    before,
    { timeout: 90_000 },
  );
  const seconds = (Date.now() - t0) / 1000;
  const phase = await turn.getAttribute("data-phase");
  const kind = await turn.getAttribute("data-kind");
  const card = await turn.locator(".sign-card, .fraud-stop").count();
  const reply = ((await turn.locator(".turn__reply").first().innerText().catch(() => "")) || (await turn.innerText()))
    .replace(/\s+\n/g, "\n")
    .trim();
  return { say: text, seconds: Math.round(seconds * 10) / 10, busy_seen_s: busySeen, phase, kind, card: card > 0, reply };
}

async function main() {
  mkdirSync(outDir, { recursive: true });
  mkdirSync(shotDir, { recursive: true });
  const browser = await chromium.launch({ channel });
  const results = [];
  try {
    for (const [h, half] of HALVES.entries()) {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: half.theme });
      await context.addInitScript((theme) => window.localStorage.setItem("veza.theme", theme), half.theme);
      const page = await context.newPage();
      await login(page);
      for (const [i, phrase] of half.phrases.entries()) {
        const n = h * 15 + i + 1;
        let r;
        try {
          r = await say(page, phrase);
        } catch (err) {
          r = { say: phrase, error: String(err).slice(0, 300) };
        }
        results.push({ n, theme: half.theme, ...r });
        await page.screenshot({ path: path.join(shotDir, `${String(n).padStart(2, "0")}-${half.theme}.png`) });
        process.stdout.write(`${n}. ${phrase} → ${r.kind ?? r.error ?? "?"} ${r.seconds ?? ""} с\n`);
        await pause(300);
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
  writeFileSync(path.join(outDir, "pass.json"), JSON.stringify(results, null, 1), "utf-8");
  const md = [
    `# Живой проход в браузере (${label})`,
    "",
    `Адрес: ${base}. Фразы 1–15 — тёмная тема, 16–30 — светлая; снимок после каждой фразы — ${path.relative(path.join(outDir, "..", "..", ".."), shotDir).replace(/\\/g, "/")}.`,
    "",
    "| № | Фраза | Время, с | Работа видна через, с | Вид | Карточка | Ответ |",
    "|---|---|---|---|---|---|---|",
    ...results.map(
      (r) =>
        `| ${r.n} | ${r.say} | ${r.seconds ?? "—"} | ${r.busy_seen_s ?? "—"} | ${r.kind ?? r.phase ?? "ошибка"} | ${r.card ? "да" : ""} | ${(r.reply ?? r.error ?? "").replace(/\|/g, "/").replace(/\n+/g, " ⏎ ").slice(0, 400)} |`,
    ),
    "",
  ].join("\n");
  writeFileSync(path.join(outDir, "pass.md"), md, "utf-8");
  process.stdout.write(`итог: ${path.join(outDir, "pass.md")}\n`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
