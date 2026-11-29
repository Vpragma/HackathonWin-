import { expect, test, type APIRequestContext } from "@playwright/test";
import { ask, isMobile, login, openAssistant, openBank, snap } from "./bank";

// Пункт 3.8: второй банк с другим форматом API. Интернет-банк тот же, помощник тот же — меняется банк:
// помощник ходит к нему через другой адаптер (/open-api/v2, свои имена полей, деньги числом, свои статусы).
// Путь тот же, что у банка А: вход → вопрос → черновик → подпись кодом из «телефона» → «исполнен».
test.describe.configure({ timeout: 120_000 });

const bankBUrl = process.env.E2E_BANK_B_URL ?? "http://127.0.0.1:8232";
const serviceKey = process.env.HW_BANK_SERVICE_KEY ?? "";
const FOLDER = "solo/bank-b";

async function resetBankB(request: APIRequestContext): Promise<void> {
  const res = await request.post(`${bankBUrl}/_service/reset`, { headers: { "X-Service-Key": serviceKey }, data: {} });
  expect(res.ok(), `сброс банка Б: ${res.status()}`).toBeTruthy();
  await request.delete(`${bankBUrl}/_service/faults`, { headers: { "X-Service-Key": serviceKey } });
}

test.beforeEach(async ({ request }) => {
  await resetBankB(request);
});

test("банк Б: вход во второй банк → остаток из него → платёж → подпись кодом → «исполнен»", async ({ page, request }, info) => {
  await page.goto("/login");
  const switcher = page.getByRole("group", { name: "Банк" });
  await expect(switcher).toBeVisible();
  await expect(switcher.getByRole("button", { name: "Банк Вежа" })).toHaveAttribute("aria-pressed", "true");
  await switcher.getByRole("button", { name: "Учебный банк Б" }).click();
  await expect(switcher.getByRole("button", { name: "Учебный банк Б" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Учебный банк Б для бизнеса")).toBeVisible();
  await snap(page, info, "01-login-bank-b", FOLDER);

  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await expect(page.getByRole("button", { name: "Выйти" })).toBeVisible();
  // имя банка в шапке и остаток — второго банка: 12 640,25 BYN, а не 4 870,40 BYN банка А
  await openBank(page, info);
  await expect(page.locator(isMobile(info) ? ".mobilebar__name" : ".nav__brand-name")).toHaveText("Учебный банк Б");
  await expect(page.getByText(/12\s640,25/).first()).toBeVisible();
  await expect(page.getByText(/4\s870,40/)).toHaveCount(0);
  await snap(page, info, "02-home-bank-b", FOLDER);
  await openAssistant(page, info);

  // 1. тот же вопрос — ответ из банка Б
  await ask(page, "Сколько денег на счёте?");
  const first = page.locator("article.turn").first();
  await expect(first).toContainText(/12\s640,25/);
  await expect(first).not.toContainText(/4\s870,40/);

  // 2. платёж: черновик создан в банке Б, карточка подписи — с полями из банка
  await ask(page, "Заплати Ковалёву 300 за аренду");
  const turn = page.locator("article.turn").nth(1);
  const card = turn.getByRole("region", { name: /Платёжное поручение № \d+/ });
  await expect(card).toContainText("Ковалёв");
  await expect(card).toContainText("300,00 BYN");
  await card.scrollIntoViewIfNeeded();
  await snap(page, info, "03-sign-card-bank-b", FOLDER);

  // 3. подпись — только человеком, кодом из «телефона»; SMS пришло от второго банка
  await card.getByRole("button", { name: "Подписать платёж" }).click();
  const phone = page.getByRole("complementary", { name: "Телефон, демо" });
  const codeText = phone.locator(".phone__code");
  await expect(codeText).toBeVisible({ timeout: 15_000 });
  await expect(phone).toContainText("Учебный банк Б");
  const code = ((await codeText.textContent()) ?? "").replace(/\D/g, "");
  expect(code).toMatch(/^\d{6}$/);
  await card.getByLabel("Код из SMS").fill(code);
  await card.getByRole("button", { name: "Подписать платёж" }).click();
  await expect(turn.locator(".sign-card--done")).toBeVisible();
  await expect(turn.locator(".doc-path__result")).toContainText("исполнил", { timeout: 30_000 });
  await phone.getByRole("button", { name: /Телефон, демо/ }).click();
  await turn.locator(".sign-card--done").scrollIntoViewIfNeeded();
  await snap(page, info, "04-executed-bank-b", FOLDER);

  // 4. документ исполнен именно в банке Б — его собственный API это подтверждает
  const access = (await (await request.post(`${bankBUrl}/v1/auth/demo-login`, { data: { profile: "main" } })).json()).access_token as string;
  const docs = await (await request.get(`${bankBUrl}/v1/documents?limit=100`, { headers: { Authorization: `Bearer ${access}` } })).json();
  const paid = (docs.items as { amount: string; status: string; created_via: string }[]).filter((d) => d.amount === "300.00" && d.created_via === "agent");
  expect(paid).toHaveLength(1);
  expect(["ACCEPTED", "EXECUTED"]).toContain(paid[0].status);

  // 5. разделы банка работают на данных второго банка: аналитика, кредит и «Что умеет помощник»
  await page.locator('a[href="/analytics"]:visible').first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Аналитика" })).toBeVisible();
  await expect(page.locator(".bars__button").first()).toBeVisible({ timeout: 15_000 });
  await page.locator('a[href="/loans"]:visible').first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Кредит" })).toBeVisible();
  await expect(page.locator(".loan__grid").first()).toBeVisible({ timeout: 15_000 });
  await page.goto("/capabilities");
  await expect(page.getByRole("region", { name: "С чем работает" }).locator('li[data-active="true"]')).toContainText("Учебный банк Б");

  // 6. выход возвращает к выбору банка; вход в первый банк — снова его данные
  await page.getByRole("button", { name: "Выйти" }).click();
  await page.getByRole("group", { name: "Банк" }).getByRole("button", { name: "Банк Вежа" }).click();
  await login(page, info);
  await openBank(page, info);
  await expect(page.locator(isMobile(info) ? ".mobilebar__name" : ".nav__brand-name")).toHaveText("Банк Вежа");
  await expect(page.getByText(/12\s640,25/)).toHaveCount(0);
});
