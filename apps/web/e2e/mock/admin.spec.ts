import { expect, test, type Page } from "@playwright/test";
import { clipped, eachWindow, lowContrast } from "../lib/legible";

// Пульт банка (docs/20, часть 1) на заглушке API: каждая надпись читается, разделы — по роли, стоп-кран и второй сотрудник.
const STAFF = { operator: "st_operator", analyst: "st_analyst", security: "st_security", admin: "st_admin" } as const;

async function enter(page: Page, base: string, who: keyof typeof STAFF, where = "", theme = "dark"): Promise<void> {
  await page.goto(`${base}/login?theme=${theme}`);
  await page.evaluate((id) => sessionStorage.setItem("hw.staff.v1", `staff_mock_${id}`), STAFF[who]);
  await page.goto(`${base}/admin/${where}${where.includes("?") ? "&" : "?"}theme=${theme}`);
  await expect(page.locator("h1")).toBeVisible();
}

async function section(page: Page, name: string): Promise<void> {
  const menu = page.getByRole("button", { name: "Разделы" });
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("navigation", { name: "Разделы пульта" }).getByRole("button", { name }).click();
  await expect(page.locator("h1")).toHaveText(name);
}

const ALL = ["Обзор", "Разговоры и журнал", "Обращения", "Оценки ответов", "Стоп-кран", "Операции", "Правила и пределы", "Модель", "Клиенты", "Тексты", "Экзамен", "Безопасность", "Стенд и показ", "Отчёты"];

test("пульт: каждая надпись на каждом разделе читается, ничего не обрезано и не перекрыто", async ({ page, baseURL }, info) => {
  test.setTimeout(240_000);
  const theme = info.project.name.endsWith("light") ? "light" : "dark";
  const found: string[] = [];
  const look = async (name: string) => {
    await page.waitForTimeout(350);
    for (const x of [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))]) found.push(`${name}: ${x}`);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (wide > 1) found.push(`${name}: страница шире экрана на ${wide} px`);
  };
  await page.goto(`${baseURL}/admin/?theme=${theme}`);
  await expect(page.getByRole("heading", { name: "Вход для сотрудников" })).toBeVisible();
  await look("вход");
  await enter(page, baseURL!, "admin", "", theme);
  for (const name of ALL) {
    await section(page, name);
    await look(name);
  }
  await page.goto(`${baseURL}/admin/journal?trace=tr_51aa&theme=${theme}`);
  await look("разбор запроса");
  await section(page, "Стоп-кран");
  await page.getByRole("button", { name: "Остановить подготовку документов" }).click();
  await page.getByRole("button", { name: "Вернуть в работу" }).click();
  await look("стоп-кран и второй сотрудник");
  expect(found, found.join("\n")).toEqual([]);
});

test("пульт: разделы по роли; без пропуска — только вход", async ({ page, baseURL }) => {
  await page.goto(`${baseURL}/admin/overview`);
  await expect(page.getByRole("heading", { name: "Вход для сотрудников" })).toBeVisible();
  await page.getByRole("button", { name: "Войти: Оператор, Анна Рудько" }).click();
  await expect(page.locator("h1")).toHaveText("Обращения");
  const menu = page.getByRole("button", { name: "Разделы" });
  if (await menu.isVisible()) await menu.click();
  const nav = page.getByRole("navigation", { name: "Разделы пульта" });
  await expect(nav.getByRole("button")).toHaveCount(2);
  await expect(nav.getByRole("button", { name: "Модель" })).toHaveCount(0);
});

test("пульт: опасное изменение ждёт второго сотрудника с другой ролью", async ({ page, baseURL }) => {
  await enter(page, baseURL!, "security", "stop");
  await page.getByRole("button", { name: "Остановить подготовку документов" }).click();
  await expect(page.locator(".adm-stop__state")).toHaveText("Только ответы на вопросы");
  await page.getByRole("button", { name: "Вернуть в работу" }).click();
  const pending = page.getByRole("region", { name: /Ждут второго сотрудника/ });
  await expect(pending).toContainText("Подтвердит сотрудник с другой ролью");
  await expect(pending.getByRole("button", { name: "Подтвердить" })).toHaveCount(0);
  // второй сотрудник входит в этой же вкладке: данные заглушки живут в памяти страницы
  const exit = page.getByRole("button", { name: "Выйти" });
  if (!(await exit.isVisible())) await page.getByRole("button", { name: "Разделы" }).click();
  await exit.click();
  await page.getByRole("button", { name: "Войти: Администратор, Дмитрий Гурин" }).click();
  await page.getByRole("region", { name: /Ждут второго сотрудника/ }).getByRole("button", { name: "Подтвердить" }).click();
  await expect(page.getByRole("region", { name: /Ждут второго сотрудника/ })).toHaveCount(0);
  await section(page, "Стоп-кран");
  await expect(page.locator(".adm-stop__state")).toHaveText("Помощник работает");
});

test("пульт: оценки — все и только гости; разговоры гостей скачиваются файлом", async ({ page, baseURL }) => {
  await enter(page, baseURL!, "analyst", "ratings");
  const cards = page.locator(".adm-cards > li");
  await expect(cards).toHaveCount(2);
  await page.getByRole("button", { name: "Гости сайта" }).click();
  await expect(cards).toHaveCount(1);
  await expect(cards.first()).toContainText("Гость 12");
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Выгрузить разговоры гостей" }).click()]);
  expect(file.suggestedFilename()).toMatch(/^guests-\d{4}-\d{2}-\d{2}\.jsonl$/);
  await expect(page.locator(".adm-note")).toContainText("Файл сохранён");
  // офицеру безопасности выгрузка не положена: кнопки нет, разделу это не мешает
  await enter(page, baseURL!, "security", "ratings");
  await expect(cards.first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Выгрузить разговоры гостей" })).toHaveCount(0);
  await section(page, "Отчёты");
  await expect(page.locator(".adm-exams")).not.toContainText("Разговоры гостей");
});

test("пульт: экзамен — два прогона рядом, провал открывается всем разговором", async ({ page, baseURL }) => {
  await enter(page, baseURL!, "analyst", "exam");
  const row = (name: string) => page.locator(".adm-results > li").filter({ hasText: name });
  await row("круг 5").getByRole("checkbox").check();
  await row("круг 3").getByRole("checkbox").check();
  await expect(page.locator(".adm-two .adm-examcard")).toHaveCount(2);
  await expect(page.locator(".adm-two")).toContainText("94,8");
  await expect(page.locator(".adm-two")).toContainText("89,5");
  await row("haiku-5").getByRole("button", { name: /Открыть/ }).click();
  const card = row("haiku-5").locator(".adm-examcard");
  await card.getByText("Провалы: 1").click();
  await expect(card.locator(".adm-fails__why")).toContainText("нет операции");
  await card.getByText("Весь разговор").click();
  await expect(card.locator(".adm-talk li")).toHaveCount(2);
});

test("пульт: после смены модели просит пересдать экзамен", async ({ page, baseURL }) => {
  await enter(page, baseURL!, "admin", "model");
  await expect(page.getByText("экзамен она ещё не сдавала")).toHaveCount(0);
  await page.locator(".adm-models li").filter({ hasText: "Claude Sonnet 5.5" }).getByRole("button", { name: "Поставить" }).click();
  await expect(page.getByText("экзамен она ещё не сдавала")).toHaveCount(0); // смена ждёт второго — модель прежняя
  const exit = page.getByRole("button", { name: "Выйти" });
  if (!(await exit.isVisible())) await page.getByRole("button", { name: "Разделы" }).click();
  await exit.click();
  await page.getByRole("button", { name: "Войти: Офицер безопасности, Ирина Ковальчук" }).click();
  await page.getByRole("region", { name: /Ждут второго сотрудника/ }).getByRole("button", { name: "Подтвердить" }).click();
  const out = page.getByRole("button", { name: "Выйти" });
  if (!(await out.isVisible())) await page.getByRole("button", { name: "Разделы" }).click();
  await out.click();
  await page.getByRole("button", { name: "Войти: Администратор, Дмитрий Гурин" }).click();
  await section(page, "Модель");
  await expect(page.locator(".adm-stats")).toContainText("Claude Sonnet 5.5");
  await expect(page.getByText("экзамен она ещё не сдавала")).toBeVisible();
  await page.getByRole("button", { name: "Пересдать экзамен" }).click();
  await expect(page.locator("h1")).toHaveText("Экзамен");
});

test("пульт: журнал отбирается по клиенту, дням и исходу; подписанный документ подписи не ждёт", async ({ page, baseURL }) => {
  await enter(page, baseURL!, "analyst", "journal");
  await expect(page.locator(".adm-turn").first()).toContainText("подписан клиентом");
  await page.getByLabel("Клиент").selectOption({ label: "Гость 12" });
  await expect(page).toHaveURL(/user=user_0a1177c2/);
  await page.getByLabel("С даты").fill("2026-11-30");
  await page.getByLabel("По дату").fill("2026-11-30");
  await expect(page).toHaveURL(/until=2026-11-30/);
  await page.getByLabel("Исход").selectOption({ label: "отказ" });
  await expect(page.locator(".adm-turn")).toHaveCount(1);
  await page.getByRole("button", { name: "Сбросить отборы" }).click();
  await expect(page).not.toHaveURL(/user=/);
  await page.locator(".adm-turn").first().click();
  await expect(page.locator(".adm-panel").first()).toContainText("подписал клиент Ольга Кравченко");
});

test("пульт: оператор видит весь разговор, готовая фраза встаёт в поле, ответ — в ленте, разговор возвращается", async ({ page, baseURL }) => {
  await enter(page, baseURL!, "operator", "queue");
  const row = page.locator(".adm-turn").first();
  await expect(row).toContainText(/ждёт \d+ мин/);
  await row.click();
  const talk = page.locator(".adm-talk").last();
  await expect(talk).toContainText("сколько идёт платёж в другой банк");
  await expect(talk.locator(".adm-talk__who")).toHaveText(["Помощник"]);
  await page.getByRole("button", { name: "Взять обращение" }).click();
  await expect(row).toContainText("в работе"); // список рядом обновился сразу, а не через опрос
  await page.getByRole("button", { name: "Здравствуйте, чем помочь?" }).click();
  await page.getByRole("button", { name: "Сейчас посмотрю." }).click();
  const input = page.getByLabel("Ответ клиенту");
  await expect(input).toHaveValue("Здравствуйте, чем помочь? Сейчас посмотрю.");
  await page.getByRole("button", { name: "Отправить" }).click();
  await expect(input).toHaveValue("");
  await expect(talk.locator('p[data-author="operator"]')).toHaveText("Здравствуйте, чем помочь? Сейчас посмотрю.");
  await page.getByRole("button", { name: "Вернуть помощнику" }).click();
  await expect(talk).toContainText("Разговор снова ведёт помощник");
  await expect(input).toHaveCount(0);
});

test("чат: оценка ответа и «Позвать сотрудника»", async ({ page, baseURL }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByRole("button", { name: /Войти/ }).first().click();
  const input = page.getByLabel("Сообщение помощнику").last();
  await input.fill("Сколько у меня денег?");
  await input.press("Enter");
  const turn = page.locator("article.turn").last();
  await turn.getByRole("button", { name: "Плохой ответ" }).click();
  await turn.getByLabel("Что не так?").fill("не про то");
  await turn.getByRole("button", { name: "Позвать сотрудника" }).click();
  await expect(page.locator(".handoff")).toContainText("ответит здесь же");
  await turn.getByRole("button", { name: "Отправить" }).click();
  await expect(turn.locator(".rate__thanks")).toContainText("увидит сотрудник банка");
});
