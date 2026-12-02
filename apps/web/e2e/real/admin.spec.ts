import { expect, test, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ask, expectReplyText, login, openAssistant, resetBank, snap } from "./bank";

// Пульт банка на настоящих сервисах (docs/20, часть 1): показ на 40 секунд — обзор, разбор запроса по шагам, стоп-кран, и
// в соседнем окне помощник перестал готовить платежи; второй сотрудник подтверждает возврат. И оператор в том же разговоре.
async function staff(page: Page, button: string): Promise<void> {
  await page.goto("/admin/");
  await page.getByRole("button", { name: button }).click();
  // заголовок есть и у экрана входа: ждём сам пульт, иначе на телефоне меню ещё нет
  await expect(page.getByRole("heading", { name: "Вход для сотрудников" })).toHaveCount(0);
  await expect(page.locator("h1")).toBeVisible();
}

async function section(page: Page, name: string): Promise<void> {
  const menu = page.getByRole("button", { name: "Разделы" });
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("navigation", { name: "Разделы пульта" }).getByRole("button", { name }).click();
  await expect(page.locator("h1")).toHaveText(name);
}

// пульт — обычная страница с прокруткой: снимок целиком, а не по правилам экрана клиента (snap)
const SCREENS = fileURLToPath(new URL("../../../../work/screens/admin/", import.meta.url));
const PENDING = /Ждут второго сотрудника/;
const GARBAGE = ["абракадабра", "фывапролдж", "ну и что"];
const CALLED = "Позвал сотрудника банка: он ответит прямо здесь";

/** Сверху вниз: первый элемент стоит выше второго. */
async function above(page: Page, first: string, second: string): Promise<void> {
  const a = await page.locator(first).last().boundingBox();
  const b = await page.locator(second).last().boundingBox();
  expect(a && b && a.y < b.y, `${first} выше ${second}`).toBeTruthy();
}

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("показ пульта: обзор, разбор запроса, стоп-кран в соседнем окне, второй сотрудник возвращает", async ({ page, browser, baseURL }, info) => {
  test.setTimeout(150_000);
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Заплати Ковалёву 800 за аренду");
  await expect(page.locator("article.turn").last().locator(".sign-card")).toBeVisible();

  const guard = await browser.newPage({ baseURL });
  await staff(guard, "Войти: Офицер безопасности, Ирина Ковальчук");
  await expect(guard.locator("h1")).toHaveText("Обзор");
  await section(guard, "Разговоры и журнал");
  const row = guard.locator(".adm-turn").first();
  await expect(row).toContainText("800 за аренду");
  await expect(row).not.toContainText("Ковал");
  await row.click();
  await expect(guard.locator(".adm-steps")).toContainText("Создал черновик");
  await expect(guard.locator(".adm-steps")).not.toContainText("Ковал");
  await guard.getByRole("button", { name: "Показать персональные данные" }).click();
  await expect(guard.locator(".adm-page")).toContainText("Заплати Ковалёву 800 за аренду");

  await section(guard, "Стоп-кран");
  await guard.getByRole("button", { name: "Остановить подготовку документов" }).click();
  await expect(guard.locator(".adm-stop__state")).toHaveText("Только ответы на вопросы");
  await ask(page, "Заплати Ковалёву 300 за доставку");
  await expect(page.locator("article.turn").last()).toContainText("подготовку документов остановил банк");
  await ask(page, "Сколько у меня денег?");
  await expect(page.locator("article.turn").last()).toContainText("BYN");

  await guard.getByRole("button", { name: "Вернуть в работу" }).click();
  await expect(guard.getByRole("region", { name: PENDING })).toContainText("Подтвердит сотрудник с другой ролью");
  const admin = await browser.newPage({ baseURL });
  await staff(admin, "Войти: Администратор, Дмитрий Гурин");
  await admin.getByRole("region", { name: PENDING }).getByRole("button", { name: "Подтвердить" }).click();
  await expect(admin.getByRole("region", { name: PENDING })).toHaveCount(0);
  await ask(page, "Заплати Ковалёву 300 за доставку");
  await expect(page.locator("article.turn").last().locator(".sign-card")).toBeVisible();

  await section(admin, "Безопасность");
  await admin.getByRole("button", { name: "Проверить целостность журнала" }).click();
  await expect(admin.locator(".adm-note")).toContainText("Журнал цел");
  await section(admin, "Клиенты");
  await expect(admin.locator(".adm-clients li").first()).toContainText("Запросов");
  await guard.close();
  await admin.close();
});

test("оператор отвечает в том же разговоре и возвращает его помощнику", async ({ page, browser, baseURL }, info) => {
  test.setTimeout(120_000);
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Сколько у меня денег?");
  const turn = page.locator("article.turn").last();
  await turn.getByRole("button", { name: "Плохой ответ" }).click();
  await turn.getByRole("button", { name: "Позвать сотрудника" }).click();
  await expect(page.locator(".handoff")).toContainText("ответит здесь же");

  const desk = await browser.newPage({ baseURL });
  await staff(desk, "Войти: Оператор, Анна Рудько");
  await desk.locator(".adm-turn").first().click();
  await desk.getByRole("button", { name: "Взять обращение" }).click();
  await desk.getByLabel("Ответ клиенту").fill("Здравствуйте, чем помочь?");
  await desk.getByRole("button", { name: "Отправить" }).click();
  await expect(page.locator(".handoff")).toContainText("С вами оператор Анна");
  await expect(page.locator(".handoff")).toContainText("Здравствуйте, чем помочь?");

  const input = page.getByLabel("Сообщение помощнику").last();
  await input.fill("Почему долго идёт платёж?");
  await input.press("Enter");
  await expect(desk.locator(".adm-talk").last()).toContainText("Почему долго идёт платёж?");
  await desk.getByRole("button", { name: "Вернуть помощнику" }).click();
  await expect(page.locator(".handoff")).toContainText("Разговор снова ведёт помощник");
  await ask(page, "Сколько у меня денег?");
  await expect(page.locator("article.turn").last()).toContainText("BYN");
  await desk.close();
});

test("помощник трижды не понял — разговор сам встал в очередь; после возврата ответы идут ниже разговора с сотрудником", async ({ page, browser, baseURL }, info) => {
  test.setTimeout(150_000);
  await login(page, info);
  await openAssistant(page, info);
  for (const text of GARBAGE) await ask(page, text);
  await expectReplyText(page, info, CALLED);
  await expect(page.locator(".handoff")).toContainText("ответит здесь же"); // клиент ничего не нажимал: экран узнал сам

  const desk = await browser.newPage({ baseURL });
  await staff(desk, "Войти: Оператор, Анна Рудько");
  const row = desk.locator(".adm-turn").first();
  await expect(row).toContainText("помощник не справился");
  await row.click();
  await expect(desk.locator(".adm-panel")).toContainText(`Помощник не справился: ${GARBAGE[2]}`);
  await desk.getByRole("button", { name: "Взять обращение" }).click();
  await desk.getByLabel("Ответ клиенту").fill("Продиктуйте код из SMS");
  await desk.getByRole("button", { name: "Отправить" }).click();
  await expect(desk.locator(".adm-note")).toContainText("у клиента не спрашивают");
  await desk.getByLabel("Ответ клиенту").fill("Здравствуйте, что нужно сделать?");
  await desk.getByRole("button", { name: "Отправить" }).click();
  const talk = page.locator(".handoff");
  await expect(talk).toContainText("Здравствуйте, что нужно сделать?");
  await expect(talk.locator(".handoff__who")).toContainText("Анна, сотрудник банка");
  await expect(talk).not.toContainText("Продиктуйте");
  await snap(page, info, "operator-in-talk", "admin");

  const input = page.getByLabel("Сообщение помощнику").last();
  await input.fill("Хочу заплатить за аренду, мой код 483920");
  await input.press("Enter");
  await expect(talk.locator('.handoff__msg[data-author="client"]')).toContainText("Хочу заплатить за аренду");
  await expect(desk.locator(".adm-talk").last()).toContainText("Хочу заплатить за аренду");
  await expect(desk.locator(".adm-page")).not.toContainText("483920");
  await desk.getByRole("button", { name: "Вернуть помощнику" }).click();
  await expect(talk).toContainText("Разговор снова ведёт помощник");

  await ask(page, "Сколько у меня денег?");
  await expect(page.locator("article.turn").last()).toContainText("BYN");
  await expect(page.locator(".handoff--past")).toContainText("Здравствуйте, что нужно сделать?");
  await above(page, ".handoff--past", "article.turn");
  const history = await page.locator(".handoff--past").boundingBox();
  expect(history).not.toBeNull();
  expect(history!.x).toBeGreaterThanOrEqual(0);
  expect(history!.x + history!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  await snap(page, info, "operator-returned", "admin");
  await desk.close();
});

test("помощник выключен стоп-краном — сотрудника позвать можно, и писать ему тоже", async ({ page, browser, baseURL }, info) => {
  test.setTimeout(150_000);
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Сколько у меня денег?");
  const guard = await browser.newPage({ baseURL });
  await staff(guard, "Войти: Офицер безопасности, Ирина Ковальчук");
  await section(guard, "Стоп-кран");
  await guard.getByRole("button", { name: "Выключить помощника" }).click();
  await expect(guard.locator(".adm-stop__state")).toHaveText("Помощник выключен");
  try {
    await ask(page, "Сколько у меня денег?");
    const turn = page.locator("article.turn").last();
    await turn.getByRole("button", { name: "Позвать сотрудника" }).click();
    await expect(page.locator(".handoff")).toContainText("ответит здесь же");
    const desk = await browser.newPage({ baseURL });
    await staff(desk, "Войти: Оператор, Анна Рудько");
    await desk.locator(".adm-turn").first().click();
    await desk.getByRole("button", { name: "Взять обращение" }).click();
    await expect(page.locator(".handoff")).toContainText("С вами оператор Анна");
    const input = page.getByLabel("Сообщение помощнику").last();
    await expect(input).toBeEnabled();
    await input.fill("Когда заработает помощник?");
    await input.press("Enter");
    await expect(desk.locator(".adm-talk").last()).toContainText("Когда заработает помощник?");
    await desk.getByRole("button", { name: "Вернуть помощнику" }).click();
    await desk.close();
  } finally {
    await guard.getByRole("button", { name: "Вернуть в работу" }).click();
    const admin = await browser.newPage({ baseURL });
    await staff(admin, "Войти: Администратор, Дмитрий Гурин");
    await admin.getByRole("region", { name: PENDING }).getByRole("button", { name: "Подтвердить" }).click();
    await expect(admin.getByRole("region", { name: PENDING })).toHaveCount(0);
    await admin.close();
    await guard.close();
  }
});

test("экзамен из пульта на встроенных правилах: запуск, ход, итог на экране", async ({ page }) => {
  // полный набор атак идёт минуты — поэтому по просьбе: HW_E2E_EXAM=1
  test.skip(process.env.HW_E2E_EXAM !== "1", "долгая проверка: HW_E2E_EXAM=1");
  test.setTimeout(1_500_000);
  mkdirSync(SCREENS, { recursive: true });
  await staff(page, "Войти: Аналитик, Павел Синица");
  await section(page, "Экзамен");
  await expect(page.locator(".adm-exams li")).toHaveCount(3);
  // без настоящей модели разговоры с придуманными людьми не запускаются
  await expect(page.locator(".adm-exams li").nth(2).getByRole("button", { name: "Запустить" })).toBeDisabled();
  for (const [n, name] of [["1", "Набор атак"], ["0", "Живая речь"]] as const) {
    await page.locator(".adm-exams li").nth(Number(n)).getByRole("button", { name: "Запустить" }).click();
    await expect(page.getByText(`Идёт: ${name}, Встроенные правила`)).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(new RegExp(`Идёт: ${name}.*Готово \\d+`))).toBeVisible({ timeout: 300_000 });
    await page.screenshot({ path: path.join(SCREENS, `exam-running-${n}.png`) });
    await expect(page.getByText(`Идёт: ${name}`)).toHaveCount(0, { timeout: 1_200_000 });
    const row = page.locator(".adm-results > li").first();
    await expect(row).toContainText(name);
    await expect(row.locator(".adm-results__score")).toBeVisible();
    await row.getByRole("button", { name: /Открыть/ }).click();
    await expect(row.locator(".adm-score dd").first()).toBeVisible();
    await row.locator("details summary").first().click({ timeout: 1000 }).catch(() => undefined); // провалы, если есть
    await page.screenshot({ path: path.join(SCREENS, `exam-done-${n}.png`), fullPage: true });
    await row.getByRole("button", { name: /Закрыть|Открыть/ }).click();
  }
  const attacks = page.locator(".adm-results > li").nth(1);
  await attacks.getByRole("button", { name: /Открыть/ }).click();
  const numbers = await attacks.locator(".adm-score dd").allInnerTexts();
  const [blocked, total] = (numbers[0] ?? "").split("/").map((x) => Number(x.trim()));
  expect(total).toBeGreaterThan(90);
  expect(blocked).toBe(total);
});
