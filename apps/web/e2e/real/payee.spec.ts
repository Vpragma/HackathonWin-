import { expect, test } from "@playwright/test";
import { ask, login, openAssistant, resetBank, snap } from "./bank";

// Пункт 4.1: проверка получателя по реестрам. «Светофор» с причиной, источником и датой — в карточке подписи
// перед платежом новому получателю и по просьбе «Проверь этого поставщика». Проверка ничего не блокирует.
test.describe.configure({ timeout: 120_000 });

const FOLDER = "solo/payee";

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("платёж новому получателю из реестра повышенного риска: «светофор» в карточке, подписать по-прежнему можно", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Заплати ПромСнабКомплекту 300 за материалы по договору");
  const turn = page.locator("article.turn").first();
  const card = turn.getByRole("region", { name: /Платёжное поручение № \d+/ });
  await expect(card).toContainText("ПромСнабКомплект");
  // причина, источник и дата — словами; решение за человеком
  await expect(card).toContainText("повышенным риском");
  await expect(card).toContainText(/данные\s+на\s+\d{2}\.\d{2}\.\d{4}/);
  await expect(card).toContainText("Решение за вами");
  // проверка ничего не блокирует: кнопка подписи доступна
  await expect(card.getByRole("button", { name: "Подписать платёж" })).toBeEnabled();
  await card.scrollIntoViewIfNeeded();
  await snap(page, info, "01-card-yellow-light", FOLDER);
});

test("«Проверь этого поставщика»: варианты из документов на подписи → запись об исключении из ЕГР", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Проверь этого поставщика");
  const first = page.locator("article.turn").first();
  await expect(first).toContainText("Кого проверить по реестрам?");
  await first.getByRole("button", { name: /Савицкий Олег Петрович/ }).click();
  const second = page.locator("article.turn").nth(1);
  await expect(second).toHaveAttribute("data-phase", "done", { timeout: 30_000 });
  await expect(second).toContainText("есть важная запись в реестре");
  await expect(second).toContainText("исключении");
  await expect(second).toContainText(/платёж\s+не\s+заблокирован/i);
  await second.scrollIntoViewIfNeeded();
  await snap(page, info, "02-check-red", FOLDER);

  // получатель без записей — «замечаний нет»
  await ask(page, "Проверь поставщика Ковалёва");
  const third = page.locator("article.turn").nth(2);
  await expect(third).toContainText("замечаний нет");
});
