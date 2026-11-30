import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import path from "node:path";

/** Разговор с помощником: на телефоне — «Помощник» в нижнем меню, на большом экране — раздел по адресу
 *  (поле в шапке открывает панель, а на главной поле своё; помощник — не вкладка разделов). */
async function openChat(page: import("@playwright/test").Page) {
  const tab = page.getByRole("navigation", { name: "Меню" }).getByRole("link", { name: "Помощник", exact: true });
  if (await tab.isVisible()) await tab.click();
  else
    await page.evaluate(() => {
      window.history.pushState({}, "", "/assistant");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
}

// Ответ-чтение по AgentResponse.view (Р-48, work/DESIGN.md 6.29) на заглушке: настоящее ядро заполняет view
// в своих задачах; здесь — как это выглядит, на 1920, 1440 и 390 px.
const stage = process.env.SCREENS_STAGE ?? "mock";
const screensDir = fileURLToPath(new URL(`../../../../work/screens/${stage}/`, import.meta.url));

test("«сколько я потратил в последнем месяце» — главное число, период, таблица с итогом", async ({ page }, info) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await expect(page.getByRole("button", { name: "Меню профиля" })).toBeVisible();
  await openChat(page);

  await page.getByLabel("Сообщение помощнику").fill("сколько я потратил в последнем месяце");
  await page.getByRole("button", { name: "Отправить" }).click();
  const read = page.locator(".read").last();
  await expect(read.locator(".read__headline")).toContainText("2 815,30 BYN");
  if (info.project.name.includes("mobile")) {
    // на телефоне видны главные строки, остальные и итог — листом снизу
    await expect(read.locator(".read__table tbody tr")).toHaveCount(4);
    await read.getByRole("button", { name: "Показать все 7" }).click();
    const sheet = page.getByRole("dialog");
    await expect(sheet.locator(".read__table tbody tr")).toHaveCount(7);
    await expect(sheet.locator(".read__table tfoot")).toContainText("2 815,30");
    await page.keyboard.press("Escape");
    await expect(sheet).toHaveCount(0);
  } else {
    await expect(read.locator(".read__table tbody tr")).toHaveCount(7);
    await expect(read.locator(".read__table tfoot")).toContainText("2 815,30");
  }
  // Ход работы свёрнут в одну строку; шаги списком не показаны, пока человек их не раскроет.
  await expect(page.locator("button.proc").last()).toContainText("Сделал:");
  await expect(page.getByRole("list", { name: "План" })).toHaveCount(0);

  const device = info.project.name.includes("mobile") ? "mobile" : info.project.name.includes("wide") ? "1920" : "desktop";
  const theme = info.project.name.includes("light") ? "-light" : "";
  await page.screenshot({ path: path.join(screensDir, `12-read-${device}${theme}.png`) });
});
