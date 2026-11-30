import { expect, test, type Page } from "@playwright/test";

// Вид один — «Ночь», светлая и тёмная (запись человека 30.11.2026, 14:55, пункт 3): палитр, вариантов раскладки и
// примерки шрифтов нет ни в меню, ни в адресе, ни в памяти браузера.

const OLD = ["veza.palette", "veza.accent", "veza.home", "veza.variant", "veza.font"];

/** Всё, что отличало бы один вид от другого: токены, шрифт, фон, кнопка и метки на корне документа. */
async function look(page: Page) {
  await page.getByRole("button", { name: "Войти как демо-ИП" }).waitFor();
  return page.evaluate(() => {
    const root = getComputedStyle(document.documentElement);
    const tokens = ["--color-bg", "--color-surface", "--color-text", "--color-brand", "--color-accent", "--color-field", "--font-sans", "--radius-lg", "--text-md"];
    const button = getComputedStyle(document.querySelector(".button--primary")!);
    return {
      tokens: tokens.map((t) => `${t}: ${root.getPropertyValue(t).trim()}`),
      page: root.backgroundColor,
      button: [button.backgroundColor, button.color, button.fontFamily, button.borderRadius],
      marks: document.documentElement.getAttributeNames().filter((n) => !["lang", "data-theme", "data-face"].includes(n)),
      theme: document.documentElement.dataset.theme,
    };
  });
}

test("старые параметры адреса и сохранённый выбор вида ничего не меняют", async ({ page, baseURL }, info) => {
  const theme = info.project.name.endsWith("light") ? "light" : "dark";
  await page.goto(`${baseURL}/login?theme=${theme}`);
  const clean = await look(page);
  expect(clean.marks).toEqual([]);

  for (const query of ["palette=b", "palette=vishnya", "variant=b", "font=rubik", "home=b", "accent=amber", "look=b"]) {
    await page.goto(`${baseURL}/login?theme=${theme}&${query}`);
    expect(await look(page), query).toEqual(clean);
  }

  await page.evaluate((keys) => {
    for (const key of keys) for (const value of ["b"]) {
      window.localStorage.setItem(key, value);
      window.sessionStorage.setItem(key, value);
    }
  }, OLD);
  await page.goto(`${baseURL}/login?theme=${theme}`);
  expect(await look(page), "сохранённый выбор").toEqual(clean);
  // и сам выбор стёрт, а не ждёт своего часа
  expect(await page.evaluate((keys) => keys.filter((k) => window.localStorage.getItem(k) ?? window.sessionStorage.getItem(k)), OLD)).toEqual([]);
});

test("сохранённое название прошлого вида вместо темы — тёмная «Ночь»", async ({ page, baseURL }) => {
  for (const old of ["b", "c", "vishnya", "ultramarin", "pushcha", "chernila", "marshrut"]) {
    await page.goto(`${baseURL}/login`);
    await page.evaluate((v) => window.localStorage.setItem("veza.theme", v), old);
    await page.goto(`${baseURL}/login?theme=${old}`);
    await expect(page.locator("html"), old).toHaveAttribute("data-theme", "dark");
  }
});

test("в меню профиля — только светлая и тёмная, выбора палитр нет", async ({ page, baseURL }) => {
  await page.goto(`${baseURL}/login`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.getByRole("button", { name: "Меню профиля" }).click();
  const menu = page.getByRole("menu");
  await expect(menu.locator(".theme-toggle__item")).toHaveCount(2);
  await expect(menu).not.toContainText(/палитр|Ультрамарин|Пуща|Вишня|оттенок/i);
  await menu.getByRole("button", { name: "Светлая" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await menu.getByRole("button", { name: "Тёмная" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});
