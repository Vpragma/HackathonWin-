import { expect, type Page, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Оболочка на своём наборе данных (work/tz/data-v2; work/HUMAN.md, запись 01.12 15:15, пункты 4 и 5): поступления,
// документы в разных статусах, прогноз по ежемесячным платежам, «где мой платёж?», выгрузка в ISO 20022.
// Остальные проверки оболочки идут на наборе организаторов: здесь банк на время проверки читает свой набор.

const SHOTS = path.resolve(fileURLToPath(new URL(".", import.meta.url)), "../../../../work/screens/tz-app");
const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;
const KEY = { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" };

test.beforeEach(async ({ request }) => {
  const res = await request.post(`${BANK}/_service/reset`, { headers: KEY, data: { set: "own" } });
  expect(res.ok(), "банк из ТЗ читает свой набор данных").toBeTruthy();
});
test.afterEach(async ({ request }) => {
  await request.post(`${BANK}/_service/reset`, { headers: KEY }); // обратно — набор, с которым банк запущен
});

async function login(page: Page) {
  await page.goto("/tz");
  await page.getByRole("button", { name: /Васин/ }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
}

async function say(page: Page, text: string) {
  await page.getByLabel("Сообщение помощнику").fill(text);
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });
}

const lastBot = (page: Page) => page.locator(".tz-msg--bot").last();

async function noOverflow(page: Page, where: string) {
  const wide = await page.evaluate(() => {
    const frame = document.querySelector(".tz-frame");
    if (!frame) return ["нет .tz-frame"];
    const box = frame.getBoundingClientRect();
    const scrollers = [".tz-track", ".tz-ribbon", ".tz-chips--scroll", ".tz-ask__hints"];
    return [...frame.querySelectorAll<HTMLElement>("*")]
      .filter((el) => !scrollers.some((s) => el.closest(s)))
      .filter((el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && (r.right > box.right + 1 || r.left < box.left - 1);
      })
      .slice(0, 5)
      .map((el) => `${el.tagName}.${el.className}`);
  });
  expect(wide, `${where}: что-то шире экрана`).toEqual([]);
}

async function shot(page: Page, name: string) {
  if (test.info().project.name !== "tz-390") return;
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, name) });
}

test("свой набор: остатки с копейками, поступления на главной и в выписке", async ({ page }) => {
  await login(page);
  await expect(page.getByText("24 950,35").first()).toBeVisible();
  await page.getByRole("tab", { name: "Поступления" }).click();
  const incomes = page.locator(".tz-op--in");
  await expect(incomes.first()).toContainText("ООО Тау");
  await expect(incomes.first()).toContainText("02.12.2026");
  await expect(incomes.first()).toContainText("+1 250,00 BYN");
  await expect(page.locator(".tz-oplist .tz-op:not(.tz-op--in)")).toHaveCount(0);
  await noOverflow(page, "поступления на главной");
  await page.locator(".tz-scroll").evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await shot(page, "25-own-incomes.png");
  await page.getByRole("tab", { name: "Списания" }).click();
  await expect(page.locator(".tz-op--in")).toHaveCount(0);
  await expect(page.locator(".tz-op").first()).toBeVisible();
  await page.locator(".tz-scroll").evaluate((el) => el.scrollTo(0, 0));
  await page.getByRole("button", { name: "Выписка", exact: true }).click();
  await expect(page.locator(".tz-total")).toContainText("Поступлений: 4 на 20 800,00 BYN");
  await noOverflow(page, "выписка с поступлениями");
});

test("свой набор: документы во всех статусах — черновик, на подписи, приостановлен, отклонён с кодом причины; ISO 20022", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Документы" }).click();
  await page.getByRole("tab", { name: "Отказанные" }).click();
  await expect(page.locator(".tz-doc")).toHaveCount(2);
  await page.locator(".tz-doc", { hasText: "ООО Ипсилон" }).click();
  await expect(page.locator(".tz-doccard")).toContainText("Код причины AC04: счёт получателя закрыт");
  await expect(page.locator(".tz-doccard")).toContainText("деньги не двигались");
  await noOverflow(page, "отклонённый документ");
  await shot(page, "26-own-rejected.png");
  await page.getByRole("button", { name: "Назад" }).click();
  await page.getByRole("tab", { name: "В обработке" }).click();
  await page.locator(".tz-doc").first().click();
  await expect(page.locator(".tz-doccard")).toContainText("Приостановлен банком: проверка операции");
  await page.getByRole("button", { name: "Назад" }).click();
  await page.getByRole("tab", { name: "Черновики" }).click();
  await expect(page.locator(".tz-doc")).toHaveCount(1);
  await page.getByRole("tab", { name: "На подпись" }).click();
  await expect(page.locator(".tz-doc")).toHaveCount(1);
  // поступления — не документы клиента: во «Всех» их нет
  await page.getByRole("tab", { name: "Все", exact: true }).click();
  await expect(page.locator(".tz-doc", { hasText: "Васин" })).toHaveCount(0);

  // исполненный платёж — сообщением ISO 20022
  await page.getByRole("tab", { name: "Исполненные" }).click();
  await page.locator(".tz-doc", { hasText: "ООО Альфа" }).first().click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Скачать в ISO 20022" }).click();
  expect((await download).suggestedFilename()).toMatch(/^pain001-\d+\.xml$/);
  await expect(page.getByRole("status")).toContainText("pain.001");
});

test("свой набор: прогноз по ежемесячным платежам и «где мой платёж?»", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Помощник" }).click();
  await say(page, "Хватит ли денег до конца месяца?");
  await expect(lastBot(page)).toContainText("ежемесячные платежи до конца декабря — 1 995,00 BYN");
  await lastBot(page).getByRole("button", { name: /^Развернуть/ }).click();
  const scheduled = lastBot(page).getByRole("list", { name: "Платежи" }).first();
  const rent = scheduled.getByRole("listitem").filter({ hasText: "ООО Лямбда" });
  await expect(rent.locator("small")).toHaveText("05.12");
  await expect(rent.locator("strong")).toHaveText("1 450,00 BYN");
  await expect(lastBot(page)).toContainText("Поступления за 01.09.2026–30.11.2026: 6 на 28 901,25 BYN");
  await noOverflow(page, "прогноз");
  await shot(page, "27-own-forecast.png");
  await say(page, "Где мой платёж Ипсилону?");
  await expect(lastBot(page)).toContainText("Приостановлен банком");
  await expect(lastBot(page)).toContainText("Код причины AC04");
  await expect(lastBot(page).getByRole("button", { name: "Перейти в документы · 2" })).toBeVisible();
  await noOverflow(page, "где мой платёж");
  await shot(page, "28-own-track.png");
});
