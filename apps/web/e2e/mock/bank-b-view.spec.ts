import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { clipped, eachWindow, lowContrast } from "../lib/legible";

// Страницы второго банка (docs/21, часть 2, п. 3) на заглушке API: свои разделы из возможностей банка, медная карточка
// счёта, движение по дням. Контраст каждой надписи и «ничего не обрезано» — в обеих темах, на 390 и 1440.
const dir = fileURLToPath(new URL("../../../../work/screens/v5/d1/", import.meta.url));

const NOW = new Date("2026-11-25T10:00:00+03:00");
const SECTIONS = ["Счёт", "Инструкции", "Движение по счёту", "Отчёты", "Карты и пакеты", "Овердрафт"];
const PAGES: { name: string; url: string; title: string }[] = [
  { name: "account", url: "/bank", title: "Счёт" },
  { name: "orders", url: "/documents", title: "Инструкции" },
  { name: "movements", url: "/statement", title: "Движение по счёту" },
  { name: "reports", url: "/analytics", title: "Отчёты" },
  { name: "cards", url: "/products", title: "Карты и пакеты" },
  { name: "overdraft", url: "/overdraft", title: "Овердрафт" },
];

const isMobile = (info: TestInfo) => info.project.name.includes("mobile");
const theme = (info: TestInfo) => (info.project.name.endsWith("light") ? "light" : "dark");

async function snap(page: Page, info: TestInfo, name: string): Promise<void> {
  mkdirSync(dir, { recursive: true });
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(dir, `bank-b-${name}-${isMobile(info) ? 390 : 1440}-${theme(info)}.png`) });
}

async function enter(page: Page, base: string, info: TestInfo): Promise<void> {
  await page.clock.install({ time: NOW });
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("hw.bank.v1")) sessionStorage.setItem("hw.bank.v1", "b");
  });
  await page.goto(`${base}/login?theme=${theme(info)}`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.waitForURL(/\/$/);
  await expect(page.getByRole("button", { name: "Меню профиля" })).toBeVisible();
}

async function go(page: Page, to: string): Promise<void> {
  await page.evaluate((url) => {
    window.history.pushState({}, "", url);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, to);
  await page.waitForTimeout(600);
}

/** Список банков виден целиком (его не режет колонка и край экрана), названия банков — по одной линии. */
async function switchMenu(page: Page): Promise<string[]> {
  return page.locator(".bank-switch__menu").evaluate((menu) => {
    const r = menu.getBoundingClientRect();
    const edges: [string, number, number][] = [
      ["слева", r.left + 2, r.top + r.height / 2],
      ["справа", r.right - 2, r.top + r.height / 2],
      ["сверху", r.left + r.width / 2, r.top + 2],
      ["снизу", r.left + r.width / 2, r.bottom - 2],
    ];
    const out = edges.filter(([, x, y]) => !menu.contains(document.elementFromPoint(x, y))).map(([side]) => `список обрезан ${side}`);
    const names = Array.from(menu.querySelectorAll(".bank-switch__item > :nth-child(2)")).map((el) => Math.round(el.getBoundingClientRect().left));
    if (new Set(names).size !== 1) out.push(`названия банков не в линию: ${names.join(", ")}`);
    return out;
  });
}

test("второй банк: каждая надпись на каждой странице читается, ничего не обрезано и не перекрыто", async ({ page, baseURL }, info) => {
  test.setTimeout(300_000);
  await enter(page, baseURL!, info);
  const found: string[] = [];
  for (const p of PAGES) {
    await go(page, p.url);
    await expect(page.getByRole("heading", { level: 1, name: p.title, exact: true })).toBeVisible();
    await snap(page, info, p.name);
    // документ не выше окна: прокручивается только раздел внутри оболочки
    const tall = await page.evaluate(() => document.scrollingElement!.scrollHeight - window.innerHeight);
    if (tall > 1) found.push(`${p.name}: документ выше окна на ${tall} px`);
    for (const x of [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))]) found.push(`${p.name}: ${x}`);
  }
  await go(page, "/assistant");
  await page.getByLabel("Сообщение помощнику").last().fill("Заплати 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).last().click();
  await page.locator(".sign-card").last().waitFor({ timeout: 15_000 });
  await page.waitForTimeout(900);
  for (const x of [...(await eachWindow(page, lowContrast)), ...(await eachWindow(page, clipped))]) found.push(`карточка подписи: ${x}`);
  await go(page, "/bank");
  await page.locator(".bank-switch__button").filter({ visible: true }).first().click();
  // открытый список накрывает разделы под собой — так и задумано; проверяется, что сам он виден целиком
  for (const x of [...(await lowContrast(page)), ...(await switchMenu(page))]) found.push(`выбор банка: ${x}`);
  expect(found, found.join("\n")).toEqual([]);
});

test("второй банк на самом узком телефоне (320): страницы не шире экрана", async ({ page, baseURL }, info) => {
  test.skip(!isMobile(info), "ширина телефона");
  await page.setViewportSize({ width: 320, height: 640 });
  await enter(page, baseURL!, info);
  const found: string[] = [];
  for (const p of PAGES) {
    await go(page, p.url);
    await expect(page.getByRole("heading", { level: 1, name: p.title, exact: true })).toBeVisible();
    for (const x of await eachWindow(page, clipped)) found.push(`${p.name}: ${x}`);
  }
  expect(found, found.join("\n")).toEqual([]);
});

test("второй банк: разделы — из его возможностей, под своими именами", async ({ page, baseURL }, info) => {
  await enter(page, baseURL!, info);
  if (isMobile(info)) {
    await go(page, "/bank");
    const list = page.getByRole("navigation", { name: "Банк" });
    await expect(list.getByRole("link")).toHaveText(SECTIONS.slice(1));
  } else {
    await expect(page.getByRole("navigation", { name: "Разделы банка" }).getByRole("link")).toHaveText(SECTIONS);
  }
  await go(page, "/products");
  await expect(page.getByRole("heading", { level: 1, name: "Карты и пакеты" })).toBeVisible();
  for (const absent of ["Депозит", "Кредит", "Валюта"]) await expect(page.getByText(absent, { exact: true })).toHaveCount(0);
  await expect(page.getByRole("tab")).toHaveCount(0);
  for (const plan of ["Калитка", "Ворота", "Крепость"]) await expect(page.getByText(plan, { exact: true }).first()).toBeVisible();
  await expect(page.locator('.bb-plan[data-current="true"]')).toContainText("Ворота");
  for (const card of ["Тропинка", "Прилавок", "Вывеска", "Кошель"]) await expect(page.locator(".bb-catalog__name", { hasText: card })).toBeVisible();
});

test("второй банк: карточка счёта — остаток, полоса овердрафта и крупно «Доступно»", async ({ page, baseURL }, info) => {
  await enter(page, baseURL!, info);
  // на телефоне строка делит ширину с тратами: коротко, чтобы не заходить на соседа
  await expect(page.getByText(isMobile(info) ? "С овердрафтом" : "Доступно с овердрафтом", { exact: true }).first()).toBeVisible();
  await go(page, "/bank");
  const card = page.getByRole("region", { name: "Текущий счёт BYN" });
  await expect(card.getByLabel("9 412,30 BYN")).toBeVisible();
  await expect(card).toContainText("Остаток6 412,30 BYN");
  await expect(card).toContainText("Овердрафт: использовано 0,00 из 3 000,00 BYN");
  const big = await card.locator(".bb-account__main dd").evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
  const rest = await card.locator(".bb-account__rest dd").evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
  expect(big).toBeGreaterThan(rest * 1.5);
});

test("второй банк: что ждёт подписи, видно на странице счёта — один раз", async ({ page, baseURL }, info) => {
  await enter(page, baseURL!, info);
  await go(page, "/bank");
  // в колонке слева «Ждут подписи» — пункт меню; на самой странице счёта блок один
  const waits = page.getByRole("main").getByRole("region", { name: /^Ждут подписи/ });
  await expect(waits).toHaveCount(1);
  await expect(waits).toContainText("ООО «БинтСнаб»");
  await expect(waits).toContainText("187,30 BYN");
});

test("второй банк: движение по дням, у каждого дня итог из его строк", async ({ page, baseURL }, info) => {
  await enter(page, baseURL!, info);
  await go(page, "/statement");
  const days = page.locator(".bb-day");
  await expect(days.first()).toContainText("+256,12 BYN");
  // итог дня = сумма показанных строк этого дня, до копейки
  const wrong = await days.evaluateAll((list) =>
    list.flatMap((day) => {
      const kop = (text: string) => Number(text.replace(/[^\d+−-]/g, "").replace("−", "-"));
      const rows = Array.from(day.querySelectorAll(".bb-move__sum")).reduce((sum, el) => sum + kop(el.textContent ?? ""), 0);
      const total = kop((day.querySelector(".bb-day__total")?.lastChild?.textContent ?? "").replace("BYN", ""));
      return rows === total ? [] : [`${day.textContent}: ${rows} ≠ ${total}`];
    }),
  );
  expect(wrong).toEqual([]);
  await expect(page.locator(".bb-strip")).toContainText("На конец6 412,30 BYN");
  await page.getByLabel("Слово для поиска").or(page.locator(".bb-search__input")).first().fill("Гурко");
  await page.keyboard.press("Enter");
  await expect(days).toHaveCount(1);
  await expect(days.first()).toContainText("ИП Гурко Павел Андреевич");
});

test("второй банк: овердрафт — лимит, ставка, срок; просьба изменить лимит уходит помощнику", async ({ page, baseURL }, info) => {
  await enter(page, baseURL!, info);
  await go(page, "/overdraft");
  const terms = page.getByRole("region", { name: "Условия овердрафта" });
  await expect(terms).toContainText("Наибольший лимит8 000,00 BYN");
  await expect(terms).toContainText("13,9 % годовых");
  await expect(terms).toContainText("долга нет");
  await page.getByRole("button", { name: "Изменить лимит" }).click();
  await expect(page.getByLabel("Сообщение помощнику").last()).toHaveValue(/^Подними овердрафт до /);
});

test("второй банк: документ называет банк, код назначения виден в карточке подписи", async ({ page, baseURL }, info) => {
  await enter(page, baseURL!, info);
  await go(page, "/documents");
  await expect(page.getByText("Платёжная инструкция № 26110046")).toBeVisible();
  await expect(page.getByText("Инструкция в бюджет № 26110041")).toBeVisible();
  await expect(page.getByText(/Платёжное поручение/)).toHaveCount(0);
  await go(page, "/assistant");
  await page.getByLabel("Сообщение помощнику").last().fill("Заплати 800 за аренду");
  await page.getByRole("button", { name: "Отправить", exact: true }).last().click();
  const card = page.getByRole("region", { name: /Платёжная инструкция № 26110047/ });
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card.locator('[data-key="purpose_code"]')).toBeVisible();
  await expect(card.locator('[data-key="purpose_code"]')).toContainText("2305 Аренда");
  await card.locator('[data-key="purpose_code"]').scrollIntoViewIfNeeded();
  await snap(page, info, "sign-card");
});

test("второй банк: новый лимит овердрафта — в карточке видно, сколько станет и сколько было", async ({ page, baseURL }, info) => {
  await enter(page, baseURL!, info);
  await go(page, "/assistant");
  await page.getByLabel("Сообщение помощнику").last().fill("Подними овердрафт до 5 000");
  await page.getByRole("button", { name: "Отправить", exact: true }).last().click();
  const card = page.getByRole("region", { name: /Обращение в банк № 26110047/ });
  await expect(card).toContainText("5 000,00 BYN вместо 3 000,00 BYN", { timeout: 15_000 });
});

test("второй банк: второй предприниматель — свой счёт, без овердрафта и чужих документов", async ({ page, baseURL }, info) => {
  await page.clock.install({ time: NOW });
  await page.addInitScript(() => sessionStorage.setItem("hw.bank.v1", "b"));
  await page.goto(`${baseURL}/login?theme=${theme(info)}`);
  await page.getByRole("button", { name: "Войти как другой демо-ИП" }).click();
  await page.waitForURL(/\/$/);
  await go(page, "/bank");
  const card = page.getByRole("region", { name: "Текущий счёт BYN" });
  await expect(card).toContainText("1 874,20");
  await expect(card).not.toContainText("Овердрафт");
  await expect(page.getByText("ИП Гурко Павел Андреевич")).toHaveCount(0);
});

test("первый банк прежний: свои разделы, овердрафта в меню нет, прямая ссылка на него ведёт на обзор", async ({ page, baseURL }, info) => {
  await page.goto(`${baseURL}/login?theme=${theme(info)}`);
  await page.getByRole("button", { name: "Войти как демо-ИП" }).click();
  await page.waitForURL(/\/$/);
  await go(page, "/overdraft");
  await expect(page).toHaveURL(/\/bank$/);
  if (!isMobile(info)) await expect(page.getByRole("navigation", { name: "Разделы банка" }).getByRole("link")).toHaveText(["Обзор", "Платежи и документы", "Операции", "Аналитика", "Продукты"]);
  await expect(page.locator(".bb-account")).toHaveCount(0);
  await go(page, "/documents");
  await expect(page.getByText("Инструкции", { exact: true })).toHaveCount(0);
});

test("длинное имя получателя на главной — целиком: без многоточия, в крае бумаг и в колонке", async ({ page, baseURL }, info) => {
  await enter(page, baseURL!, info);
  const names = page.locator(isMobile(info) ? ".p7-edge .p7-row__n" : ".p7-edge .p7-row__n, .p7-paperlink b").filter({ visible: true });
  await expect(names.filter({ hasText: "Гурко Денис Викторович" }).first()).toBeVisible();
  for (const el of await names.all()) {
    const cut = await el.evaluate((n) => [n.scrollWidth - n.clientWidth, n.scrollHeight - n.clientHeight, getComputedStyle(n).textOverflow]);
    expect(cut[0]).toBeLessThanOrEqual(1);
    expect(cut[1]).toBeLessThanOrEqual(2);
    expect(cut[2]).not.toBe("ellipsis");
  }
});

test("главная на телефоне: край бумаг с длинным именем и строки на столе — целиком над полем, на любой высоте", async ({ page, baseURL }, info) => {
  test.skip(!isMobile(info), "телефон");
  await enter(page, baseURL!, info);
  for (const [width, height] of [[390, 844], [360, 740], [390, 664], [430, 932]] as const) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(400);
    const field = (await page.locator(".composer__box").last().boundingBox())!;
    for (const [name, part] of [["кнопка", page.locator(".ph__go")], ["край бумаг", page.locator(".p7-edge")], ["остаток", page.locator(".ph__rows a[href='/bank']")], ["траты", page.locator(".ph__rows [data-row='spend'] .ph__row")]] as const) {
      const r = (await part.boundingBox())!;
      expect(r.y + r.height, `${width}×${height}: ${name} над полем`).toBeLessThanOrEqual(field.y + 1);
      expect(r.x + r.width, `${width}×${height}: ${name} в окне`).toBeLessThanOrEqual(width);
    }
    // счёт по фото: строкой, где ей есть место (390 и шире, не низкое окно)
    if (width >= 375 && height > 700) {
      const photo = (await page.locator(".ph__rows label").boundingBox())!;
      expect(photo.x + photo.width).toBeLessThanOrEqual(width);
      expect(photo.y + photo.height).toBeLessThanOrEqual(field.y + 1);
    }
  }
});
