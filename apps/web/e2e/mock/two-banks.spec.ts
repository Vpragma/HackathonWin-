import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { clipped, eachWindow, lowContrast } from "../lib/legible";

// Экран «Два банка — один помощник» (docs/21, часть 2, п. 4) на заглушке API: одна фраза — два ответа, два документа и
// запросы в двух форматах; таблица отличий; строка итога. Подписи нет, пропуска — только в памяти страницы.
const dir = fileURLToPath(new URL("../../../../work/screens/v5/d1/", import.meta.url));
const RENT = "Заплати 800 за аренду";

const isMobile = (info: TestInfo) => info.project.name.includes("mobile");
const theme = (info: TestInfo) => (info.project.name.endsWith("light") ? "light" : "dark");
const side = (page: Page, name: string) => page.getByRole("region", { name, exact: true });

async function open(page: Page, base: string, info: TestInfo): Promise<void> {
  await page.clock.install({ time: new Date("2026-11-25T10:00:00+03:00") });
  await page.goto(`${base}/two-banks?theme=${theme(info)}`);
  await expect(page.getByRole("heading", { level: 1, name: "Два банка — один помощник" })).toBeVisible();
}

async function ask(page: Page, phrase: string): Promise<void> {
  await page.getByRole("button", { name: phrase, exact: true }).click();
  await expect(page.getByRole("button", { name: "Показать" })).toBeEnabled({ timeout: 20_000 });
  await expect(page.locator('.tb-side[aria-busy="true"]')).toHaveCount(0);
}

async function snap(page: Page, info: TestInfo, name: string): Promise<void> {
  mkdirSync(dir, { recursive: true });
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(dir, `two-banks-${name}-${isMobile(info) ? 390 : 1440}-${theme(info)}.png`) });
}

test("«Два банка»: каждая надпись читается, ничего не обрезано и не перекрыто", async ({ page, baseURL }, info) => {
  test.setTimeout(240_000);
  await open(page, baseURL!, info);
  const found: string[] = [];
  const look = async (name: string) => {
    await snap(page, info, name);
    for (const x of [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))]) found.push(`${name}: ${x}`);
  };
  await look("start");
  await ask(page, "Сколько денег на счёте");
  await look("balance");
  await ask(page, RENT);
  await look("rent");
  await ask(page, "Положи 1 000 на депозит");
  await look("missing");
  await ask(page, "Заплати 4 000 за аренду");
  await look("limit");
  await page.getByRole("tab", { name: "Отличия" }).click();
  await expect(page.getByRole("row", { name: /^Депозиты/ })).toBeVisible();
  await look("diff");
  expect(found, found.join("\n")).toEqual([]);
});

test("«Два банка»: одна фраза — два документа, два формата запросов; выбор обмена общий", async ({ page, baseURL }, info) => {
  await open(page, baseURL!, info);
  await ask(page, RENT);
  const a = side(page, "Банк Вежа");
  const b = side(page, "Банк Брама");
  await expect(a.getByRole("article", { name: "Платёжное поручение № 58" })).toContainText("800,00 BYN, без комиссии");
  const doc = b.getByRole("article", { name: "Платёжная инструкция № 26110047" });
  await expect(doc).toContainText("800,00 + комиссия 0,30 = 800,30 BYN");
  await expect(doc).toContainText("Код назначения 2305 Аренда");
  await expect(a.locator(".tb-json").first()).toContainText('"amount": "800.00"');
  await expect(b.locator(".tb-json").first()).toContainText('"sum": {"units": 80000, "scale": 2}');
  await expect(b.locator(".tb-json").last()).toContainText('"state": "DOC_NEW"');
  await b.getByRole("button", { name: /\/open-api\/v2\/ledgers/ }).click();
  await expect(a.getByRole("button", { name: /\/v1\/accounts/ })).toHaveAttribute("aria-pressed", "true");
  await expect(a.locator(".tb-json").last()).toContainText('"available": "3870.40"');
  await expect(b.locator(".tb-json").last()).toContainText('"freeRest": {"units": 941230, "scale": 2}');
});

test("«Два банка»: подписать нельзя, пропусков в хранилищах нет, вход во вкладке не появляется", async ({ page, baseURL }, info) => {
  await open(page, baseURL!, info);
  await ask(page, RENT);
  await expect(page.getByRole("button", { name: /подписать/i })).toHaveCount(0);
  await expect(page.getByLabel(/код из sms/i)).toHaveCount(0);
  await expect(page.getByRole("complementary", { name: /Телефон/ })).toHaveCount(0);
  const stored = await page.evaluate(() => JSON.stringify([{ ...sessionStorage }, { ...localStorage }]));
  expect(stored).not.toMatch(/mock-(access|sign|phone)|hw\.session/);
  await page.goto(`${baseURL}/`);
  await expect(page).toHaveURL(/\/login/);
});

test("«Два банка»: чего в банке нет — честно и без документа; предел банка — с числами", async ({ page, baseURL }, info) => {
  await open(page, baseURL!, info);
  await ask(page, "Положи 1 000 на депозит");
  const b = side(page, "Банк Брама");
  await expect(b).toContainText("В Банке Брама депозитов нет");
  await expect(b.getByRole("article")).toHaveCount(0);
  await ask(page, "Заплати 4 000 за аренду");
  await expect(b).toContainText("Лимит — 3 000,00 BYN");
  await expect(b.getByRole("article")).toHaveCount(0);
});

test("«Два банка»: таблица отличий и строка итога", async ({ page, baseURL }, info) => {
  await open(page, baseURL!, info);
  await page.getByRole("tab", { name: "Отличия" }).click();
  for (const [what, a, b] of [
    ["Депозиты", "есть", "нет"],
    ["Овердрафт к счёту", "нет", "есть"],
    ["Платёж в другой банк", "1,20 BYN", "0,2 % от суммы, от 0,90 до 15,00 BYN"],
    ["Один платёж", "20 000,00 BYN", "3 000,00 BYN"],
    ["Код назначения платежа", "не нужен", "обязателен, значений: 5"],
    ["Платёж получателю", "Платёжное поручение", "Платёжная инструкция"],
  ]) {
    const row = page.getByRole("row", { name: new RegExp(`^${what}`) });
    await expect(row.getByRole("cell")).toHaveText([a, b]);
  }
  await expect(page.locator(".tb-total")).toContainText("Переходник для Банка Брама — 412 строк в 3 файлах; ядро помощника для него изменено на 0 строк.");
});

test("«Два банка» на 1440×900 — без прокрутки, на телефоне — банки друг под другом", async ({ page, baseURL }, info) => {
  await open(page, baseURL!, info);
  await ask(page, RENT);
  const box = async (name: string) => (await side(page, name).boundingBox())!;
  const [a, b] = [await box("Банк Вежа"), await box("Банк Брама")];
  if (isMobile(info)) {
    expect(b.y).toBeGreaterThan(a.y + a.height - 1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    return;
  }
  expect(Math.abs(a.y - b.y)).toBeLessThan(2);
  expect(Math.abs(a.width - b.width)).toBeLessThan(2);
  const tall = () =>
    page.evaluate(() => [document.scrollingElement!, ...Array.from(document.querySelectorAll(".tb-side, .tb-panel"))].map((el) => el.scrollHeight - el.clientHeight).filter((x) => x > 1));
  expect(await tall()).toEqual([]);
  await page.getByRole("tab", { name: "Отличия" }).click();
  await expect(page.getByRole("row", { name: /^Депозиты/ })).toBeVisible();
  expect(await tall()).toEqual([]);
});

test("ссылка на экран — в служебном меню клиента и в пульте банка", async ({ page, baseURL }, info) => {
  await page.goto(`${baseURL}/login?theme=${theme(info)}`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.getByRole("button", { name: "Меню профиля" }).filter({ visible: true }).first().click();
  await page.getByRole("menuitem", { name: "Два банка — один помощник" }).click();
  await expect(page).toHaveURL(/\/two-banks$/);
  await page.goto(`${baseURL}/login`);
  await page.evaluate(() => sessionStorage.setItem("hw.staff.v1", "staff_mock_st_admin"));
  await page.goto(`${baseURL}/admin/stand?theme=${theme(info)}`);
  const link = page.getByRole("link", { name: "Открыть" });
  await expect(link).toHaveAttribute("href", "/two-banks");
});
