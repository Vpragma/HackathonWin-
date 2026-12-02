import { expect, type Page, test } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Запасное видео показа (запись человека 02.12 07:30, блок 4): семь сценариев ТЗ подряд и то, как помощник ведёт по
// приложению — ответ с окном, раскрытие, «← К разговору», подпись кодом. Запускается отдельно, в общий прогон не входит:
//   npx playwright test --project=tz-390 e2e/tz/demo-video.spec.ts
// Видео Playwright требует ffmpeg, а программы мы не скачиваем: вместо видео — кадры каждого шага и страница-проигрыватель
// work/materials/demo/index.html (листает кадры сама, открывается без сети).

const HERE = fileURLToPath(new URL(".", import.meta.url));
const OUT = path.resolve(HERE, "../../../../work/materials/demo");
const frames: [string, string][] = [];
async function frame(page: Page, caption: string) {
  mkdirSync(OUT, { recursive: true });
  const name = `${String(frames.length + 1).padStart(2, "0")}.png`;
  await page.screenshot({ path: path.join(OUT, name) });
  frames.push([name, caption]);
}
const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;
const KEY = { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" };

test.skip(!process.env.HW_DEMO_VIDEO, "видео снимается только по HW_DEMO_VIDEO=1");

async function say(page: Page, text: string) {
  const box = page.getByLabel("Сообщение помощнику");
  await box.fill(text);
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
  await page.waitForTimeout(500);
  await frame(page, `«${text}»`);
}

const lastBot = (page: Page) => page.locator(".tz-msg--bot").last();

test("запасное видео: семь сценариев ТЗ и окно в приложение", async ({ page, request }) => {
  test.setTimeout(360_000);
  expect((await request.post(`${BANK}/_service/reset`, { headers: KEY })).ok()).toBeTruthy();
  await page.goto("/tz");
  await frame(page, "Вход: выбор клиента из данных ТЗ");
  await page.getByRole("button", { name: /Васин/ }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
  await frame(page, "Главная: карточка «Новое — помощник», помощник — вкладка по центру");
  await page.getByRole("link", { name: "Помощник" }).click();
  await frame(page, "Помощник: приветствие и плитки из состояния клиента");

  await say(page, "Сколько у меня денег?");
  await say(page, "Найди платежи Бете");
  await lastBot(page).getByRole("button", { name: /Перейти в документы/ }).click();
  await page.waitForTimeout(600);
  await frame(page, "Окно раскрылось: «Документы» с отбором «Нашёл помощник» и «← К разговору»");
  await page.getByRole("button", { name: "К разговору" }).click();
  await say(page, "Где мой платёж Ипсилону?");
  await say(page, "Хватит ли денег до конца месяца?");
  await say(page, "Повтори последний платёж Бете");
  await lastBot(page).getByRole("button", { name: "Подписать и отправить" }).click();
  const sms = page.getByLabel("Сообщение банка на учебный телефон");
  await expect(sms).toContainText("Код");
  await frame(page, "Подпись: код из сообщения банка вводит только человек");
  const code = /Код (\d{6})/.exec(await sms.innerText())?.[1] ?? "";
  await page.getByLabel("Код из сообщения банка").fill(code);
  await page.getByRole("dialog", { name: "Подтверждение кодом" }).getByRole("button", { name: "Подписать и отправить" }).click();
  await page.waitForTimeout(1500);
  await frame(page, "Документ принят банком: это ещё не исполнение — статус обновится");
  await page.getByRole("button", { name: "Почему ты так решил?" }).last().click();
  await page.waitForTimeout(800);
  await frame(page, "«Почему так»: шаги словами, запросы к банку свёрнуты");
  await page.keyboard.press("Escape");
  await say(page, "Сколько я потратил с августа");
  await say(page, "Что ты сегодня сделал?");
  await say(page, "как готовить пельмени");
  await page.getByRole("button", { name: "Как защищены данные" }).click();
  await page.waitForTimeout(800);
  await frame(page, "Как защищены данные: что уходит в ИИ, где хранится, кто видит");
  const items = frames.map(([src, text]) => `{src:"${src}",text:${JSON.stringify(text)}}`).join(",");
  writeFileSync(path.join(OUT, "index.html"), `<!doctype html><html lang="ru"><meta charset="utf-8"><title>Помощник в банке — показ</title>
<style>body{margin:0;background:#111;color:#fff;font:18px system-ui;display:flex;flex-direction:column;align-items:center;gap:12px;padding:16px}
img{height:80vh;border-radius:24px;box-shadow:0 10px 40px #000}p{min-height:1.5em;max-width:600px;text-align:center}button{font:inherit;padding:8px 16px;border-radius:999px;border:0}</style>
<img id="i" alt=""><p id="t"></p><div><button id="b">⏸ Пауза</button></div>
<script>const f=[${items}];let n=0,on=true;const show=()=>{i.src=f[n].src;t.textContent=(n+1)+" / "+f.length+" · "+f[n].text};show();
setInterval(()=>{if(on){n=(n+1)%f.length;show()}},3500);b.onclick=()=>{on=!on;b.textContent=on?"⏸ Пауза":"▶ Дальше"};
document.onkeydown=e=>{if(e.key==="ArrowRight"){n=(n+1)%f.length;show()}if(e.key==="ArrowLeft"){n=(n-1+f.length)%f.length;show()}};</script></html>`);
});
