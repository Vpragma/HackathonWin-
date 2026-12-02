import { expect, type Page, test } from "@playwright/test";
import { copyFileSync, mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Запасное видео показа (запись человека 02.12 07:30, блок 4): семь сценариев ТЗ подряд и то, как помощник ведёт по
// приложению — ответ с окном, раскрытие, «← К разговору», подпись кодом. Запускается отдельно, в общий прогон не входит:
//   npx playwright test --project=tz-390 e2e/tz/demo-video.spec.ts
// Видео — work/materials/demo.webm.

const HERE = fileURLToPath(new URL(".", import.meta.url));
const OUT = path.resolve(HERE, "../../../../work/materials");
const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;
const KEY = { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" };

test.use({ video: { mode: "on", size: { width: 390, height: 844 } } });
test.skip(!process.env.HW_DEMO_VIDEO, "видео снимается только по HW_DEMO_VIDEO=1");

async function say(page: Page, text: string, pause = 2600) {
  const box = page.getByLabel("Сообщение помощнику");
  await box.click();
  await box.pressSequentially(text, { delay: 35 });
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
  await page.waitForTimeout(pause);
}

const lastBot = (page: Page) => page.locator(".tz-msg--bot").last();

test("запасное видео: семь сценариев ТЗ и окно в приложение", async ({ page, request }) => {
  test.setTimeout(360_000);
  expect((await request.post(`${BANK}/_service/reset`, { headers: KEY })).ok()).toBeTruthy();
  await page.goto("/tz");
  await page.waitForTimeout(1200);
  await page.getByRole("button", { name: /Васин/ }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
  await page.waitForTimeout(2200);
  await page.getByRole("link", { name: "Помощник" }).click();
  await page.waitForTimeout(1500);

  await say(page, "Сколько у меня денег?");
  await say(page, "Найди платежи Бете", 1800);
  await lastBot(page).getByRole("button", { name: /Документы.*Открыть/ }).click();
  await page.waitForTimeout(2600);
  await page.getByRole("button", { name: "К разговору" }).click();
  await page.waitForTimeout(1200);
  await say(page, "Где мой платёж Ипсилону?");
  await say(page, "Хватит ли денег до конца месяца?");
  await say(page, "Повтори последний платёж Бете", 3200);
  await lastBot(page).getByRole("button", { name: "Подписать и отправить" }).click();
  const sms = page.getByLabel("Сообщение банка на учебный телефон");
  await expect(sms).toContainText("Код");
  await page.waitForTimeout(1500);
  const code = /Код (\d{6})/.exec(await sms.innerText())?.[1] ?? "";
  await page.getByLabel("Код из сообщения банка").pressSequentially(code, { delay: 120 });
  await page.getByRole("dialog", { name: "Подтверждение кодом" }).getByRole("button", { name: "Подписать и отправить" }).click();
  await page.waitForTimeout(2600);
  await page.getByRole("button", { name: "Почему ты так решил?" }).last().click();
  await page.waitForTimeout(3000);
  await page.keyboard.press("Escape");
  await say(page, "Сколько я потратил с августа");
  await say(page, "Что ты сегодня сделал?");
  await say(page, "как готовить пельмени");
  await page.getByRole("button", { name: "Как защищены данные" }).click();
  await page.waitForTimeout(3500);
  await page.mouse.wheel(0, 900);
  await page.waitForTimeout(2500);

  const video = page.video();
  await page.close();
  if (video) {
    mkdirSync(OUT, { recursive: true });
    copyFileSync(await video.path(), path.join(OUT, "demo.webm"));
  }
});
