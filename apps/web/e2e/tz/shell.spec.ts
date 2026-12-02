import { expect, type Page, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Оболочка банка из ТЗ (work/HUMAN.md, запись 01.12 13:25): «рабочее, без багов».
// Банк — имитация API организаторов на их данных; помощник здесь не нужен. Проверяется:
// каждая кнопка живая или открывает «В прототипе не подключено»; платёж от формы до подписи кодом;
// черновик; все десять клиентов; ошибка банка; ничего не шире экрана на 390 и 430.

const MAIN = "Васин";
const SHOTS = path.resolve(fileURLToPath(new URL(".", import.meta.url)), "../../../../work/screens/tz-app");
const SCREENS = ["/tz", "/tz/documents", "/tz/create", "/tz/products", "/tz/info", "/tz/profile", "/tz/actions", "/tz/accounts", "/tz/bank", "/tz/bank-day", "/tz/about"];
// «Проверка по ТЗ» и «Сбои банка» в этот список не входят: их кнопки нарочно ломают банк («долго» — 8 секунд на запрос,
// сбой держится 10 минут), общий обход «нажми всё» на них не кончается. Каждая их кнопка проверена в check.spec.ts.

// Банк один на весь прогон: перед каждой проверкой он возвращается к данным организаторов (служебная точка, по ключу).
const BANK = `http://127.0.0.1:${Number(process.env.HW_PORT_BASE ?? 8230) + 4}`;
test.beforeEach(async ({ request }) => {
  const res = await request.post(`${BANK}/_service/reset`, { headers: { "X-Service-Key": process.env.HW_BANK_SERVICE_KEY ?? "" } });
  expect(res.ok(), "банк из ТЗ сброшен к исходным данным").toBeTruthy();
});

async function login(page: Page, name = MAIN) {
  await page.addInitScript(() => {
    window.print = () => {
      document.body.dataset.printed = String(Date.now());
    };
  });
  await page.goto("/tz");
  await page.getByRole("button", { name: new RegExp(name) }).first().click();
  await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
}

async function session(page: Page): Promise<string> {
  return (await page.evaluate(() => sessionStorage.getItem("tz.session.v1"))) ?? "";
}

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

test("вход: десять клиентов из данных, прототип подписан", async ({ page }) => {
  await page.goto("/tz");
  await expect(page.getByText("Прототип для хакатона")).toBeVisible();
  await expect(page.locator(".tz-login__row")).toHaveCount(10);
  await noOverflow(page, "вход");
  mkdirSync(SHOTS, { recursive: true });
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "00-login.png") });
});

test("главная: счета, итог, реквизиты, выписка, настройка счетов", async ({ page }) => {
  await login(page);
  await expect(page.getByText("24 950,00")).toBeVisible();
  await expect(page.getByText("Новых: 0")).toBeVisible();
  await expect(page.locator(".tz-op").first()).toBeVisible();
  await noOverflow(page, "главная");
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "01-home.png") });
  // нижнее меню не закрывает последнюю строку
  await page.locator(".tz-scroll").evaluate((el) => el.scrollTo(0, el.scrollHeight));
  const last = await page.locator(".tz-op").last().boundingBox();
  const nav = await page.locator(".tz-nav").boundingBox();
  expect((last?.y ?? 0) + (last?.height ?? 0)).toBeLessThanOrEqual((nav?.y ?? 0) + 1);

  await page.getByRole("button", { name: "Реквизиты" }).click();
  await expect(page.getByRole("heading", { name: "Реквизиты счета" })).toBeVisible();
  await expect(page.getByText("791006979")).toBeVisible();
  await noOverflow(page, "реквизиты");
  await page.getByRole("button", { name: "Назад" }).click();
  await page.getByRole("button", { name: "Выписка", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Выписка по счету" })).toBeVisible();
  await expect(page.locator(".tz-op").first()).toBeVisible();
  await page.getByRole("button", { name: "Сегодня" }).click();
  await expect(page.getByText("По данным фильтрам операции не найдены")).toBeVisible();
  await page.getByRole("button", { name: "Сбросить фильтры" }).click();
  await expect(page.locator(".tz-op").first()).toBeVisible();
  await page.getByRole("button", { name: "Фильтры" }).click();
  await page.getByRole("button", { name: "Применить" }).click();
  await noOverflow(page, "выписка");
  await page.getByRole("button", { name: "Назад" }).click();

  // настройка счетов: итог первым — и на главной первая карточка «Всего доступно»
  await page.getByRole("button", { name: "Настройка счетов" }).click();
  await page.locator(".tz-switch").first().click();
  await page.getByRole("button", { name: "Сохранить" }).click();
  await expect(page.getByText("Всего доступно на счетах:")).toBeVisible();
  await expect(page.getByText("44 780,00")).toBeVisible();
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "02-home-total.png") });
});

test("мёртвых кнопок нет: каждая что-то делает или открывает «В прототипе не подключено»", async ({ page }) => {
  await login(page);
  const saved = await session(page);
  let downloads = 0;
  page.on("download", () => (downloads += 1));
  const dead: string[] = [];
  for (const route of SCREENS) {
    await page.goto(route);
    await expect(page.locator(".tz-frame")).toBeVisible();
    await page.waitForLoadState("networkidle");
    const total = await page.locator(".tz-frame button:visible, .tz-frame a:visible").count();
    expect(total, `${route}: на экране есть что нажать`).toBeGreaterThan(0);
    for (let i = 0; i < total; i += 1) {
      await page.evaluate((s) => sessionStorage.setItem("tz.session.v1", s), saved);
      await page.goto(route);
      await page.waitForLoadState("networkidle");
      const target = page.locator(".tz-frame button:visible, .tz-frame a:visible").nth(i);
      if (!(await target.count()) || (await target.isDisabled())) continue;
      // уже выбранная вкладка и текущий раздел меню по нажатию ничего менять и не должны
      if ((await target.getAttribute("aria-selected")) === "true" || (await target.getAttribute("aria-current")) === "page") continue;
      const label = ((await target.getAttribute("aria-label")) ?? (await target.innerText())).replace(/\s+/g, " ").slice(0, 60);
      const before = await page.evaluate(() => location.href + "|" + (document.querySelector(".tz-frame")?.innerHTML ?? "") + "|" + (document.body.dataset.printed ?? ""));
      const had = downloads;
      await target.scrollIntoViewIfNeeded();
      await target.click();
      await page.waitForTimeout(250);
      const after = await page.evaluate(() => location.href + "|" + (document.querySelector(".tz-frame")?.innerHTML ?? "") + "|" + (document.body.dataset.printed ?? ""));
      if (before === after && downloads === had) dead.push(`${route} → «${label}»`);
    }
  }
  expect(dead, "кнопки, после которых ничего не произошло").toEqual([]);
});

test("платёж: форма по шагам → создать, заполнить, код, подписать → документ в обработке", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Создать" }).click();
  await expect(page.getByRole("heading", { name: "Платежи" })).toBeVisible();
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "05-create.png") });
  await page.getByRole("button", { name: /^Внутри РБ/ }).first().click();
  await expect(page.getByRole("heading", { name: /Платежное поручение/ })).toBeVisible();
  // пустую форму дальше не пускает
  await page.getByRole("button", { name: "Продолжить" }).click();
  await expect(page.getByText("Выберите получателя из справочника")).toBeVisible();
  await page.getByRole("button", { name: "Выбрать: Счет получателя" }).click();
  await page.getByRole("button", { name: /ООО Бета/ }).click();
  await expect(page.getByText("200000102")).toBeVisible();
  await noOverflow(page, "форма, шаг 1");
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "06-form-payee.png") });
  await page.getByRole("button", { name: "Продолжить" }).click();
  await page.getByLabel("Сумма платежа").fill("-5");
  await page.getByRole("button", { name: "Продолжить" }).click();
  await expect(page.getByText("Сумма должна быть больше нуля")).toBeVisible();
  await page.getByLabel("Сумма платежа").fill("99999999");
  await page.getByRole("button", { name: "Продолжить" }).click();
  await expect(page.locator(".tz-field__error")).toContainText("не хватает");
  await page.getByLabel("Сумма платежа").fill("10,50");
  await page.getByRole("button", { name: "Продолжить" }).click();
  await page.getByLabel("Назначение платежа", { exact: true }).fill("Оплата по договору № 45 за услуги");
  await page.getByRole("button", { name: "Продолжить" }).click();
  await expect(page.getByText("Проверьте документ")).toBeVisible();
  await expect(page.getByText("10,50 BYN")).toBeVisible();
  await noOverflow(page, "форма, проверка");
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "07-form-check.png") });
  await page.getByRole("button", { name: "Подписать и отправить" }).click();
  const sms = page.getByLabel("Сообщение банка на учебный телефон");
  await expect(sms).toContainText("Код");
  const code = /Код (\d{6})/.exec(await sms.innerText())?.[1] ?? "";
  // неверный код — понятный отказ, документ не уходит
  await page.getByLabel("Код из сообщения банка").fill(code === "000000" ? "111111" : "000000");
  await page.getByRole("dialog").getByRole("button", { name: "Подписать и отправить" }).click();
  await expect(page.getByText(/Неверный код/)).toBeVisible();
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "08-sign.png") });
  await page.getByLabel("Код из сообщения банка").fill(code);
  await page.getByRole("dialog").getByRole("button", { name: "Подписать и отправить" }).click();
  await expect(page.getByText("Документ принят банком")).toBeVisible();
  await page.getByRole("button", { name: "К документу" }).click();
  await expect(page.getByRole("heading", { name: /Документ №/ })).toBeVisible();
  await expect(page.locator(".tz-doccard .tz-status--accepted, .tz-doccard .tz-status--executed")).toBeVisible();
  await expect(page.getByText("Оплата по договору № 45 за услуги")).toBeVisible();
});

test("черновик: выйти с сохранением → «Черновики» → удалить", async ({ page }) => {
  await login(page);
  await page.goto("/tz/create/payment");
  await page.getByRole("button", { name: "Выбрать: Счет получателя" }).click();
  await page.getByRole("button", { name: /ООО Альфа/ }).click();
  await page.getByRole("button", { name: "Закрыть" }).click();
  await expect(page.getByText("Сохранить документ как черновик?")).toBeVisible();
  await page.getByRole("button", { name: "Сохранить" }).click();
  await expect(page).toHaveURL(/tab=drafts&new=\d+/);
  await expect(page.locator(".tz-doc.is-new")).toBeVisible();
  await expect(page.getByRole("tab", { name: "Черновики" })).toBeInViewport();
  await expect(page.locator(".tz-doc")).toHaveCount(1);
  await expect(page.locator(".tz-doc .tz-status")).toHaveText("Черновик");
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "04-documents-drafts.png") });
  await page.locator(".tz-doc").click();
  await page.getByRole("button", { name: "Удалить черновик" }).click();
  await page.getByRole("button", { name: "Удалить", exact: true }).click();
  await expect(page.getByText("Документы не найдены")).toBeVisible();
});

test("документы: вкладки, избранное, карточка, ошибка банка и «Обновить»", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Документы" }).click();
  await expect(page.locator(".tz-doc").first()).toBeVisible();
  await noOverflow(page, "документы");
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "03-documents.png") });
  for (const tab of ["Исполненные", "На подпись", "Подписанные", "В обработке", "Отказанные", "Черновики", "Избранные", "Удаленные", "Все"]) {
    await page.getByRole("tab", { name: tab, exact: true }).click();
    await expect(page.locator(".tz-doc, .tz-empty").first()).toBeVisible();
  }
  await page.locator(".tz-doc").first().click();
  await expect(page.getByText("Назначение платежа")).toBeVisible();
  await noOverflow(page, "карточка документа");
  // банк отвечает 500 — свой экран с «Обновить», а не пустота
  await page.route("**/bank-tz/api/api/v1/clients/*/documents*", (r) => r.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ status: 500, error: "Internal Server Error", message: "Внутренняя ошибка сервиса", path: "" }) }));
  await page.goto("/tz/documents");
  await expect(page.getByText("Произошла ошибка при получении документов")).toBeVisible();
  // экран второго уровня при той же ошибке — тоже с «Обновить», а не вечная загрузка
  await page.goto("/tz/profile");
  await expect(page.getByText("Произошла ошибка при получении данных")).toBeVisible();
  await page.goto("/tz/documents");
  await expect(page.getByText("Произошла ошибка при получении документов")).toBeVisible();
  await page.unroute("**/bank-tz/api/api/v1/clients/*/documents*");
  await page.getByRole("button", { name: "Обновить" }).click();
  await expect(page.locator(".tz-doc").first()).toBeVisible();
});

test("все десять клиентов открываются: без счетов, без истории, с расхождениями", async ({ page }) => {
  await page.goto("/tz");
  await expect(page.locator(".tz-login__row")).toHaveCount(10);
  const names = await page.locator(".tz-login__row strong").allInnerTexts();
  expect(names).toHaveLength(10);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  for (let i = 0; i < names.length; i += 1) {
    await page.evaluate(() => sessionStorage.removeItem("tz.session.v1"));
    await page.goto("/tz");
    await page.locator(".tz-login__row").nth(i).click();
    await expect(page.getByRole("navigation", { name: "Разделы" })).toBeVisible();
    await expect(page.locator(".tz-acc").first()).toBeVisible();
    await noOverflow(page, `главная, клиент ${i + 1}`);
    for (const route of ["/tz/documents", "/tz/create/payment", "/tz/profile", "/tz/accounts"]) {
      await page.goto(route);
      await page.waitForLoadState("networkidle");
      await expect(page.locator(".tz-frame h1").first()).toBeVisible();
      await noOverflow(page, `${route}, клиент ${i + 1}`);
    }
  }
  expect(errors, "ошибки в консоли страницы").toEqual([]);
});

test("продукты и инфо: заглушка честная, профиль и журнал действий — живые", async ({ page }) => {
  await login(page);
  await page.getByRole("link", { name: "Продукты" }).click();
  await noOverflow(page, "продукты");
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "09-products.png") });
  await page.getByRole("button", { name: "Депозиты" }).click();
  await expect(page.getByRole("alertdialog")).toContainText("В прототипе не подключено");
  await page.getByRole("button", { name: "ОК" }).click();
  await page.getByRole("link", { name: "Инфо" }).click();
  await noOverflow(page, "инфо");
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "10-info.png") });
  await page.getByRole("button", { name: "Профиль организации" }).click();
  await expect(page.getByText("791006979")).toBeVisible();
  await page.getByRole("button", { name: "Назад" }).click();
  await page.getByRole("button", { name: "Журнал действий" }).click();
  await expect(page.locator(".tz-log").first()).toContainText("X-Request-ID");
  await noOverflow(page, "журнал действий");
  if (test.info().project.name === "tz-390") await page.screenshot({ path: path.join(SHOTS, "11-actions.png") });
  await page.getByRole("button", { name: "Назад" }).click();
  // чат: окно открывается; помощника в этой сборке может не быть — тогда об этом сказано, а не тишина
  await page.getByRole("button", { name: "Написать в чат" }).click();
  await expect(page.getByRole("region", { name: "Помощник" })).toBeVisible();
  await page.getByLabel("Сообщение помощнику").fill("Сколько у меня денег?");
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await expect(page.locator(".tz-msg--bot").last()).not.toHaveText("Думаю…");
  await page.getByRole("link", { name: "Инфо" }).click();
  // выход возвращает к выбору клиента
  await page.getByRole("button", { name: /Выйти/ }).click();
  await expect(page.locator(".tz-login__row")).toHaveCount(10);
});
