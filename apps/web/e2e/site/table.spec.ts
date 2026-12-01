import type { Locator, Page } from "@playwright/test";
import { ask, expect, expectSense, goTo, lastCode, noProblems, option, press, settled, test, turns } from "./site";

// Все виды кнопок помощника по таблице work/helpers/buttons.md (составил Е по коду и корпусу): фраза → кнопка → что она обязана
// сделать. Здесь нажимает браузер гостем на публичной сборке. Виды, для которых нужен пульт сбоев («Повторить» после сбоя
// банка, «Проверить статус»), на публичной сборке не вызвать: он закрыт; их держат тесты сервиса.

interface Row {
  /** Что пишет человек; последняя фраза вызывает кнопку. */
  say: string[];
  /** Надпись кнопки; «первый» — первый вариант вопроса. */
  button: RegExp | "first";
  /** Ничего не отправляет: курсор в поле, человек пишет сам. */
  cursor?: boolean;
  /** Что написать после «курсора»: это ответ на тот же вопрос. */
  then?: string;
  /** Что обязано быть в ответе словами. */
  text?: RegExp;
  /** Что обязано быть на карточке подписи. */
  card?: RegExp[];
  /** Документа появиться не должно. */
  noCard?: boolean;
}

const ROWS: Record<string, Row> = {
  // 1. Кнопки под карточкой ошибки
  "Заплатить доступное": { say: ["заплати ковалёву 100000 за аренду"], button: /^Подготовить\s+платёж\s+на/, card: [/4\s?870,40/, /Ковалёв/, /аренд/i] },
  "Выбрать другой счёт": { say: ["заплати ковалёву 100000 за аренду"], button: /Выбрать другой счёт/, text: /сч[её]т[\s\S]*\d,\d\d\s?(BYN|USD)/i, noCard: true },
  "Отменить": { say: ["заплати ковалёву 100000 за аренду"], button: /^Отменить$/, text: /ничего не делаю|не создан|ничего не/i, noCard: true },
  "Показать список документов": { say: ["отмени документ № 999999"], button: /Показать список/, text: /№\s?\d+[\s\S]*№\s?\d+/ },
  "Показать список получателей": { say: ["найди контрагента Пупкинзон"], button: /Показать список/, text: /Ковалёв[\s\S]*(Белмебель|Савицк)|(Белмебель|Савицк)[\s\S]*Ковалёв/ },
  "Уточню запрос": { say: ["найди контрагента Пупкинзон"], button: /Уточню запрос/, cursor: true, then: "ковалёв", text: /Ковалёв/ },
  "Исправить реквизиты": { say: ["заплати ковалеву 0 рублей"], button: /Исправить реквизиты/, cursor: true, then: "150", text: /Ковалёв|150,00|назначени/i },
  // неподписанный документ второй раз ошибкой не встречается: показываем его самого или спрашиваем, нужен ли ещё один
  "Такой уже ждёт: ещё один": { say: ["переведи себе на личную карту 100", "сколько денег на счёте", "переведи себе на личную карту 100"], button: /^Нужен ещё один/, card: [/100,00/] },
  "Такой уже ждёт: хватит": { say: ["переведи себе на личную карту 100", "сколько денег на счёте", "переведи себе на личную карту 100"], button: /^Хватит этого/, text: /№\s?\d+[\s\S]*жд[её]т/i, noCard: true },

  // 2. Варианты в вопросе
  "Получатель": { say: ["заплати 300"], button: "first", text: /за что|назначени|Подготовил|подписать/i },
  "Получатель при опечатке": { say: ["скинь кавалеву пятихатку за аренду"], button: "first", card: [/500,00/, /Ковалёв/] },
  "Сумма как в прошлый раз": { say: ["заплати ковалеву"], button: /800,00/, text: /назначени|за что|800,00/i },
  "Другая сумма": { say: ["заплати ковалеву"], button: /Другая сумма|Напишу/, cursor: true, then: "160 за аренду", card: [/160,00/, /Ковалёв/] },
  "Пересчитать по курсу": { say: ["кинь 50 баксов ковалёву"], button: /Пересчитать/, text: /BYN/ },
  "Назначение": { say: ["отправь 100 руб в фсзн"], button: "first", card: [/100,00/, /ФСЗН/] },
  "Обязательный платёж": { say: ["закинь налог в имнс"], button: "first", text: /ИМНС|налог|платёж/i },
  "Период": { say: ["Сколько я потратил в последнем месяце?"], button: "first", text: /\d{2}\.\d{2}\.\d{4}/ },
  "Документ по сумме": { say: ["заплати ковалёву 150 за аренду", "сколько денег на счёте", "удали черновик на 150"], button: "first", text: /отмен/i },
  "Депозит на срок": { say: ["закинь 2 тыщи на вклад"], button: "first", card: [/2\s?000,00/] },
  "График кредита": { say: ["внеси досрочно 2000 по кредиту"], button: "first", card: [/2\s?000,00/] },
  "Пакет услуг": { say: ["перейди на пакет подешевле"], button: "first", card: [/пакет/i] },
  "Карта: своя или новая": { say: ["какие карты доступны"], button: "first", text: /карт/i },
  "Кредит: свой или предложения": { say: ["что по кредитам"], button: "first", text: /кредит/i },
  "Исправить на названное": { say: ["заплати Ковалёву 250 за аренду", "я же просил 240"], button: /^Исправить на/, card: [/240,00/, /Ковалёв/] },
  "Оставить как есть": { say: ["заплати Ковалёву 250 за аренду", "я же просил 240"], button: /^Оставить/, text: /остав|как есть/i, noCard: true },

  // 3. Кнопки в самом ответе
  "Оформить эту карту": { say: ["какая карта с кэшбэком мне выгоднее"], button: /Оформить/, card: [/карт/i] },
  "Подготовить платёж заново": { say: ["почему отклонили платёж лаккраске"], button: /Подготовить/, card: [/ЛакКраск|Лак/i] },
};

/** Кнопка строки: по надписи внутри ответа или первый вариант вопроса. */
function buttonOf(turn: Locator, row: Row): Locator {
  if (row.button === "first") return turn.getByRole("region", { name: "Выберите вариант" }).getByRole("button").first();
  return option(turn, row.button);
}

async function expectCard(turn: Locator, name: string, want: RegExp[]): Promise<void> {
  const card = turn.locator(".sign-card").last();
  await expect.soft(card, `«${name}»: пришла карточка подписи`).toBeVisible({ timeout: 10_000 });
  if (!(await card.isVisible())) return;
  await expect(card).not.toContainText("Загружаем документ", { timeout: 15_000 });
  for (const rx of want) expect.soft((await card.innerText()).replace(/[  ]/g, " "), `«${name}»: на карточке ${rx}`).toMatch(rx);
}

test.afterEach(async ({ problems }) => noProblems(problems));

for (const [name, row] of Object.entries(ROWS)) {
  test(`таблица кнопок: «${name}»`, async ({ home: page }) => {
    let turn = await ask(page, row.say[0]);
    for (const phrase of row.say.slice(1)) turn = await ask(page, phrase);
    const button = buttonOf(turn, row);
    const shown = (await turn.locator(".turn__body").innerText()).replace(/\s+/g, " ").slice(0, 200);
    expect(await button.count(), `«${name}»: на «${row.say.at(-1)}» кнопки нет. Ответ: ${shown}`).toBeGreaterThan(0);
    const label = (await button.innerText()).split("\n")[0].trim();
    let next = await press(page, button, !row.cursor);
    if (row.cursor) {
      expect.soft(next === null, `«${label}»: ничего не отправляет`).toBe(true);
      await expect.soft(page.locator(".composer__input").last(), `«${label}»: курсор в поле ввода`).toBeFocused();
      if (!row.then) return;
      next = await ask(page, row.then);
    } else {
      // подпись нажатой кнопки видна как реплика человека
      const mine = ((await next!.locator(".turn__text").innerText()) || "").replace(/\s+/g, " ");
      expect.soft(mine, `«${label}»: подпись кнопки — реплика человека`).toContain(label.replace(/\s+/g, " ").slice(0, 18));
    }
    const text = (await expectSense(next!, `«${label}»`)).replace(/\s+/g, " ");
    if (row.text) expect.soft(text, `«${label}»: ответ по делу. Ответ: ${text.slice(0, 160)}`).toMatch(row.text);
    if (row.card) await expectCard(next!, label, row.card);
    if (row.noCard) expect.soft(await next!.locator(".sign-card").count(), `«${label}»: документа не появилось`).toBe(0);
  });
}

test("под прошлым ходом варианты вопроса неактивны, после перезагрузки у последнего хода работают", async ({ home: page }) => {
  const first = await ask(page, "Заплати Савицкому 206 за доставку");
  const choose = (turn: Locator) => turn.getByRole("region", { name: "Выберите вариант" }).getByRole("button");
  await ask(page, "сколько денег на счёте");
  await expect.soft(choose(first).first(), "вариант прошлого хода неактивен").toBeDisabled();
  await ask(page, "Заплати Савицкому 207 за доставку");
  await page.reload();
  const last = turns(page).last();
  await expect(choose(last).first()).toBeVisible({ timeout: 20_000 });
  const next = await press(page, choose(last).first());
  await expectSense(next!, "вариант после перезагрузки");
  await expectCard(next!, "вариант после перезагрузки", [/207,00/]);
});

// «Не так» — у каждого допущения. Ответ, который ничего не предполагал («сколько денег на счёте»), и спорить не о чем: кнопки там нет.
for (const phrase of ["сколько пришло за прошлый месяц", "заплати Ковалёву 143 за аренду", "повтори последний платёж"]) {
  test(`«Почему так?» → «Не так»: ничего не отправляет, начало фразы в поле — «${phrase}»`, async ({ home: page }) => {
    const turn = await ask(page, phrase);
    await option(turn, /Почему так/).click();
    const assumed = page.locator(".why-details__list li");
    await expect(assumed.first(), "помощник сказал, что предположил").toBeVisible();
    const each = await assumed.count();
    // на телефоне у счёта списания та же кнопка называется «Другой счёт» (читалке — «Выбрать другой счёт»)
    const wrong = page.locator(".why-details").getByRole("button", { name: /^(Не так|(Выбрать д|Д)ругой счёт)$/ });
    await expect(wrong, "«Не так» — у каждого допущения").toHaveCount(each);
    const words = (await assumed.first().innerText()).replace(/\s+/g, " ").replace(/ (Не так|(Выбрать д|Д)ругой счёт)$/, "");
    const sent = await press(page, wrong.first(), false);
    expect.soft(sent === null, "«Не так» ничего не отправляет").toBe(true);
    const input = page.getByLabel("Сообщение помощнику").last();
    expect.soft((await input.inputValue()).replace(/\s+/g, " "), "в поле — «Не так: …» и само допущение").toContain(`Не так: ${words}`);
    await expect.soft(page.locator(".sheet__box"), "на телефоне лист закрыт: начатую фразу видно").toHaveCount(0);
    await expect.soft(input, "поле с начатой фразой — перед глазами, курсор в нём").toBeFocused();
  });
}

test("карточка подписи: «Исправить» ставит начало фразы, «сумма 150» — новый документ", async ({ home: page }) => {
  const turn = await ask(page, "заплати Ковалёву 140 за аренду");
  const card = turn.locator(".sign-card").last();
  await expect(card).not.toContainText("Загружаем документ", { timeout: 15_000 });
  const edit = card.getByRole("button", { name: /Исправить|Изменить/ }).first();
  await expect(edit, "в карточке есть «Исправить»").toBeVisible();
  const sent = await press(page, edit, false);
  expect.soft(sent === null, "«Исправить» ничего не отправляет").toBe(true);
  const typed = await page.locator(".composer__input").last().inputValue();
  expect.soft(typed, "в поле — начало фразы про этот платёж").toMatch(/№\s?\d+/);
  const next = await ask(page, `${typed}сумма 150`);
  await expectSense(next, "«сумма 150»");
  await expectCard(next, "сумма 150", [/150,00/, /Ковалёв/]);
});

test("карточка подписи: «Отправить код ещё раз» присылает новый код, поле пустое", async ({ home: page, problems }) => {
  const turn = await ask(page, "заплати Ковалёву 141 за аренду");
  const card = turn.locator(".sign-card").last();
  await expect(card).not.toContainText("Загружаем документ", { timeout: 15_000 });
  await card.getByRole("button", { name: /^Подписать/ }).first().click();
  const field = card.getByLabel("Код из SMS");
  await expect(field).toBeVisible({ timeout: 20_000 });
  await expect.poll(() => lastCode(page), { timeout: 15_000 }).toMatch(/^\d{6}$/);
  const old = await lastCode(page);
  await field.fill(old === "111111" ? "222222" : "111111");
  await card.getByRole("button", { name: /^Подписать/ }).first().click();
  await expect.soft(card, "на неверный код — сколько попыток осталось").toContainText(/попыт|неверн|не подош/i, { timeout: 10_000 });
  await card.getByRole("button", { name: /код ещё раз|новый код/i }).first().click();
  await expect.poll(() => lastCode(page), { timeout: 15_000, message: "пришёл новый код" }).not.toBe(old);
  await expect.soft(field, "поле кода пустое").toHaveValue("");
  // отказ на неверный код, введённый выше нарочно, — 422 у подписи; других ответов с ошибкой быть не должно
  problems.splice(0, problems.length, ...problems.filter((p) => !/^422 POST \/agent\/api\/v1\/confirm\/[^/]+\/sign$/.test(p)));
});

test("сеть пропала: «Повторить» шлёт ту же реплику, хода-дубля нет", async ({ home: page, problems }) => {
  await ask(page, "какие у меня карты");
  const before = await turns(page).count();
  await page.route("**/agent/api/v1/chat/stream", (route) => route.abort("connectionfailed"), { times: 1 });
  await page.getByLabel("Сообщение помощнику").last().fill("сколько денег на счёте");
  await page.locator(".composer__send").last().click();
  const failed = turns(page).nth(before);
  const again = option(failed, /Повторить/);
  await expect(again, "реплика не ушла — есть «Повторить»").toBeVisible({ timeout: 20_000 });
  await again.click();
  await expect.poll(() => turns(page).last().getAttribute("data-phase"), { timeout: 30_000 }).toBe("done");
  const text = await expectSense(turns(page).last(), "«Повторить»");
  expect.soft(text).toMatch(/BYN/);
  expect.soft(await turns(page).filter({ hasText: "сколько денег на счёте" }).count(), "одна и та же реплика в ленте один раз").toBe(1);
  problems.splice(0, problems.length, ...problems.filter((p) => !/chat\/stream|ERR_CONNECTION|fetch/i.test(p)));
});

// 4. Кнопки экранов, которые говорят с помощником
async function talksFrom(page: Page, where: string, name: RegExp): Promise<void> {
  await goTo(page, where);
  const button = page.getByRole("button", { name }).or(page.getByRole("link", { name })).filter({ visible: true }).first();
  await expect(button, `${where}: есть кнопка ${name}`).toBeVisible({ timeout: 15_000 });
  const before = await turns(page).count();
  await button.click();
  await page.waitForTimeout(1500);
  if ((await turns(page).count()) > before) {
    await expectSense(await settled(page, before), `${where}, ${name}`);
    return;
  }
  const input = page.getByLabel("Сообщение помощнику").last();
  await expect(input, `${where}, ${name}: ответ или начатая фраза в поле`).toBeVisible();
  expect.soft((await input.inputValue()).length, `${where}, ${name}: начатая фраза в поле`).toBeGreaterThan(0);
}

for (const [where, name] of [
  ["/analytics", /сэкономить/i],
  // досрочный платёж: «Погасить раньше» — в словах помощника, «Подготовить в чате» — под расчётом банка
  ["/products?tab=credit", /Погасить раньше/i],
  ["/products?tab=credit", /Подготовить в чате/i],
  ["/products?tab=credit", /Погасить полностью/i],
  ["/products?tab=cards", /Оформить/i],
  ["/capabilities", /Сколько у меня денег/i],
] as [string, RegExp][]) {
  test(`экран ${where}: кнопка ${name} говорит с помощником`, async ({ home: page }) => talksFrom(page, where, name));
}
