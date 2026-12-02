import { expect, type Page, test } from "@playwright/test";

// Запись человека 02.12 07:30: блок 1 — клиент нигде не видит названия модели и её поставщика; блок 2 — экран
// «Как защищены данные» из «Инфо» и из шапки помощника.

const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;
const NAMES = /claude|haiku|sonnet|anthropic/i;

test.beforeEach(async ({ request }) => {
  const res = await request.post(`${BANK}/_service/reset`, { headers: { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" } });
  expect(res.ok()).toBeTruthy();
});

async function login(page: Page) {
  await page.goto("/tz");
  await page.getByRole("button", { name: /Васин/ }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
}

test("«Как защищены данные»: путь данных, пример до и после, сроки — из «Инфо»", async ({ page }) => {
  await login(page);
  await page.goto("/tz/info");
  await page.getByRole("button", { name: "Как защищены данные" }).click();
  await expect(page.getByRole("heading", { name: "Как защищены данные" })).toBeVisible();
  await expect(page.getByText("Ваши данные остаются в банке")).toBeVisible();
  await expect(page.getByText(/\[КОНТРАГЕНТ_1\].*\[СЧЁТ_1\].*\[ЛИЦО_1\].*\[ТЕЛЕФОН_1\]/)).toBeVisible();
  await expect(page.getByText(/AES-256-GCM/)).toBeVisible();
  await expect(page.getByText(/удаляется сразу после разбора/)).toBeVisible();
  expect(await page.locator("body").innerText()).not.toMatch(NAMES);
});

test("щит в шапке помощника ведёт на тот же экран; в помощнике нет названия модели", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Помощник" }).click();
  const chat = page.getByRole("region", { name: "Помощник" });
  await expect(chat).toBeVisible();
  expect(await chat.innerText()).not.toMatch(NAMES);
  await chat.getByRole("button", { name: "Как защищены данные" }).click();
  await expect(page.getByRole("heading", { name: "Как защищены данные" })).toBeVisible();
});
