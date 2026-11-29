import { expect, test } from "@playwright/test";
import { ask, login, openAssistant, readCode, resetBank, snap } from "./bank";

// Операция 33 «Напоминания»: поставил в чате → подтвердил в карточке → вижу в списке.
// Дата и текст — только из слов человека; напоминание денег не двигает.
test.describe.configure({ timeout: 120_000 });

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("напоминание: «Напомни завтра позвонить бухгалтеру» → подтверждение в карточке → список напоминаний", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Напомни завтра позвонить бухгалтеру");
  const turn = page.locator("article.turn").first();
  await expect(turn).toContainText("позвонить бухгалтеру");
  const card = turn.getByRole("region", { name: /Напоминание/ });
  await expect(card).toBeVisible();
  await card.scrollIntoViewIfNeeded();
  await snap(page, info, "01-reminder-card", "solo/reminder");
  // подтверждает только человек: интерфейс просит код из «телефона» и для напоминания
  await card.getByRole("button", { name: "Сохранить напоминание" }).click();
  const code = await readCode(page, info);
  expect(code).toMatch(/^\d{6}$/);
  await card.getByLabel("Код из SMS").fill(code);
  await card.getByRole("button", { name: "Сохранить напоминание" }).click();
  await expect(turn.locator('.sign-card--done[data-doc-status="EXECUTED"]')).toBeVisible({ timeout: 20_000 });

  await ask(page, "Какие у меня напоминания?");
  const second = page.locator("article.turn").nth(1);
  await expect(second).toContainText("позвонить бухгалтеру");
  await second.scrollIntoViewIfNeeded();
  await snap(page, info, "02-reminder-list", "solo/reminder");
});
