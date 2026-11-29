import { expect, test } from "@playwright/test";
import { isMobile, login, openAssistant, resetBank, snap } from "./bank";

// BACKLOG 3.10: «Что умеет помощник» — все операции, банки, каналы и модель на одном экране, из реестра помощника.
test.describe.configure({ timeout: 90_000 });

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("что умеет помощник: счётчики из реестра, два банка, пример уходит в чат", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  await page.getByRole("link", { name: "Что умеет помощник" }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Что умеет помощник" })).toBeVisible();

  // счётчики: операций исполнения у помощника нет вовсе
  const counts = page.getByRole("region", { name: "Сколько операций" });
  // 47 операций: 25 чтений (с курсами, картами и реквизитами — операции 45–47, с выгрузкой в ISO 20022 — 48,
  // docs/15) и 22 черновика (с платежом по файлу счёта — операция 21, docs/14)
  await expect(counts.locator("dd").nth(0)).toHaveText("47");
  await expect(counts.locator("dd").nth(1)).toHaveText("25");
  await expect(counts.locator("dd").nth(2)).toHaveText("22");
  await expect(counts.locator("dd").nth(3)).toHaveText("0");

  // оба банка стенда; человек вошёл в первый
  const works = page.getByRole("region", { name: "С чем работает" });
  await expect(works.locator('li[data-active="true"]')).toContainText("Банк Вежа");
  await expect(works).toContainText("Учебный банк Б");
  await expect(works).toContainText("Без модели: встроенные правила");
  await snap(page, info, "01-capabilities", "solo/capabilities");

  // разделы каталога и операции с классом
  const payments = page.getByRole("region", { name: "Платежи", exact: true });
  await expect(payments).toContainText("Платёж контрагенту");
  await expect(payments).toContainText("Готовит документ — подписываете вы");
  await payments.scrollIntoViewIfNeeded();
  await snap(page, info, "02-capabilities-payments", "solo/capabilities");

  // пример — кнопка: фраза уходит помощнику, ответ приходит
  await page.getByRole("button", { name: "Сколько у меня денег?" }).click();
  if (isMobile(info)) await openAssistant(page, info);
  const turn = page.locator("article.turn").first();
  await expect(turn).toHaveAttribute("data-phase", "done", { timeout: 30_000 });
  await expect(turn).toContainText("4 870,40");
});
