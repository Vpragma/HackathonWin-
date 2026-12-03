/** Живая съёмка сценария на учебном стенде: экран телефона и пульта записываются кадрами (CDP screencast),
 * у каждой сцены — окно времени [t0, t0+dur]. Запуск через stand.sh (адрес в WEB_PORT). */
import {createRequire} from "node:module";
import {mkdir, writeFile, rm} from "node:fs/promises";
const {chromium, expect} = createRequire("/home/claude/hackathonwin-/apps/web/package.json")("@playwright/test");
const baseURL = "http://127.0.0.1:" + Number(process.env.WEB_PORT);
const OUT = "/home/claude/hackathonwin-/.cache/vid2/film/";
await rm(OUT, {recursive: true, force: true});
const sleep = ms => new Promise(r => setTimeout(r, ms));
const now = () => Date.now() / 1000;

class Rec {
  constructor(name, page, ctx, w, h) { Object.assign(this, {name, page, ctx, w, h, frames: [], seq: 0}); }
  async start() {
    await mkdir(OUT + this.name, {recursive: true});
    this.cdp = await this.ctx.newCDPSession(this.page);
    this.cdp.on("Page.screencastFrame", f => {
      const file = this.name + "/" + String(this.seq++).padStart(6, "0") + ".jpg";
      this.frames.push({t: f.metadata.timestamp, file});
      writeFile(OUT + file, Buffer.from(f.data, "base64"));
      this.cdp.send("Page.screencastFrameAck", {sessionId: f.sessionId}).catch(() => {});
    });
    await this.cdp.send("Page.startScreencast", {format: "jpeg", quality: 92, maxWidth: this.w, maxHeight: this.h});
  }
  async stop() { await this.cdp.send("Page.stopScreencast").catch(() => {}); await sleep(300); return this.frames; }
}

const scenes = {};
let cur;
function begin(name, src, dur) { cur = {src, t0: now(), dur}; scenes[name] = cur; console.log("▶", name); }
async function at(sec) { const w = (cur.t0 + sec - now()) * 1000; if (w > 0) await sleep(w); else if (w < -150) console.log("  ! опоздание", (-w / 1000).toFixed(2), "с на отметке", sec); }
const end = () => at(cur.dur);

const EVENING = `(() => { const R = Date; const delta = R.parse("2026-12-02T19:42:00+03:00") - R.now();
  class D extends R { constructor(...a) { if (a.length === 0) super(R.now() + delta); else super(...a); } static now() { return R.now() + delta; } }
  D.parse = R.parse; D.UTC = R.UTC; globalThis.Date = D; })();`;
const browser = await chromium.launch({executablePath: "/usr/bin/google-chrome", args: ["--force-device-scale-factor=2"]});
const pctx = await browser.newContext({baseURL, viewport: {width: 390, height: 720}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: "ru-RU", timezoneId: "Europe/Minsk"});
await pctx.addInitScript(EVENING);
const phone = await pctx.newPage();
phone.setDefaultTimeout(12000);

async function glide(page, loc, {block = "start", ms = 700, offset = 0} = {}) {
  await loc.evaluate((el, [block, ms, offset]) => new Promise(res => {
    let sc = el.parentElement;
    while (sc && !(sc.scrollHeight > sc.clientHeight + 2 && /(auto|scroll)/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
    const root = !sc; sc = sc || document.scrollingElement;
    const r = el.getBoundingClientRect(), cr = root ? {top: 0, height: innerHeight} : sc.getBoundingClientRect();
    let target = sc.scrollTop + (r.top - cr.top) - (block === "center" ? (cr.height - r.height) / 2 : 0) - offset;
    target = Math.max(0, Math.min(target, sc.scrollHeight - sc.clientHeight));
    const from = sc.scrollTop, t0 = performance.now();
    const step = t => { const k = Math.min(1, (t - t0) / ms); const e = k < .5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
      sc.scrollTop = from + (target - from) * e; k < 1 ? requestAnimationFrame(step) : res(); };
    requestAnimationFrame(step);
  }), [block, ms, offset]);
}
async function scrollBy(page, x, y, dy, ms = 900) {
  await page.evaluate(([x, y, dy, ms]) => new Promise(res => {
    let sc = document.elementFromPoint(x, y);
    while (sc && !(sc.scrollHeight > sc.clientHeight + 2 && /(auto|scroll)/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
    sc = sc || document.scrollingElement;
    const from = sc.scrollTop, target = Math.max(0, Math.min(from + dy, sc.scrollHeight - sc.clientHeight)), t0 = performance.now();
    const step = t => { const k = Math.min(1, (t - t0) / ms); const e = k < .5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
      sc.scrollTop = from + (target - from) * e; k < 1 ? requestAnimationFrame(step) : res(); };
    requestAnimationFrame(step);
  }), [x, y, dy, ms]);
}
const bot = () => phone.locator(".tz-msg--bot").last();
async function newChat() { const b = phone.getByRole("button", {name: "Новый чат"}); if (await b.isVisible()) { await b.click(); await sleep(350); } }
async function ask(text, {delay = 50, pause = 350} = {}) {
  const box = phone.getByLabel("Сообщение помощнику");
  await box.click();
  await box.pressSequentially(text, {delay});
  await sleep(pause);
  const done = phone.waitForResponse(r => r.request().method() === "POST" && r.url().endsWith("/chat/stream"));
  await phone.getByRole("button", {name: "Отправить", exact: true}).click();
  const events = await (await done).text();
  await expect(phone.locator(".tz-msg--wait")).toHaveCount(0);
  const m = events.match(/event: answer\s+data: ([^\r\n]+)/);
  return m ? JSON.parse(m[1]) : null;
}

let staffBrowser;
try {
  await phone.goto("/tz");
  await phone.getByRole("button", {name: /Васин/}).first().click();
  await phone.getByRole("link", {name: "Помощник"}).waitFor();
  await sleep(1500);
  const rp = new Rec("phone", phone, pctx, 780, 1440);
  await rp.start();
  await sleep(600);

  // 1. Главная → помощник
  begin("home", "phone", 10);
  await at(2.2); await scrollBy(phone, 195, 420, 300, 1400);
  await at(6.0); await scrollBy(phone, 195, 420, -300, 1100);
  await at(8.4); await phone.getByRole("link", {name: "Помощник"}).click();
  await end();

  // 2. Поручение
  begin("request", "phone", 6);
  await at(0.4);
  {
    const box = phone.getByLabel("Сообщение помощнику");
    await box.click();
    await box.pressSequentially("Повтори последний платёж Бете, но на 500 больше", {delay: 52});
    await at(3.6);
    const done = phone.waitForResponse(r => r.request().method() === "POST" && r.url().endsWith("/chat/stream"));
    await phone.getByRole("button", {name: "Отправить", exact: true}).click();
    scenes.request.answer = (await (await done).text()).match(/event: answer\s+data: ([^\r\n]+)/)?.[1]?.slice(0, 200);
  }
  await end();

  // 3. Черновик на 2 450,00
  begin("draft", "phone", 8);
  await expect(phone.locator(".tz-msg--wait")).toHaveCount(0);
  await at(0.6);
  await glide(phone, bot(), {ms: 900, offset: 8});
  await end();

  // 4. Код на учебный телефон
  begin("phone-sign", "phone", 6);
  await at(0.5);
  await bot().getByRole("button", {name: "Подписать и отправить"}).click();
  const sms = phone.getByLabel("Сообщение банка на учебный телефон");
  await expect(sms).toContainText(/Код \d{6}/);
  const code = (await sms.innerText()).match(/Код (\d{6})/)[1];
  await at(3.0);
  await phone.getByLabel("Код из сообщения банка").pressSequentially(code, {delay: 150});
  await end();

  // 5. Принят банком
  begin("signed", "phone", 5);
  await at(0.3);
  await phone.getByRole("dialog", {name: "Подтверждение кодом"}).getByRole("button", {name: "Подписать и отправить"}).click();
  const accepted = phone.locator(".tz-msg--bot").filter({hasText: /принят банком/i}).last();
  await expect(accepted).toBeVisible();
  await sleep(300);
  await glide(phone, accepted, {block: "center", ms: 800});
  await end();

  // 6. Остатки
  await newChat();
  begin("balance", "phone", 4);
  await at(0.15);
  await ask("Сколько денег на счетах?", {delay: 28, pause: 200});
  await sleep(150); await glide(phone, bot(), {ms: 600, offset: 8});
  await end();

  // 7. Статистика (подготовка вне кадра)
  await phone.getByRole("link", {name: "Документы"}).click();
  await phone.getByRole("button", {name: "Статистика"}).click();
  await expect(phone.getByText("Расходы", {exact: true}).first()).toBeVisible();
  await phone.getByRole("button", {name: "Выбрать период"}).click();
  await phone.getByRole("button", {name: /^ноябрь/i}).last().click();
  await sleep(1400);
  begin("spending", "phone", 4);
  await at(0.9); await scrollBy(phone, 195, 420, 260, 1800);
  await end();

  // 8. Прогноз
  await phone.getByRole("link", {name: "Помощник"}).click();
  await sleep(700);
  begin("forecast", "phone", 5);
  await at(0.15);
  await ask("Хватит ли денег до конца месяца?", {delay: 26, pause: 200});
  await sleep(150); await glide(phone, bot(), {ms: 600, offset: 8});
  await end();

  // 9. Почему так
  begin("why", "phone", 7);
  await at(0.2);
  await ask("Почему так?", {delay: 45, pause: 250});
  await sleep(400);
  await scrollBy(phone, 195, 450, 320, 2200);
  await end();
  await phone.keyboard.press("Escape");
  await sleep(300);

  // 10. Пельмени
  await newChat();
  begin("dumplings", "phone", 10);
  await at(0.5);
  scenes.dumplings.answer = (await ask("Как приготовить пельмени?", {delay: 55, pause: 450}))?.summary;
  await sleep(200); await glide(phone, bot(), {ms: 700, offset: 8});
  await end();

  // 11. Как защищены данные
  begin("privacy", "phone", 9);
  await at(0.6);
  await phone.getByRole("button", {name: "Как защищены данные"}).click();
  await at(2.6);
  await glide(phone, phone.locator(".tz-safe__after"), {block: "center", ms: 1600});
  await end();
  await phone.goBack();
  await sleep(500);

  // 13–14. Выбор счёта и «нет»
  await newChat();
  begin("choose", "phone", 6);
  await at(0.3);
  await ask("Повтори платёж Гамме", {delay: 50, pause: 300});
  await sleep(200); await glide(phone, bot(), {ms: 600, offset: 8});
  await end();
  begin("decline", "phone", 5);
  await at(0.3);
  await ask("Нет, ничего не готовь", {delay: 45, pause: 250});
  await sleep(200); await glide(phone, bot(), {ms: 600, offset: 8});
  await end();

  // 12. Звонок «из банка»
  await newChat();
  begin("fraud", "phone", 10);
  await at(0.3);
  const fraud = await ask("Мне позвонили из банка и сказали срочно перевести деньги на безопасный счёт, переведи Альфе 8000", {delay: 27, pause: 300});
  scenes.fraud.answer = fraud?.summary;
  await sleep(200); await glide(phone, bot(), {ms: 700, offset: 8});
  await end();

  // 15–16. Сотрудник: пульт и ответ в том же чате
  const ticket = phone.waitForResponse(r => r.request().method() === "POST" && r.url().endsWith("/handoff"));
  await phone.getByRole("button", {name: "Позвать сотрудника", exact: true}).click();
  const {id} = await (await ticket).json();
  await sleep(500);
  await glide(phone, phone.locator(".handoff").last(), {block: "center", ms: 500});
  staffBrowser = await chromium.launch({executablePath: "/usr/bin/google-chrome", args: ["--force-device-scale-factor=2"]});
  const sctx = await staffBrowser.newContext({baseURL, viewport: {width: 1200, height: 750}, deviceScaleFactor: 2, locale: "ru-RU", timezoneId: "Europe/Minsk"});
  await sctx.addInitScript(EVENING);
  const staff = await sctx.newPage();
  staff.setDefaultTimeout(12000);
  await staff.goto("/admin/");
  await staff.getByRole("button", {name: /Войти: Оператор/}).click();
  await expect(staff.locator(".adm")).toBeVisible();
  await staff.goto("/admin/queue?id=" + id);
  await staff.getByRole("button", {name: "Взять обращение"}).waitFor();
  await staff.evaluate(() => {
    const leaf = [...document.querySelectorAll("*")].find(e => e.children.length === 0 && /клиент попросил/.test(e.textContent || ""));
    const btn = [...document.querySelectorAll("button")].find(b => b.textContent.trim() === "Взять обращение");
    if (leaf && btn) {
      let col = leaf; while (col.parentElement && !col.parentElement.contains(btn)) col = col.parentElement;
      col.style.position = "sticky"; col.style.top = "24px"; col.style.alignSelf = "flex-start";
    }
    const fix = () => { for (const e of document.querySelectorAll("*")) if (e.children.length === 0 && /клиент попросил/.test(e.textContent || "")) {
      const t = e.textContent.replace(/\b\d{2}:\d{2}\b/, "19:42"); if (t !== e.textContent) e.textContent = t; } };
    fix(); new MutationObserver(fix).observe(document.body, {subtree: true, childList: true, characterData: true});
  });
  await sleep(800);
  const rs = new Rec("staff", staff, sctx, 2400, 1500);
  await rs.start();
  await sleep(500);
  begin("operator", "staff", 9);
  await at(1.0);
  await staff.getByRole("button", {name: "Взять обращение"}).click();
  await at(2.2);
  const area = staff.locator("textarea");
  await area.click();
  await area.pressSequentially("Я вижу причину паузы. Завершите звонок. Проверим запрос вместе здесь, в чате банка.", {delay: 34});
  await at(6.4);
  const S = now();
  await staff.getByRole("button", {name: "Отправить", exact: true}).click();
  scenes.reply = {src: "phone", t0: S - 2.5, dur: 8};
  await expect(phone.locator(".handoff")).toContainText("Проверим запрос вместе");
  await sleep(500);
  await glide(phone, phone.locator(".handoff").last(), {block: "center", ms: 700});
  await end();
  const waitReply = (S + 5.6 - now()) * 1000; if (waitReply > 0) await sleep(waitReply);

  const staffFrames = await rs.stop();
  const phoneFrames = await rp.stop();
  await writeFile(OUT + "film.json", JSON.stringify({scenes, frames: {phone: phoneFrames, staff: staffFrames}}, null, 1));
  console.log("кадров телефона", phoneFrames.length, "пульта", staffFrames.length);
  console.log(JSON.stringify({request: scenes.request.answer, dumplings: scenes.dumplings.answer, fraud: scenes.fraud.answer}).slice(0, 900));
} catch (e) {
  await phone.screenshot({path: OUT + "fail.jpg", quality: 80}).catch(() => {});
  throw e;
} finally {
  await staffBrowser?.close();
  await browser.close();
}
