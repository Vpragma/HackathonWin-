import { expect, test } from "@playwright/test";
import { ask, isMobile, login, openAssistant, profileMenu, readCode, resetBank, snap } from "./bank";

// Служебные экраны в новой системе (docs/11, пункт 6.8): «Почему так?», журнал запроса, «Что видела модель»,
// пульт сбоев, паспорт платежа. Снимки — в work/screens/solo/service на трёх ширинах.
const FOLDER = "solo/service";

test.beforeEach(async ({ request }) => {
  await resetBank(request);
});

test("служебные экраны: «Почему так?», журнал запроса, «Что видела модель», пульт сбоев, паспорт", async ({ page }, info) => {
  test.setTimeout(120_000);
  await login(page, info);
  await openAssistant(page, info);
  await ask(page, "Заплати Ковалёву 800 за аренду");
  const turn = page.locator("article.turn").last();
  const card = turn.locator(".sign-card");
  await expect(card.getByRole("button", { name: "Подписать платёж" })).toBeVisible();

  // «Почему так?» — шаги, проверки и откуда числа.
  await turn.getByRole("button", { name: "Почему так?" }).click();
  await expect(page.locator(".why-details").first()).toBeVisible();
  await turn.getByRole("button", { name: "Почему так?" }).scrollIntoViewIfNeeded();
  await snap(page, info, "01-why", FOLDER);
  if (isMobile(info)) await page.keyboard.press("Escape"); // на телефоне — листом снизу

  // Журнал запроса: события по порядку, состояния — по-русски.
  await turn.getByRole("button", { name: "Журнал запроса" }).click();
  const panel = page.getByRole("dialog", { name: "Журнал запроса" });
  await expect(panel).toBeVisible();
  await expect(panel).toContainText("Понимаю запрос");
  await expect(panel).toContainText("Составляю план");
  await expect(panel.locator(".journal__result").filter({ hasText: /^(understanding|planning|executing|verifying|answering|done)$/ })).toHaveCount(0);
  await snap(page, info, "02-journal", FOLDER);
  await panel.getByRole("button", { name: "Закрыть окно" }).click();

  // «Что видела модель»: вместо имён, УНП и счетов — метки.
  await turn.getByRole("button", { name: /^Что видел/ }).click();
  const model = page.getByRole("dialog", { name: "Что видела модель" });
  await expect(model).toBeVisible();
  await expect(model).not.toContainText("Ковалёв");
  // В показе — сама реплика с меткой вместо имени, а не пустые заголовки.
  await expect(model.locator(".model-view__text").first()).toContainText("800 за аренду");
  await expect(model.locator(".label-chip").first()).toContainText("КОНТРАГЕНТ");
  await expect(model).toContainText("Служебная инструкция помощнику здесь не показывается");
  await snap(page, info, "03-model", FOLDER);
  await model.getByRole("button", { name: "Закрыть окно" }).click();

  // Пульт сбоев.
  // Пульт сбоев: на большом экране — кнопка в шапке, на телефоне — пункт меню профиля.
  if (isMobile(info)) await (await profileMenu(page)).getByRole("menuitem", { name: "Пульт сбоев" }).click();
  else await page.getByRole("banner").getByRole("button", { name: "Пульт сбоев" }).click();
  const console_ = page.getByRole("dialog", { name: "Пульт сбоев" });
  await expect(console_).toBeVisible();
  await snap(page, info, "04-faults", FOLDER);
  await console_.getByRole("button", { name: "Закрыть окно" }).click();

  // Подпись и паспорт платежа.
  await card.getByRole("button", { name: "Подписать платёж" }).click();
  const code = await readCode(page, info);
  await card.getByLabel(/Код/).fill(code);
  await card.getByRole("button", { name: "Подписать платёж" }).click();
  await expect(turn.locator('.sign-card--done[data-doc-status="EXECUTED"]')).toBeVisible({ timeout: 20_000 });
  await turn.getByRole("link", { name: "Паспорт платежа" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Паспорт платежа");
  // Имя получателя — из документа банка; в тексте шагов метка заменена именем.
  const payment = page.getByRole("region", { name: "Платёж" });
  await expect(payment).toContainText("ИП Ковалёв Сергей Михайлович");
  await expect(payment).toContainText("800,00 BYN");
  await expect(page.locator(".passport__quote")).toContainText("Заплати ИП Ковалёв Сергей Михайлович 800 за аренду");
  await expect(page.locator("main")).not.toContainText("[КОНТРАГЕНТ_1]");
  await snap(page, info, "05-passport", FOLDER);
  await page.locator(".app__main").evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await snap(page, info, "06-passport-bottom", FOLDER);
});
