import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { login, openAssistant, resetBank, snap } from "./bank";

// Оплата по файлу счёта (docs/14, раздел 1; пункты 9.1, 9.4): скрепка в поле ввода → файл уходит помощнику →
// карточка подписи с пометками «из счёта». Счёт известного поставщика с другим счётом — красное предупреждение,
// а деньги — на счёт из справочника. Модель не нужна: файл читает код (на стенде — встроенные правила).
test.describe.configure({ timeout: 150_000 });

const FOLDER = "solo/invoice";
const demo = (name: string) => fileURLToPath(new URL(`../../../../demo/invoices/${name}`, import.meta.url));
const PICKER = '.composer input[type="file"][accept^="application/pdf,image/jpeg,image/png,image/webp"]';

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("счёт файлом: скрепка → превью → карточка подписи с пометками «из счёта»", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);

  await page.locator(PICKER).first().setInputFiles(demo("01-schet-lakkraska.pdf"));
  const chip = page.locator(".composer .attach-chip");
  await expect(chip).toContainText("01-schet-lakkraska.pdf");
  // без слов: «оплати» подразумевается, кнопка отправки доступна
  await page.getByRole("button", { name: "Отправить", exact: true }).click();

  const turn = page.locator("article.turn").last();
  await expect(turn.locator(".turn__ask .attach-chip")).toContainText("01-schet-lakkraska.pdf");
  const card = turn.locator(".sign-card");
  await expect(card).toContainText("ЛакКраска", { timeout: 30_000 });
  await expect(card).toContainText("365,00 BYN");
  // в короткой карточке видна пометка у назначения; остальные реквизиты — по «Все реквизиты»
  await expect(card.locator(".from-file:visible").first()).toBeVisible();
  await expect(turn).toContainText("1207"); // номер счёта — в назначении
  await card.scrollIntoViewIfNeeded();
  await snap(page, info, "01-invoice-card", FOLDER);
});

test("счёт с другим счётом известного поставщика: красное предупреждение, платёж — на счёт из справочника", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);

  await page.locator(PICKER).first().setInputFiles(demo("03-schet-belmebeltorg-drugoy-schet.pdf"));
  await page.getByLabel("Сообщение помощнику").fill("оплати");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();

  const turn = page.locator("article.turn").last();
  await expect(turn.locator(".sign-card")).toContainText("Белмебельторг", { timeout: 30_000 });
  await expect(turn).toContainText("не совпадает со счётом поставщика в справочнике");
  // в карточке — счёт из справочника, а не из файла
  await expect(turn.locator(".sign-card")).not.toContainText("BY07 XPUS 3012 0000 0000 0000 5501");
  await turn.locator(".sign-card").scrollIntoViewIfNeeded();
  await snap(page, info, "02-invoice-substituted", FOLDER);
});
