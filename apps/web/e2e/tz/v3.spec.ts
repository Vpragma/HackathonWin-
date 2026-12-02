import { expect, type Page, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Вид помощника, третий круг (записи человека 02.12 07:30 блок 3 и 07:40 А–В): ответ с «окном в приложение» для четырёх
// главных ответов — деньги, документы и статус, платёж, выписка; окно раскрывается в экран с полосой «← К разговору».
// Снимки 390 px — в work/screens/tz-app/v3/ (страница «было / стало» — compare.html там же).

const HERE = fileURLToPath(new URL(".", import.meta.url));
const SHOTS = path.resolve(HERE, "../../../../work/screens/tz-app/v3");
const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;
const KEY = { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" };

test.beforeEach(async ({ request }) => {
  expect((await request.post(`${BANK}/_service/reset`, { headers: KEY })).ok()).toBeTruthy();
});

async function shot(page: Page, name: string) {
  if (test.info().project.name !== "tz-390") return;
  mkdirSync(SHOTS, { recursive: true });
  await page.waitForTimeout(400); // окно уменьшает экран по ширине ответа: дождаться, пока встанет
  await page.screenshot({ path: path.join(SHOTS, name) });
}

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

/** Текста мельче 13 px в разговоре нет; ничего не выходит за экран. */
async function legible(page: Page, where: string) {
  const bad = await page.evaluate(() => {
    const out: string[] = [];
    const frame = document.querySelector(".tz-frame")?.getBoundingClientRect();
    for (const el of document.querySelectorAll<HTMLElement>(".tz-chat .tz-msg *")) {
      const r = el.getBoundingClientRect();
      if (!r.width || !el.childNodes.length || ![...el.childNodes].some((n) => n.nodeType === 3 && n.textContent?.trim())) continue;
      const size = parseFloat(getComputedStyle(el).fontSize);
      if (size < 13) out.push(`${size}px: ${el.textContent?.trim().slice(0, 30)}`);
      if (frame && (r.right > frame.right + 1 || r.left < frame.left - 1)) out.push(`шире экрана: ${el.className}`);
    }
    return out.slice(0, 6);
  });
  expect(bad, where).toEqual([]);
}

test("ответ текстом и «Перейти в …»: деньги, документы, платёж, выписка; раскрытие с «← К разговору»", async ({ page }) => {
  test.setTimeout(240_000);
  await login(page);
  await shot(page, "after-01-home.png");
  // знакомство при первом открытии: автотестам — только по ?intro=1
  await page.goto("/tz/assistant?intro=1");
  await expect(page.getByRole("dialog", { name: "Знакомство с помощником" })).toBeVisible();
  await shot(page, "after-00-intro.png");
  await page.getByRole("button", { name: "Пропустить" }).click();
  await expect(page.getByRole("dialog", { name: "Знакомство с помощником" })).toHaveCount(0);
  await shot(page, "after-02-assistant-empty.png");

  await say(page, "Сколько у меня денег?");
  await expect(lastBot(page).getByRole("button", { name: "Перейти к счетам" })).toBeVisible();
  await expect(lastBot(page)).toContainText("Всего");
  await expect(lastBot(page).locator(".tz-win")).toHaveCount(0); // мини-окна больше нет (запись 11:45, п. 5)
  await legible(page, "деньги");
  await shot(page, "after-03-money.png");

  await say(page, "Найди платежи Бете");
  await expect(lastBot(page).getByRole("button", { name: /Перейти в документы · \d+/ })).toBeVisible();
  await expect(lastBot(page)).toContainText("№ "); // номера документов — текстом
  await legible(page, "найденные");
  await shot(page, "after-04-found.png");
  // нажатие — экран «Документы» с тем же отбором и «← К разговору» в шапке
  await lastBot(page).getByRole("button", { name: /Перейти в документы/ }).click();
  await expect(page.locator(".tz-docs > .tz-found")).toContainText("Нашёл помощник");
  await expect(page.getByRole("button", { name: "К разговору" })).toBeVisible();
  await shot(page, "after-05-opened.png");
  await page.getByRole("button", { name: "К разговору" }).click();
  await expect(lastBot(page).getByRole("button", { name: /Перейти в документы/ })).toBeInViewport();

  await say(page, "Повтори последний платёж Бете");
  await expect(lastBot(page).getByRole("button", { name: /Открыть платёж № \d+/ })).toBeVisible();
  await expect(lastBot(page).getByRole("button", { name: "Подписать и отправить" })).toBeVisible();
  await legible(page, "черновик");
  await shot(page, "after-06-draft.png");

  await say(page, "Сколько я потратил с августа");
  await expect(lastBot(page).getByRole("button", { name: "Перейти в статистику" })).toBeVisible(); // траты — в статистику (запись 13:55)
  await shot(page, "after-07-statement.png");

  // управление банком (запись 07:40, Б): переход в раздел по адресу
  await say(page, "Скинь реквизиты счёта");
  await expect(lastBot(page).getByRole("button", { name: "Перейти к реквизитам счёта" })).toBeVisible();
  await shot(page, "after-09-requisites.png");
  await say(page, "Что ты сегодня сделал?");
  await expect(lastBot(page).getByRole("button", { name: "Перейти в журнал действий" })).toBeVisible();
  await shot(page, "after-10-actions.png");
  await lastBot(page).getByRole("button", { name: "Перейти в журнал действий" }).click();
  await expect(page.getByRole("heading", { name: "Журнал действий" })).toBeVisible();
  await page.getByRole("button", { name: "К разговору" }).click();

  await say(page, "как готовить пельмени");
  await expect(lastBot(page).locator(".tz-go")).toHaveCount(0);
  await expect(lastBot(page)).toContainText("Пельмени варить не научу");
  await shot(page, "after-08-offtopic.png");
  // нижнее меню симметрично (запись 09:40): два — помощник — два; «Ещё» — продукты и инфо; на 320 подписи целиком
  await page.getByRole("link", { name: "Ещё" }).click();
  await expect(page.getByRole("button", { name: "Как защищены данные" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Депозиты" })).toBeVisible();
  await shot(page, "after-12-more.png");
  await page.setViewportSize({ width: 320, height: 700 });
  await page.waitForTimeout(300);
  const nav = page.getByRole("navigation", { name: "Разделы" });
  await expect(nav.getByRole("link")).toHaveText(["Главная", "Документы", /Помощник/, "Создать", "Ещё"]);
  const cut = await nav.locator("a span").evaluateAll((els) => els.filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent));
  expect(cut, "подписи меню обрезаны на 320").toEqual([]);
  await shot(page, "after-13-nav-320.png");
  // на компьютере — приложение в рамке телефона по центру (под проектор)
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForTimeout(500);
  await shot(page, "after-11-desktop.png");
});
