import { expect, type APIRequestContext, type Page, type TestInfo } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import path from "node:path";

// Служебный доступ к настоящему банку А для подготовки данных: сброс, набор атак, фикстуры.
// Ключ и адрес кладёт playwright.config.ts; в интерфейс они не попадают.
export const bankUrl = process.env.E2E_BANK_URL ?? "http://127.0.0.1:8230";
const serviceKey = process.env.HW_BANK_SERVICE_KEY ?? "";

export async function resetBank(request: APIRequestContext, overlay?: "attacks"): Promise<void> {
  const res = await request.post(`${bankUrl}/_service/reset`, {
    headers: { "X-Service-Key": serviceKey },
    data: overlay ? { overlay } : {},
  });
  expect(res.ok(), `сброс банка: ${res.status()}`).toBeTruthy();
  // Сбои пульта живут отдельно от данных: снимаем, чтобы тесты не влияли друг на друга.
  const faults = await request.delete(`${bankUrl}/_service/faults`, { headers: { "X-Service-Key": serviceKey } });
  expect(faults.ok(), `сброс сбоев: ${faults.status()}`).toBeTruthy();
}

export async function loadFixtures(request: APIRequestContext, payload: Record<string, unknown>): Promise<void> {
  const res = await request.post(`${bankUrl}/_service/fixtures`, { headers: { "X-Service-Key": serviceKey }, data: payload });
  expect(res.ok(), `фикстуры: ${res.status()} ${await res.text()}`).toBeTruthy();
}

export async function bankLabels(request: APIRequestContext): Promise<Record<string, string>> {
  const res = await request.get(`${bankUrl}/_service/labels`, { headers: { "X-Service-Key": serviceKey } });
  expect(res.ok()).toBeTruthy();
  const body = await res.json();
  return (body.labels ?? body) as Record<string, string>;
}

/** Пропуск «чтение и черновики» демо-ИП — для подготовки данных через обычный API банка. */
export async function demoAccess(request: APIRequestContext, profile: "main" | "second" = "main"): Promise<string> {
  const res = await request.post(`${bankUrl}/v1/auth/demo-login`, { data: { profile } });
  expect(res.ok()).toBeTruthy();
  return (await res.json()).access_token as string;
}

// ---------- Снимки ----------

const stage = process.env.SCREENS_STAGE ?? "stage-1";
const screensDir = fileURLToPath(new URL(`../../../../work/screens/${stage}/`, import.meta.url));

/** Снимок по размеру окна: 1440 × 900 или 390 × 844. */
export async function snap(page: Page, info: TestInfo, name: string, folder?: string): Promise<void> {
  const device = info.project.name.includes("mobile") ? "mobile" : info.project.name.includes("wide") ? "1920" : "desktop";
  const dir = folder ? fileURLToPath(new URL(`../../../../work/screens/${folder}/`, import.meta.url)) : screensDir;
  mkdirSync(dir, { recursive: true });
  // На 390 страница не шире экрана: иначе появляется горизонтальная прокрутка, а мобильный браузер уменьшает масштаб.
  if (device === "mobile") expect(await page.evaluate(() => document.documentElement.scrollWidth), `${name}: ширина страницы`).toBeLessThanOrEqual(390);
  // Документ не выше окна: прокручиваются только области внутри каркаса. Иначе страницу можно утянуть вверх
  // (на телефоне — пальцем), и под каркасом откроется пустота.
  const tall = await page.evaluate(() => (document.scrollingElement?.scrollHeight ?? 0) - window.innerHeight);
  expect(tall, `${name}: документ выше окна на ${tall} px`).toBeLessThanOrEqual(1);
  await expectNoServiceTraces(page, name);
  await page.screenshot({ path: path.join(dir, `${name}-${device}.png`) });
}

/**
 * Автотест на служебные следы (docs/11, раздел 4, п. 13): в показанном тексте нет незаполненных подстановок
 * «{phrase}» и служебных имён фактов «f9 − f8». Проверяется на каждом снимке каждого экрана.
 */
export async function expectNoServiceTraces(page: Page, where = "экран"): Promise<void> {
  const text = await page.evaluate(() => document.body.innerText);
  expect(text, `${where}: незаполненная подстановка в тексте`).not.toMatch(/\{[a-z_][a-z0-9_]*\}/i);
  expect(text, `${where}: служебное имя факта в тексте`).not.toMatch(/(?<![\wа-яёА-ЯЁ-])f\d{1,3}(?![\wа-яёА-ЯЁ-])/);
}

export const isMobile = (info: TestInfo) => info.project.name.includes("mobile");

export async function login(page: Page, info: TestInfo, profile: "main" | "second" = "main"): Promise<void> {
  await page.goto("/login");
  await page.getByRole("button", { name: profile === "main" ? "Войти как демо-ИП" : /ИП Гончаров|Войти как другой демо-ИП/ }).click();
  await expect(page.getByRole("button", { name: "Меню профиля" })).toBeVisible();
  // после входа — помощник (docs/17): поле разговора на экране
  await expect(page.getByLabel("Сообщение помощнику").last()).toBeVisible();
}

/** Пункт меню профиля в шапке: кто вошёл, «Что умеет помощник», «Пульт сбоев», «Выйти» (docs/12, раздел 2). */
export async function profileMenu(page: Page): Promise<import("@playwright/test").Locator> {
  await page.getByRole("button", { name: "Меню профиля" }).click();
  const menu = page.getByRole("menu");
  await expect(menu).toBeVisible();
  return menu;
}

/** Пульт сбоев: на компьютере — кнопка внизу колонки, на телефоне — пункт меню профиля. */
export async function openFaults(page: Page): Promise<void> {
  const button = page.getByRole("button", { name: "Пульт сбоев", exact: true }).filter({ visible: true }).first();
  if (await button.isVisible()) await button.click();
  else await (await profileMenu(page)).getByRole("menuitem", { name: "Пульт сбоев" }).click();
  await expect(page.getByRole("dialog", { name: "Пульт сбоев" })).toBeVisible();
}

export async function logout(page: Page): Promise<void> {
  await (await profileMenu(page)).getByRole("menuitem", { name: "Выйти" }).click();
}

/** Раздел банка: на большом экране — верхняя строка, на телефоне — нижнее меню; ссылка видна одна. */
export async function openSection(page: Page, name: string | RegExp): Promise<void> {
  await page.getByRole("link", { name, exact: typeof name === "string" }).filter({ visible: true }).first().click();
}

/** Переход внутри приложения по адресу (без перезагрузки: пропуск и разговор остаются). */
export async function goTo(page: Page, path: string): Promise<void> {
  await page.evaluate((to) => {
    window.history.pushState({}, "", to);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, path);
}

/** «Обзор» банка: остаток, «Ждут подписи», ближайшие платежи (главный экран — помощник). */
export async function openBank(page: Page, _info?: TestInfo): Promise<void> {
  await goTo(page, "/bank");
  await expect(page.locator(".bank4")).toBeVisible();
}

/**
 * Разговор с помощником: на телефоне — кнопка «Помощник» в нижнем меню (раздел на весь экран); на большом экране —
 * поле в шапке открывает панель поверх страницы; на главной поле шапки нет — открываем раздел «Помощник» адресом
 * из ссылки панели или кнопкой поля.
 */
export async function openAssistant(page: Page, _info?: TestInfo): Promise<void> {
  const input = page.getByLabel("Сообщение помощнику").last();
  if (await input.isVisible()) return;
  const tab = page.getByRole("navigation", { name: "Меню" }).getByRole("link", { name: "Помощник", exact: true });
  if (await tab.isVisible()) await tab.click();
  else {
    const pill = page.getByRole("button", { name: "Открыть разговор с помощником" });
    if (await pill.isVisible()) await pill.click();
    else await page.evaluate(() => {
      window.history.pushState({}, "", "/assistant");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
  }
  await expect(input).toBeVisible();
}

/** Реплика в чат и ожидание итога (последняя реплика перестала «работать»). */
export async function ask(page: Page, text: string): Promise<void> {
  await openAssistant(page);
  const before = await page.locator("article.turn").count();
  await page.getByLabel("Сообщение помощнику").last().fill(text);
  await page.locator(".composer__send").last().click();
  const turn = page.locator("article.turn").nth(before);
  await expect(turn).toHaveAttribute("data-phase", "done", { timeout: 30_000 });
}

/** На телефоне продолжение длинного ответа открывается в нижнем листе. */
export async function expectReplyText(page: Page, info: TestInfo, value: string | RegExp) {
  const turn = page.locator("article.turn").last();
  const more = turn.locator("button.answer__more");
  if (isMobile(info) && await more.isVisible()) {
    await more.click();
    await expect(page.getByRole("dialog", { name: "Подробнее" })).toContainText(value);
    await page.keyboard.press("Escape");
  } else {
    await expect(turn).toContainText(value);
  }
}

/** Прочитать код в окне «телефон» и на 390 смахнуть уведомление, как это сделал бы человек. */
export async function readCode(page: Page, info: TestInfo): Promise<string> {
  const phone = page.getByRole("complementary", { name: "Телефон, демо" });
  const codeText = phone.locator(".phone__code");
  await expect(codeText).toBeVisible({ timeout: 15_000 });
  const code = ((await codeText.textContent()) ?? "").replace(/\D/g, "");
  if (isMobile(info)) await phone.getByRole("button", { name: /Телефон, демо/ }).click();
  return code;
}
