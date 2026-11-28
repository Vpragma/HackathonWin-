import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { fileURLToPath } from "node:url";
import path from "node:path";

// Сборка на заглушке API: вход → главный экран → помощник. Снимки — в work/screens/<этап>/.
const stage = process.env.SCREENS_STAGE ?? "mock";
const screensDir = fileURLToPath(new URL(`../../../../work/screens/${stage}/`, import.meta.url));

async function snap(page: Page, info: TestInfo, name: string) {
  // На телефоне — по размеру экрана: прилипшие шапка и вкладки в снимке «всей страницы» встают не на место.
  await page.screenshot({ path: path.join(screensDir, `${name}-${info.project.name}.png`) });
}

test("вход демо-ИП и главный экран банка с помощником", async ({ page }, info) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Вход в интернет-банк" })).toBeVisible();
  // Без входа чата нет.
  await expect(page.getByLabel("Сообщение помощнику")).toHaveCount(0);

  // Фокус с клавиатуры доходит до кнопки входа.
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Войти как демо-ИП" })).toBeFocused();
  await snap(page, info, "01-login");

  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await expect(page).toHaveURL(/\/$/);
  // На 390 после входа открыт помощник; счета — под переключателем «Обзор».
  if (info.project.name.includes("mobile")) await page.getByRole("button", { name: "Обзор", exact: true }).click();
  await expect(page.getByText("ИП Кравченко О. Н.").filter({ visible: true })).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Выйти" })).toBeVisible();
  await expect(page.getByText("3 870,40 BYN").first()).toBeVisible();
  await snap(page, info, "02-home");

  if (info.project.name.includes("mobile")) {
    await page.getByRole("button", { name: "Помощник", exact: true }).click();
  }
  const input = page.getByLabel("Сообщение помощнику");
  await expect(input).toBeVisible();
  await input.fill("Сколько у меня денег?");
  await page.getByRole("button", { name: "Отправить" }).click();
  // Итог ответа: цифры — ссылки на факты; нажатие раскрывает источник.
  const fact = page.locator(".fact-link").first();
  await expect(fact).toBeVisible();
  await fact.click();
  await expect(page.locator(".fact-source")).toContainText("данные банка");
  await snap(page, info, "03-assistant");
});

test("второй ИП видит только свои данные", async ({ page }, info) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Войти как другой демо-ИП" }).click();
  if (info.project.name.includes("mobile")) await page.getByRole("button", { name: "Обзор", exact: true }).click();
  await expect(page.getByText("ИП Мельник Д. А.").filter({ visible: true })).toHaveCount(1);
  await expect(page.getByText("ИП Кравченко О. Н.")).toHaveCount(0);
  await expect(page.getByText(/Белмебельторг/)).toHaveCount(0);
});

test("сборка закрыта политикой CSP: и в разметке, и заголовком сервера", async ({ page }) => {
  const res = await page.goto("/login");
  const header = res?.headers()["content-security-policy"] ?? "";
  const meta = (await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute("content")) ?? "";
  for (const csp of [header, meta]) {
    expect(csp).toContain("script-src 'self'");
    expect(csp).not.toContain("unsafe-inline");
    expect(csp).not.toContain("unsafe-eval");
  }
  expect(header).toContain("frame-ancestors 'none'");
});
