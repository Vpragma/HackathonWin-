import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { clipped, lowContrast } from "../lib/legible";
import { installFakeSpeech, type FakeSpeech, type FakeSpeechOptions } from "../../src/voice/fakeSpeech";

// Голосовой ввод (15.6). Распознавание браузера подменено (src/voice/fakeSpeech.ts): настоящий микрофон и служба
// распознавания в тестах не включаются никогда. Обе темы, 390 и 1440 — проекты набора.

interface Watched {
  /** Запросы в чат и запросы не на свой адрес. */
  asked: string[];
  foreign: string[];
}

declare global {
  interface Window {
    __speech: FakeSpeech;
    /** Что страница сделала со звуком сама и что ей запретила её же политика. */
    __sound: string[];
  }
}

async function enter(page: Page, info: TestInfo, options: FakeSpeechOptions = {}): Promise<Watched> {
  const baseURL = info.project.use.baseURL!;
  const watched: Watched = { asked: [], foreign: [] };
  page.on("request", (r) => {
    const url = new URL(r.url());
    if (/\/chat(\/stream)?$/.test(url.pathname)) watched.asked.push(r.url());
    if (/^(https?|wss?):$/.test(url.protocol) && url.origin !== new URL(baseURL).origin) watched.foreign.push(r.url());
  });
  await page.addInitScript(installFakeSpeech, options);
  await page.addInitScript(() => {
    window.__sound = [];
    const trap = (owner: object, name: string) => {
      const used = function () {
        window.__sound.push(name);
        throw new Error(name);
      };
      Object.defineProperty(owner, name, { value: used, configurable: true, writable: true });
    };
    if (navigator.mediaDevices) trap(navigator.mediaDevices, "getUserMedia");
    for (const name of ["MediaRecorder", "AudioContext", "webkitAudioContext", "RTCPeerConnection", "WebSocket"]) trap(window, name);
    document.addEventListener("securitypolicyviolation", (e) => window.__sound.push(`CSP: ${e.violatedDirective} ${e.blockedURI}`));
  });
  const theme = info.project.name.endsWith("light") ? "light" : "dark";
  await page.goto(`${baseURL}/login?theme=${theme}`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.waitForURL(/\/$/);
  await field(page).waitFor();
  await page.waitForTimeout(500);
  return watched;
}

const field = (page: Page) => page.getByLabel(/^(Сообщение помощнику|Спросить помощника)$/).last();
const mic = (page: Page) => page.getByRole("button", { name: "Сказать голосом" });
const stop = (page: Page) => page.getByRole("button", { name: "Остановить запись" });
const stopWord = (page: Page) => page.getByRole("button", { name: "Остановить", exact: true });
const line = (page: Page) => page.locator(".voice-line");
const send = (page: Page) => page.getByRole("button", { name: "Отправить", exact: true });
const turns = (page: Page) => page.locator("article.turn");
const aloud = (page: Page) => page.locator('.composer [role="status"][aria-live="polite"]');

const hear = (page: Page, text: string, final = false) => page.evaluate(([said, done]) => window.__speech.hear(said as string, done as boolean), [text, final] as const);
const calls = (page: Page) => page.evaluate(() => window.__speech.calls);
const live = (page: Page) => page.evaluate(() => window.__speech.live);

async function listen(page: Page) {
  await mic(page).click();
  await expect(line(page)).toHaveAttribute("data-state", "listening");
}

async function go(page: Page, to: string) {
  // переход внутри приложения: данные заглушки живут в памяти страницы, перезагрузка их сбросит
  await page.evaluate((url) => {
    window.history.pushState({}, "", url);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, to);
  await page.waitForTimeout(500);
}

async function typeAndSend(page: Page, text: string) {
  await field(page).fill(text);
  await send(page).click();
  await page.locator("article.turn[data-phase='done']").last().waitFor();
}

/** Как голос работает, от темы не зависит: в светлой — только вид (место кнопок, подсказка, читаемость). */
const anyTheme = (info: TestInfo) => test.skip(info.project.name.endsWith("light"), "от темы не зависит");

/** Экран цел: нет прокрутки вбок, поле и меню на месте, ошибок в странице нет. */
async function intact(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
  await expect(field(page)).toBeVisible();
  await expect(field(page)).toBeEnabled();
  expect(await clipped(page)).toEqual([]);
}

test("слова появляются в поле по ходу речи, дописываются к набранному и сами не отправляются", async ({ page }, info) => {
  anyTheme(info);
  const watched = await enter(page, info);
  await field(page).fill("Заплати");
  await listen(page);
  expect(await page.evaluate(() => window.__speech.asked)).toEqual({ lang: "ru-RU", continuous: true, interimResults: true });

  await hear(page, "ковалёву");
  await expect(field(page)).toHaveValue("Заплати ковалёву");
  await hear(page, "ковалёву восемьсот рублей", true);
  await hear(page, "пятьдесят копеек за аренду", true);
  await expect(field(page)).toHaveValue("Заплати ковалёву восемьсот рублей пятьдесят копеек за аренду");

  // ни по слову «отправь», ни по паузе, ни когда браузер закончил запись сам
  await hear(page, "отправь", true);
  await hear(page, "отправить сообщение", true);
  await page.waitForTimeout(1500);
  await page.evaluate(() => window.__speech.end());
  await expect(line(page)).toContainText("Проверьте, кому и сколько, и отправьте сами");
  await page.waitForTimeout(1000);
  await expect(field(page)).toHaveValue("Заплати ковалёву восемьсот рублей пятьдесят копеек за аренду отправь отправить сообщение");
  await expect(turns(page)).toHaveCount(0);
  expect(watched.asked).toEqual([]);

  // человек правит и отправляет сам
  await field(page).fill("Заплати Ковалёву восемьсот рублей пятьдесят копеек за аренду");
  await send(page).click();
  await expect(turns(page)).toHaveCount(1);
  await expect(page.locator(".turn__text").last()).toHaveText("Заплати Ковалёву восемьсот рублей пятьдесят копеек за аренду");
});

test("остановить: кнопкой в поле, кнопкой «Остановить» и клавишей Esc; сказанное остаётся", async ({ page }, info) => {
  anyTheme(info);
  await enter(page, info, { tail: 150 });
  for (const [n, how] of [
    [1, () => stop(page).click()],
    [2, () => stopWord(page).click()],
    [3, () => page.keyboard.press("Escape")],
  ] as const) {
    await listen(page);
    await hear(page, `слово${n}`);
    await how();
    await expect(line(page)).toHaveAttribute("data-state", "recognized");
    await expect.poll(() => live(page)).toBe(false);
    await expect(mic(page)).toBeVisible();
  }
  await expect(field(page)).toHaveValue("слово1 слово2 слово3");
  expect(await calls(page)).toEqual(["start", "stop", "start", "stop", "start", "stop"]);
  await expect(turns(page)).toHaveCount(0);
});

test("состояния видны и озвучены: включаю, слушаю, остановлено; подпись про браузер — у кнопки и в строке", async ({ page }, info) => {
  anyTheme(info);
  await enter(page, info, { ask: true });
  await expect(line(page)).toHaveCount(0);
  await expect(mic(page)).toHaveAttribute("title", "Сказать голосом. Речь распознаёт ваш браузер. В настоящем банке — свой сервис распознавания");

  await mic(page).click();
  await expect(line(page)).toContainText("Включаю микрофон");
  await expect(aloud(page)).toContainText("Включаю микрофон");
  await page.evaluate(() => window.__speech.allow());
  await expect(line(page)).toContainText("Слушаю");
  await expect(line(page)).toContainText("Речь распознаёт ваш браузер. В настоящем банке — свой сервис распознавания");
  await expect(aloud(page)).toContainText("Слушаю");
  await expect(stop(page)).toBeVisible();
  await expect(stopWord(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(line(page)).toHaveCount(0);
  await expect(aloud(page)).toHaveText("Запись остановлена.");
});

test("с клавиатуры: до микрофона доходит Tab, Enter начинает, Esc останавливает, фокус не теряется", async ({ page }, info) => {
  anyTheme(info);
  await enter(page, info);
  await field(page).focus();
  await page.keyboard.press("Tab");
  await expect(mic(page)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(stop(page)).toBeFocused();
  await hear(page, "сколько у меня денег");
  await page.keyboard.press("Escape");
  await expect(mic(page)).toBeFocused();
  await expect(field(page)).toHaveValue("сколько у меня денег");
  await expect(turns(page)).toHaveCount(0);
  // пробелом — так же
  await page.keyboard.press("Space");
  await expect(line(page)).toHaveAttribute("data-state", "listening");
  await hear(page, "на счёте");
  await page.keyboard.press("Space");
  await expect(line(page)).toHaveAttribute("data-state", "recognized");
  await expect(field(page)).toHaveValue("сколько у меня денег на счёте");
  await expect(turns(page)).toHaveCount(0);
});

test("отправил — запись остановлена; в журнале запроса «ввод голосом», у набранной реплики пометки нет", async ({ page }, info) => {
  anyTheme(info);
  await enter(page, info);
  await typeAndSend(page, "Сколько у меня денег?");
  await page.getByRole("button", { name: "Журнал запроса" }).last().click();
  const journal = page.locator(".journal");
  await expect(journal).toContainText("Сколько у меня денег?");
  await expect(journal).not.toContainText("ввод голосом");
  await page.keyboard.press("Escape");

  await listen(page);
  await hear(page, "сколько у меня денег на счёте");
  await send(page).click();
  await expect.poll(() => live(page)).toBe(false);
  await page.evaluate(() => window.__speech.late("сколько у меня денег на счёте и ещё что-то"));
  await expect(field(page)).toHaveValue("");
  await expect(turns(page)).toHaveCount(2);
  await expect(page.locator(".turn__text").last()).toHaveText("сколько у меня денег на счёте");
  await page.locator("article.turn[data-phase='done']").nth(1).waitFor();
  await page.getByRole("button", { name: "Журнал запроса" }).last().click();
  await expect(page.locator(".journal")).toContainText("ввод голосом");
});

test("начал писать, ушёл на другой экран, свернул вкладку — запись остановлена, слова целы", async ({ page }, info) => {
  anyTheme(info);
  await enter(page, info);
  await listen(page);
  await hear(page, "заплати ковалёву");
  await field(page).focus();
  await page.keyboard.press("End");
  await page.keyboard.type("!");
  await expect.poll(() => live(page)).toBe(false);
  await page.evaluate(() => window.__speech.late("заплати ковалёву тысячу"));
  await expect(field(page)).toHaveValue("заплати ковалёву!");

  await go(page, "/documents");
  await listen(page);
  await hear(page, "найди платёж");
  await go(page, "/statement");
  await expect.poll(() => live(page)).toBe(false);
  await expect(field(page)).toHaveValue("найди платёж");

  // открыл меню — под ним микрофон не слушает
  await listen(page);
  await page.getByRole("button", { name: "Меню профиля" }).filter({ visible: true }).first().click();
  await expect.poll(() => live(page)).toBe(false);
  await page.keyboard.press("Escape");

  await listen(page);
  await hear(page, "ковалёву");
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await expect.poll(() => live(page)).toBe(false);
  await expect(field(page)).toHaveValue("найди платёж ковалёву");
  // с экрана банка реплика уходит так же: нажатием человека
  await send(page).click();
  await expect(turns(page)).toHaveCount(1);
});

// строкой, а не образцом: в показанном тексте стоят неразрывные пробелы, со строкой Playwright их не различает
const PROBLEMS: [error: string, text: string][] = [
  ["not-allowed", "Голосовой ввод недоступен: нет доступа к микрофону"],
  ["audio-capture", "Голосовой ввод недоступен: микрофон не найден"],
  ["network", "Голосовой ввод недоступен: у браузера нет связи со службой распознавания"],
  ["service-not-allowed", "В этом браузере голосовой ввод недоступен"],
  ["no-speech", "Ничего не расслышал"],
];

test("отказ в доступе, нет микрофона, нет сети, служба закрыта, тишина: честная строка, экран цел, писать можно", async ({ page }, info) => {
  anyTheme(info);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  await enter(page, info);
  for (const route of ["/", "/documents"]) {
    await go(page, route);
    for (const [error, text] of PROBLEMS) {
      await page.evaluate(installFakeSpeech, { deny: error });
      await mic(page).click();
      await expect(line(page), error).toContainText(text);
      await expect(aloud(page), error).toContainText(text);
      await expect(stopWord(page), error).toHaveCount(0);
      await intact(page);
      // человек пишет дальше — строка уходит
      await field(page).fill(`после ${error}`);
      await expect(line(page), error).toHaveCount(0);
      await field(page).fill("");
    }
  }
  await field(page).fill("Сколько у меня денег?");
  await send(page).click();
  await expect(turns(page)).toHaveCount(1);
  expect(errors).toEqual([]);
});

test("браузер не умеет: кнопки нет, экран как раньше; честная строка — в «Как это работает»", async ({ page }, info) => {
  anyTheme(info);
  await enter(page, info, { none: true });
  await expect(mic(page)).toHaveCount(0);
  await expect(line(page)).toHaveCount(0);
  await expect(page.getByText("голосовой ввод недоступен")).toHaveCount(0);
  await intact(page);
  await typeAndSend(page, "Сколько у меня денег?");
  await go(page, "/capabilities");
  const how = page.getByRole("region", { name: "Голосовой ввод: как это работает" });
  await expect(how).toContainText("В этом браузере голосовой ввод недоступен");
  await expect(how).toContainText("Речь распознаёт ваш браузер. В настоящем банке — свой сервис распознавания");
});

test("кнопка не уезжает из-под пальца: «стоп» там же, где был микрофон, «Отправить» — в стороне", async ({ page }, info) => {
  await enter(page, info);
  const mobile = info.project.name.includes("mobile");
  const box = async (what: ReturnType<typeof mic>) => (await what.boundingBox())!;
  const places: [name: string, open: () => Promise<void>][] = [
    ["главная", () => go(page, "/")],
    ["экран банка", () => go(page, "/documents")],
    ["разговор", async () => { await go(page, "/"); await typeAndSend(page, "Сколько у меня денег?"); await page.waitForTimeout(700); }],
  ];
  for (const [name, open] of places) {
    await open();
    const before = await box(mic(page));
    await listen(page);
    await page.waitForTimeout(300);
    const during = await box(stop(page));
    // залитая часть: 40 по высоте и не уже 40 (телефонный круг ставит 44); круга в виде v7 нет, место под палец — ниже
    if (mobile) expect(await stop(page).evaluate((el) => [el.clientWidth >= 40 && el.clientWidth <= 44, el.clientHeight, getComputedStyle(el).backgroundClip]), `${name}: «стоп»`).toEqual([true, 40, "padding-box"]);
    await hear(page, "заплати ковалёву");
    await page.waitForTimeout(200);
    const words = await box(stop(page));
    const go2 = await box(send(page));
    for (const [what, b] of [["слушаю", during], ["слова", words]] as const) {
      expect(Math.abs(b.x - before.x), `${name}: ${what} по горизонтали`).toBeLessThanOrEqual(1);
      expect(Math.abs(b.y - before.y), `${name}: ${what} по вертикали`).toBeLessThanOrEqual(1);
    }
    expect(go2.x, `${name}: «Отправить» правее микрофона`).toBeGreaterThanOrEqual(before.x + before.width - 1);
    if (mobile) {
      // место для пальца: каждая кнопка поля — не ниже 44 и не уже 40
      for (const b of await page.locator(".composer__box").last().locator("button").filter({ visible: true }).all()) {
        const size = (await b.boundingBox())!;
        expect(Math.round(size.height), `${name}: ${await b.getAttribute("aria-label")}`).toBeGreaterThanOrEqual(44);
        expect(Math.round(size.width), `${name}: ${await b.getAttribute("aria-label")}`).toBeGreaterThanOrEqual(40);
      }
      // залитая кнопка — того же размера, что «стоп»
      const filled = await send(page).evaluate((el) => [el.clientWidth >= 40 && el.clientWidth <= 44, el.clientHeight, getComputedStyle(el).backgroundClip]);
      expect(filled, name).toEqual([true, 40, "padding-box"]);
    }
    // надиктованное видно целиком: поле растёт, кнопки остаются у нижнего края
    await hear(page, "заплати ковалёву восемьсот рублей пятьдесят копеек за аренду помещения в ноябре по договору двенадцать");
    await page.waitForTimeout(250);
    const seen = await field(page).evaluate((el) => el.scrollHeight - el.clientHeight);
    expect(seen, `${name}: слова не спрятаны прокруткой`).toBeLessThanOrEqual(2);
    if (mobile || name !== "главная") expect(Math.abs((await box(stop(page))).y - before.y), `${name}: длинная фраза`).toBeLessThanOrEqual(1);
    await page.keyboard.press("Escape");
    await field(page).fill("");
  }
});

test("подсказка в пустом поле — одной строкой и целиком", async ({ page }, info) => {
  await enter(page, info);
  for (const route of ["/", "/documents"]) {
    await go(page, route);
    const size = await field(page).evaluate((el: HTMLTextAreaElement) => {
      const st = getComputedStyle(el);
      const ctx = document.createElement("canvas").getContext("2d")!;
      ctx.font = `${st.fontWeight} ${st.fontSize} ${st.fontFamily}`;
      return { text: ctx.measureText(el.placeholder).width, room: el.clientWidth - parseFloat(st.paddingLeft) - parseFloat(st.paddingRight), height: el.clientHeight - parseFloat(st.paddingTop) - parseFloat(st.paddingBottom) };
    });
    expect(size.room, `${route}: ${JSON.stringify(size)}`).toBeGreaterThanOrEqual(size.text);
    expect(size.height, route).toBeLessThanOrEqual(26);
  }
});

test("меньше движения: кольцо и точка не двигаются, состояние видно и так", async ({ page }, info) => {
  anyTheme(info);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await enter(page, info);
  await listen(page);
  // анимации, а не мгновенные переходы цвета кнопки (0,01 мс при «меньше движения»)
  const moving = () => page.evaluate(() => document.getAnimations().map((a) => (a as CSSAnimation).animationName ?? "").filter((name) => name.startsWith("voice-")));
  expect(await moving()).toEqual([]);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  expect((await moving()).sort()).toEqual(["voice-dot", "voice-ring"]);
  await page.emulateMedia({ reducedMotion: "reduce" });
  const ring = await stop(page).evaluate((el) => getComputedStyle(el, "::after").borderTopWidth);
  expect(parseFloat(ring)).toBeGreaterThan(0);
  await expect(line(page)).toContainText("Слушаю");
});

test("звук никуда не уходит: страница микрофон сама не открывает, чужих адресов не зовёт, её политика ничего не ломает", async ({ page }, info) => {
  anyTheme(info);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  const watched = await enter(page, info);
  await listen(page);
  await hear(page, "сколько у меня денег");
  await page.evaluate(() => window.__speech.end());
  await send(page).click();
  await page.locator("article.turn[data-phase='done']").waitFor();
  expect(await page.evaluate(() => window.__sound)).toEqual([]);
  expect(watched.foreign).toEqual([]);
  expect(errors).toEqual([]);
  // микрофон и распознавание этой странице разрешены, вложенной чужой — нет (заголовок сайта проверяет scripts/tests)
  const csp = (await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute("content")) ?? "";
  expect(csp).toContain("connect-src 'self'");
  expect(csp).not.toContain("unsafe");
});

test("каждое состояние голоса читается, ничего не обрезано и не перекрыто", async ({ page }, info) => {
  test.setTimeout(240_000);
  await enter(page, info);
  const found: string[] = [];
  const look = async (name: string) => {
    await page.waitForTimeout(350);
    for (const x of [...(await lowContrast(page)), ...(await clipped(page))]) found.push(`${name}: ${x}`);
  };
  const phrase = "заплати ковалёву восемьсот рублей пятьдесят копеек за аренду помещения в ноябре";
  for (const route of ["/", "/documents"]) {
    await go(page, route);
    await look(`${route}: покой`);
    await page.evaluate(installFakeSpeech, { ask: true });
    await mic(page).click();
    await look(`${route}: включаю`);
    await page.evaluate(() => window.__speech.allow());
    await look(`${route}: слушаю`);
    await hear(page, phrase);
    await look(`${route}: слова`);
    await page.keyboard.press("Escape");
    await look(`${route}: проверьте`);
    await field(page).fill("");
    for (const [error, text] of PROBLEMS) {
      await page.evaluate(installFakeSpeech, { deny: error });
      await mic(page).click();
      await expect(line(page)).toContainText(text);
      await look(`${route}: ${error}`);
      await field(page).fill("слово");
      await field(page).fill("");
      await expect(line(page)).toHaveCount(0);
    }
  }
  await page.evaluate(installFakeSpeech, {});
  await go(page, "/");
  await typeAndSend(page, "Сколько у меня денег?");
  await listen(page);
  await hear(page, phrase);
  await look("разговор: слова");
  await page.keyboard.press("Escape");
  await field(page).fill("");
  await go(page, "/capabilities");
  await page.locator("#caps-voice").scrollIntoViewIfNeeded();
  await look("как это работает");
  // остальное на странице «Что умеет помощник» проверяет legible.spec.ts
  const voice = found.filter((x) => !x.includes("caps__"));
  expect(voice, voice.join("\n")).toEqual([]);
});
