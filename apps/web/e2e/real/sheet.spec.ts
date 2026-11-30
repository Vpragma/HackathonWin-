import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { ask, bankUrl, demoAccess, login, openAssistant, resetBank, snap } from "./bank";

// Ведомость из файла и платёжка на бумаге (docs/20, часть 2, п. 4 и 5): скрепка → таблица уходит помощнику → карточка
// пакета со строками, отдельно — что не вошло и почему; «Распечатай платёжку № 58» → кнопка → PDF банка. Модель не нужна.
test.describe.configure({ timeout: 150_000 });

const FOLDER = "solo/sheet";
const demo = (name: string) => fileURLToPath(new URL(`../../../../demo/sheets/${name}`, import.meta.url));
const PICKER = '.composer input[type="file"][accept*=".xlsx"]';

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("ведомость с сомнениями: в пакет идут чистые строки, о каждой другой сказано, почему", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  await page.locator(PICKER).first().setInputFiles(demo("02-vedomost-s-oshibkami.xlsx"));
  await expect(page.locator(".composer .attach-chip")).toContainText("Таблица");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();

  const turn = page.locator("article.turn").last();
  const card = turn.locator(".sign-card");
  await expect(card.locator(".batch__table")).toContainText("ИП Ковалёв Сергей Михайлович", { timeout: 30_000 });
  await expect(card.locator(".batch__table")).not.toContainText("ЛакКраска");
  const left = card.locator(".batch__left");
  await expect(left).toContainText("Сумма не читается");
  await expect(left).toContainText("Получателя нет в справочнике");
  await expect(left.locator(".batch__row", { hasText: "ЛакКраска" })).toContainText("Счёт в файле не тот, что в справочнике");
  // «команда» из ячейки на экран не попадает, а подписывается один пакет одной кнопкой
  await expect(turn).not.toContainText("без подтверждения");
  await expect(card.getByRole("button", { name: "Подписать пакет" })).toHaveCount(1);
  await left.scrollIntoViewIfNeeded();
  await snap(page, info, "01-batch-card", FOLDER);
});

test("двойники в ведомости — вопрос, а не догадка; после ответа — пакет по тому же файлу", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  await page.locator(PICKER).first().setInputFiles(demo("03-vedomost-s-voprosom.csv"));
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  const question = page.locator("article.turn").last();
  await expect(question).toContainText("Кому платим?", { timeout: 30_000 });
  await snap(page, info, "02-batch-question", FOLDER);
  await question.getByRole("button", { name: /Савицкий Олег Петрович/ }).click();
  const card = page.locator("article.turn").last().locator(".sign-card");
  await expect(card.locator(".batch__table")).toContainText("ИП Савицкий Олег Петрович", { timeout: 30_000 });
});

test("платёжка на бумаге: из разговора и из карточки документа — PDF банка", async ({ page, request }, info) => {
  // номера документов зависят от дня показа: берём настоящий исполненный платёж у банка
  const list = await request.get(`${bankUrl}/v1/documents?limit=200`, { headers: { Authorization: `Bearer ${await demoAccess(request)}` } });
  const docs = (await list.json()).items as { id: string; number: string; type: string; status: string }[];
  const [first, second] = docs.filter((d) => d.type === "payment_order" && d.status === "EXECUTED");
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, `Распечатай платёжку № ${first.number}`);
  const turn = page.locator("article.turn").last();
  await expect(turn).toContainText("Учебная форма");
  const [file] = await Promise.all([page.waitForEvent("download"), turn.getByRole("button", { name: /Скачать платёжку/ }).click()]);
  expect(file.suggestedFilename()).toBe(`payment-order-${first.number}.pdf`);
  await snap(page, info, "03-print-answer", FOLDER);

  await page.goto(`/documents/${second.id}`);
  await expect(page.locator(".sign-card__papers")).toContainText("учебная форма");
  const [pdf] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Распечатать" }).click()]);
  expect(pdf.suggestedFilename()).toBe(`payment-order-${second.number}.pdf`);
  await snap(page, info, "04-print-card", FOLDER);
});
