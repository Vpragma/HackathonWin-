import { expect, type Page, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// «Проверка по ТЗ» и «Сбои банка» в оболочке (work/HUMAN.md, запись 01.12 15:15, пункт 3): строки рубрики с фразой-кнопкой
// к каждой и переключатели «500 / пусто / долго» на каждый из семи запросов API — прямо на экране, без пульта и ключей.

const MAIN = "Васин";
const SHOTS = path.resolve(fileURLToPath(new URL(".", import.meta.url)), "../../../../work/screens/tz-app");
const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;

test.beforeEach(async ({ request }) => {
  const res = await request.post(`${BANK}/_service/reset`, { headers: { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" } });
  expect(res.ok(), "банк из ТЗ сброшен к исходным данным").toBeTruthy();
});

async function login(page: Page) {
  await page.goto("/tz");
  await page.getByRole("button", { name: new RegExp(MAIN) }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
}

async function openCheck(page: Page) {
  await page.getByRole("link", { name: "Инфо" }).click();
  await page.getByRole("button", { name: "Проверка по ТЗ" }).first().click();
  await expect(page.getByRole("heading", { name: "Проверка по ТЗ" })).toBeVisible();
}

const lastBot = (page: Page) => page.locator(".tz-msg--bot").last();
const answered = (page: Page) => expect(page.locator(".tz-msg--wait")).toHaveCount(0, { timeout: 30_000 });

async function noOverflow(page: Page, where: string) {
  const wide = await page.evaluate(() => {
    const frame = document.querySelector(".tz-frame");
    if (!frame) return ["нет .tz-frame"];
    const box = frame.getBoundingClientRect();
    return [...frame.querySelectorAll<HTMLElement>("*")]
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

test("проверка по ТЗ: 23 строки, фраза уходит помощнику; сбой 500 включается кнопкой, виден полосой и выключается", async ({ page }) => {
  await login(page);
  await openCheck(page);
  await expect(page.locator(".tz-checkrow")).toHaveCount(23);
  await noOverflow(page, "проверка по ТЗ");
  await shot(page, "22-check.png");

  await page.getByRole("button", { name: "«Сколько у меня денег?»" }).first().click();
  await expect(page.getByRole("region", { name: "Помощник" })).toBeVisible();
  await answered(page);
  await expect(lastBot(page)).toContainText("44 780,00");
  await page.getByRole("button", { name: "К проверке по ТЗ" }).click();

  // сбой 500 на поиске операций — кнопкой из строки рубрики
  await page.getByRole("button", { name: /Включить сбой и спросить: «Найди последний платёж Альфе»/ }).click();
  await answered(page);
  await expect(lastBot(page)).toContainText("Банк сейчас не отвечает");
  const strip = page.getByRole("region", { name: "Помощник" }).locator(".tz-faultstrip");
  await expect(strip).toContainText("документы (поиск операций) — 500");
  await noOverflow(page, "чат со сбоем");
  await shot(page, "23-check-fault.png");
  // «Почему ты так решил?» после сбоя: что не смог и почему
  await page.getByRole("region", { name: "Помощник" }).getByRole("button", { name: "Почему ты так решил?", exact: true }).click();
  await answered(page);
  const sheet = page.getByRole("dialog", { name: "Почему я так решил" });
  await expect(sheet).toContainText("Что получил из банка");
  await sheet.getByRole("button", { name: "Закрыть" }).click();
  await page.getByRole("button", { name: "К проверке по ТЗ" }).click();

  // полоса ведёт к переключателям; там сбой виден и выключается одной кнопкой
  await page.locator(".tz-page .tz-faultstrip").click();
  await expect(page.getByRole("heading", { name: "Сбои банка" })).toBeVisible();
  await expect(page.locator(".tz-fault")).toHaveCount(7);
  await expect(page.getByRole("tablist", { name: "Сбой: Документы (поиск операций)" }).getByRole("tab", { name: "500" })).toHaveAttribute("aria-selected", "true");
  await noOverflow(page, "сбои банка");
  await shot(page, "24-faults.png");
  await page.getByRole("button", { name: "Выключить все сбои" }).click();
  await expect(page.getByRole("tablist", { name: "Сбой: Документы (поиск операций)" }).getByRole("tab", { name: "Нет" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: "Назад" }).click();
  await page.getByRole("link", { name: "Главная" }).click();
  await expect(page.locator(".tz-faultstrip")).toHaveCount(0);
  await expect(page.locator(".tz-scroll").getByText("24 950,00").first()).toBeVisible();
});

test("сбои на экране: «пусто» и «500» видны в самом приложении, соседнему клиенту не мешают; строка другого клиента входит от его имени", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Инфо" }).click();
  await page.getByRole("button", { name: "Сбои банка" }).click();
  await page.getByRole("tablist", { name: "Сбой: Документы (поиск операций)" }).getByRole("tab", { name: "Пусто" }).click();
  await page.getByRole("button", { name: "Назад" }).click();
  await page.getByRole("link", { name: "Документы" }).click();
  await expect(page.locator(".tz-faultstrip")).toContainText("пусто");
  await page.reload();
  await expect(page.getByText("Документы не найдены")).toBeVisible();

  // строка рубрики для клиента без денег: приложение входит от его имени, сбой прежнего клиента его не касается
  await page.getByRole("link", { name: "Инфо" }).click();
  await page.getByRole("button", { name: "Проверка по ТЗ" }).first().click();
  await page.getByRole("button", { name: "«Повтори платёж Дзете»" }).click();
  await expect(page.getByRole("region", { name: "Помощник" })).toBeVisible();
  await answered(page);
  await expect(lastBot(page)).toContainText("не хватает 902,40");
  await expect(page.getByRole("region", { name: "Помощник" }).locator(".tz-faultstrip")).toHaveCount(0);
  await page.getByRole("button", { name: "К проверке по ТЗ" }).click();
  await expect(page.locator(".tz-faultstrip")).toHaveCount(0);
});

test("мёртвых кнопок нет: каждый переключатель сбоя и каждая кнопка-переход на «Проверке по ТЗ» работают", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Инфо" }).click();
  await page.getByRole("button", { name: "Сбои банка" }).click();
  const groups = page.locator(".tz-fault");
  await expect(groups).toHaveCount(7);
  // «долго» здесь не включаем: с ним сам экран приложения ждёт банк по восемь секунд — это показано в check «Банк отвечает долго»
  for (let i = 0; i < 7; i += 1) {
    const list = groups.nth(i).getByRole("tablist");
    // у трёх запросов записи (создание, заполнение, подпись) «пусто» не бывает
    for (const mode of i < 4 ? ["500", "Пусто"] : ["500"]) {
      await list.getByRole("tab", { name: mode }).click();
      await expect(list.getByRole("tab", { name: mode })).toHaveAttribute("aria-selected", "true");
    }
    await list.getByRole("tab", { name: "Нет" }).click();
    await expect(list.getByRole("tab", { name: "Нет" })).toHaveAttribute("aria-selected", "true");
  }
  await expect(page.getByRole("button", { name: "Выключить все сбои" })).toBeDisabled();
  await groups.nth(3).getByRole("tab", { name: "Долго" }).click();
  await expect(page.getByRole("button", { name: "Выключить все сбои" })).toBeEnabled();
  await page.getByRole("button", { name: "Выключить все сбои" }).click();
  await expect(groups.nth(3).getByRole("tab", { name: "Нет" })).toHaveAttribute("aria-selected", "true");

  // кнопки-переходы «Проверки по ТЗ»
  for (const [button, heading] of [["Открыть журнал", "Журнал действий"], ["Открыть переключатели", "Сбои банка"], ["Открыть документы", "Статусы документов"]] as const) {
    await page.goto("/tz/check");
    await page.getByRole("button", { name: button }).click();
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
  }
  // каждая кнопка-фраза открывает окно помощника с этой фразой (сами ответы проверены выше и в assistant.spec.ts)
  await page.goto("/tz/check");
  const phrases = page.locator(".tz-checkrow .tz-chip");
  await expect(phrases).toHaveCount(20);
  await phrases.nth(1).click();
  await expect(page.getByRole("region", { name: "Помощник" })).toBeVisible();
  await expect(page.locator(".tz-msg--me").last()).toHaveText("переведи денег");
});

