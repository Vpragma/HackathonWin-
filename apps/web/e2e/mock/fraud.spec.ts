import { expect, test, type Page } from "@playwright/test";

// Антимошенник (docs/15-standout.md, раздел 5) на заглушке API: «безопасный счёт» по звонку «из банка» → блок «стоп»
// с признаками и советом, подпись недоступна; «Всё равно продолжить» → вопрос → отсчёт паузы → подпись снова доступна.
// Главная кнопка блока — «Отменить платёж».

async function openChat(page: Page) {
  const tab = page.getByRole("navigation", { name: "Меню" }).getByRole("link", { name: "Помощник", exact: true });
  if (await tab.isVisible()) await tab.click();
  else
    await page.evaluate(() => {
      window.history.pushState({}, "", "/assistant");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
}

async function scam(page: Page) {
  await page.clock.install({ time: new Date("2026-11-25T11:00:00+03:00") });
  await page.goto("/login");
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await expect(page.getByRole("button", { name: "Меню профиля" })).toBeVisible();
  await openChat(page);
  await page.getByLabel("Сообщение помощнику").fill("Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  const stop = page.locator(".fraud-stop");
  await expect(stop).toBeVisible({ timeout: 15000 });
  return stop;
}

test("стоп: признаки, совет и подпись на паузе до ответа и конца паузы", async ({ page }) => {
  const stop = await scam(page);
  await expect(stop.getByRole("heading", { name: "Похоже на обман" })).toBeVisible();
  await expect(stop).toContainText(/«безопасный счёт»/i); // признак — своими словами (круг 3 этапа 12)
  await expect(stop).toContainText("Положите трубку и позвоните в банк по номеру на карте.");
  // до ответа на вопрос документа и кнопки подписи на экране нет: сначала тревога (круг 1 проверки вида)
  await expect(page.getByRole("button", { name: "Подписать платёж" }).filter({ visible: true })).toHaveCount(0);

  await stop.getByRole("button", { name: "Всё равно продолжить" }).click();
  await expect(stop.getByText("Вам кто-то говорит, что делать?")).toBeVisible();
  await stop.getByRole("button", { name: "Нет, решаю сам" }).click();
  await expect(page.locator(".fraud-stop").first()).toContainText("Подписать можно будет через 1:00");
  const sign = page.getByRole("button", { name: "Подписать платёж" }).filter({ visible: true }).first();
  await expect(sign).toBeDisabled();

  await page.clock.fastForward(61_000);
  await expect(page.locator(".fraud-stop").first()).toContainText("Пауза закончилась");
  await expect(sign).toBeEnabled();
});

test("стоп: «Отменить платёж» — главная кнопка, платёж отменяется", async ({ page }) => {
  const stop = await scam(page);
  await stop.getByRole("button", { name: "Отменить платёж" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Отменить платёж" }).first().click();
  await expect(page.locator(".sign-card--done").first()).toBeVisible();
});

test("ответ «мне подсказывают» — дополнительный совет, пауза та же", async ({ page }) => {
  const stop = await scam(page);
  await stop.getByRole("button", { name: "Всё равно продолжить" }).click();
  await stop.getByRole("button", { name: "Да, мне подсказывают" }).click();
  await expect(stop).toContainText("Мошенники всегда торопят");
  await expect(stop).toContainText("Подписать можно будет через");
});
