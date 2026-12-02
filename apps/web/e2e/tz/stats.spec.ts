import { expect, type Page, test } from "@playwright/test";

// Статистика банка из ТЗ (запись человека 02.12 13:55): вход — «Статистика» в «Документах» сверху слева (выделение —
// справа) и в «Ещё»; категории, месяцы, сравнение; категория раскрывается в операции; «Объяснить» и плитки открывают
// помощника с вопросом; ответ о тратах ведёт в статистику с тем же периодом.

const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;
const KEY = { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" };

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${BANK}/_service/reset`, { headers: KEY })).ok()).toBeTruthy();
});

async function login(page: Page) {
  await page.goto("/tz");
  await page.getByRole("button", { name: /Васин/ }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
}

const num = (s: string) => Number(s.replace(/[^\d,]/g, "").replace(",", "."));

test("«Статистика» в «Документах»: категории сходятся с итогом, операции категории, «Объяснить» открывает помощника", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Документы" }).click();
  // выделение документов не потерялось — оно справа
  await expect(page.getByRole("button", { name: "Выбрать несколько документов" })).toBeVisible();
  await page.getByRole("button", { name: "Статистика" }).click();
  await expect(page.getByTestId("tz-stats")).toBeVisible();
  await page.getByRole("tab", { name: "6 месяцев" }).click();
  const total = num(await page.getByTestId("tz-stats-total").innerText());
  expect(total).toBeGreaterThan(0);
  const rows = page.locator(".tz-stats__row strong");
  const sums = (await rows.allInnerTexts()).map(num);
  expect(Math.round(sums.reduce((a, b) => a + b, 0) * 100)).toBe(Math.round(total * 100)); // до копейки
  await expect(page.getByTestId("tz-stats-says")).toContainText("Больше всего уходит на"); // голос помощника, как в «Веже»
  await page.locator(".tz-stats__row").first().click();
  await expect(page.locator(".tz-stats__ops .tz-op").first()).toBeVisible();
  await page.getByRole("button", { name: "Объяснить" }).click();
  await expect(page.getByLabel("Сообщение помощнику")).toBeVisible();
  await expect(page.locator(".tz-msg--me").last()).toContainText("Объясни траты на");
});

test("вход из «Ещё» и плитка быстрого вызова", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Ещё" }).click();
  await page.getByRole("button", { name: "Статистика" }).first().click();
  await expect(page.getByTestId("tz-stats")).toBeVisible();
  await page.getByRole("button", { name: "Где мой платёж?" }).click();
  await expect(page.locator(".tz-msg--me").last()).toContainText("Где мой платёж?");
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
});

test("ответ о тратах → «Перейти в статистику» с тем же периодом", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Помощник" }).click();
  await page.getByLabel("Сообщение помощнику").fill("Сколько я потратил с августа");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
  await page.locator(".tz-msg--bot").last().getByRole("button", { name: "Перейти в статистику" }).click();
  await expect(page.getByTestId("tz-stats")).toBeVisible();
  await expect(page.getByText("Период из ответа помощника")).toBeVisible();
});
