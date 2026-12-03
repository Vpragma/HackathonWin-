/** v3: снимки и короткие записи пульта (2×) после наполнения, старый банк «Вежа» в телефоне. */
import {createRequire} from "node:module";
import {mkdir, writeFile} from "node:fs/promises";
const {chromium, expect} = createRequire("/home/claude/hackathonwin-/apps/web/package.json")("@playwright/test");
const baseURL = "http://127.0.0.1:" + Number(process.env.WEB_PORT);
const OUT = "/home/claude/hackathonwin-/.cache/vid2/v3/cap/";
await mkdir(OUT, {recursive: true});
const sleep = ms => new Promise(r => setTimeout(r, ms));
const EVENING = `(() => { const R = Date; const delta = R.parse("2026-12-02T19:48:00+03:00") - R.now();
  class D extends R { constructor(...a) { if (a.length === 0) super(R.now() + delta); else super(...a); } static now() { return R.now() + delta; } }
  D.parse = R.parse; D.UTC = R.UTC; globalThis.Date = D; })();`;
const browser = await chromium.launch({executablePath: "/usr/bin/google-chrome", args: ["--force-device-scale-factor=2"]});
const log = [];
async function clip(page, ctx, name, act, ms = 2600) {
  await mkdir(OUT + name, {recursive: true});
  const cdp = await ctx.newCDPSession(page); const frames = []; let n = 0;
  cdp.on("Page.screencastFrame", f => { const file = name + "/" + String(n++).padStart(5, "0") + ".jpg"; frames.push({t: f.metadata.timestamp, file});
    writeFile(OUT + file, Buffer.from(f.data, "base64")); cdp.send("Page.screencastFrameAck", {sessionId: f.sessionId}).catch(() => {}); });
  await cdp.send("Page.startScreencast", {format: "jpeg", quality: 92, maxWidth: 2880, maxHeight: 1800});
  await sleep(500); const t0 = Date.now() / 1000; await act(); await sleep(ms);
  await cdp.send("Page.stopScreencast"); await sleep(300);
  await writeFile(OUT + name + ".json", JSON.stringify({t0, frames})); log.push(name + ": " + frames.length);
}
try {
  // --- пульт: администратор
  const actx = await browser.newContext({baseURL, viewport: {width: 1440, height: 900}, deviceScaleFactor: 2, locale: "ru-RU", timezoneId: "Europe/Minsk"});
  await actx.addInitScript(EVENING);
  const a = await actx.newPage(); a.setDefaultTimeout(15000);
  await a.goto("/admin/");
  await a.getByRole("button", {name: /Войти: Администратор/}).click();
  await a.locator(".adm-nav__item").first().waitFor();
  const go = async name => {
    await a.locator(".adm-nav__item").filter({hasText: name}).first().click();
    await a.getByRole("heading", {name, exact: true, level: 1}).waitFor();
    await a.locator(".adm-page").getByText("Загрузка…", {exact: true}).waitFor({state: "hidden"}).catch(() => {});
    await sleep(700);
  };
  for (const [name, key] of [["Обзор", "overview"], ["Разговоры и журнал", "journal"], ["Обращения", "queue"], ["Оценки ответов", "ratings"],
                              ["Операции", "operations"], ["Модель", "model"], ["Безопасность", "security"], ["Стоп-кран", "stop"], ["Клиенты", "clients"]]) {
    try { await go(name); await a.screenshot({path: OUT + "admin-" + key + ".jpg", quality: 92}); log.push("shot " + key); }
    catch (e) { log.push("! " + key + " " + e.message.split("\n")[0]); }
  }
  try { await go("Безопасность");
    await clip(a, actx, "clip-integrity", async () => { await a.getByRole("button", {name: /Проверить целостность журнала/}).click(); }, 3000);
    await a.screenshot({path: OUT + "admin-integrity.jpg", quality: 92}); } catch (e) { log.push("! integrity " + e.message.split("\n")[0]); }
  try { await go("Модель");
    const row = a.locator("li, tr, .adm-row, div").filter({hasText: /^GigaChat/}).filter({has: a.getByRole("button", {name: "Поставить"})}).last();
    await clip(a, actx, "clip-model", async () => { await row.getByRole("button", {name: "Поставить"}).click(); }, 3000);
    await a.screenshot({path: OUT + "admin-model-after.jpg", quality: 92}); } catch (e) { log.push("! model " + e.message.split("\n")[0]); }
  try { await go("Стоп-кран");
    await clip(a, actx, "clip-stop", async () => { await a.getByRole("button", {name: /Остановить подготовку документов/}).click(); }, 3000);
    await a.screenshot({path: OUT + "admin-stop-after.jpg", quality: 92}); } catch (e) { log.push("! stop " + e.message.split("\n")[0]); }
  await actx.close();

  // --- старый банк «Вежа» в телефоне
  const pctx = await browser.newContext({baseURL, viewport: {width: 390, height: 720}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: "ru-RU", timezoneId: "Europe/Minsk"});
  await pctx.addInitScript(EVENING);
  const p = await pctx.newPage(); p.setDefaultTimeout(15000);
  try {
    await p.goto("/login?theme=dark");
    await p.getByRole("button", {name: "Войти как демо-ИП"}).click();
    await p.waitForURL(/\/$/); await sleep(1500);
    await p.screenshot({path: OUT + "veja-home.jpg", quality: 92}); log.push("veja home");
    const chat = p.getByRole("link", {name: /Помощник|Чат/}).or(p.getByRole("button", {name: /^Помощник$|^Чат$/})).first();
    await chat.click(); await sleep(1200);
    await p.screenshot({path: OUT + "veja-chat.jpg", quality: 92});
    const box = p.locator("textarea").first();
    await box.click(); await box.pressSequentially("Сколько денег на счетах?", {delay: 30});
    await p.keyboard.press("Enter"); await sleep(4500);
    await p.screenshot({path: OUT + "veja-answer.jpg", quality: 92}); log.push("veja answer");
  } catch (e) { log.push("! veja " + e.message.split("\n")[0]); await p.screenshot({path: OUT + "veja-fail.jpg", quality: 80}).catch(() => {}); }
} finally { await browser.close(); console.log(log.join("\n")); }
