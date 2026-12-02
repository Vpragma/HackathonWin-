import { expect, type Page, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Снимки «стало» для утра (запись 02.12 01:15, пункт 6): главная, ответы помощника родными элементами, «Почему» листом и
// приложение в рамке телефона на компьютере. Сами проверки поведения — в assistant.spec.ts и shell.spec.ts.

// v2 — снимки ночи 02.12 («было» для v3/compare.html): их не перезаписываем, нынешний вид — в look/
const SHOTS = path.resolve(fileURLToPath(new URL(".", import.meta.url)), "../../../../work/screens/tz-app/look");
const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;

test.beforeEach(async ({ request }) => {
  const res = await request.post(`${BANK}/_service/reset`, { headers: { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" }, data: { set: "own" } });
  expect(res.ok()).toBeTruthy();
});
test.afterEach(async ({ request }) => {
  await request.post(`${BANK}/_service/reset`, { headers: { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" } });
});

async function login(page: Page) {
  await page.goto("/tz");
  await page.getByRole("button", { name: /Васин/ }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
}

async function say(page: Page, text: string) {
  await page.getByLabel("Сообщение помощнику").fill(text);
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
}

const shot = (page: Page, name: string) => page.screenshot({ path: path.join(SHOTS, name) });

test("стало: телефон", async ({ page }) => {
  test.skip(test.info().project.name !== "tz-390", "снимки — на 390");
  mkdirSync(SHOTS, { recursive: true });
  await login(page);
  await expect(page.getByText("24 950,35")).toBeVisible();
  await shot(page, "after-01-home.png");
  await page.getByRole("link", { name: "Помощник" }).click();
  await shot(page, "after-02-assistant-empty.png");
  await say(page, "Сколько у меня денег?");
  await shot(page, "after-03-money.png");
  await say(page, "Найди платежи Бете");
  await shot(page, "after-04-found.png");
  await say(page, "Повтори последний платёж Бете");
  await expect(page.locator(".tz-win--draft").last()).toBeVisible();
  await shot(page, "after-05-draft.png");
  await page.getByRole("button", { name: "Почему ты так решил?" }).click();
  await expect(page.getByRole("dialog", { name: "Почему я так решил" })).toBeVisible();
  await shot(page, "after-06-why.png");
  await page.getByRole("dialog", { name: "Почему я так решил" }).getByRole("button", { name: "Закрыть" }).click();
  await say(page, "как готовить пельмени");
  await shot(page, "after-07-offtopic.png");
});

test("стало: компьютер — приложение в рамке телефона", async ({ page }) => {
  test.skip(test.info().project.name !== "tz-390", "снимки — один раз");
  mkdirSync(SHOTS, { recursive: true });
  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page);
  await expect(page.getByText("24 950,35")).toBeVisible();
  const frame = await page.locator(".tz-frame").boundingBox();
  expect(frame?.width ?? 0).toBeLessThan(440);
  await shot(page, "after-08-desktop.png");
});
