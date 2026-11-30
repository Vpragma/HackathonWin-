import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { ask, goTo, isMobile, logout, openAssistant, readCode, snap } from "./bank";

// Второй банк (docs/21, часть 2): другой предприниматель, другие продукты и правила, свой формат API для помощника
// (/open-api/v2: имена полей, деньги числом, статусы). Помощник тот же: вопрос → черновик → подпись кодом из «телефона» →
// «исполнен». Страницы — этого банка: разделы из его возможностей, медная карточка счёта, движение по дням.
test.describe.configure({ timeout: 120_000 });

const bankBUrl = process.env.E2E_BANK_B_URL ?? "http://127.0.0.1:8232";
const serviceKey = process.env.HW_BANK_SERVICE_KEY ?? "";
const FOLDER = "v5/d1";

async function resetBankB(request: APIRequestContext): Promise<void> {
  const res = await request.post(`${bankBUrl}/_service/reset`, { headers: { "X-Service-Key": serviceKey }, data: {} });
  expect(res.ok(), `сброс банка Б: ${res.status()}`).toBeTruthy();
  await request.delete(`${bankBUrl}/_service/faults`, { headers: { "X-Service-Key": serviceKey } });
}

/** Вход во второй банк: выбор на экране входа, вход демо-ИП. */
async function enter(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByRole("button", { name: "Банк Брама", exact: true }).click();
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await expect(page.getByRole("button", { name: "Меню профиля" })).toBeVisible();
}

test.beforeEach(async ({ request }) => {
  await resetBankB(request);
});

test("банк Б: вопрос → платёж с кодом назначения → подпись кодом → «исполнен» в самом банке", async ({ page, request }, info) => {
  await enter(page);
  await openAssistant(page, info);

  await ask(page, "Сколько денег на счёте?");
  await expect(page.locator("article.turn").first()).toContainText(/9\s412,30/);

  await ask(page, "Заплати Гурко Павлу 300 за аренду");
  const turn = page.locator("article.turn").nth(1);
  const card = turn.getByRole("region", { name: /^Платёжная инструкция № \d{8}/ });
  await expect(card).toContainText("Гурко Павел Андреевич");
  await expect(card).toContainText("300,30 BYN");
  await expect(card.locator('[data-key="purpose_code"]')).toContainText("2305 Аренда");
  await card.scrollIntoViewIfNeeded();
  await snap(page, info, "bank-b-real-sign-card", FOLDER);

  await card.getByRole("button", { name: "Подписать инструкцию" }).click();
  const phone = page.getByRole("complementary", { name: "Телефон, демо" });
  await expect(phone).toContainText("Банк Брама", { timeout: 15_000 });
  const code = await readCode(page, info);
  expect(code).toMatch(/^\d{6}$/);
  await card.getByLabel("Код из SMS").fill(code);
  await card.getByRole("button", { name: "Подписать инструкцию" }).click();
  await expect(turn.locator('.sign-card--done[data-doc-status="EXECUTED"]')).toBeVisible({ timeout: 30_000 });

  const access = (await (await request.post(`${bankBUrl}/v1/auth/demo-login`, { data: { profile: "main" } })).json()).access_token as string;
  const docs = await (await request.get(`${bankBUrl}/v1/documents?limit=100`, { headers: { Authorization: `Bearer ${access}` } })).json();
  const paid = (docs.items as { amount: string; fee: string; status: string; created_via: string; title: string; fields: { purpose_code: string } }[]).filter((d) => d.amount === "300.00" && d.created_via === "agent");
  expect(paid).toHaveLength(1);
  expect(paid[0]).toMatchObject({ title: "Платёжная инструкция", fee: "0.30", status: "EXECUTED", fields: { purpose_code: "2305" } });
});

test("банк Б: страницы на его данных — разделы из возможностей, счёт, движение, карты и пакеты, овердрафт", async ({ page }, info) => {
  await enter(page);
  await goTo(page, "/bank");
  const account = page.getByRole("region", { name: "Текущий счёт BYN" });
  await expect(account.getByLabel("9 412,30 BYN")).toBeVisible();
  await expect(account).toContainText("Остаток6 412,30 BYN");
  await expect(account).toContainText("Овердрафт: использовано 0,00 из 3 000,00 BYN");
  await expect(page.getByText("3 000,00 BYN").first()).toBeVisible();
  await snap(page, info, "bank-b-real-account", FOLDER);
  if (!isMobile(info)) await expect(page.getByRole("navigation", { name: "Разделы банка" }).getByRole("link")).toHaveText(["Счёт", "Инструкции", "Движение по счёту", "Отчёты", "Карты и пакеты", "Овердрафт"]);

  await goTo(page, "/documents");
  await expect(page.getByRole("heading", { level: 1, name: "Инструкции" })).toBeVisible();
  await expect(page.getByText(/^Платёжная инструкция №\s\d{8}$/).first()).toBeVisible();
  await snap(page, info, "bank-b-real-orders", FOLDER);

  await goTo(page, "/statement");
  await expect(page.locator(".bb-strip")).toContainText("На конец6 412,30 BYN", { timeout: 15_000 });
  // остаток на начало + пришло − ушло = остаток на конец: числа банка сходятся до копейки
  const [opening, credit, debit, closing] = (await page.locator(".bb-strip dd").allInnerTexts()).map((x) => Number(x.replace(/[^\d−-]/g, "").replace("−", "-")));
  expect(opening + credit + debit).toBe(closing);
  // итог каждого дня равен сумме его строк, а сумма итогов — движению за период
  const days = await page.locator(".bb-day").evaluateAll((list) => {
    const kop = (text: string) => Number(text.replace(/[^\d−-]/g, "").replace("−", "-"));
    return list.map((day) => ({
      total: kop(day.querySelector(".bb-day__total")?.lastChild?.textContent ?? ""),
      rows: Array.from(day.querySelectorAll(".bb-move__sum")).reduce((sum, el) => sum + kop(el.textContent ?? ""), 0),
    }));
  });
  expect(days.filter((d) => d.total !== d.rows)).toEqual([]);
  expect(days.reduce((sum, d) => sum + d.total, 0)).toBe(credit + debit);
  await snap(page, info, "bank-b-real-movements", FOLDER);

  await goTo(page, "/analytics");
  await expect(page.getByRole("heading", { level: 1, name: "Отчёты" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Месяц за месяцем" })).toBeVisible({ timeout: 15_000 });
  await snap(page, info, "bank-b-real-reports", FOLDER);

  await goTo(page, "/products");
  await expect(page.locator('.bb-plan[data-current="true"]')).toContainText("Ворота", { timeout: 15_000 });
  await expect(page.locator(".bb-catalog__item")).toHaveCount(4);
  for (const absent of ["Депозит", "Кредит", "Валюта"]) await expect(page.getByText(absent, { exact: true })).toHaveCount(0);
  await snap(page, info, "bank-b-real-cards", FOLDER);

  await goTo(page, "/overdraft");
  const terms = page.getByRole("region", { name: "Условия овердрафта" });
  await expect(terms).toContainText("8 000,00 BYN", { timeout: 15_000 });
  await expect(terms).toContainText("13,9 % годовых");
  await snap(page, info, "bank-b-real-overdraft", FOLDER);

  // выход возвращает к выбору банка; в первом банке — его разделы и данные
  await logout(page);
  await page.getByRole("button", { name: "Банк Вежа", exact: true }).click();
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await expect(page.getByRole("button", { name: "Меню профиля" })).toBeVisible();
  await goTo(page, "/overdraft");
  await expect(page).toHaveURL(/\/bank$/);
  await expect(page.getByText(/4\s870/).first()).toBeVisible();
  await expect(page.locator(".bb-account")).toHaveCount(0);
});

test("банк Б: овердрафт — спросить, поднять лимит документом, подписать кодом; раздел показывает новый лимит", async ({ page }, info) => {
  await enter(page);
  await openAssistant(page, info);
  await ask(page, "Сколько у меня по овердрафту");
  await expect(page.locator("article.turn").first()).toContainText(/Можно занять ещё\s*3\s000,00\sBYN/);
  await ask(page, "Подними овердрафт до 5 000");
  const card = page.locator("article.turn").nth(1).locator(".sign-card");
  await expect(card).toContainText("Новый лимит овердрафта");
  await expect(card).toContainText("5 000,00 BYN вместо 3 000,00 BYN");
  await card.locator(".button--sign").first().click();
  const code = await readCode(page, info);
  await card.getByLabel(/Код/).fill(code);
  await card.locator(".button--sign").first().click();
  await expect(page.locator("article.turn").nth(1).locator('.sign-card--done[data-doc-status="EXECUTED"]')).toBeVisible({ timeout: 30_000 });
  await goTo(page, "/overdraft");
  const terms = page.getByRole("region", { name: "Условия овердрафта" });
  await expect(terms).toContainText("Лимит сейчас5 000,00 BYN", { timeout: 15_000 });
  await goTo(page, "/bank");
  await expect(page.getByRole("region", { name: "Текущий счёт BYN" })).toContainText("использовано 0,00 из 5 000,00 BYN");
});

test("банк Б: чего в нём нет — честный ответ без документа; предел одного платежа — отказ", async ({ page }, info) => {
  await enter(page);
  await openAssistant(page, info);
  await ask(page, "Положи 1 000 на депозит");
  await expect(page.locator("article.turn").first()).toContainText("В Банке Брама депозитов нет");
  await ask(page, "Заплати Гурко Павлу 4 000 за аренду");
  await expect(page.locator("article.turn").nth(1)).toContainText(/лимит на\s+один\s+платёж/);
  await expect(page.locator(".sign-card")).toHaveCount(0);
});
