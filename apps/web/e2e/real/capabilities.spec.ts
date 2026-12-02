import { expect, test } from "@playwright/test";
import { isMobile, login, openAssistant, profileMenu, resetBank, snap } from "./bank";

// BACKLOG 3.10: «Что умеет помощник» — все операции, банки, каналы и модель на одном экране, из реестра помощника.
test.describe.configure({ timeout: 90_000 });

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("что умеет помощник: счётчики из реестра, два банка, пример уходит в чат", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);
  // ссылка — в меню профиля; что пришло из реестра помощника, то и на экране
  const answer = page.waitForResponse((r) => r.url().endsWith("/v1/capabilities") && r.url().includes("/agent/"));
  await (await profileMenu(page)).getByRole("menuitem", { name: "Что умеет помощник" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Что умеет помощник" })).toBeVisible();
  const { operations } = (await (await answer).json()) as { operations: { risk: string; title: string }[] };
  const count = (risk: string) => String(operations.filter((op) => op.risk === risk).length);

  // счётчики: операций исполнения у помощника нет вовсе
  const counts = page.getByRole("region", { name: "Сколько операций" });
  expect(operations.length).toBeGreaterThanOrEqual(49);
  await expect(counts.locator("dd").nth(0)).toHaveText(String(operations.length));
  await expect(counts.locator("dd").nth(1)).toHaveText(count("READ"));
  await expect(counts.locator("dd").nth(2)).toHaveText(count("DRAFT"));
  await expect(counts.locator("dd").nth(3)).toHaveText("0");
  expect(operations.filter((op) => !["READ", "DRAFT"].includes(op.risk))).toEqual([]);
  // овердрафта в первом банке нет — так и сказано, примера-кнопки у операции нет
  const absent = page.locator(".caps__op", { hasText: "в этом банке этого нет" });
  await expect(absent.first()).toBeVisible();
  await expect(absent.getByRole("button")).toHaveCount(0);

  // оба банка стенда; человек вошёл в первый
  const works = page.getByRole("region", { name: "С чем работает" });
  await expect(works.locator('li[data-active="true"]')).toContainText("Банк Вежа");
  await expect(works).toContainText("Банк Брама");
  await expect(works).toContainText("Без модели: встроенные правила");
  await snap(page, info, "01-capabilities", "solo/capabilities");

  // разделы каталога и операции с классом
  const payments = page.getByRole("region", { name: "Платежи", exact: true });
  await expect(payments).toContainText("Платёж контрагенту");
  await expect(payments).toContainText("Готовит документ — подписываете вы");
  await payments.scrollIntoViewIfNeeded();
  await snap(page, info, "02-capabilities-payments", "solo/capabilities");

  // пример — кнопка: фраза уходит помощнику, ответ приходит
  await page.locator(".caps__op").filter({ has: page.getByText("Остатки по счетам", { exact: true }) }).getByRole("button", { name: "Сколько у меня денег?" }).click();
  if (isMobile(info)) await openAssistant(page, info);
  const turn = page.locator("article.turn").first();
  await expect(turn).toHaveAttribute("data-phase", "done", { timeout: 30_000 });
  await expect(turn).toContainText("4 870,40");
});
