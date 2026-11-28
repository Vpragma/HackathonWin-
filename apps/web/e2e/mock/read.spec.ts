import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import path from "node:path";

// Ответ-чтение по AgentResponse.view (Р-48, work/DESIGN.md 6.29) на заглушке: настоящее ядро заполняет view
// в своих задачах; здесь — как это выглядит, на 1920, 1440 и 390 px.
const stage = process.env.SCREENS_STAGE ?? "mock";
const screensDir = fileURLToPath(new URL(`../../../../work/screens/${stage}/`, import.meta.url));

test("«сколько я потратил в последнем месяце» — главное число, период, таблица с итогом", async ({ page }, info) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await expect(page.getByRole("button", { name: "Выйти" })).toBeVisible();
  if (info.project.name.includes("mobile")) await page.getByRole("button", { name: "Помощник", exact: true }).click();

  await page.getByLabel("Сообщение помощнику").fill("сколько я потратил в последнем месяце");
  await page.getByRole("button", { name: "Отправить" }).click();
  const read = page.locator(".read").last();
  await expect(read.locator(".read__headline")).toContainText("12 209,00 BYN");
  await expect(read.locator(".read__table tbody tr")).toHaveCount(5);
  await expect(read.locator(".read__table tfoot")).toContainText("12 209,00");
  // Ход работы свёрнут в одну строку; шаги списком не показаны, пока человек их не раскроет.
  await expect(page.locator("button.proc").last()).toContainText("Выполнил");
  await expect(page.getByRole("list", { name: "План" })).toHaveCount(0);

  const device = info.project.name.includes("mobile") ? "mobile" : info.project.name.includes("wide") ? "1920" : "desktop";
  await page.screenshot({ path: path.join(screensDir, `12-read-${device}.png`) });
});
