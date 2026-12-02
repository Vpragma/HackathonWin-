import { expect, test, type Page } from "@playwright/test";
import { clipped, eachWindow, lowContrast } from "../lib/legible";

// Сайт по ссылке (docs/21, часть 1) на заглушке (?site=1): три банка, вход «Войти как», клиент, сотрудник, строка «учебный
// банк», табло — не клиенту (запись 02.12 07:40, Г; 08:15, п. 3 — пропуск только во вкладке).
const themeOf = (name: string) => (name.endsWith("light") ? "light" : "dark");
const LINE = "Учебный банк. Деньги и люди вымышлены.";

async function open(page: Page, base: string, theme: string): Promise<void> {
  await page.goto(`${base}/login?site=1&bank=a&theme=${theme}`);
  await expect(page.getByRole("heading", { name: "Войти как" })).toBeVisible();
}

/** «Войти как» — первый клиент списка: своя копия его данных. */
async function asFirst(page: Page): Promise<void> {
  await page.locator(".login__others .login__client").first().click();
}

test("вход на сайт читается, ничего не обрезано: гость, клиент, сотрудник, шапка гостя", async ({ page, baseURL }, info) => {
  test.setTimeout(120_000);
  const theme = themeOf(info.project.name);
  const found: string[] = [];
  const look = async (name: string) => {
    await page.waitForTimeout(350);
    for (const x of [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))]) found.push(`${name}: ${x}`);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (wide > 1) found.push(`${name}: страница шире экрана на ${wide} px`);
  };
  await open(page, baseURL!, theme);
  await look("вход");
  await page.getByRole("button", { name: "Войти клиентом банка" }).click();
  await look("вход клиента");
  await page.goto(`${baseURL}/admin?theme=${theme}`);
  await page.getByRole("button", { name: "Войти: Оператор, Анна Рудько" }).click();
  await expect(page.getByLabel("Пароль")).toBeVisible();
  await look("вход сотрудника");
  await page.goto(`${baseURL}/login?site=1&theme=${theme}`);
  await expect(page.getByRole("link", { name: /Банк из задания хакатона/ })).toBeVisible();
  await look("три банка");
  await open(page, baseURL!, theme);
  await asFirst(page);
  await expect(page.getByText(LINE).first()).toBeVisible();
  await look("главная гостя");
  expect(found, found.join("\n")).toEqual([]);
});

test("гость входит без пароля выбранным клиентом; пропуск живёт только во вкладке", async ({ page, baseURL, context }) => {
  await open(page, baseURL!, "dark");
  await asFirst(page);
  await expect(page.getByText(LINE).first()).toBeVisible();
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain("access_token");
  const again = await context.newPage(); // новая вкладка: пропуска в ней нет — закрыл вкладку, пропуск стёрт
  await again.goto(`${baseURL}/login?site=1&bank=a`);
  await expect(again.getByRole("heading", { name: "Войти как" })).toBeVisible();
  await expect(again.getByRole("button", { name: /^Продолжить:/ })).toHaveCount(0);
});

test("клиент входит по паролю, пароль на экране скрыт", async ({ page, baseURL }) => {
  await open(page, baseURL!, "dark");
  await page.getByRole("button", { name: "Войти клиентом банка" }).click();
  const field = page.getByLabel("Пароль");
  await expect(field).toHaveAttribute("type", "password");
  await expect(page.getByRole("button", { name: "Войти", exact: true })).toBeDisabled();
  await field.fill("любой-пароль-заглушки");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page.getByLabel("Сообщение помощнику").last()).toBeVisible();
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toContain("любой-пароль");
});

test("дома всё как раньше: вход одной кнопкой, гостя и паролей нет", async ({ page, baseURL }) => {
  await page.goto(`${baseURL}/login`);
  await expect(page.getByRole("button", { name: "Войти как демо-ИП", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Войти как" })).toHaveCount(0);
  await expect(page.getByLabel("Пароль")).toHaveCount(0);
  await page.getByRole("button", { name: "Войти как демо-ИП", exact: true }).click();
  await expect(page.getByLabel("Сообщение помощнику").last()).toBeVisible();
  await expect(page.getByText(LINE)).toHaveCount(0);
});

test("вход гостей закрыт: «Тестирование закрыто», клиент и сотрудник входят как обычно", async ({ page, baseURL }, info) => {
  const theme = themeOf(info.project.name);
  await page.goto(`${baseURL}/login?site=1&bank=a&closed=1&theme=${theme}`);
  await expect(page.getByText("Тестирование закрыто")).toBeVisible();
  await expect(page.locator(".login__others .login__client")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Вход для сотрудников банка" })).toBeVisible();
  const found = [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))];
  expect(found, found.join("\n")).toEqual([]);
  await page.getByRole("button", { name: "Войти клиентом банка" }).click();
  await expect(page.getByLabel("Пароль")).toBeVisible();
});
