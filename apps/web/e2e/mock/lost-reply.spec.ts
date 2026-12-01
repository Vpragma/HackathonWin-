import { expect, test, type Page } from "@playwright/test";

// Круг 4 живых проверяющих: чат терял реплики. Здесь — настоящие нажатия в браузере; остальное — src/chat/lostReply.test.tsx.

async function enter(page: Page, baseURL: string | undefined) {
  await page.goto(`${baseURL}/login`);
  await page.getByRole("button", { name: "Войти как демо-ИП", exact: true }).click();
  await page.getByLabel("Сообщение помощнику").last().waitFor();
}
const field = (page: Page) => page.getByLabel("Сообщение помощнику").last();
const turns = (page: Page) => page.locator("article.turn");

test("набрал и нажал Enter, пока идёт ответ: текст остаётся, после ответа уходит", async ({ page, baseURL }) => {
  await enter(page, baseURL);
  await field(page).fill("Сколько у меня денег?");
  await field(page).press("Enter");
  await expect(turns(page)).toHaveCount(1);
  await field(page).fill("Переведи деньги");
  await field(page).press("Enter");
  // либо ещё идёт ответ — и текст на месте, либо ответ успел прийти — и реплика уже в ленте; третьего нет
  if ((await turns(page).count()) === 1) await expect(field(page)).toHaveValue("Переведи деньги");
  await expect(turns(page).first()).toHaveAttribute("data-phase", "done", { timeout: 15_000 });
  if ((await turns(page).count()) === 1) await field(page).press("Enter");
  await expect(turns(page)).toHaveCount(2);
  await expect(turns(page).last()).toContainText("Переведи деньги");
});

test("первый нажим по надписи варианта срабатывает — сразу, как вариант появился, и с курсором в поле", async ({ page, baseURL }) => {
  await enter(page, baseURL);
  await field(page).fill("Переведи деньги");
  await field(page).press("Enter");
  const option = turns(page).last().locator(".option-button:not([data-own]) .option-button__label").first();
  await option.waitFor({ timeout: 15_000 });
  const label = (await option.innerText()).trim();
  await field(page).focus();
  await option.click({ timeout: 3000, force: true });
  await expect(turns(page)).toHaveCount(2, { timeout: 2000 });
  await expect(turns(page).last()).toContainText(label.replace(/\s+/g, " "));
});

test("ушёл в другой раздел, пока идёт ответ, и вернулся: реплика и ответ на месте", async ({ page, baseURL }) => {
  await enter(page, baseURL);
  await field(page).fill("Заплати Ковалёву 800 за аренду");
  await field(page).press("Enter");
  await expect(turns(page)).toHaveCount(1);
  await page.evaluate(() => {
    history.pushState({}, "", "/bank");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(turns(page)).toHaveCount(0);
  await page.evaluate(() => {
    history.pushState({}, "", "/");
    dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(turns(page)).toHaveCount(1);
  await expect(turns(page).first()).toContainText("Заплати Ковалёву 800 за аренду");
  await expect(page.locator(".sign-card")).toHaveCount(1, { timeout: 15_000 });
});
