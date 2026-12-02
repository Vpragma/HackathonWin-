import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { ask, expectReplyText, isMobile, login, openAssistant, openBank, readCode, resetBank, snap } from "./bank";

// «Деньги под контролем» (docs/10) на настоящих банке А и помощнике: восемь фраз показа в чате и четыре экрана.
// Снимки — в work/screens/solo/money. Проверяется то, что обещано жюри: график совпадает с таблицей, столбец
// раскрывается до операций, файл выписки скачивается и его итог совпадает с экраном.
const FOLDER = "solo/money";

test.beforeEach(async ({ request }) => {
  await resetBank(request);
  previousCode = "";
});

const last = (page: Page) => page.locator("article.turn").last();

/** Снимок ответа с его начала: длинный ответ (график, карточки) иначе виден только хвостом. */
async function shot(page: Page, info: Parameters<typeof snap>[1], name: string) {
  await last(page).locator(".turn__reply").evaluate((el) => {
    const feed = el.closest(".assistant__scroll");
    if (feed) feed.scrollTo({ top: el.getBoundingClientRect().top - feed.getBoundingClientRect().top + feed.scrollTop - 72 });
  });
  await page.waitForTimeout(350);
  await snap(page, info, name, FOLDER);
}

/** Подпись кодом из «телефона». Второй документ в том же тесте ждёт своего кода, а не берёт прежний. */
let previousCode = "";
async function signByCode(page: Page, info: Parameters<typeof readCode>[1], label: RegExp) {
  const turn = last(page);
  const card = turn.locator(".sign-card");
  await card.getByRole("button", { name: label }).click();
  const shown = page.getByRole("complementary", { name: "Телефон, демо" }).locator(".phone__code");
  await expect.poll(async () => ((await shown.first().textContent().catch(() => "")) ?? "").replace(/\D/g, ""), { timeout: 15_000 }).not.toBe(previousCode);
  const code = await readCode(page, info);
  previousCode = code;
  await card.getByLabel(/Код/).fill(code);
  await card.getByRole("button", { name: label }).click();
  await expect(turn.locator('.sign-card--done[data-doc-status="EXECUTED"]')).toBeVisible({ timeout: 20_000 });
}

test("фразы показа: выписка с отбором и файлом, сравнение, «больше обычного», экономия", async ({ page }, info) => {
  await login(page, info);
  await openAssistant(page, info);

  await ask(page, "Выписка за три месяца, только где есть Evolution");
  let turn = last(page);
  // платёж Evolution приходит раз в месяц: в начале месяца в «три месяца» входят два прихода, потом три — по 2 400,00
  await expect(turn).toContainText(/(4\s800|7\s200),00\s+BYN/);
  const twoDeposits = /4\s800,00\s+BYN/.test(await turn.innerText());
  await expectReplyText(page, info, twoDeposits ? "Без поступлений:" : "Поступления были в каждом месяце периода");
  const [download] = await Promise.all([page.waitForEvent("download"), turn.getByRole("button", { name: "Скачать PDF" }).click()]);
  expect(download.suggestedFilename()).toMatch(/^statement_\d{8}_\d{8}\.pdf$/);
  const pdf = readFileSync(await download.path());
  expect(pdf.subarray(0, 4).toString()).toBe("%PDF");
  expect(pdf.length).toBeGreaterThan(5000);
  await shot(page, info, "01-chat-statement");

  await ask(page, "Куда я трачу больше — на поездки или на продукты?");
  turn = last(page);
  await expect(turn.locator(".money-view .bars__row")).toHaveCount(2);
  await expect(turn).toContainText("больше на");
  // Нажатие на столбец показывает, откуда число: источник — ответ банка.
  await turn.locator(".money-view .bars__button").first().click();
  const source = isMobile(info) ? page.getByRole("dialog", { name: /расходы/ }).getByRole("note") : turn.locator(".fact-source").first();
  await expect(source).toContainText("Источник:");
  if (isMobile(info)) await page.keyboard.press("Escape");
  await shot(page, info, "02-chat-compare");

  await ask(page, "На что я стал тратить больше, чем обычно?");
  turn = last(page);
  await expect(turn.locator(".money-view .bars__row").first()).toBeVisible();
  await expect(turn).toContainText("обычно");
  await shot(page, info, "03-chat-trends");

  await ask(page, "Как мне сэкономить?");
  turn = last(page);
  expect(await turn.locator(".money-view__items .finding").count()).toBeGreaterThanOrEqual(3);
  await expect(turn.getByRole("button", { name: /Перейти на «Лёгкий»/ })).toBeVisible();
  await shot(page, info, "04-chat-savings");
});

test("фразы показа: карта с возвратом и заявка, кредит и досрочное погашение, справка на английском", async ({ page }, info) => {
  test.setTimeout(150_000);
  await login(page, info);
  await openAssistant(page, info);

  await ask(page, "Какая карта с кэшбэком мне выгоднее?");
  let turn = last(page);
  await expect(turn).toContainText("выгоднее всего");
  await expect(turn.locator(".money-view .bars__row")).toHaveCount(4);
  await expect(turn.locator(".money-view__items .finding")).toHaveCount(1);
  await shot(page, info, "05-chat-cards");
  const before = await page.locator("article.turn").count();
  await turn.getByRole("button", { name: "Оформить эту карту" }).click();
  await expect(page.locator("article.turn").nth(before)).toHaveAttribute("data-phase", "done", { timeout: 30_000 });
  turn = last(page);
  await expect(turn.locator(".sign-card")).toContainText("Карта");
  await expect(turn.locator(".sign-card").getByRole("button", { name: "Отправить заявку" })).toBeVisible();
  await shot(page, info, "06-chat-card-order");

  await ask(page, "Когда платёж по кредиту и хватит ли денег?");
  turn = last(page);
  await expect(turn).toContainText("Ближайший платёж по кредиту");
  await expectReplyText(page, info, /Денег\s+(хватает|может\s+не\s+хватить)/);
  await shot(page, info, "07-chat-loan");

  await ask(page, "Внеси досрочно 2 000");
  turn = last(page);
  const options = turn.locator(".option-button");
  await expect(options).toHaveCount(2);
  await expect(options.nth(1)).toContainText("Сократить срок");
  await shot(page, info, "08-chat-loan-mode");
  const count = await page.locator("article.turn").count();
  await options.nth(1).click();
  await expect(page.locator("article.turn").nth(count)).toHaveAttribute("data-phase", "done", { timeout: 30_000 });
  turn = last(page);
  const card = turn.locator(".sign-card");
  await expect(card).toContainText("Экономия на процентах");
  await expect(card).toContainText("Сократится срок");
  await shot(page, info, "09-chat-loan-sign");
  await signByCode(page, info, /Подписать досрочное погашение/);
  await shot(page, info, "10-chat-loan-done");

  await ask(page, "Справка об остатке на английском");
  turn = last(page);
  await expect(turn).toContainText("5,00 BYN");
  await expect(turn.locator(".sign-card")).toContainText("Английский");
  await signByCode(page, info, /^Отправить заявку$/);
  const [cert] = await Promise.all([page.waitForEvent("download"), last(page).getByRole("button", { name: /Скачать справку/ }).click()]);
  expect(cert.suggestedFilename()).toMatch(/_en\.pdf$/);
  expect(readFileSync(await cert.path()).subarray(0, 4).toString()).toBe("%PDF");
  await shot(page, info, "11-chat-certificate");
});

test("экраны: аналитика — график совпадает с таблицей, столбец раскрывается до операций", async ({ page }, info) => {
  await login(page, info);
  await page.goto("/analytics");
  const cat = page.getByRole("region", { name: "Расходы по категориям" });
  await expect(cat.locator(".bars__row").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "По месяцам" }).locator(".columns__seg").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Больше и меньше обычного" }).locator(".bars__row").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Где можно сэкономить" }).locator(".finding").first()).toBeVisible();
  // Строки графика не выходят за карточку (на 390 длинное название сжимается, а не распирает строку).
  const fits = await cat.evaluate((panel) => {
    const edge = panel.getBoundingClientRect().right;
    return Array.from(panel.querySelectorAll(".bars__value, .bars__track")).every((el) => el.getBoundingClientRect().right <= edge - 8);
  });
  expect(fits, "строки графика выходят за карточку").toBe(true);
  await snap(page, info, "20-analytics", FOLDER);

  // Итог — в центре кольца (над графиком он больше не повторяется); те же цифры — в таблице.
  // textContent, а не innerText: целая часть и копейки — разные элементы, innerText вставляет между ними пробел
  const total = ((await page.locator(".ring-tile .donut__total").textContent()) ?? "").replace(/\s/g, " ");
  const firstLabel = await cat.locator(".bars__label").first().innerText();
  const firstValue = (await cat.locator(".bars__value").first().innerText()).replace(/\s/g, " ");
  await cat.locator(".bars__button").first().click();
  const ops = page.getByRole("region", { name: `Операции: ${firstLabel}` });
  await expect(ops.locator(".ops__row").first()).toBeVisible();
  // Операции под столбцом складываются в его сумму: считаем в копейках.
  const kop = (text: string) => Number(text.replace(/[^\d,]/g, "").replace(",", ""));
  const amounts = await ops.locator(".ops__amount").allInnerTexts();
  expect(amounts.reduce((s, a) => s + kop(a), 0)).toBe(kop(firstValue));
  await snap(page, info, "21-analytics-operations", FOLDER);

  await cat.getByRole("button", { name: "Таблицей" }).click();
  const table = cat.getByRole("table", { name: "Расходы по категориям" });
  await expect(table.locator("tbody tr").first()).toContainText(firstLabel);
  expect((await table.locator("tbody tr").first().locator("td").first().innerText()).replace(/\s/g, " ")).toBe(firstValue);
  expect((await table.locator("tfoot td").first().innerText()).replace(/\s/g, " ")).toBe(total);
  const rows = await table.locator("tbody td:nth-child(2)").allInnerTexts();
  expect(rows.reduce((s, a) => s + kop(a), 0)).toBe(kop(total));
  await snap(page, info, "22-analytics-table", FOLDER);

  // Период меняет данные: за год расходов не меньше, чем за полгода.
  await page.getByRole("group", { name: "Период" }).getByRole("button", { name: "Год", exact: true }).click();
  await expect.poll(async () => kop(await cat.locator("tfoot td").first().innerText())).toBeGreaterThanOrEqual(kop(total));
  if (!isMobile(info)) await snap(page, info, "23-analytics-year", FOLDER);
});

test("экраны: выписка с отбором и файлом, карты, кредит с расчётом досрочного платежа", async ({ page }, info) => {
  // четыре экрана и разговор подряд: на телефоне (касания, прокрутка) не укладывается в общую минуту
  test.setTimeout(150_000);
  await login(page, info);
  // «Обзор» знает о кредите: ближайший платёж стоит в одной ленте с обязательными платежами.
  await openBank(page, info);
  if (!isMobile(info)) await expect(page.getByRole("region", { name: "Ближайшие платежи" })).toContainText("Платёж по кредиту");
  await page.goto("/statement");
  await expect(page.getByTestId("statement-count")).toBeVisible();
  await page.getByLabel("Слово в названии или назначении").fill("Evolution");
  await page.getByRole("button", { name: "Показать" }).click();
  await expect(page.getByTestId("statement-count")).toHaveText(/^[23]$/); // два прихода в начале месяца, потом три
  const came = Number(await page.getByTestId("statement-count").innerText());
  await expect(page.getByTestId("statement-credit")).toContainText(came === 2 ? "4 800,00" : "7 200,00");
  await expect(page.getByText(came === 2 ? /^Без поступлений:/ : "Поступления были в каждом месяце периода.")).toBeVisible();
  // Файл с тем же отбором: итог в нём совпадает с экраном.
  const [csv] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Скачать CSV" }).click()]);
  const text = readFileSync(await csv.path(), "utf-8").replace(/ /g, " ");
  expect(text).toContain("Evolution");
  expect(text.replace(/\s/g, "")).toContain(came === 2 ? "4800,00" : "7200,00");
  await snap(page, info, "30-statement-filter", FOLDER);

  await page.goto("/cards");
  await expect(page.locator(".offer")).toHaveCount(4);
  await expect(page.locator('.offer[data-best="true"]')).toContainText("Выгоднее всего");
  await snap(page, info, "31-cards", FOLDER);

  await page.goto("/loans");
  await expect(page.getByRole("table", { name: "График платежей" }).locator("tbody tr")).toHaveCount(24);
  const modes = page.getByRole("radiogroup", { name: "Что сделать с графиком" });
  await expect(modes.getByRole("radio")).toHaveCount(2);
  await expect(modes).toContainText("Экономия на процентах");
  await snap(page, info, "32-loans", FOLDER);
  // Меньше наименьшей суммы по договору — понятное объяснение, а не пустой расчёт.
  await page.getByLabel("Сумма досрочного платежа, BYN").fill("100");
  await expect(page.getByRole("alert")).toContainText("не меньше 500,00 BYN");
  // «Подготовить в чате» — фраза помощнику: вопрос уже не нужен, вариант выбран на экране.
  await page.getByLabel("Сумма досрочного платежа, BYN").fill("1500");
  await expect(modes.getByRole("radio")).toHaveCount(2);
  const prepare = page.getByRole("button", { name: "Подготовить в чате" });
  await prepare.scrollIntoViewIfNeeded();
  // Кнопка — верхний элемент в своей точке (проверяем, как браузер), а нажатие — событием: в эмуляции телефона
  // Playwright считает точку нажатия до конца прокрутки области каркаса и видит под ней соседнюю плитку.
  const topmost = await prepare.evaluate((el) => {
    const r = el.getBoundingClientRect();
    return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === el;
  });
  expect(topmost).toBe(true);
  await prepare.dispatchEvent("click");
  // фраза ушла помощнику: разговор открылся поверх страницы (на телефоне — разделом), страница — на месте
  await openAssistant(page, info);
  const turn = page.locator("article.turn").last();
  await expect(turn).toHaveAttribute("data-phase", "done", { timeout: 30_000 });
  await expect(turn.locator(".sign-card")).toContainText("1 500,00 BYN");
  await expect(turn.locator(".sign-card").getByRole("button", { name: /Подписать досрочное погашение/ })).toBeVisible();
});
