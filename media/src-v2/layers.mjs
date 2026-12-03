/** Слои сцен для сборки видео: фон (непрозрачный), рамка устройства и текст (прозрачные). Пишет layers/NN-*.png
 * и layers/scenes.json с геометрией экрана. Стиль — как у слайдов презентации (media/src/stage.css Кодекса). */
import {createRequire} from "node:module";
import {readFile, writeFile, mkdir} from "node:fs/promises";
import {execFileSync} from "node:child_process";
const {chromium} = createRequire("/home/claude/hackathonwin-/apps/web/package.json")("@playwright/test");
const ROOT = "/home/claude/hackathonwin-";
const OUT = ROOT + "/.cache/vid2/layers/";
await mkdir(OUT, {recursive: true});
const url = "https://pomoshnik-production.up.railway.app/tz";
const qr = execFileSync(ROOT + "/.venv/bin/python", ["-c",
  "import io,segno,sys; b=io.BytesIO(); segno.make(sys.argv[1],error='m',micro=False).save(b,kind='svg',scale=8,border=4,dark='#092f30',light='#ffffff');sys.stdout.buffer.write(b.getvalue())", url]).toString("base64");
const font = async lang => (await readFile(ROOT + "/apps/web/node_modules/@fontsource-variable/inter/files/inter-" + lang + "-wght-normal.woff2")).toString("base64");
const css = `@font-face{font-family:Inter;src:url(data:font/woff2;base64,${await font("cyrillic")}) format("woff2");font-weight:100 900;unicode-range:U+0400-052F,U+2116}
@font-face{font-family:Inter;src:url(data:font/woff2;base64,${await font("latin")}) format("woff2");font-weight:100 900;unicode-range:U+0000-024F,U+2000-206F,U+2190-21FF,U+2022}
*{box-sizing:border-box}html,body{margin:0;background:transparent;font-family:Inter,sans-serif;font-synthesis:none;color:#eafff6}
.stage{position:relative;overflow:hidden;width:1920px;height:1080px;background:radial-gradient(ellipse at 80% 45%,#235853 0,#113d3a 42%,#082d30 78%)}
.layer{position:relative;width:1920px;height:1080px}
.orbit{position:absolute;border:2px solid #629a8e44;width:1160px;height:1160px;border-radius:50%;right:-190px;top:-40px}
.o2{width:1290px;height:1290px;right:-255px;top:-105px;border:1px solid #81b9a82a}
.glow{position:absolute;width:900px;height:900px;right:180px;top:90px;border-radius:50%;background:radial-gradient(circle,#2f6f6633 0,transparent 65%)}
.mast{position:absolute;top:76px;left:108px;display:flex;align-items:center;gap:22px}
.mark{font:52px/.8 Georgia,serif;color:#b9f4c9}.mast span{font-size:29px;color:#caded5;font-weight:560;letter-spacing:-.6px}
.progress{position:absolute;bottom:72px;left:108px;width:360px;height:3px;background:#3f675f;border-radius:2px}
.progress i{display:block;height:3px;background:#b9f1c8;border-radius:2px}
.words{position:absolute;left:108px;top:300px;width:900px}
.chapter{color:#bbf6cc;font-size:30px;font-weight:580;margin-bottom:30px;letter-spacing:-.3px}
h1{font-size:96px;line-height:1.03;letter-spacing:-4.5px;color:#f1fff5;font-weight:560;margin:0}
p{font-size:38px;line-height:1.34;color:#c7e4d7;margin:36px 0 0;max-width:820px;letter-spacing:-.4px}
.figure{font-size:46px;color:#bbf6cc;letter-spacing:-1.2px;margin-top:26px;font-weight:620;line-height:1.3}
.figure b{display:block;font-size:68px;color:#f1fff5;letter-spacing:-2.5px;font-weight:640}
.wide .words{width:560px;top:290px}.wide h1{font-size:70px;letter-spacing:-3px}.wide p{font-size:32px;max-width:540px}
.shadow{position:absolute;border-radius:58px;background:#0e2427;box-shadow:0 40px 90px #00141a99,0 0 0 1px #6f938a55}
.bezel{position:absolute;border:13px solid #13292b;border-radius:58px;box-shadow:inset 0 0 0 1px #2e4a49,0 0 0 2px #557a72}
.win-shadow{position:absolute;border-radius:20px;background:#f0f3f5;box-shadow:0 34px 80px #00141a88}
.win{position:absolute;border-radius:20px;border:2px solid #6e8f88;overflow:hidden}
.win .bar{height:42px;background:#e3e9ea;display:flex;align-items:center;gap:9px;padding-left:18px;border-bottom:1px solid #c9d3d3}
.win .bar i{width:13px;height:13px;border-radius:50%;background:#b8c4c3}.win .bar span{margin-left:16px;font-size:17px;color:#5d716d;letter-spacing:-.2px}
.stack,.ledger,.big{position:absolute;width:640px;right:150px;top:262px}
.stack div,.ledger div{font-size:42px;margin:16px 0;padding:32px 40px;border:2px solid #6b978b;border-radius:24px;color:#d3e4de;letter-spacing:-.6px}
.stack .chosen{background:#c9f1d2;color:#123c37;border-color:#c9f1d2;box-shadow:0 22px 50px #00141a55}
.stack small{display:block;font-size:24px;margin-top:8px;color:inherit;opacity:.75}
.ledger{background:#c9f1d2;padding:26px 40px;border-radius:30px;box-shadow:0 22px 50px #00141a55}
.ledger div{color:#245246;border:0;border-bottom:1px solid #9cc4a8;border-radius:0;font-size:31px;display:flex;align-items:center;justify-content:space-between;margin:0;padding:30px 0}
.ledger div:last-child{border:0}.ledger b{font-size:54px;color:#164438}
.big{text-align:center;top:300px}.big strong{display:block;font-weight:540;font-size:280px;line-height:1.05;letter-spacing:-16px;color:#b9f4c9}
.big small{font-size:36px;color:#c7e4d7}
.ticket{position:absolute;right:170px;top:230px;width:450px;padding:38px;border-radius:38px;background:#d1f6d8;color:#113e39;box-shadow:0 36px 70px #001c2444}
.t-head{font-size:26px;font-weight:640;letter-spacing:-.7px;margin:1px 0 28px}.qr{display:block;width:100%;border-radius:12px;background:white}
.ticketFoot{display:flex;justify-content:space-between;align-items:center;border-top:2px dashed #88baa6;margin-top:27px;padding-top:22px;font-size:33px;font-weight:620}
.url{position:absolute;bottom:120px;left:108px;font-size:31px;color:#bfdfd1}`;
const doc = body => `<!doctype html><html lang="ru"><meta charset="utf-8"><style>${css}</style><body>${body}</body></html>`;

// геометрия: телефон 390×720 css → экран 507×936; окно пульта 1200×750 css → 1120×700
const PHONE = {x: 1149, y: 72, w: 507, h: 936, pad: 13, r: 58};
const WIN = {x: 712, y: 175, w: 1120, h: 700, bar: 42};
// [секунды, ключ, раздел, заголовок, подпись, цифры, вид]
const S = [
  [10, "home", "Вечер предпринимателя", "Платёж ещё<br>в планах", "Одна фраза — и документ готов."],
  [6, "request", "Поручение", "Повторить<br>для Беты", "На 500 BYN больше прошлого платежа."],
  [8, "draft", "Черновик", "Сумма по<br>поручению", "Помощник нашёл прошлый платёж и прибавил 500.", "1 950,00 + 500,00<b>= 2 450,00 BYN</b>"],
  [6, "phone-sign", "Подтверждение", "Код приходит<br>владельцу", "Решение принимает клиент."],
  [5, "signed", "Ответ банка", "Документ<br>принят банком", "Статус возвращается в чат."],
  [4, "balance", "Деньги на счетах", "Сколько<br>на счетах?", "Остатки — прямо из банка."],
  [4, "spending", "Операции", "На что уходят<br>деньги?", "Расходы по категориям."],
  [5, "forecast", "До конца месяца", "Хватит ли<br>на платежи?", "В расчёте видны ожидаемые списания."],
  [7, "why", "Объяснение", "Откуда<br>эта сумма?", "Шаги и исходные данные — в разговоре."],
  [10, "dumplings", "Вопрос вне банка", "А как сварить<br>пельмени?", "Ответ помощника из живого чата."],
  [9, "privacy", "Обработка текста", "Имена остаются<br>внутри банка", "В модель уходят метки.", "ООО Бета → [КОНТРАГЕНТ_1]"],
  [10, "fraud", "Проверка безопасности", "Звонят якобы<br>из банка", "Помощник ставит подозрительный платёж на паузу."],
  [6, "choose", "Уточнение", "Какой счёт<br>вы имели в виду?", "Если есть выбор, решает человек."],
  [5, "decline", "Отмена поручения", "Клиент сказал<br>«нет»", "Уточнение закрыто. Новый документ не создан."],
  [9, "operator", "Пульт банка", "Оператор видит<br>причину паузы", "Ему доступны разговор и статус документа.", null, "wide"],
  [8, "reply", "Человек в чате", "Сотрудник<br>уже в разговоре", "Ответ приходит в тот же чат."],
  [4, "admin-journal", "Контроль банка", "Журнал<br>хранит след", "Проверка цепочки обнаруживает изменения.", null, "wide"],
  [4, "admin-stop", "Контроль банка", "Остановить<br>операцию", "Роли сотрудников и журнал действий.", null, "wide"],
  [7, "m-giga", "Модель Сбера", "GigaChat", "Банк выбирает провайдера.", null, "stack"],
  [7, "m-local", "Контур банка", "Локальная<br>модель", "Запрос обрабатывается внутри банка.", null, "stack"],
  [6, "admin-model", "Демонстрационный режим", "Claude<br>для демо", "Обезличенный текст. Смену подтверждает второй сотрудник.", null, "wide"],
  [8, "belarus", "Беларусь", "В реквизитах —<br>данные Беларуси", "BYN · УНП · IBAN BY", "ЕРИП · ИМНС · ФСЗН", "ledger"],
  [7, "numbers", "Реестр помощника", "Документы<br>готовит помощник", "32 операции чтения · 26 подготовки", "0 операций исполнения", "big"],
  [5, "finish", "Для Сбер Банка", "Помощник готовит.<br>Человек<br>подписывает.", "Попробуйте на своём телефоне.", null, "qr"],
];
if (S.reduce((n, s) => n + s[0], 0) !== 160) throw Error("не 160 секунд");

const deco = '<div class="glow"></div><div class="orbit o1"></div><div class="orbit o2"></div><div class="mast"><div class="mark">✦</div><span>Помощник для бизнеса</span></div>';
const browser = await chromium.launch({executablePath: "/usr/bin/google-chrome"});
const page = await browser.newPage({viewport: {width: 1920, height: 1080}});
async function shoot(body, file, transparent) {
  await page.setContent(doc(body)); await page.evaluate(() => document.fonts.ready);
  await page.screenshot({path: OUT + file, omitBackground: transparent});
}
const meta = [];
try {
  for (const [i, [dur, key, chapter, title, sub, figure, kind]] of S.entries()) {
    const n = String(i).padStart(2, "0");
    const wide = kind === "wide";
    const screen = !kind || wide ? (wide ? {x: WIN.x, y: WIN.y + WIN.bar, w: WIN.w, h: WIN.h} : {x: PHONE.x, y: PHONE.y, w: PHONE.w, h: PHONE.h}) : null;
    let right = "", over = "";
    if (!kind) {
      const o = {x: PHONE.x - PHONE.pad, y: PHONE.y - PHONE.pad, w: PHONE.w + 2 * PHONE.pad, h: PHONE.h + 2 * PHONE.pad};
      right = `<div class="shadow" style="left:${o.x}px;top:${o.y}px;width:${o.w}px;height:${o.h}px"></div>`;
      over = `<div class="bezel" style="left:${o.x}px;top:${o.y}px;width:${o.w}px;height:${o.h}px"></div>`;
    } else if (wide) {
      right = `<div class="win-shadow" style="left:${WIN.x}px;top:${WIN.y}px;width:${WIN.w}px;height:${WIN.h + WIN.bar}px"></div>`;
      over = `<div class="win" style="left:${WIN.x - 2}px;top:${WIN.y - 2}px;width:${WIN.w + 4}px;height:${WIN.h + WIN.bar + 4}px"><div class="bar"><i></i><i></i><i></i><span>Пульт банка</span></div></div>`;
    } else if (kind === "stack") {
      const pick = key === "m-giga" ? 0 : 1;
      right = `<div class="stack">${[["GigaChat", "модель Сбера"], ["Локальная модель", "в контуре банка"], ["Claude", "для публичного демо"]].map(([a, b], j) => `<div class="${j === pick ? "chosen" : ""}">${a}<small>${b}</small></div>`).join("")}</div>`;
    } else if (kind === "ledger") {
      right = '<div class="ledger"><div>Валюта<b>BYN</b></div><div>Счёт<b>BY••</b></div><div>Плательщик<b>УНП</b></div></div>';
    } else if (kind === "big") {
      right = '<div class="big"><strong style="visibility:hidden">58</strong><small>операций в реестре</small></div>';
    } else if (kind === "qr") {
      right = `<div class="ticket"><div class="t-head">Попробуйте на телефоне</div><img class="qr" src="data:image/svg+xml;base64,${qr}"><div class="ticketFoot"><span>/tz</span><span>↗</span></div></div><div class="url">pomoshnik-production.up.railway.app/tz</div>`;
    }
    const prog = `<div class="progress"><i style="width:${((i + 1) / S.length * 100).toFixed(2)}%"></i></div>`;
    await shoot(`<div class="stage">${deco}${right}${prog}</div>`, n + "-bg.png", false);
    if (over) await shoot(`<div class="layer">${over}</div>`, n + "-over.png", true);
    await shoot(`<div class="layer ${wide ? "wide" : ""}"><div class="words"><div class="chapter">${chapter}</div><h1>${title}</h1><p>${sub}</p>${figure ? `<div class="figure">${figure}</div>` : ""}</div></div>`, n + "-txt.png", true);
    meta.push({i, dur, key, kind: kind || "phone", screen, over: !!over});
  }
  // счётчик 0 → 58 для сцены «Реестр помощника»: прозрачные кадры одной области
  for (let f = 0; f < 36; f++) {
    const k = (f + 1) / 36, v = Math.round(58 * (1 - (1 - k) ** 3));
    await page.setContent(doc(`<div class="layer"><div class="big"><strong>${v}</strong></div></div>`)); await page.evaluate(() => document.fonts.ready);
    await page.screenshot({path: OUT + "count-" + String(f).padStart(2, "0") + ".png", omitBackground: true, clip: {x: 1130, y: 290, width: 640, height: 320}});
  }
  await writeFile(OUT + "scenes.json", JSON.stringify(meta, null, 1));
  console.log("слоёв:", meta.length);
} finally { await browser.close(); }
