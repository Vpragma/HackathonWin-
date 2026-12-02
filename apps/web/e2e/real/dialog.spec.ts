import { expect, test } from "@playwright/test";
import { ask, login, openAssistant, resetBank, snap } from "./bank";

// Диалог как у живого человека (work/HUMAN.md, 29.11.2026): «отправь … 100 руб» сразу готовит платёж, вопрос один —
// о назначении, с вариантами; «Напишу сам» ничего не отправляет, ответ словами доходит до карточки подписи;
// служебных строк («Итог собран по шаблону», «Выполнил 2 из 4») на экране нет; «Отмени его» отменяет.
test.describe.configure({ timeout: 150_000 });

const FOLDER = "solo/dialog";

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("живой диалог: «отправь … 100 руб» → один вопрос с вариантами → «Напишу сам» → ответ словами → карточка → отмена", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);

  await ask(page, "отправь Отдел ФСЗН Ленинского района г. Минск 100 руб");
  const first = page.locator("article.turn").first();
  // ни про валюту, ни «подготовить или только проверить» помощник не спрашивает — только назначение
  await expect(first).toContainText("Что написать в назначении платежа?");
  await expect(first).not.toContainText("валют");
  await expect(first.locator(".sign-card")).toHaveCount(0);
  const options = first.getByRole("region", { name: "Выберите вариант" });
  await expect(options.getByRole("button", { name: "Взносы в ФСЗН за себя" })).toBeVisible();
  await expect(options.getByRole("button", { name: "Взносы в ФСЗН за работников" })).toBeVisible();
  await options.scrollIntoViewIfNeeded();
  await snap(page, info, "01-purpose-question", FOLDER);

  // «Напишу сам» ничего не отправляет: новой реплики нет, курсор — в поле ввода
  await options.getByRole("button", { name: "Напишу сам" }).click();
  await expect(page.locator("article.turn")).toHaveCount(1);
  await expect(page.locator(".composer__input")).toBeFocused();

  // ответ словами — это ответ на заданный вопрос, а не новый запрос
  await ask(page, "взносы за ноябрь");
  const second = page.locator("article.turn").nth(1);
  const card = second.locator(".sign-card");
  await expect(card).toContainText("ФСЗН");
  await expect(card).toContainText("100,00 BYN");
  await expect(card).toContainText("взносы за ноябрь");
  // «Подготовил … Осталось подписать»: «готово» звучало так, будто дело сделано (переписка человека 16:00)
  await expect(card.getByRole("button", { name: "Подписать платёж в бюджет" })).toBeVisible();
  await expect(card).toContainText("Черновик");
  await expect(second.locator("button.proc")).toContainText("Сделал:");
  await expect(page.locator("body")).not.toContainText("Итог собран по шаблону");
  await expect(page.locator("body")).not.toContainText("Выполнил");
  await card.scrollIntoViewIfNeeded();
  await snap(page, info, "02-card-after-answer", FOLDER);

  // «Отмени его» — последний документ разговора отменён, списка документов вместо отмены нет
  await ask(page, "Отмени его");
  const third = page.locator("article.turn").nth(2);
  await expect(third).toContainText("отменён");
  await expect(third).toContainText("Деньги не списаны");
  await snap(page, info, "03-cancelled", FOLDER);
});

test("живой диалог: два уточнения — и честная остановка с кнопкой «Начать заново»", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);

  await ask(page, "Заплати Ковалёву");
  await expect(page.locator("article.turn").first()).toContainText("Сколько и за что перевести");
  await ask(page, "не знаю");
  const second = page.locator("article.turn").nth(1);
  await expect(second).toContainText("Можно выбрать вариант ниже или сказать своими словами.");
  await ask(page, "ну не знаю я");
  const third = page.locator("article.turn").nth(2);
  await expect(third).toContainText("останавливаюсь");
  await expect(third).toContainText("Документов по этому запросу не создано");
  await expect(third.locator(".sign-card")).toHaveCount(0);
  const restart = third.getByRole("button", { name: "Начать заново" });
  await expect(restart).toBeVisible();
  await third.scrollIntoViewIfNeeded();
  await snap(page, info, "04-honest-stop", FOLDER);
  await restart.click();
  await expect(page.locator("article.turn")).toHaveCount(3);
  await expect(page.locator(".composer__input")).toBeFocused();
});
