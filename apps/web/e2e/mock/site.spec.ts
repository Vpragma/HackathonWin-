import { expect, test, type Page } from "@playwright/test";
import { clipped, eachWindow, lowContrast } from "../lib/legible";

// Сайт по ссылке (docs/21, часть 1) на заглушке (?site=1): три пути входа, строка «учебный банк», табло — не клиенту.
const themeOf = (name: string) => (name.endsWith("light") ? "light" : "dark");
const LINE = "Учебный банк. Деньги и люди вымышлены.";

async function open(page: Page, base: string, theme: string): Promise<void> {
  await page.goto(`${base}/login?site=1&theme=${theme}`);
  await expect(page.getByRole("button", { name: "Попробовать как гость" })).toBeVisible();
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
  await open(page, baseURL!, theme);
  await page.getByRole("button", { name: "Попробовать как гость" }).click();
  await expect(page.getByText(LINE).first()).toBeVisible();
  await look("главная гостя");
  expect(found, found.join("\n")).toEqual([]);
});

test("гость входит без пароля, видит своё имя и возвращается после закрытия вкладки", async ({ page, baseURL, context }, info) => {
  await open(page, baseURL!, "dark");
  await page.getByRole("button", { name: "Попробовать как гость" }).click();
  if (info.project.name.includes("mobile")) {
    // вид v7: в шапке телефона — первые буквы имени, само имя — в меню профиля
    await page.getByRole("button", { name: "Меню профиля" }).click();
    await expect(page.getByRole("menu")).toContainText("Гость 12");
    await page.keyboard.press("Escape");
  } else await expect(page.getByText("Гость 12").first()).toBeVisible();
  const again = await context.newPage(); // новая вкладка: пропуск вкладки пуст, гость сохранён в браузере
  await again.goto(`${baseURL}/login?site=1`);
  await again.getByRole("button", { name: "Продолжить: Гость 12" }).click();
  await expect(again.getByText(LINE).first()).toBeVisible();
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
  await expect(page.getByRole("button", { name: "Попробовать как гость" })).toHaveCount(0);
  await expect(page.getByLabel("Пароль")).toHaveCount(0);
  await page.getByRole("button", { name: "Войти как демо-ИП", exact: true }).click();
  await expect(page.getByLabel("Сообщение помощнику").last()).toBeVisible();
  await expect(page.getByText(LINE)).toHaveCount(0);
});

test("вход гостей закрыт: «Тестирование закрыто», клиент и сотрудник входят как обычно", async ({ page, baseURL }, info) => {
  const theme = themeOf(info.project.name);
  await page.goto(`${baseURL}/login?site=1&closed=1&theme=${theme}`);
  await expect(page.getByText("Тестирование закрыто")).toBeVisible();
  await expect(page.getByRole("button", { name: "Попробовать как гость" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Вход для сотрудников банка" })).toBeVisible();
  const found = [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))];
  expect(found, found.join("\n")).toEqual([]);
  await page.getByRole("button", { name: "Войти клиентом банка" }).click();
  await expect(page.getByLabel("Пароль")).toBeVisible();
});
