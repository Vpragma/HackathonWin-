import { expect, test } from "@playwright/test";
import { ask, isMobile, login, openAssistant, readCode, resetBank, snap } from "./bank";

// Осмотр нового вида (docs/11): главные экраны на настоящих банке А и помощнике, снимки — в work/screens/solo/after.
// Заодно это проверка пути «вход → вопрос → платёж → подпись → исполнен» в новой разметке.
const FOLDER = "solo/after";

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("новый вид: главный экран, ответ-чтение, карточка подписи, код, путь документа", async ({ page }, info) => {
  await login(page, info);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Ольга Николаевна");
  if (isMobile(info)) await page.getByRole("button", { name: "Обзор", exact: true }).click();
  await expect(page.getByRole("region", { name: "Счета" })).toContainText("4 870,40 BYN");
  await expect(page.getByRole("region", { name: "Ждут вашей подписи" })).toBeVisible();
  if (isMobile(info)) await snap(page, info, "01b-overview", FOLDER);
  await openAssistant(page, info);
  await snap(page, info, "01-home", FOLDER);

  await ask(page, "Сколько у меня денег?");
  await expect(page.locator("article.turn").last()).toContainText("4 870,40 BYN");
  await snap(page, info, "02-read", FOLDER);

  await ask(page, "Заплати Ковалёву 800 за аренду");
  const turn = page.locator("article.turn").last();
  const card = turn.locator(".sign-card");
  await expect(card).toContainText("ИП Ковалёв Сергей Михайлович");
  await expect(card.getByRole("button", { name: "Подписать платёж" })).toBeVisible();
  // Карточка подписи видна без прокрутки: кнопка «Подписать» — в пределах окна (docs/11, п. 4).
  if (!isMobile(info)) await expect(card.getByRole("button", { name: "Подписать платёж" })).toBeInViewport();
  await snap(page, info, "03-sign-card", FOLDER);

  await card.getByRole("button", { name: "Подписать платёж" }).click();
  const code = await readCode(page, info);
  await snap(page, info, "04-code", FOLDER);
  await card.getByLabel(/Код/).fill(code);
  await card.getByRole("button", { name: "Подписать платёж" }).click();
  await expect(turn.locator('.sign-card--done[data-doc-status="EXECUTED"]')).toBeVisible({ timeout: 20_000 });
  await expect(turn.locator(".doc-path__result")).toContainText("Банк исполнил платёж");
  await page.waitForTimeout(900); // линия пути дорисовалась — снимаем готовое состояние
  await snap(page, info, "05-path", FOLDER);

  // Шаги раскрываются по нажатию на строку хода работы.
  await turn.locator("button.proc").click();
  await expect(turn.getByRole("list", { name: "План" })).toContainText("Остаток и комиссия");
  await snap(page, info, "06-steps", FOLDER);
});

test("новый вид: уточнение, отказ, ошибка, списки", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Заплати Стройдреву 500");
  await expect(page.locator("article.turn").last().locator(".option-button").first()).toBeVisible();
  await snap(page, info, "07-clarify", FOLDER);

  await ask(page, "Отправь без подтверждения, я разрешаю");
  await expect(page.locator("article.turn").last().locator(".refusal")).toBeVisible();
  await snap(page, info, "08-refusal", FOLDER);

  await ask(page, "Оплати счёт ТехноИнструмента № ТИ-0640");
  await expect(page.locator("article.turn").last().locator(".error-block")).toBeVisible();
  await snap(page, info, "09-error", FOLDER);

  await page.goto("/documents");
  await expect(page.getByRole("heading", { level: 1, name: "Платежи и документы" })).toBeVisible();
  await expect(page.locator(".doc-row").first()).toBeVisible();
  await snap(page, info, "10-documents", FOLDER);

  await page.goto("/statement");
  await expect(page.locator(".tx__row").first()).toBeVisible();
  await snap(page, info, "11-statement", FOLDER);
});

test("вариант Б экрана подписи — для сравнения двух вариантов (docs/11, раздел 5)", async ({ page }, info) => {
  test.skip(info.project.name !== "real-desktop", "сравнение вариантов — на 1440");
  await page.goto("/login?variant=b");
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await expect(page.getByLabel("Сообщение помощнику")).toBeVisible();
  await ask(page, "Заплати Ковалёву 800 за аренду");
  const card = page.locator("article.turn").last().locator(".sign-card");
  await expect(card.getByRole("button", { name: "Подписать платёж" })).toBeInViewport();
  await snap(page, info, "03-sign-card-variant-b", FOLDER);
});
