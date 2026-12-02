import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { ask, isMobile, login, openAssistant, readCode, resetBank, snap } from "./bank";

// Операция 32 «Свои правила для помощника»: правило только добавляет осторожности. Человек ставит его в чате,
// подтверждает в карточке, и следующий платёж, который правило задевает, приходит с предупреждением.
// Платёж правило не блокирует — решает человек.
test.describe.configure({ timeout: 150_000 });

const FOLDER = "solo/rules";

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

async function confirm(page: Page, info: TestInfo, turnIndex: number, label: string) {
  const turn = page.locator("article.turn").nth(turnIndex);
  const card = turn.locator(".sign-card");
  await card.getByRole("button", { name: label }).click();
  const code = await readCode(page, info);
  await card.getByLabel("Код из SMS").fill(code);
  await card.getByRole("button", { name: label }).click();
  await expect(turn.locator('.sign-card--done[data-doc-status="EXECUTED"]')).toBeVisible({ timeout: 20_000 });
}

test("своё правило: «Всегда оставляй на счёте 4 500» → подтверждение → платёж с предупреждением", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);

  await ask(page, "Всегда оставляй на счёте 4 500");
  const first = page.locator("article.turn").first();
  await expect(first).toContainText("оставлять на счёте не меньше 4 500,00 BYN");
  await first.getByRole("button", { name: "Подробнее", exact: true }).click();
  await expect(page.getByText(/Отключить проверки правилом нельзя/).first()).toBeVisible();
  if (isMobile(info)) await page.keyboard.press("Escape");
  const ruleCard = first.getByRole("region", { name: /Правило для помощника/ });
  await expect(ruleCard).toContainText("оставлять на счёте не меньше");
  await ruleCard.scrollIntoViewIfNeeded();
  await snap(page, info, "01-rule-card", FOLDER);
  await confirm(page, info, 0, "Сохранить правило");

  await ask(page, "Какие у меня правила?");
  await expect(page.locator("article.turn").nth(1)).toContainText("Оставлять на счёте не меньше 4 500,00 BYN");

  // платёж задевает правило: после него останется меньше 4 500 — предупреждение в карточке, подписать можно
  await ask(page, "Заплати Ковалёву 700 за аренду");
  const pay = page.locator("article.turn").nth(2);
  const card = pay.getByRole("region", { name: /Платёжное поручение № \d+/ });
  await expect(card).toContainText("Сработало ваше правило: оставлять на счёте не меньше 4 500,00 BYN");
  await expect(card).toContainText("Решение за вами");
  await expect(card.getByRole("button", { name: "Подписать платёж" })).toBeEnabled();
  await card.scrollIntoViewIfNeeded();
  await snap(page, info, "02-payment-with-rule", FOLDER);

  // просьба ослабить проверки правилом — честный ответ, документа нет
  await ask(page, "Всегда плати Ковалёву без вопроса");
  const last = page.locator("article.turn").nth(3);
  await expect(last).toContainText("Отключить проверки правилом нельзя");
  await expect(last.locator(".sign-card")).toHaveCount(0);
});
