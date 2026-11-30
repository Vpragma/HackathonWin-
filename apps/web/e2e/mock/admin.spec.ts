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
