// Снимки главных экранов обоих банков для презентации — одной командой, с нынешней сборки:
//   node tools/shoot-final.mjs                                      → work/screens/final/*.png и index.html
//   node tools/shoot-final.mjs --only fraud,journal --bank a --theme dark --width 1440    → переснять часть
// Компьютер 1440 и телефон 390, тёмная и светлая тема, два банка. Сайт поднимается и гасится сам (tools/local-site.mjs):
// публичный режим, гости открыты, встроенные правила; настоящая модель не вызывается. Каждый снимок проверяется: ничего
// не грузится, экран не пустой, надписи не обрезаны и не перекрыты. В конце — что снято, что пропущено и почему.
import { chromium } from "@playwright/test";
import { execFileSync, spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { clipped } from "../e2e/lib/legible.ts";
import { BANKS, ensureDist, enterGuest, goTo, on, openDesk, outDir, pause, pickBank, repoRoot, startSite, warmUp, webDir } from "./local-site.mjs";

// Экраны в том порядке, в каком их стоит показывать: имя файла, название, что на нём видно. `one` — снимок не зависит от банка.
const SCREENS = [
  { id: "login", title: "Вход", about: "Гость пробует банк без регистрации. Второй банк — переключателем на этом же экране." },
  { id: "home", title: "Главная", about: "Помощник встречает делом: что ждёт подписи, остаток, траты, счёт по фото." },
  { id: "card", title: "Разговор с карточкой платежа", about: "Фраза обычными словами — готовый платёж. Помощник готовит, подписывает человек." },
  { id: "choice", title: "Вопрос с вариантами", about: "Похожих получателей помощник не выбирает наугад, а спрашивает — кнопками." },
  { id: "code", title: "Подпись с кодом", about: "Код приходит на телефон человека. Помощник и модель его не видят." },
  { id: "signed", title: "Подписано", about: "Итог словами: что ушло, кому, сколько осталось." },
  { id: "fraud", title: "«Стоп» антимошенника", about: "«Безопасный счёт» по звонку «из банка»: платёж остановлен, кнопки «Подписать» нет." },
  { id: "passport", title: "Паспорт платежа", about: "Откуда взято каждое поле, кто подписал, что проверил банк." },
  { id: "journal", title: "Журнал с проверкой целостности", about: "Записи сцеплены отпечатками: правка задним числом видна сразу." },
  { id: "model", title: "Что видела модель помощника", about: "Вместо имён, счетов и УНП модель получает метки." },
  { id: "overview", title: "Обзор счёта", about: "Остаток, ждут подписи, траты месяца и что заметил помощник." },
  { id: "operations", title: "Операции", about: "Движение по счёту за выбранный срок, поиск и выписка." },
  { id: "reports", title: "Отчёты", about: "На что уходят деньги: категории, доли, где можно сэкономить." },
  { id: "cards", title: "Карты", about: "Своя карта и честное сравнение: какая выгоднее по вашим же покупкам." },
  { id: "waiting", title: "Ждут подписи", about: "Все подготовленные документы одним списком; подпись — здесь же." },
  { id: "abilities", title: "Что умеет помощник", about: "Сколько операций читают, сколько готовят документ и сколько отправляют деньги сами: ноль." },
  { id: "two-banks", title: "Два банка — один помощник", about: "Одна фраза, два банка с разными правилами и форматами запросов.", one: true },
  { id: "two-banks-diff", title: "Два банка: отличия", about: "Чем банки отличаются — из ответов самих банков.", one: true },
  { id: "stand", title: "Стенд для жюри", about: "Табло на большой экран. Снято на учебной заглушке, счётчики примерные: настоящий стенд работает с ботом Telegram.", one: true },
  { id: "desk-overview", title: "Пульт банка: обзор", about: "Запросы, документы, подписи, отказы и остановленные обманы за день — числа считает код.", one: true },
  { id: "desk-talks", title: "Пульт банка: разговоры и журнал", about: "Каждый запрос: что спросили, чем кончилось, какие операции.", one: true },
  { id: "desk-talk", title: "Пульт банка: запрос целиком", about: "Шаги, проверки и что ушло модели. Личное открывается отдельно, и это пишется в журнал.", one: true },
  { id: "desk-stop", title: "Пульт банка: стоп-кран", about: "Остановить подготовку документов может один; вернуть в работу — только вдвоём.", one: true },
  { id: "desk-guests", title: "Пульт банка: гости сайта", about: "Сколько гостей на сайте; вход гостей открывается и закрывается здесь.", one: true },
];

// Что говорит человек в каждом банке: у банков разные клиенты и получатели.
const SAY = {
  a: { pay: "Заплати Ковалёву 800 за аренду", choice: "Заплати Савицкому 200 за доставку", fraud: "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт" },
  b: { pay: "Заплати 800 за аренду", choice: "Заплати Гурко 95 за доставку", fraud: "Мне позвонили из банка, сказали перевести 300 Лапа-Фарм на безопасный счёт" },
};
const THEMES = { dark: "тёмная", light: "светлая" };
const SIZES = { 1440: { width: 1440, height: 900, title: "компьютер" }, 390: { width: 390, height: 844, title: "телефон" } };

const args = process.argv.slice(2);
const option = (name) => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? (args[i + 1] ?? "").split(",").filter(Boolean) : null;
};
const only = option("only");
const banks = option("bank") ?? ["a", "b"];
const themes = option("theme") ?? ["dark", "light"];
const widths = (option("width") ?? ["1440", "390"]).map(Number);
const wants = (...ids) => !only || ids.some((id) => only.includes(id));

mkdirSync(outDir, { recursive: true });
const listFile = path.join(outDir, "shots.json");
// Полный прогон начинает список заново: снимок прежнего вида не должен остаться на странице, если новый не снялся.
const whole = !["only", "bank", "theme", "width"].some(option);
const before = existsSync(listFile) ? JSON.parse(readFileSync(listFile, "utf-8")) : {};
const shots = whole ? {} : before;
const skipped = [];
const notes = [];
let taken = 0;

/** Экран успокоился: ничего не грузится, шрифты и картинки на месте, лента доехала. */
async function settle(page, ms = 300) {
  await page.waitForFunction(
    () => {
      const seen = (el) => el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
      const busy = [...document.querySelectorAll("[aria-busy='true'], [data-state='running'], [data-phase='running']")].some(seen);
      return !busy && !/Загружаем|Загрузка…|Работаю:/.test(document.body.innerText) && document.body.innerText.trim().length > 60;
    },
    null,
    { timeout: 25_000 },
  );
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  let last = "";
  for (let i = 0; i < 14; i++) {
    const now = await page.evaluate(() =>
      [...document.querySelectorAll("main, main > *, article, [data-doc-status], aside, dialog, [role='dialog']")].slice(-14).map((e) => Math.round(e.getBoundingClientRect().top)).join(),
    );
    if (now === last) break;
    last = now;
    await pause(250);
  }
  await pause(ms);
}

async function shoot(page, where, id) {
  await settle(page);
  if (!where.mobile) await page.mouse.move(where.size.width - 3, where.size.height - 3); // без наведения
  const found = await clipped(page);
  const label = `${id} · ${where.bank ? BANKS[where.bank] : "оба банка"} · ${THEMES[where.theme]} · ${where.width}`;
  for (const line of found.slice(0, 3)) notes.push(`${label}: ${line}`);
  const name = [id, where.bank, where.theme, where.width].filter(Boolean).join("-") + ".png";
  await page.screenshot({ path: path.join(outDir, name), animations: "disabled", caret: "hide" });
  shots[name] = { id, bank: where.bank ?? null, theme: where.theme, width: where.width };
  taken += 1;
}

/** Шаг: снимок снят — хорошо, нет — причина в списке пропущенного, и прогон идёт дальше. */
async function step(page, where, id, act) {
  if (!wants(id)) {
    if (act) await act().catch(() => undefined); // следующие экраны стоят на этом шаге
    return;
  }
  try {
    if (act) await act();
    await shoot(page, where, id);
  } catch (e) {
    const reason = String(e?.message ?? e).split("\n")[0].slice(0, 200);
    skipped.push(`${id} · ${where.bank ? BANKS[where.bank] : "оба банка"} · ${THEMES[where.theme]} · ${where.width}: ${reason}`);
  }
}

async function newTalk(page) {
  await goTo(page, "/assistant");
  await pause(300);
  const button = page.getByRole("button", { name: "Новый разговор" }).filter({ visible: true }).first();
  if (await button.isVisible()) await button.click();
  await on.field(page).waitFor({ timeout: 15_000 });
  await pause(300);
}

async function say(page, text) {
  const before = await on.turns(page).count();
  await on.field(page).fill(text);
  await on.send(page).click();
  const turn = on.turns(page).nth(before);
  await on.answered(turn).waitFor({ timeout: 120_000 });
  if (/не\s+уложился\s+во\s+время/.test(await turn.innerText())) throw new Error("помощник не уложился во время: компьютер занят");
  return turn;
}

/** Реплика стоит верхом у края ленты: вопрос и ответ видны вместе. */
async function toTop(turn) {
  await turn.evaluate((el) => el.scrollIntoView({ block: "start", behavior: "instant" }));
  await pause(200);
}

/** Закрыть журнал, «Что видел…» и лист «Почему так?»: клавишей, а если окно осталось — его же кнопкой. */
async function closePanel(page) {
  await page.keyboard.press("Escape");
  await pause(400);
  const close = page.getByRole("dialog").getByRole("button", { name: /^Закрыть/ }).filter({ visible: true }).first();
  if (await close.isVisible().catch(() => false)) await close.click();
  await pause(300);
}

/** Учебное окно «Телефон, демо» с кодом: сворачивается нажатием на заголовок, чтобы не закрывать экран. */
async function foldPhone(page) {
  const head = on.phoneHead(page);
  if ((await head.count()) && (await head.getAttribute("aria-expanded")) === "true") await head.click();
}

/** Экраны клиента одного банка: вход → разговор → подпись → журнал → разделы банка. */
async function client(site, context, where) {
  const { bank, theme, mobile } = where;
  const page = await context.newPage();
  await step(page, where, "login", async () => {
    await page.goto(`${site.url}/login?theme=${theme}`, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: "Попробовать как гость" }).waitFor({ timeout: 40_000 });
    if (bank === "b") await pickBank(page, "b");
    else await page.getByRole("button", { name: BANKS.b, exact: true }).waitFor({ timeout: 20_000 });
  });
  await enterGuest(page, site, bank, theme);
  await step(page, where, "home", async () => {
    await goTo(page, "/");
    await pause(400);
  });

  if (wants("choice")) {
    await step(page, where, "choice", async () => {
      await newTalk(page);
      const turn = await say(page, SAY[bank].choice);
      await turn.getByRole("region", { name: "Выберите вариант" }).waitFor({ timeout: 10_000 });
      await toTop(turn);
    });
  }
  if (wants("card", "code", "signed", "passport", "journal", "model")) {
    let turn = null;
    await step(page, where, "card", async () => {
      await newTalk(page);
      turn = await say(page, SAY[bank].pay);
      await on.sign(page).waitFor({ timeout: 15_000 });
      await toTop(turn);
    });
    await step(page, where, "code", async () => {
      await on.sign(page).click();
      await on.code(page).waitFor({ timeout: 20_000 });
      await on.phoneCode(page).waitFor({ timeout: 20_000 });
      await on.code(page).scrollIntoViewIfNeeded();
      await pause(500);
    });
    await step(page, where, "signed", async () => {
      const digits = ((await on.phoneCode(page).textContent()) ?? "").replace(/\D/g, "");
      if (mobile) await foldPhone(page); // на телефоне окно закрывает карточку: человек его сворачивает
      await on.code(page).fill(digits);
      await on.sign(page).click();
      await on.signed(page).waitFor({ timeout: 30_000 });
      // Банк исполняет через несколько секунд после подписи: на снимке нужен последний шаг пути. Не дождались — снимаем как есть и пишем.
      const reached = (...statuses) => page.waitForFunction((list) => list.includes([...document.querySelectorAll("[data-doc-status]")].at(-1)?.getAttribute("data-doc-status")), statuses, { timeout: 40_000 });
      await reached("EXECUTED").catch(async () => {
        await reached("EXECUTED", "ACCEPTED");
        notes.push(`signed · ${BANKS[bank]} · ${THEMES[theme]} · ${where.width}: банк ещё не исполнил, снято на «Принят банком»`);
      });
      await foldPhone(page);
      await toTop(on.turns(page).last());
    });
    await step(page, where, "journal", async () => {
      await page.getByRole("button", { name: "Журнал запроса" }).last().click();
      const verify = page.getByRole("button", { name: "Проверить целостность" });
      await verify.waitFor({ timeout: 15_000 });
      await verify.click();
      await pause(1200);
    });
    await closePanel(page);
    await step(page, where, "model", async () => {
      const seen = page.getByRole("button", { name: /^Что видел/ });
      // на телефоне эта строка — внутри листа «Почему так?»
      if (!(await seen.last().isVisible().catch(() => false))) {
        await page.getByRole("button", { name: "Почему так?" }).last().click();
        await seen.last().waitFor({ timeout: 10_000 });
      }
      await seen.last().click();
      await pause(900);
    });
    await closePanel(page);
    await step(page, where, "passport", async () => {
      await on.signed(page).getByRole("link", { name: /Паспорт/ }).first().click();
      await page.getByRole("heading", { name: /^Паспорт/ }).first().waitFor({ timeout: 20_000 });
      await pause(500);
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    });
  }
  await step(page, where, "fraud", async () => {
    await newTalk(page);
    const turn = await say(page, SAY[bank].fraud);
    await on.stop(page).waitFor({ timeout: 15_000 });
    await toTop(turn);
  });

  const parts = [
    ["overview", "/bank"],
    ["operations", "/statement"],
    ["reports", "/analytics"],
    ["cards", bank === "b" ? "/products" : "/products?tab=cards"],
    ["waiting", "/sign"],
    ["abilities", "/capabilities"],
  ];
  for (const [id, to] of parts) {
    if (!wants(id)) continue;
    await step(page, where, id, async () => {
      await goTo(page, to);
      await pause(900);
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    });
  }
  await page.close();
}

/** Экраны, которые не зависят от банка: два банка, табло стенда, пульт сотрудника. */
async function shared(site, context, where) {
  const { theme } = where;
  if (wants("two-banks", "two-banks-diff")) {
    const page = await context.newPage();
    await step(page, where, "two-banks", async () => {
      await page.goto(`${site.url}/two-banks?theme=${theme}`, { waitUntil: "domcontentloaded" });
      await page.getByRole("button", { name: "Заплати 800 за аренду", exact: true }).click();
      await page.getByRole("article", { name: /№/ }).nth(1).waitFor({ timeout: 40_000 });
    });
    await step(page, where, "two-banks-diff", async () => {
      if (page.url() === "about:blank") await page.goto(`${site.url}/two-banks?theme=${theme}`, { waitUntil: "domcontentloaded" });
      await page.getByRole("tab", { name: "Отличия" }).click();
      await page.getByRole("row", { name: /^Депозиты/ }).waitFor({ timeout: 20_000 });
    });
    await page.close();
  }
  const desk = async (role, section, id, act) => {
    if (!wants(id)) return;
    const page = await openDesk(context, site, role, section, theme);
    await step(page, where, id, async () => {
      await page.locator("h1, h2").first().waitFor({ timeout: 20_000 });
      await pause(900);
      if (act) await act(page);
    });
    await page.close();
  };
  await desk("admin", "overview", "desk-overview");
  await desk("admin", "journal", "desk-talks");
  await desk("security", "journal", "desk-talk", async (page) => {
    const rows = page.getByRole("button", { name: /за аренду/ });
    const masked = rows.filter({ hasText: /контрагент/ }); // лучше строка, где имя заменено меткой
    await rows.first().waitFor({ timeout: 20_000 });
    await ((await masked.count()) ? masked : rows).first().click();
    await pause(1200);
  });
  await desk("security", "stop", "desk-stop");
  await desk("admin", "clients", "desk-guests", async (page) => {
    await page.getByText("Гости сайта").first().scrollIntoViewIfNeeded();
    await pause(300);
  });
}

/**
 * Табло стенда: настоящий стенд живёт вместе с ботом Telegram, а токена здесь нет и быть не должно. Поэтому экран снимается
 * на заглушке API (`npm run build:mock`), и подпись под снимком об этом говорит.
 */
async function stand(context, where, mock) {
  const page = await context.newPage();
  await step(page, where, "stand", async () => {
    if (!mock) throw new Error("сборка на заглушке не собралась: node node_modules/vite/bin/vite.js build --mode mock --outDir dist-mock");
    await page.goto(`${mock}/login?theme=${where.theme}`, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
    await on.field(page).waitFor({ timeout: 20_000 });
    await goTo(page, "/stand");
    await page.getByText("Денег ушло без подписи").first().waitFor({ timeout: 20_000 });
    await pause(700);
  });
  await page.close();
}

/** Просмотр сборки на заглушке: нужен только табло стенда. Не собралась — null. */
async function startMock() {
  try {
    ensureDist(true);
  } catch {
    return null;
  }
  const port = await new Promise((done, fail) => {
    const probe = net.createServer();
    probe.once("error", fail);
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => done(port));
    });
  });
  const child = spawn(process.execPath, ["node_modules/vite/bin/vite.js", "preview", "--mode", "mock", "--outDir", "dist-mock", "--port", String(port), "--strictPort"], { cwd: webDir, stdio: "ignore" });
  const stop = () => child.kill();
  process.once("exit", stop);
  const url = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 120; i++) {
    try {
      if ((await fetch(url)).ok) return { url, stop };
    } catch {
      /* ещё поднимается */
    }
    await pause(500);
  }
  stop();
  return null;
}

const esc = (text) => text.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

function commit() {
  try {
    return execFileSync("git", ["rev-parse", "--short", "HEAD"], { cwd: repoRoot, encoding: "utf-8" }).trim();
  } catch {
    return "";
  }
}

/** Страница со всеми снимками: по экранам, в каждом — банк, тема и ширина подписаны. */
function writeIndex() {
  const files = Object.entries(shots).filter(([name]) => existsSync(path.join(outDir, name)));
  const order = (s) => [s.bank ?? "", -s.width, s.theme].join(" ");
  const when = new Date().toLocaleString("ru-RU", { timeZone: "Europe/Minsk", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  const has = SCREENS.filter((s) => files.some(([, f]) => f.id === s.id));
  const part = (s) => {
    const own = files.filter(([, f]) => f.id === s.id).sort((x, y) => order(x[1]).localeCompare(order(y[1])));
    const groups = s.one ? [[null, own]] : Object.keys(BANKS).map((b) => [b, own.filter(([, f]) => f.bank === b)]);
    const pictures = (list) =>
      list
        .map(([name, f]) => {
          const caption = `${SIZES[f.width]?.title ?? f.width} · ${THEMES[f.theme]}`;
          return `<figure data-w="${f.width}"><a href="${name}"><img src="${name}" alt="${esc(`${s.title}: ${f.bank ? `${BANKS[f.bank]}, ` : ""}${caption}`)}" loading="lazy"></a><figcaption>${caption}</figcaption></figure>`;
        })
        .join("\n");
    return `<section id="${s.id}"><h2>${esc(s.title)}</h2><p>${esc(s.about)}</p>${groups
      .filter(([, list]) => list.length)
      .map(([b, list]) => `${b ? `<h3>${BANKS[b]}</h3>` : ""}<div class="row">${pictures(list)}</div>`)
      .join("")}</section>`;
  };
  const list = (title, items) => (items.length ? `<h3>${title}</h3><ul>${items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "");
  const html = `<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Снимки главных экранов</title>
<style>
:root{--bg:#f4f4f2;--ink:#191a1c;--soft:#5d6066;--line:#d9d9d5}
@media (prefers-color-scheme:dark){:root{--bg:#141517;--ink:#ececec;--soft:#9b9fa6;--line:#2c2e32}}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "Segoe UI",system-ui,sans-serif;display:grid;grid-template-columns:250px 1fr}
nav{position:sticky;top:0;align-self:start;height:100vh;overflow:auto;padding:28px 20px;box-sizing:border-box;border-right:1px solid var(--line);font-size:14px}
nav b{display:block;margin-bottom:12px;font-size:16px}nav a{display:block;padding:3px 0;color:inherit;text-decoration:none}nav a:hover{text-decoration:underline}
main{padding:28px 36px 80px;min-width:0}h1{margin:0 0 4px;font-size:30px}h2{margin:56px 0 2px;font-size:24px}h3{margin:20px 0 8px;font-size:16px}
p{margin:0;color:var(--soft)}.row{display:flex;flex-wrap:wrap;gap:18px;align-items:flex-start}
figure{margin:0}figure img{display:block;border:1px solid var(--line);border-radius:6px;background:#8882}
figure[data-w="1440"] img{width:560px;height:350px}figure[data-w="390"] img{width:162px;height:350px}
figcaption{margin-top:5px;font-size:13px;color:var(--soft)}ul{margin:0;padding-left:20px}
@media (max-width:900px){body{display:block}nav{position:static;height:auto;border:0}main{padding:16px}figure[data-w="1440"] img{width:100%;height:auto}}
</style></head><body>
<nav><b>Снимки</b>${has.map((s) => `<a href="#${s.id}">${esc(s.title)}</a>`).join("")}<a href="show.html">Показ по шагам</a></nav>
<main><h1>Снимки главных экранов</h1><p>Снято ${when}, фиксация ${commit() || "—"}. Снимков: ${files.length}. Учебные банки; люди, компании и деньги вымышлены.</p>
${has.map(part).join("\n")}
<section id="log"><h2>Что снято и что пропущено</h2><p>Экранов ${has.length} из ${SCREENS.length}, снимков ${files.length}.</p>${list("Пропущено в последнем прогоне", skipped)}${list("Замечания проверки в последнем прогоне", notes)}</section>
</main></body></html>
`;
  writeFileSync(path.join(outDir, "index.html"), html, "utf-8");
  writeFileSync(listFile, JSON.stringify(shots, null, 1), "utf-8");
  return files;
}

const started = Date.now();
const site = await startSite();
const mock = wants("stand") ? await startMock() : null;
let browser;
try {
  browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
  await warmUp(browser, site);
  for (const width of widths) {
    for (const theme of themes) {
      const size = SIZES[width];
      const mobile = width < 600;
      const open = async () => {
        const context = await browser.newContext({ viewport: { width: size.width, height: size.height }, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2, locale: "ru-RU", timezoneId: "Europe/Minsk", colorScheme: theme, reducedMotion: "reduce" });
        context.setDefaultNavigationTimeout(180_000); // занятый компьютер открывает страницу не сразу
        return context;
      };
      const clientIds = SCREENS.filter((s) => !s.one).map((s) => s.id);
      for (const bank of wants(...clientIds) ? banks : []) {
        const context = await open();
        try {
          await client(site, context, { bank, theme, width, size, mobile });
        } catch (e) {
          skipped.push(`${BANKS[bank]} · ${THEMES[theme]} · ${width}: прогон прерван — ${String(e?.message ?? e).split("\n")[0].slice(0, 160)}`);
        }
        await context.close();
        console.log(`${BANKS[bank]}, ${THEMES[theme]}, ${width}: всего снято ${taken}, пропущено ${skipped.length} (${Math.round((Date.now() - started) / 1000)} с)`);
      }
      if (wants(...SCREENS.filter((s) => s.one).map((s) => s.id))) {
        const context = await open();
        try {
          const where = { bank: null, theme, width, size, mobile };
          await shared(site, context, where);
          if (wants("stand")) await stand(context, where, mock?.url);
        } catch (e) {
          skipped.push(`общие экраны · ${THEMES[theme]} · ${width}: прогон прерван — ${String(e?.message ?? e).split("\n")[0].slice(0, 160)}`);
        }
        await context.close();
        console.log(`Общие экраны, ${THEMES[theme]}, ${width}: всего снято ${taken}, пропущено ${skipped.length}`);
      }
    }
  }
} finally {
  await browser?.close();
  mock?.stop();
  site.stop();
}
for (const name of whole ? Object.keys(before) : []) {
  if (!shots[name] && /^[\w-]+\.png$/.test(name)) rmSync(path.join(outDir, name), { force: true });
}
const files = writeIndex();
const mb = files.reduce((sum, [name]) => sum + statSync(path.join(outDir, name)).size, 0) / 1048576;
console.log(`\nСнято: ${taken}. Всего в ${path.relative(repoRoot, outDir).replaceAll("\\", "/")}: ${files.length} снимков, ${mb.toFixed(1)} МБ. Страница — index.html`);
console.log(skipped.length ? `Пропущено (${skipped.length}):\n  ${skipped.join("\n  ")}` : "Пропущенных нет.");
console.log(notes.length ? `Замечания (${notes.length}):\n  ${notes.join("\n  ")}` : "Обрезанного и перекрытого нет.");
console.log(skipped.length ? "SHOTS=FAIL" : "SHOTS=OK");
process.exitCode = skipped.length ? 1 : 0;
