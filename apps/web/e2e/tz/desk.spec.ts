import { expect, test } from "@playwright/test";

test("Клиент /tz получает ответ сотрудника в своём чате", async ({ page, browser, baseURL }) => {
  await page.goto("/tz");
  await page.getByRole("button", { name: /Васин/ }).first().click();
  await page.getByRole("link", { name: "Помощник" }).click();
  await page.getByLabel("Сообщение помощнику").fill("Сколько денег на счетах?");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  const ticket = page.waitForResponse(r => r.url().endsWith("/handoff") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Позвать сотрудника", exact: true }).click();
  const { id } = await (await ticket).json();
  expect(id).toBeTruthy();
  const staff = await browser.newPage({ baseURL });
  try {
    await staff.goto("/admin/");
    await staff.getByRole("button", { name: /Войти: Оператор/ }).click();
    await expect(staff.locator(".adm")).toBeVisible();
    await staff.goto("/admin/queue?id=" + id);
    await expect(staff.getByText("Сколько денег на счетах?", { exact: true }).last()).toBeVisible();
    await staff.getByRole("button", { name: "Взять обращение" }).click();
    await staff.locator("textarea").fill("Я вижу ваш вопрос об остатках. За какой период нужна выписка?");
    await staff.getByRole("button", { name: "Отправить", exact: true }).click();
    await expect(page.locator(".handoff")).toContainText("За какой период нужна выписка?");
    await page.getByLabel("Сообщение помощнику").fill("За ноябрь, пожалуйста");
    await page.getByRole("button", { name: "Отправить", exact: true }).click();
    await expect(staff.locator(".adm-page")).toContainText("За ноябрь, пожалуйста");
  } finally {
    await staff.close();
  }
});
