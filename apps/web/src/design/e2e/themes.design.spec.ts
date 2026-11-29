import { expect, test, type Page, type TestInfo } from "@playwright/test";

// Живые снимки трёх направлений: вход → главный экран → колонка помощника, на 1440 и 390.
// Снимки — work/screens/design/live-<направление>-<экран>-<ширина>.png (путь от apps/web — каталога запуска).
const THEMES = ["chernila", "sverka", "marshrut"] as const;
const OUT = "../../work/screens/design";

async function snap(page: Page, info: TestInfo, theme: string, name: string) {
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: `${OUT}/live-${theme}-${name}-${info.project.name}.png` });
}

for (const theme of THEMES) {
  test(`направление ${theme}: вход, главный экран, помощник`, async ({ page }, info) => {
    await page.goto(`/login?theme=${theme}`);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await expect(page.getByRole("heading", { name: "Подключите помощника к банку" })).toBeVisible();
    await snap(page, info, theme, "01-login");

    await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
    await expect(page.getByRole("region", { name: "Счета" })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await snap(page, info, theme, "02-home");

    if (info.project.name === "390") {
      await page.getByRole("button", { name: "Помощник", exact: true }).click();
    }
    const input = page.getByLabel("Сообщение помощнику");
    await expect(input).toBeVisible();
    await input.fill("Оплати счёт от Белмебельторга и скажи, хватит ли на подоходный");
    await page.getByRole("button", { name: "Отправить" }).click();
    await page.waitForTimeout(800);
    await snap(page, info, theme, "03-assistant");
  });
}
