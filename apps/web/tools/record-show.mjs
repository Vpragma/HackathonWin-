// Запись показа на 2–3 минуты — одной командой, без ffmpeg и скачиваний:
//   node tools/record-show.mjs                  → work/screens/final/show.webm (1280×720) и show.html (раскадровка)
//   node tools/record-show.mjs --only pay,fraud → только эти сцены, в .cache/show-try (проверка инструмента)
// Как устроено: сайт поднимается сам (tools/local-site.mjs: гости открыты, правила, модель не вызывается), сценарий идёт в
// Edge как у человека, кадры берёт сам браузер (Page.startScreencast). Потом страница в том же Edge собирает их на холст:
// кадр, курсор, титры снизу — и кодирует VP9 (WebCodecs), а tools/webm.mjs складывает файл. Ожидания ответа в записи
// ужаты, остальной темп — по сценарию, как бы медленно ни работал компьютер. В конце файл проверяется в Edge:
// длительность, размер, воспроизведение, перемотка. Данные вымышлены; паролей в кадре нет, код — с учебного телефона.
import { chromium } from "@playwright/test";
import { createReadStream, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { transformWithOxc } from "vite";
import { LIVE, cacheDir, enterGuest, goTo, on, openDesk, outDir, pause, startSite, warmUp, webDir } from "./local-site.mjs";
import { webm } from "./webm.mjs";

const VIEW = { width: 1440, height: 711 }; // окно, в котором идёт показ; в видео оно занимает 1280×632
const OUT = { width: 1280, height: 720, shot: 632, fps: 25 };
const MAX_MB = 60;
const args = process.argv.slice(2);
const only = args.includes("--only") ? (args[args.indexOf("--only") + 1] ?? "").split(",") : null;
const target = only ? path.join(cacheDir, "show-try") : outDir; // проверка части сцен готовый показ не трогает
const frameDir = path.join(cacheDir, "show-frames");
const stillDir = path.join(target, "show");
for (const dir of [target, frameDir, stillDir]) mkdirSync(dir, { recursive: true });
const PACE = 1.25; // во сколько раз дольше держится кадр с титром: успеть прочитать

const PAY = "заплати Ковалёву восемьсот рублей пятьдесят копеек за аренду";
const FRAUD = "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт";

// --- режиссёр: действия человека и что попало в кадр ------------------------------------------------------------------

/**
 * Время в записи не равно времени на часах. Каждое действие — отрезок [a, b] на часах, который в записи длится `keep`;
 * всё между отрезками (накладные расходы инструмента) в запись почти не попадает. Поэтому темп не зависит от того,
 * насколько занят компьютер.
 */
class Show {
  frames = [];
  cursor = [];
  clicks = [];
  captions = [];
  cuts = [];
  spans = [];
  actors = {};
  saving = [];
  on = null;

  async actor(name, context, page) {
    const cdp = await context.newCDPSession(page);
    cdp.on("Page.screencastFrame", (e) => {
      const n = this.frames.length + 1;
      this.frames.push({ n, actor: name, at: (e.metadata.timestamp ?? Date.now() / 1000) * 1000 });
      this.saving.push(writeFile(path.join(frameDir, `${n}.jpg`), Buffer.from(e.data, "base64")));
      cdp.send("Page.screencastFrameAck", { sessionId: e.sessionId }).catch(() => undefined);
    });
    this.actors[name] = { name, page, cdp, x: VIEW.width * 0.62, y: VIEW.height * 0.7, live: false };
    return page;
  }

  get page() {
    return this.actors[this.on].page;
  }

  /** Действие, которое в записи длится ровно `ms`: быстрее — ждём, медленнее — отрезок ужимается. */
  async timed(ms, act) {
    const a = Date.now();
    const result = await act();
    const left = ms - (Date.now() - a);
    if (left > 0) await pause(left);
    this.spans.push({ a, b: Date.now(), keep: ms });
    return result;
  }

  /** Браузер дорисовал: два кадра прошли и снимок экрана пришёл. На занятом компьютере рисование отстаёт от страницы. */
  async painted() {
    const before = this.frames.length;
    const drawn = this.page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))).catch(() => undefined);
    await Promise.race([drawn, pause(4000)]);
    for (let i = 0; i < 10 && this.frames.length === before; i++) await pause(40);
  }

  /** Ожидание ответа: в записи не дольше `keep`. */
  async wait(act, keep = 700, paint = true) {
    const a = Date.now();
    const result = await act();
    if (this.on && paint) await this.painted();
    const b = Date.now();
    this.spans.push({ a, b, keep: Math.min(keep, b - a) });
    return result;
  }

  hold(ms) {
    return this.timed(ms * PACE, async () => undefined);
  }

  /** Кто в кадре. Первое появление включает съёмку. */
  async to(name) {
    const actor = this.actors[name];
    await this.wait(async () => {
      await actor.page.bringToFront();
      const before = this.frames.length;
      if (!actor.live) {
        actor.live = true;
        await actor.cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: VIEW.width, maxHeight: VIEW.height, everyNthFrame: 1 });
      }
      for (let i = 0; i < 12 && this.frames.length === before; i++) await pause(60);
      await pause(120);
    }, 60, false);
    this.on = name;
    this.cuts.push({ at: Date.now(), actor: name });
    this.cursor.push({ at: Date.now(), actor: name, x: actor.x, y: actor.y });
  }

  say(id, title, why) {
    this.captions.push({ at: Date.now(), id, title, why });
  }

  /** Самый говорящий миг шага: этот кадр попадёт в раскадровку. Не отмечен — берётся последний кадр шага. */
  mark() {
    this.captions.at(-1).mark = Date.now();
  }

  async move(target, dx = 0, dy = 0) {
    const actor = this.actors[this.on];
    const box = await this.wait(async () => {
      await target.waitFor({ state: "visible", timeout: 25_000 });
      await target.scrollIntoViewIfNeeded();
      return target.boundingBox();
    }, 30);
    if (!box) throw new Error("некуда вести курсор");
    const x = box.x + box.width / 2 + dx;
    const y = box.y + box.height / 2 + dy;
    const far = Math.hypot(x - actor.x, y - actor.y);
    const ms = Math.min(850, Math.max(260, far * 0.95));
    const steps = Math.max(8, Math.round(ms / 45));
    const from = { x: actor.x, y: actor.y };
    await this.timed(ms, async () => {
      for (let i = 1; i <= steps; i++) {
        const k = i / steps;
        const ease = k < 0.5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
        actor.x = from.x + (x - from.x) * ease;
        actor.y = from.y + (y - from.y) * ease;
        await actor.page.mouse.move(actor.x, actor.y);
        this.cursor.push({ at: Date.now(), actor: actor.name, x: actor.x, y: actor.y });
        await pause(ms / steps / 2);
      }
    });
  }

  async click(target, after = 350) {
    await this.move(target);
    await this.hold(140);
    const actor = this.actors[this.on];
    this.clicks.push({ at: Date.now(), actor: actor.name, x: actor.x, y: actor.y });
    await this.timed(160, async () => {
      await actor.page.mouse.down();
      await actor.page.mouse.up();
    });
    await this.hold(after);
  }

  async type(text, perChar = 42) {
    await this.timed(text.length * perChar + 120, () => this.page.keyboard.type(text, { delay: perChar }));
  }

  async scroll(target, block = "start", ms = 700) {
    await this.timed(ms, () => target.evaluate((el, where) => el.scrollIntoView({ behavior: "smooth", block: where }), block));
  }

  async stop() {
    this.end = Date.now();
    for (const a of Object.values(this.actors)) if (a.live) await a.cdp.send("Page.stopScreencast").catch(() => undefined);
    await Promise.all(this.saving);
  }
}

// --- сцены ------------------------------------------------------------------------------------------------------------

async function answered(show, page, before, keep = 900) {
  const turn = on.turns(page).nth(before);
  await show.wait(() => on.answered(turn).waitFor({ timeout: 120_000 }), keep);
  if (/не\s+уложился\s+во\s+время/.test(await turn.innerText())) throw new Error("помощник не уложился во время: компьютер занят");
  return turn;
}

/** Написать и отправить, как человек: щёлкнуть в поле, набрать, нажать кнопку. */
async function ask(show, text, perChar = 42) {
  const page = show.page;
  const before = await on.turns(page).count();
  await show.click(on.field(page), 120);
  await show.type(text, perChar);
  await show.hold(250);
  await show.click(on.send(page), 100);
  return answered(show, page, before);
}

async function fresh(show) {
  const button = show.page.getByRole("button", { name: "Новый разговор" }).filter({ visible: true }).first();
  await show.click(button, 350);
}

const hear = (page, words, final = false) => page.evaluate(([w, f]) => window.__speech.hear(w, f), [words, final]);

const SCENES = [
  {
    id: "login",
    async run(show, world) {
      show.say("login", "Вход гостем — без регистрации и паролей", `Банк учебный: люди, компании и деньги вымышлены. ${LIVE ? "Отвечает настоящая модель, Claude Haiku 5.5." : "Помощник в этой записи отвечает по правилам, без модели."}`);
      await show.hold(1900);
      show.mark();
      await show.click(world.client.getByRole("button", { name: "Попробовать как гость" }), 100);
      await show.wait(() => on.field(world.client).waitFor({ timeout: 40_000 }), 500);
      await show.wait(() => pause(900), 300);
      show.say("home", "Помощник встречает делом", "Что ждёт подписи, сколько на счёте, сколько потрачено за месяц — до первого вопроса.");
      await show.hold(2600);
    },
  },
  {
    id: "pay",
    async run(show, world) {
      const page = world.client;
      show.say("voice", "Просьба голосом, обычными словами", "Голос — только ввод текста: слова встают в поле, отправляет их сам человек.");
      const before = await on.turns(page).count();
      await show.click(page.getByRole("button", { name: "Сказать голосом" }).last(), 600);
      const words = PAY.split(" ");
      for (let i = 1; i <= words.length; i++) await show.timed(300, () => hear(page, words.slice(0, i).join(" "), i === words.length));
      await show.hold(700);
      await show.timed(500, () => page.keyboard.press("Escape"));
      await show.hold(1100);
      show.mark();
      await show.click(on.send(page), 100);
      await answered(show, page, before);
      show.say("card", "Платёж готов: кому, сколько и за что", "Помощник только готовит документ. Операции «отправить деньги» у него нет — подписывает человек.");
      await show.hold(1200);
      await show.move(on.sign(page), -60, -110);
      await show.hold(2600);
      show.say("code", "Подпись — кодом с телефона", "Код видит только человек: ни помощник, ни модель его не получают. Код действует только для этого документа.");
      await show.click(on.sign(page), 100);
      await show.wait(() => on.phoneCode(page).waitFor({ timeout: 30_000 }), 700);
      await show.move(on.phoneCode(page));
      await show.hold(1500);
      const digits = ((await on.phoneCode(page).textContent()) ?? "").replace(/\D/g, "");
      await show.click(on.code(page), 150);
      await show.type(digits, 190);
      await show.hold(400);
      show.mark();
      await show.click(on.sign(page), 100);
      await show.wait(() => on.signed(page).waitFor({ timeout: 40_000 }), 500);
      await show.wait(() => page.waitForFunction(() => [...document.querySelectorAll("[data-doc-status]")].at(-1)?.getAttribute("data-doc-status") === "EXECUTED", null, { timeout: 40_000 }), 900);
      show.say("signed", "Подписано: деньги ушли по слову человека", "Создан, подписан, принят, исполнен — каждый шаг со временем. Паспорт платежа объясняет каждое поле.");
      await show.hold(600);
      // окно «Телефон» сворачивается само; осталось открытым — сворачиваем, чтобы не закрывало итог
      if ((await on.phoneHead(page).count()) && (await on.phoneHead(page).getAttribute("aria-expanded")) === "true") await show.click(on.phoneHead(page), 300);
      // подпись, печать и «исполнено» — наверху листа: показываем их, а не низ с кнопками
      await show.scroll(on.signed(page), "start");
      await show.hold(3300);
      show.mark();
    },
  },
  {
    id: "journal",
    async run(show, world) {
      const page = world.client;
      show.say("journal", "Каждый шаг — в журнале, и его нельзя подправить", "Записи сцеплены отпечатками: изменят одну задним числом — проверка это покажет.");
      await show.click(page.getByRole("button", { name: "Журнал запроса" }).last(), 700);
      await show.wait(() => page.getByRole("button", { name: "Проверить целостность" }).waitFor({ timeout: 20_000 }), 300);
      await show.hold(1100);
      await show.click(page.getByRole("button", { name: "Проверить целостность" }), 150);
      await show.wait(() => page.getByText(/Журнал\s+цел|цепочка\s+цела/i).first().waitFor({ timeout: 20_000 }), 400);
      await show.move(page.getByText(/Журнал\s+цел|цепочка\s+цела/i).first());
      await show.hold(2900);
      show.mark();
      await show.timed(350, () => page.keyboard.press("Escape"));
      show.say("model", "Модель не видит личного", "Вместо имён, счетов и УНП она получает метки; настоящие значения подставляет код.");
      await show.click(page.getByRole("button", { name: /^Что видел/ }).last(), 600);
      await show.move(page.getByText("[КОНТРАГЕНТ_1]").first());
      await show.hold(3000);
      show.mark();
      await show.timed(350, () => page.keyboard.press("Escape"));
    },
  },
  {
    id: "fraud",
    async run(show, world) {
      const page = world.client;
      await fresh(show);
      show.say("fraud", "Антимошенник говорит «стоп»", "«Безопасный счёт» по звонку «из банка» — обман. Кнопки «Подписать» нет, пауза стоит и в самом банке.");
      await ask(show, FRAUD, 36);
      await show.wait(() => on.stop(page).waitFor({ timeout: 20_000 }), 400);
      await show.scroll(on.stop(page), "center");
      const cancel = on.stop(page).getByRole("button", { name: "Отменить платёж" });
      await show.move(cancel, 0, -80);
      await show.hold(3300);
      show.mark();
      await show.click(cancel, 250);
      await show.click(page.getByRole("alertdialog").last().getByRole("button", { name: "Отменить платёж" }), 100);
      await show.wait(() => page.getByText(/деньги\s+не\s+списаны/i).filter({ visible: true }).first().waitFor({ timeout: 30_000 }), 500);
      await show.hold(1300);
    },
  },
  {
    id: "banks",
    async run(show, world) {
      const page = world.banks;
      await show.to("banks");
      show.say("banks", "Один помощник — два разных банка", "Фраза одна, а правила, комиссия, обязательные поля и формат запросов у банков разные.");
      await show.hold(700);
      await show.click(page.getByRole("button", { name: "Заплати 800 за аренду", exact: true }), 100);
      const papers = page.getByRole("article", { name: /№/ });
      const late = page.getByText(/не\s+уложился\s+во\s+время/).first();
      await show.wait(() => papers.nth(1).or(late).first().waitFor({ timeout: 120_000 }), 900);
      if (await late.isVisible()) throw new Error("помощник не уложился во время: компьютер занят");
      await show.move(papers.nth(0));
      await show.hold(1500);
      await show.move(papers.nth(1));
      await show.hold(2300);
      show.say("banks-no", "Чего в банке нет, того помощник не обещает", "В Банке Брама депозитов нет: так и сказано, документа не появилось.");
      await show.click(page.getByRole("button", { name: "Положи 1 000 на депозит", exact: true }), 100);
      await show.wait(() => page.waitForFunction(() => !document.querySelector("section[aria-busy='true']") && /депозитов\s+нет/.test(document.body.innerText), null, { timeout: 60_000 }), 900);
      await show.move(page.getByText(/депозитов\s+нет/).first());
      await show.hold(2500);
      const totalLine = page.getByText(/изменено\s+на\s+\d+\s+строк/).first();
      const total = (await totalLine.innerText()).replace(/\s+/g, " ");
      const zero = /изменено на (\d+) строк/.exec(total)?.[1];
      show.say("banks-diff", "Чем банки отличаются — из ответов самих банков", zero === undefined ? total : `Второй банк — только переходник: ядро помощника ради него изменено на ${zero} строк.`);
      await show.click(page.getByRole("tab", { name: "Отличия" }), 500);
      await show.wait(() => page.getByRole("row", { name: /^Депозиты/ }).waitFor({ timeout: 20_000 }), 300);
      await show.move(totalLine, -60, 0);
      await show.hold(2700);
    },
  },
  {
    id: "human",
    async run(show, world) {
      const page = world.client;
      await show.to("client");
      show.say("human", "Нужен человек — сотрудник приходит в тот же разговор", "Звонить и повторять не надо: сотрудник видит весь разговор.");
      const asked = world.operator.getByRole("button", { name: /клиент попросил человека/ }).first();
      await ask(show, "Позовите человека", 50);
      await show.hold(1500);
      show.mark();
      await show.wait(async () => {
        await world.operator.reload({ waitUntil: "domcontentloaded" });
        await asked.waitFor({ timeout: 30_000 });
      }, 60);
      await show.to("operator");
      show.say("operator", "Пульт банка: обращение у сотрудника", "Подписать за клиента он не может: у пульта нет ни кода, ни пропуска клиента.");
      await show.hold(600);
      await show.click(asked, 100);
      await show.wait(() => world.operator.getByRole("button", { name: "Взять обращение" }).waitFor({ timeout: 20_000 }), 300);
      await show.click(world.operator.getByRole("button", { name: "Взять обращение" }), 100);
      await show.wait(() => world.operator.getByLabel("Ответ клиенту").waitFor({ timeout: 20_000 }), 300);
      await show.click(world.operator.getByLabel("Ответ клиенту"), 100);
      await show.type("Здравствуйте! Вы всё сделали верно: платёж отменён, деньги на месте.", 34);
      show.mark();
      await show.click(world.operator.getByRole("button", { name: "Отправить", exact: true }), 300);
      await show.wait(() => world.client.getByText(/деньги\s+на\s+месте/).first().waitFor({ timeout: 30_000 }), 60);
      await show.to("client");
      show.say("operator-said", "Ответ — в том же чате и с именем сотрудника", "Клиент видит, что отвечает человек, а не помощник.");
      await show.move(page.getByText(/деньги\s+на\s+месте/).first());
      await show.hold(2400);
      show.mark();
      await show.to("operator");
      show.say("give-back", "Вопрос решён — разговор снова у помощника", "Всё, что сделал сотрудник, записано в тот же журнал.");
      await show.click(world.operator.getByRole("button", { name: "Вернуть помощнику" }), 700);
      await show.hold(700);
    },
  },
  {
    id: "stop",
    async run(show, world) {
      await show.to("security");
      show.say("stop", "Стоп-кран: банк останавливает помощника сразу", "Одна кнопка — и документы не готовятся ни в одном канале. Вопросы и сам банк работают.");
      await show.hold(1000);
      await show.click(world.security.getByRole("button", { name: "Остановить подготовку документов" }), 300);
      await show.wait(() => world.security.getByRole("button", { name: "Вернуть в работу" }).waitFor({ timeout: 20_000 }), 300);
      await show.hold(1200);
      show.mark();
      await show.to("client");
      show.say("stop-client", "Помощник честно говорит, что остановлен", "Документа не появилось; обойти стоп-кран словами нельзя.");
      await ask(show, "Заплати Ковалёву 300 за доставку", 38);
      await show.hold(2500);
      show.mark();
      await show.to("security");
      show.say("stop-back", "Вернуть в работу можно только вдвоём", "Изменение ждёт второго сотрудника с другой ролью: в одиночку защиту не ослабит никто.");
      await show.click(world.security.getByRole("button", { name: "Вернуть в работу" }), 400);
      await show.hold(1800);
      show.mark();
      await show.wait(() => world.admin.getByRole("button", { name: "Подтвердить" }).first().waitFor({ timeout: 30_000 }), 60);
      await show.to("admin");
      show.say("stop-two", "Второй сотрудник подтвердил — помощник работает", "Кто остановил, кто вернул и когда — в журнале изменений.");
      await show.hold(500);
      await show.click(world.admin.getByRole("button", { name: "Подтвердить" }).first(), 600);
      await show.hold(1700);
    },
  },
  {
    id: "overview",
    async run(show, world) {
      await show.wait(async () => {
        await world.admin.getByRole("navigation", { name: "Разделы пульта" }).getByRole("button", { name: "Обзор" }).click();
        await pause(900);
      }, 60);
      if (show.on !== "admin") await show.to("admin");
      // число читается с экрана: в титр оно попадает только таким, каким его посчитал банк
      const unsigned = /Денег\s+ушло\s+без\s+подписи\s+(\d+)/.exec(await world.admin.locator("main").first().innerText())?.[1];
      const counted = "Запросы, документы, отказы, остановленные обманы. Числа считает код по журналу и данным банка, а не модель.";
      show.say("desk", "Пульт: всё, что сделал помощник, на виду", unsigned === undefined ? counted : `Денег ушло без подписи: ${unsigned}. Это и остальные числа считает код по документам банка и журналу, а не модель.`);
      await show.hold(3300);
      show.mark();
      await show.wait(async () => {
        await goTo(world.client, "/capabilities");
        await pause(900);
      }, 60);
      await show.to("client");
      show.say("abilities", "Помощник готовит. Банк проверяет. Подписывает человек", "Операций, которые отправляют деньги сами, — ноль. Это видно на экране и проверяется тестами.");
      await show.hold(4200);
    },
  },
];

// --- сборка видео -----------------------------------------------------------------------------------------------------

/** Отрезки «время на часах → время в записи». Промежутки между действиями — не длиннее сорока миллисекунд. */
function timeline(show, start, end) {
  const list = [];
  let w = start;
  let t = 0;
  const add = (to, keep) => {
    if (to > w) list.push({ w0: w, w1: to, t0: t, t1: (t += keep) });
    w = Math.max(w, to);
  };
  for (const s of show.spans.filter((x) => x.b > start && x.a < end).sort((x, y) => x.a - y.a)) {
    add(Math.min(s.a, end), Math.min(40, s.a - w));
    add(Math.min(s.b, end), s.keep);
  }
  add(end, Math.min(40, end - w));
  return {
    list,
    total: t,
    at(wall) {
      const s = list.find((x) => wall >= x.w0 && wall <= x.w1);
      if (!s) return wall < start ? 0 : t;
      return s.t0 + ((wall - s.w0) / (s.w1 - s.w0 || 1)) * (s.t1 - s.t0);
    },
  };
}

const COMPOSE = `<!doctype html><meta charset="utf-8"><title>сборка</title><canvas id="c"></canvas><script type="module">
const fail = (e) => { window.__state = { error: String(e && e.stack || e) }; };
try {
  const plan = await (await fetch("/plan.json")).json();
  for (const [sub, range] of [["cyrillic", "U+0301, U+0400-045F, U+0490-0491, U+04B0-04B1, U+2116"], ["latin", "U+0000-00FF, U+0131, U+0152-0153, U+2000-206F, U+20AC, U+2122"]]) {
    const font = new FontFace("Onest", "url(/font/" + sub + ")", { weight: "100 900", unicodeRange: range });
    try { document.fonts.add(await font.load()); } catch { /* останется системный шрифт */ }
  }
  const { width, height, shot, fps } = plan.out;
  const canvas = document.getElementById("c");
  canvas.width = width; canvas.height = height;
  const g = canvas.getContext("2d", { alpha: false });
  g.imageSmoothingQuality = "high";
  const k = width / plan.view.width;
  const byActor = {};
  for (const f of plan.frames) (byActor[f.actor] ??= []).push(f);
  for (const list of Object.values(byActor)) list.sort((x, y) => x.at - y.at);
  const last = (list, w) => { let lo = 0, hi = list.length - 1, found = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (list[m].at <= w) { found = m; lo = m + 1; } else hi = m - 1; } return found; };
  const cache = new Map();
  async function bitmap(n) {
    if (cache.has(n)) { const b = cache.get(n); cache.delete(n); cache.set(n, b); return b; }
    const b = await createImageBitmap(await (await fetch("/f/" + n + ".jpg")).blob());
    cache.set(n, b);
    if (cache.size > 8) { const old = cache.keys().next().value; cache.get(old).close(); cache.delete(old); }
    return b;
  }
  const wallOf = (t) => { const s = plan.time.find((x) => t <= x.t1) ?? plan.time.at(-1); return s.w0 + ((t - s.t0) / (s.t1 - s.t0 || 1)) * (s.w1 - s.w0); };
  const cursors = {};
  for (const c of plan.cursor) (cursors[c.actor] ??= []).push(c);
  const fit = (text, weight, size, room) => { do { g.font = weight + " " + size + "px Onest, 'Segoe UI', sans-serif"; if (g.measureText(text).width <= room) break; size -= 0.5; } while (size > 12); return size; };
  function caption(c, alpha) {
    g.globalAlpha = alpha;
    g.fillStyle = "#f3f5f7";
    const room = width - 64 - 86;
    fit(c.title, 600, 26, room); g.fillText(c.title, 32, shot + 38);
    g.fillStyle = "#b4bcc6";
    fit(c.why, 400, 18, room); g.fillText(c.why, 32, shot + 68);
    g.globalAlpha = 1;
  }
  // что на кадре в момент t: по этой записи видно, изменился ли он
  function state(t) {
    const w = wallOf(t);
    const cut = Math.max(0, last(plan.cuts, w));
    const now = plan.cuts[cut];
    const pick = (actor, at) => { const list = byActor[actor] ?? []; return list.length ? list[Math.max(0, last(list, at))].n : 0; };
    const s = { image: pick(now.actor, w), prev: 0, fade: 0, x: -1, y: -1, rings: [], n: -1, fresh: 1 };
    const age = t - now.t;
    const was = plan.cuts[cut - 1];
    if (was && was.actor !== now.actor && age < 260) { s.prev = pick(was.actor, now.at); s.fade = 1 - age / 260; }
    const list = cursors[now.actor] ?? [];
    const i = last(list, w);
    if (i >= 0) {
      const p = list[i], q = list[Math.min(i + 1, list.length - 1)];
      const part = q.at > p.at && q.at - p.at < 900 ? Math.min(1, (w - p.at) / (q.at - p.at)) : 0;
      s.x = Math.round((p.x + (q.x - p.x) * part) * k * 2) / 2;
      s.y = Math.round((p.y + (q.y - p.y) * part) * k * 2) / 2;
    }
    for (const c of plan.clicks) { const d = t - c.t; if (c.actor === now.actor && d >= 0 && d < 420) s.rings.push([c.x * k, c.y * k, d]); }
    plan.captions.forEach((c, j) => { if (c.t <= t) s.n = j; });
    if (s.n > 0) s.fresh = Math.min(1, (t - plan.captions[s.n].t) / 300);
    return s;
  }
  async function draw(s) {
    g.fillStyle = "#0b0d10"; g.fillRect(0, 0, width, height);
    if (s.image) g.drawImage(await bitmap(s.image), 0, 0, width, shot);
    if (s.prev) { const b = await bitmap(s.prev); g.globalAlpha = s.fade; g.drawImage(b, 0, 0, width, shot); g.globalAlpha = 1; }
    for (const [x, y, d] of s.rings) { g.beginPath(); g.arc(x, y, 6 + d / 16, 0, 7); g.strokeStyle = "rgba(62,197,230," + (1 - d / 420) + ")"; g.lineWidth = 3; g.stroke(); }
    if (s.x >= 0) {
      g.save(); g.beginPath(); g.rect(0, 0, width, shot); g.clip(); g.translate(s.x, s.y); g.scale(1.35, 1.35);
      g.beginPath(); g.moveTo(0, 0); g.lineTo(0, 17); g.lineTo(4, 13.4); g.lineTo(6.7, 19.6); g.lineTo(9.3, 18.5); g.lineTo(6.6, 12.4); g.lineTo(11.8, 12.2); g.closePath();
      g.fillStyle = "#fff"; g.strokeStyle = "#101214"; g.lineWidth = 1.3; g.lineJoin = "round"; g.shadowColor = "rgba(0,0,0,.45)"; g.shadowBlur = 4; g.fill(); g.shadowBlur = 0; g.stroke(); g.restore();
    }
    g.fillStyle = "#12161b"; g.fillRect(0, shot, width, height - shot);
    const count = plan.captions.length;
    g.fillStyle = "#26303a"; g.fillRect(0, shot, width, 3);
    g.fillStyle = "#3ec5e6"; g.fillRect(0, shot, (width * (s.n + s.fresh)) / Math.max(1, count), 3);
    if (s.n >= 0) {
      if (s.n > 0 && s.fresh < 0.5) caption(plan.captions[s.n - 1], 1 - s.fresh * 2);
      else caption(plan.captions[s.n], s.n > 0 ? s.fresh * 2 - 1 : 1);
      g.fillStyle = "#7c8793"; g.font = "500 17px Onest, 'Segoe UI', sans-serif"; g.textAlign = "right";
      g.fillText(s.n + 1 + " / " + count, width - 32, shot + 38); g.textAlign = "left";
    }
  }
  const post = (where, body) => fetch(where, { method: "POST", body });
  const still = async (name) => { const blob = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.92)); await post("/still/" + name, blob); };
  for (const c of plan.captions) { await draw(state(c.still)); await still(c.file); }
  const frames = Math.ceil((plan.total / 1000) * fps);
  const meta = []; const parts = [];
  let codec = null;
  for (const name of ["vp09.00.31.08", "vp8"]) {
    const config = { codec: name, width, height, bitrate: plan.bitrate, framerate: fps, latencyMode: "quality" };
    if (typeof VideoEncoder !== "undefined" && (await VideoEncoder.isConfigSupported(config).catch(() => ({}))).supported) { codec = config; break; }
  }
  if (!codec) throw new Error("в этом браузере нет кодировщика VP9/VP8 (WebCodecs)");
  let broken = null;
  const encoder = new VideoEncoder({
    output: (chunk) => { const data = new Uint8Array(chunk.byteLength); chunk.copyTo(data); parts.push(data); meta.push({ t: chunk.timestamp / 1000, key: chunk.type === "key", size: data.byteLength }); },
    error: (e) => { broken = e; },
  });
  encoder.configure(codec);
  // на неподвижном экране кадры не повторяются: новый — когда что-то изменилось, но не реже двух в секунду
  let shown = "", since = 0, keyAt = -1e9, sent = 0;
  for (let i = 0; i < frames; i++) {
    if (broken) throw broken;
    const t = Math.min((i * 1000) / fps, plan.total);
    const s = state(t);
    const now = JSON.stringify(s);
    if (now !== shown || t - since >= 500 || i === frames - 1) {
      await draw(s);
      const keyFrame = t - keyAt >= 2000;
      const frame = new VideoFrame(canvas, { timestamp: Math.round(t * 1000) });
      encoder.encode(frame, { keyFrame });
      frame.close();
      if (keyFrame) keyAt = t;
      shown = now; since = t; sent += 1;
      while (encoder.encodeQueueSize > 6) await new Promise((r) => setTimeout(r, 4));
    }
    if (i % 50 === 0) { window.__state = { done: i, of: frames }; await new Promise((r) => setTimeout(r, 0)); }
  }
  await encoder.flush();
  await post("/meta", JSON.stringify({ meta, codec: codec.codec, frames }));
  await post("/data", new Blob(parts));
  window.__state = { ready: true, done: frames, of: frames, codec: codec.codec };
} catch (e) { fail(e); }
</script>`;

/** Небольшой местный сервер: план, кадры, шрифт — странице сборки; обратно — готовые куски и кадры раскадровки. */
function serve(plan) {
  const got = {};
  const fonts = path.join(webDir, "node_modules/@fontsource-variable/onest/files");
  const server = http.createServer((req, res) => {
    const url = decodeURIComponent((req.url ?? "/").split("?")[0]);
    if (req.method === "POST") {
      const parts = [];
      req.on("data", (b) => parts.push(b));
      req.on("end", () => {
        const body = Buffer.concat(parts);
        if (url === "/meta") got.meta = JSON.parse(body.toString("utf-8"));
        else if (url === "/data") got.data = body;
        else if (/^\/still\/[\w-]+\.jpg$/.test(url)) writeFileSync(path.join(stillDir, path.basename(url)), body);
        res.end("ok");
      });
      return;
    }
    const frame = /^\/f\/(\d+)\.jpg$/.exec(url);
    const font = /^\/font\/(cyrillic|latin)$/.exec(url);
    const file = frame ? path.join(frameDir, `${frame[1]}.jpg`) : font ? path.join(fonts, `onest-${font[1]}-wght-normal.woff2`) : null;
    if (file && existsSync(file)) {
      res.setHeader("Content-Type", frame ? "image/jpeg" : "font/woff2");
      createReadStream(file).pipe(res);
      return;
    }
    if (url === "/plan.json") {
      res.setHeader("Content-Type", "application/json; charset=utf-8");
      res.end(JSON.stringify(plan));
      return;
    }
    res.statusCode = url === "/" ? 200 : 404;
    res.setHeader("Content-Type", "text/html; charset=utf-8");
    res.end(url === "/" ? COMPOSE : "");
  });
  return new Promise((ready) => server.listen(0, "127.0.0.1", () => ready({ server, got, url: `http://127.0.0.1:${server.address().port}/` })));
}

const clock = (ms) => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

/** Раскадровка: видео и кадр каждого шага с титром; по кадру видео переходит к этому месту. */
function storyboard(plan, info) {
  const when = new Date().toLocaleString("ru-RU", { timeZone: "Europe/Minsk", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  const steps = plan.captions
    .map((c, i) => `<li><button type="button" data-t="${(c.t / 1000).toFixed(2)}"><img src="show/${c.file}" alt="${esc(c.title)}" loading="lazy" width="640" height="360"></button><div><span>${i + 1} · ${clock(c.t)}</span><h2>${esc(c.title)}</h2><p>${esc(c.why)}</p></div></li>`)
    .join("\n");
  const html = `<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Показ по шагам</title>
<style>
:root{--bg:#f4f4f2;--ink:#191a1c;--soft:#5d6066;--line:#d9d9d5}
@media (prefers-color-scheme:dark){:root{--bg:#141517;--ink:#ececec;--soft:#9b9fa6;--line:#2c2e32}}
body{margin:0 auto;max-width:1180px;padding:28px 24px 80px;background:var(--bg);color:var(--ink);font:17px/1.5 "Segoe UI",system-ui,sans-serif}
h1{margin:0 0 4px;font-size:30px}p{margin:0;color:var(--soft)}video{display:block;width:100%;margin:20px 0 40px;border:1px solid var(--line);border-radius:6px;background:#000}
ol{list-style:none;margin:0;padding:0}li{display:grid;grid-template-columns:minmax(0,640px) 1fr;gap:28px;padding:22px 0;border-top:1px solid var(--line);align-items:center}
button{padding:0;border:0;background:none;cursor:pointer}img{display:block;width:100%;height:auto;border:1px solid var(--line);border-radius:6px}
span{color:var(--soft);font-size:15px}h2{margin:2px 0 6px;font-size:22px;line-height:1.25}
@media (max-width:800px){li{display:block}}
</style></head><body>
<h1>Показ по шагам</h1><p>Записано ${when}, ${clock(info.total)}, ${OUT.width}×${OUT.height}, ${info.mb} МБ. Учебный банк: люди, компании и деньги вымышлены, ${LIVE ? "отвечает настоящая модель" : "отвечают правила без модели"}. Не проигрывается видео — ниже кадр и титр каждого шага. <a href="index.html">Снимки всех экранов</a></p>
<video id="v" controls preload="metadata" src="show.webm" poster="show/${plan.captions[0]?.file ?? ""}"></video>
<ol>
${steps}
</ol>
<script>for(const b of document.querySelectorAll("[data-t]"))b.onclick=()=>{const v=document.getElementById("v");v.currentTime=Number(b.dataset.t);v.scrollIntoView({behavior:"smooth"});v.play().catch(()=>{})};</script>
</body></html>
`;
  writeFileSync(path.join(target, "show.html"), html, "utf-8");
  const fresh = new Set(plan.captions.map((c) => c.file));
  for (const name of readdirSync(stillDir)) if (/^\d\d-[\w-]+\.jpg$/.test(name) && !fresh.has(name)) rmSync(path.join(stillDir, name));
}

/** Готовый файл в Edge: длительность, размер, играет, перематывается. */
async function check(browser, total) {
  const page = await browser.newPage();
  await page.goto(pathToFileURL(path.join(target, "show.html")).href);
  const r = await page.evaluate(async () => {
    const v = document.getElementById("v");
    v.muted = true;
    const event = (name, ms = 15000) => new Promise((done, no) => { v.addEventListener(name, done, { once: true }); setTimeout(() => no(new Error(`нет события ${name}`)), ms); });
    if (v.readyState < 1) await event("loadedmetadata");
    const out = { duration: v.duration, width: v.videoWidth, height: v.videoHeight, seeks: [] };
    await v.play();
    await new Promise((r) => setTimeout(r, 2500));
    out.played = v.currentTime;
    v.pause();
    for (const part of [0.5, 0.97, 0.1]) {
      const wait = event("seeked");
      v.currentTime = v.duration * part;
      await wait;
      out.seeks.push(Math.abs(v.currentTime - v.duration * part) < 0.3 && v.readyState >= 2);
    }
    out.error = v.error?.message ?? null;
    return out;
  }).catch((e) => ({ error: String(e.message ?? e).split("\n")[0] }));
  r.picture = (await page.locator("#v").screenshot()).length; // чёрный кадр сжимается в ничто
  await page.close();
  const good = !r.error && Math.abs(r.duration - total / 1000) < 1 && r.width === OUT.width && r.height === OUT.height && r.played > 0.8 && r.seeks.every(Boolean) && r.picture > 20_000;
  return { ...r, good };
}

// --- запуск -----------------------------------------------------------------------------------------------------------

const started = Date.now();
const spent = () => `${Math.round((Date.now() - started) / 1000)} с`;
const speech = (await transformWithOxc(readFileSync(path.join(webDir, "src/voice/fakeSpeech.ts"), "utf-8"), "fakeSpeech.ts")).code.replace(/export /g, "");
const site = await startSite({ bankDelayMs: 500 });
console.log(`сайт поднят (${spent()})`);
let browser;
let result = null;
const skipped = [];
try {
  browser = await chromium.launch({ channel: process.env.PW_CHANNEL ?? "msedge" });
  const open = async () => {
    const context = await browser.newContext({ viewport: VIEW, deviceScaleFactor: 1, locale: "ru-RU", timezoneId: "Europe/Minsk", colorScheme: "dark" });
    context.setDefaultNavigationTimeout(180_000); // занятый компьютер открывает страницу не сразу
    return context;
  };
  await warmUp(browser, site);
  const show = new Show();
  const world = {};
  const clientContext = await open();
  world.client = await clientContext.newPage();
  await world.client.addInitScript(`${speech}\ninstallFakeSpeech({});`);
  await show.actor("client", clientContext, world.client);
  const deskOf = async (name, role, section) => {
    const context = await open();
    world[name] = await openDesk(context, site, role, section);
    await world[name].locator("h1").first().waitFor({ timeout: 40_000 });
    await show.actor(name, context, world[name]);
  };
  const scenes = SCENES.filter((s) => !only || only.includes(s.id));
  const need = (...ids) => scenes.some((s) => ids.includes(s.id));
  if (need("banks")) {
    const context = await open();
    world.banks = await context.newPage();
    await world.banks.goto(`${site.url}/two-banks?theme=dark`, { waitUntil: "domcontentloaded" });
    await world.banks.getByRole("button", { name: "Заплати 800 за аренду", exact: true }).waitFor({ timeout: 40_000 });
    await show.actor("banks", context, world.banks);
  }
  if (need("human")) await deskOf("operator", "operator", "queue");
  if (need("stop")) await deskOf("security", "security", "stop");
  if (need("stop", "overview")) await deskOf("admin", "admin", "stop");
  if (scenes.some((s) => s.id === "login")) {
    await world.client.goto(`${site.url}/login?theme=dark`, { waitUntil: "domcontentloaded" });
    await world.client.getByRole("button", { name: "Попробовать как гость" }).waitFor({ timeout: 40_000 });
  } else {
    await enterGuest(world.client, site, "a", "dark");
  }
  await pause(1500);
  console.log(`окна готовы, идёт запись (${spent()})`);
  await show.to("client");
  const first = Date.now();
  for (const scene of scenes) {
    try {
      await scene.run(show, world);
      console.log(`  сцена ${scene.id} снята (${spent()})`);
    } catch (e) {
      skipped.push(`${scene.id}: ${String(e?.message ?? e).split("\n")[0].slice(0, 200)}`);
      console.log(`  сцена ${scene.id} прервана: ${String(e?.message ?? e).split("\n")[0].slice(0, 200)}`);
      await show.page.screenshot({ path: path.join(cacheDir, `show-fail-${scene.id}.png`) }).catch(() => undefined);
      await show.page.keyboard.press("Escape").catch(() => undefined);
    }
  }
  await show.stop();
  site.stop();

  const time = timeline(show, first, show.end);
  const captions = show.captions.map((c, i) => {
    const next = show.captions[i + 1];
    const until = next ? time.at(next.at) : time.total;
    return { ...c, t: time.at(c.at), still: c.mark ? time.at(c.mark) : Math.max(time.at(c.at), until - 160), file: `${String(i + 1).padStart(2, "0")}-${c.id}.jpg` };
  });
  const plan = {
    out: OUT,
    view: VIEW,
    total: time.total,
    time: time.list,
    bitrate: 1_900_000,
    frames: show.frames,
    cursor: show.cursor,
    clicks: show.clicks.map((c) => ({ ...c, t: time.at(c.at) })),
    cuts: show.cuts.map((c) => ({ ...c, t: time.at(c.at) })),
    captions,
  };
  console.log(`снято кадров ${show.frames.length}, показ ${clock(time.total)}; собираю видео (${spent()})`);
  const { server, got, url } = await serve(plan);
  const page = await browser.newPage();
  await page.goto(url);
  let told = 0;
  for (;;) {
    await pause(1000);
    const state = (await page.evaluate(() => window.__state)) ?? {};
    if (state.error) throw new Error(`сборка: ${state.error}`);
    if (state.ready) break;
    if (Date.now() - told > 20_000 && state.of) {
      told = Date.now();
      console.log(`  собрано ${Math.round((100 * state.done) / state.of)} % (${spent()})`);
    }
  }
  await page.close();
  server.close();
  let at = 0;
  const chunks = got.meta.meta.map((m) => ({ t: m.t, key: m.key, data: got.data.subarray(at, (at += m.size)) }));
  const file = path.join(target, "show.webm");
  writeFileSync(file, webm(chunks, { width: OUT.width, height: OUT.height, codec: got.meta.codec, durationMs: (got.meta.frames * 1000) / OUT.fps }));
  const mb = (statSync(file).size / 1048576).toFixed(1);
  storyboard(plan, { total: time.total, mb });
  for (const f of show.frames) rmSync(path.join(frameDir, `${f.n}.jpg`), { force: true });
  const video = await check(browser, (got.meta.frames * 1000) / OUT.fps);
  result = { total: time.total, mb: Number(mb), video, captions: captions.length, codec: got.meta.codec };
} finally {
  await browser?.close();
  site.stop();
}
if (result) {
  const { video } = result;
  console.log(`\n${path.join(target, "show.webm")}: ${clock(result.total)}, ${video.width}×${video.height}, ${result.mb} МБ, ${result.codec}; шагов ${result.captions}`);
  console.log(`  в Edge: длительность ${video.duration?.toFixed(1)} с, играет — ${video.played > 0.8 ? "да" : "нет"}, перематывается — ${video.seeks?.every(Boolean) ? "да" : "нет"}${video.error ? `, ошибка: ${video.error}` : ""}`);
}
if (skipped.length) console.log(`Прерванные сцены (${skipped.length}):\n  ${skipped.join("\n  ")}`);
const fine = result && result.video.good && result.mb <= MAX_MB && !skipped.length && (only || (result.total >= 120_000 && result.total <= 185_000));
console.log(fine ? "SHOW=OK" : "SHOW=FAIL");
process.exit(fine ? 0 : 1);
