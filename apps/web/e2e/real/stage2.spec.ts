import { expect, test, type Page } from "@playwright/test";
import { ask, isMobile, login, openAssistant, openFaults, readCode, resetBank, snap } from "./bank";

// Экраны этапа 2 на настоящих банке А и помощнике (BACKLOG 2.4, 2.6, 2.7, 2.13, 2.15): пульт сбоев, разбор ошибки,
// подмена черновика при подписи, «Почему так?», журнал запроса, «Что видела модель», паспорт платежа.
test.describe.configure({ timeout: 150_000 });

const STAGE = "stage-2";

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

async function closePanel(page: Page) {
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

test("пульт сбоев: «Не хватает денег» → разбор ошибки по четырём пунктам", async ({ page }, info) => {
  await login(page, info);
  await openFaults(page);
  const panel = page.getByRole("dialog", { name: "Пульт сбоев" });
  await panel.getByRole("radio", { name: /^Не хватает денег/ }).check();
  await panel.getByRole("button", { name: "Включить сбой" }).click();
  await expect(panel.locator(".faults__item")).toHaveCount(1);
  await snap(page, info, "13-faults", STAGE);
  await closePanel(page);
  await openFaults(page);
  await expect(panel.locator(".faults__item")).toContainText("Не хватает денег");
  await closePanel(page);

  await openAssistant(page, info);
  await ask(page, "Заплати Ковалёву 800 за аренду");
  const turn = page.locator("article.turn").last();
  await expect(turn.locator(".error-block, .refusal, .notice").first()).toBeVisible();
  await expect(turn.locator(".sign-card")).toHaveCount(0);
  await snap(page, info, "14-fault-error", STAGE);
});

test("подмена черновика после запроса кода — подпись не проходит, карточка показывает, что изменилось", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Заплати Ковалёву 800 за аренду");
  const turn = page.locator("article.turn").last();
  const card = turn.getByRole("region", { name: /Платёжное поручение № \d+/ });
  const number = /№\s*(\d+)/.exec((await card.getByRole("heading").first().textContent()) ?? "")?.[1];
  await card.getByRole("button", { name: "Подписать платёж" }).click();
  await readCode(page, info);

  // Банк меняет сумму мимо помощника.
  await openFaults(page);
  const panel = page.getByRole("dialog", { name: "Пульт сбоев" });
  expect(number).toBeTruthy();
  const select = panel.getByRole("combobox", { name: "Документ на подписи" });
  const doc = select.locator("option").filter({ hasText: new RegExp('№\\s*' + number + ',') });
  await expect(doc).toHaveCount(1);
  await select.selectOption((await doc.getAttribute("value"))!);
  await panel.getByLabel("Новая сумма").fill("900");
  await panel.getByRole("button", { name: "Подменить черновик" }).last().click();
  await closePanel(page);
  await openAssistant(page, info);

  // При обновлении изменённого документа сам интерфейс закрывает ввод прежнего кода.
  await expect(card).toContainText(/документ изменился/i);
  await expect(card.getByLabel("Код из SMS")).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Подписать платёж" })).toBeDisabled();
  await expect(card).toContainText("Изменилось: Сумма");
  await expect(card.locator('.fields__row[data-changed="true"]')).toContainText("900,00 BYN");
  await expect(turn.locator('.sign-card--done')).toHaveCount(0);
  await turn.locator(".sign-card").first().scrollIntoViewIfNeeded();
  await snap(page, info, "15-tamper", STAGE);
});

test("«Почему так?», журнал запроса, «Что видела модель», паспорт платежа", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Заплати Ковалёву 800 за аренду");
  const turn = page.locator("article.turn").last();

  // «Почему так?» раскрывает допущения, проверки и источники цифр под ответом.
  await turn.getByRole("button", { name: "Почему так?" }).click();
  await expect(page.locator(".why-details").first()).toBeVisible();
  await page.locator(".why-details").first().scrollIntoViewIfNeeded();
  await snap(page, info, "16-why", STAGE);
  if (info.project.name.includes("mobile")) await page.keyboard.press("Escape"); // на телефоне — листом снизу

  // Журнал запроса — служебная панель: события по порядку.
  await turn.getByRole("button", { name: "Журнал запроса" }).click();
  const journal = page.getByRole("dialog", { name: "Журнал запроса" });
  await expect(journal.locator(".journal__table tbody tr, .journal__item").first()).toBeVisible();
  await snap(page, info, "17-journal", STAGE);
  await closePanel(page);

  // Что видела модель — на заглушке модели обращений нет, это и написано.
  if (info.project.name.includes("mobile")) await turn.getByRole("button", { name: "Почему так?" }).click(); // строкой в этом листе
  await page.getByRole("button", { name: /^Что видел/ }).filter({ visible: true }).last().click();
  const model = page.getByRole("dialog", { name: /^Что видел/ });
  await expect(model).toBeVisible();
  await expect(model.locator(".model-view__call, .empty, .model-view__main").first()).toBeVisible();
  await snap(page, info, "18-model", STAGE);
  await closePanel(page);

  // Подпись и паспорт платежа.
  const card = turn.getByRole("region", { name: /Платёжное поручение № \d+/ });
  await card.getByRole("button", { name: "Подписать платёж" }).click();
  await card.getByLabel("Код из SMS").fill(await readCode(page, info));
  await card.getByRole("button", { name: "Подписать платёж" }).click();
  await expect(turn.locator(".doc-path__result")).toContainText("исполнил", { timeout: 30_000 });
  await turn.getByRole("link", { name: "Паспорт платежа" }).click();
  await expect(page.getByRole("heading", { name: /Паспорт платежа № \d+/ })).toBeVisible();
  await expect(page.locator(".passport__rows")).toBeVisible();
  await snap(page, info, "19-passport", STAGE);
  if (!isMobile(info)) await expect(page.getByRole("button", { name: "Печать" })).toBeVisible();
});
