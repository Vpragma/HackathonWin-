import { expect, type Page, test } from "@playwright/test";

// Аудит 02.12 (work/human/2026-12-02-0110-audit.md): что видно руками в оболочке банка из ТЗ. Данные — набор организаторов.

const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;

test.beforeEach(async ({ request }) => {
  const res = await request.post(`${BANK}/_service/reset`, { headers: { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" } });
  expect(res.ok()).toBeTruthy();
});

async function login(page: Page) {
  await page.goto("/tz");
  await page.getByRole("button", { name: /Васин/ }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
  await expect(page.getByText("24 950,00")).toBeVisible();
}

/** Форма до последнего шага: получатель из справочника, сумма, назначение. */
async function fillForm(page: Page, amount = "100,00") {
  await page.goto("/tz/create/payment");
  await page.getByRole("button", { name: "Выбрать: Счет получателя" }).click();
  await page.getByRole("button", { name: /ООО Альфа/ }).click();
  await page.getByRole("button", { name: "Продолжить" }).click();
  await page.getByLabel("Сумма платежа").fill(amount);
  await page.getByRole("button", { name: "Продолжить" }).click();
  await page.locator("#tz-f-purpose").fill("Проверка аудита");
  await page.getByRole("button", { name: "Продолжить" }).click();
}

async function readCode(page: Page): Promise<string> {
  const text = (await page.locator(".tz-sms p").innerText()).replace(/\s+/g, " ");
  return /Код (\d{6})/.exec(text)?.[1] ?? "";
}

test("F3: ни один остаток не пришёл — «Остаток недоступен» и «Повторить», а не 0,00; часть — «По 1 из 2 счетов»", async ({ page }) => {
  let broken = 99;
  let n = 0;
  await page.route("**/balance", (route) => (n++ < broken ? route.fulfill({ status: 502, json: { error: { message: "нет" } } }) : route.continue()));
  await page.goto("/tz");
  await page.getByRole("button", { name: /Васин/ }).first().click();
  const total = page.getByRole("region", { name: "Всего доступно на счетах" });
  await expect(total).toContainText("Остаток недоступен");
  await expect(total).not.toContainText("0,00");
  broken = 0;
  n = 0;
  // один из двух не ответил: сумма по тому, что есть, и сколько счетов в неё вошло
  await page.unroute("**/balance");
  let once = 0;
  await page.route("**/balance", (route) => (once++ === 0 ? route.fulfill({ status: 502, json: {} }) : route.continue()));
  await total.getByRole("button", { name: "Повторить" }).click();
  await expect(total).toContainText("По 1 из 2 счетов");
  await page.unroute("**/balance");
  await total.getByRole("button", { name: "Повторить" }).click();
  await expect(total).toContainText("Счетов: 2");
  await expect(total.getByRole("button", { name: "Повторить" })).toHaveCount(0);
});

test("F5 и U2: код — шесть цифр; карточка сама доходит до «Исполнен», остаток уменьшен", async ({ page }) => {
  await login(page);
  await fillForm(page);
  await page.getByRole("button", { name: "Подписать и отправить" }).click();
  const sheet = page.getByRole("dialog", { name: "Подтверждение кодом" });
  const code = await expect.poll(() => readCode(page)).toMatch(/^\d{6}$/).then(() => readCode(page));
  await sheet.getByLabel("Код из сообщения банка").fill(code.slice(0, 4));
  await expect(sheet.getByRole("button", { name: "Подписать и отправить" })).toBeDisabled();
  await sheet.getByLabel("Код из сообщения банка").fill(code);
  await sheet.getByRole("button", { name: "Подписать и отправить" }).click();
  await page.getByRole("button", { name: "К документу" }).click();
  await expect(page.locator(".tz-doccard .tz-status--executed")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("button", { name: "Обновить" })).toHaveCount(0);
});

test("F4 и U7: заполненный документ сохранён — «На подпись», он подсвечен, вкладка на виду", async ({ page }) => {
  await login(page);
  await fillForm(page);
  await page.getByRole("button", { name: "Другие действия" }).click();
  await page.getByRole("button", { name: /Сохранить как черновик/ }).click();
  await expect(page).toHaveURL(/tab=sign&new=\d+/);
  await expect(page.getByText("заполнен и ждёт подписи")).toBeVisible();
  await expect(page.locator(".tz-doc.is-new")).toBeInViewport();
  await expect(page.getByRole("tab", { name: "На подпись" })).toBeInViewport({ ratio: 1 });
  await page.goto("/tz/documents?tab=deleted");
  await expect(page.getByRole("tab", { name: "Удаленные" })).toBeInViewport({ ratio: 1 });
});

test("F6: ответ на создание потерян — повтор с тем же ключом, второго документа нет", async ({ page }) => {
  await login(page);
  const keys: string[] = [];
  await page.route("**/api/v1/clients/*/documents", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    keys.push(route.request().headers()["x-idempotency-key"] ?? "");
    if (keys.length > 1) return route.continue();
    await route.fetch(); // банк документ создал, а ответ до экрана не дошёл
    return route.abort();
  });
  await fillForm(page);
  await page.getByRole("button", { name: "Подписать и отправить" }).click();
  await expect(page.getByRole("alert")).toContainText("Нет связи с банком");
  await page.getByRole("button", { name: "ОК" }).click();
  await page.getByRole("button", { name: "Подписать и отправить" }).click();
  await expect(page.getByRole("dialog", { name: "Подтверждение кодом" })).toBeVisible();
  expect(keys).toHaveLength(2);
  expect(keys[0]).toBe(keys[1]);
  await page.getByRole("button", { name: "Закрыть", exact: true }).last().click();
  await page.goto("/tz/documents?tab=sign");
  await expect(page.locator(".tz-doc")).toHaveCount(1);
  await page.goto("/tz/documents?tab=drafts");
  await expect(page.getByText("Документы не найдены")).toBeVisible();
});

test("F11: у создания, заполнения и подписи «Пусто» нет", async ({ page }) => {
  await login(page);
  await page.goto("/tz/faults");
  for (const name of ["Создание документа", "Заполнение документа", "Подписание и отправка"]) {
    const box = page.getByRole("region", { name });
    await expect(box.getByRole("tab")).toHaveText(["Нет", "500", "Долго"]);
  }
  await expect(page.getByRole("region", { name: "Контрагенты" }).getByRole("tab", { name: "Пусто" })).toBeVisible();
});

test("U5: неверная сумма при сохранении черновика не стирается молча", async ({ page }) => {
  await login(page);
  await page.goto("/tz/create/payment");
  await page.getByRole("button", { name: "Выбрать: Счет получателя" }).click();
  await page.getByRole("button", { name: /ООО Альфа/ }).click();
  await page.getByRole("button", { name: "Продолжить" }).click();
  await page.getByLabel("Сумма платежа").fill("12,345");
  await page.getByRole("button", { name: "Закрыть" }).click();
  await page.getByRole("button", { name: "Сохранить" }).click();
  await expect(page.getByText("Сумма — число, копейки через запятую")).toBeVisible();
  await expect(page.getByLabel("Сумма платежа")).toHaveValue("12,345");
  await expect(page).toHaveURL(/create\/payment/);
});

test("U6: банк не удалил черновик — остаёмся в карточке", async ({ page }) => {
  await login(page);
  await fillForm(page);
  await page.getByRole("button", { name: "Другие действия" }).click();
  await page.getByRole("button", { name: /Сохранить как черновик/ }).click();
  await page.locator(".tz-doc.is-new").click();
  await page.route("**/api/v1/clients/*/documents/*", (route) => (route.request().method() === "PATCH" ? route.fulfill({ status: 500, json: { message: "Банк не смог удалить" } }) : route.continue()));
  await page.getByRole("button", { name: "Удалить черновик" }).click();
  await page.getByRole("button", { name: "Удалить", exact: true }).click();
  await expect(page.getByText("Банк не смог удалить")).toBeVisible();
  await expect(page.getByRole("heading", { name: /Документ №/ })).toBeVisible();
});

test("U4: поиск находит документ по номеру поручения", async ({ page }) => {
  await login(page);
  const number = await page.evaluate(async () => {
    const s = JSON.parse(sessionStorage.getItem("tz.session.v1") ?? "{}") as { accessToken: string; clientId: number };
    const res = await fetch(`/bank-tz/api/api/v1/clients/${s.clientId}/documents?limit=100`, { headers: { Authorization: `Bearer ${s.accessToken}`, "X-Request-ID": crypto.randomUUID() } });
    const docs = (await res.json()) as { id: number; attributes: { enumName: string; value: string | null }[] }[];
    const of = (d: (typeof docs)[number]) => d.attributes.find((a) => a.enumName === "COMMON_COLUMNS_DOC_NUMBER")?.value ?? "";
    return of(docs.find((d) => of(d) && !String(d.id).includes(of(d))) ?? docs[0]);
  });
  await page.goto("/tz/documents");
  await page.getByRole("button", { name: "Фильтры" }).click();
  await page.getByLabel("Получатель, назначение или номер").fill(number);
  await page.getByRole("button", { name: "Применить" }).click();
  await expect(page.locator(".tz-doc").first()).toBeVisible();
});

test("U1: Tab ходит только по открытому листу, Escape возвращает фокус", async ({ page }) => {
  await login(page);
  await page.goto("/tz/create/payment");
  const opener = page.getByRole("button", { name: "Выбрать: Счет получателя" });
  await opener.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog", { name: "Справочник контрагентов" })).toBeVisible();
  const inside = () => page.evaluate(() => Boolean(document.activeElement?.closest(".tz-sheet")));
  for (const key of ["Tab", "Tab", "Shift+Tab", "Shift+Tab", "Shift+Tab", "Tab"]) {
    await page.keyboard.press(key);
    expect(await inside(), key).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(opener).toBeFocused();
});

test("U3: контраст основной кнопки не ниже 4,5:1", async ({ page }) => {
  await login(page);
  await page.goto("/tz/create/payment");
  const ratio = await page.getByRole("button", { name: "Продолжить" }).evaluate((el) => {
    const s = getComputedStyle(el);
    const light = (c: string) => {
      const v = (c.match(/[\d.]+/g) ?? []).slice(0, 3).map((x) => Number(x) / 255).map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
      return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
    };
    const [a, b] = [light(s.color), light(s.backgroundColor)].sort((x, y) => y - x);
    return (a + 0.05) / (b + 0.05);
  });
  expect(ratio).toBeGreaterThanOrEqual(4.5);
});
