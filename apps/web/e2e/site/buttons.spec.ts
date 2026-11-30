import type { Locator, Page } from "@playwright/test";
import { ask, expect, expectSense, noProblems, openChat, option, press, said, sign, test, turns } from "./site";

// Круг живых проверяющих, раздел А1: каждая кнопка под любым ответом делает то, что на ней написано. Человек нажимает её
// мышью в браузере на публичной сборке; ответ — по делу, а не карточка «Сообщение пустое или слишком длинное».

const NAMES = /Ковалёв|Белмебель|Савицк|Связь-Онлайн|ФСЗН/g;

/** Получатели, названные в ответе: разные, без повторов. */
const names = (text: string) => new Set(text.match(NAMES) ?? []).size;

/** Кнопка ничего не отправляет: новой реплики нет, курсор — в поле, человек пишет сам. */
async function writesHimself(page: Page, button: Locator, what: string): Promise<void> {
  const sent = await press(page, button, false);
  expect.soft(sent, `${what}: ничего не отправлено`).toBeNull();
  if (sent) await expectSense(sent, what);
  await expect.soft(page.locator(".composer__input").last(), `${what}: курсор в поле ввода`).toBeFocused();
}

test.afterEach(async ({ problems }) => noProblems(problems));

test.describe("карточка «не нашёл»", () => {
  const PHRASE = "Покажи реквизиты Ромашки";

  test("«Показать список» показывает список", async ({ home: page }) => {
    const turn = await ask(page, PHRASE);
    const next = await press(page, option(turn, "Показать список"));
    const text = await expectSense(next!, "«Показать список»");
    expect.soft(names(text), `в списке хотя бы три получателя. Ответ: ${text.slice(0, 200)}`).toBeGreaterThanOrEqual(3);
  });

  test("«Уточню запрос» ставит курсор в поле, набранное — ответ на тот же вопрос", async ({ home: page }) => {
    const turn = await ask(page, PHRASE);
    await writesHimself(page, option(turn, "Уточню запрос"), "«Уточню запрос»");
    const next = await ask(page, "Белмебельторг");
    const text = await expectSense(next, "уточнение «Белмебельторг»");
    expect.soft(text, "показаны реквизиты Белмебельторга").toMatch(/Белмебельторг/);
    expect.soft(text, "это ответ на вопрос о реквизитах: УНП или счёт").toMatch(/УНП|BY\d{2}/);
  });

  test("повторное нажатие той же кнопки ничего не дублирует", async ({ home: page }) => {
    const turn = await ask(page, PHRASE);
    const button = option(turn, "Показать список");
    const before = await turns(page).count();
    await button.dblclick();
    await page.waitForTimeout(2500);
    expect.soft((await turns(page).count()) - before, "двойное нажатие — одна реплика").toBeLessThanOrEqual(1);
  });

  test("«Позвать сотрудника» под ответом — очередь к человеку, а не реплика помощнику", async ({ home: page }) => {
    await ask(page, PHRASE);
    const before = await turns(page).count();
    await page.getByRole("button", { name: "Позвать сотрудника" }).last().click();
    await expect.soft(page.getByText(/сотрудник|оператор/i).last(), "видно, что сотрудника позвали").toBeVisible();
    await page.waitForTimeout(800);
    expect.soft(await turns(page).count(), "помощнику ничего не отправлено").toBe(before);
    await expect.soft(page.locator("body"), "нет карточки ошибки").not.toContainText("Сообщение пустое или слишком длинное");
  });
});

test.describe("карточка «не хватает денег»", () => {
  const PHRASE = "Заплати Ковалёву 9000 за аренду";

  test("«Заплатить …» готовит платёж на доступную сумму", async ({ home: page }) => {
    const turn = await ask(page, PHRASE);
    const button = option(turn, /^Подготовить\s+платёж\s+на/);
    await expect(button).toBeVisible();
    const next = await press(page, button);
    await expectSense(next!, "«Заплатить …»");
    await expect.soft(next!.locator(".sign-card"), "пришла карточка подписи").toContainText("Ковалёв");
  });

  test("«Выбрать другой счёт» спрашивает, с какого счёта", async ({ home: page }) => {
    const turn = await ask(page, PHRASE);
    const next = await press(page, option(turn, "Выбрать другой счёт"));
    const text = await expectSense(next!, "«Выбрать другой счёт»");
    expect.soft(text, "речь о счетах").toMatch(/сч[её]т/i);
    await expect.soft(next!.locator(".sign-card"), "платёж сам не создан").toHaveCount(0);
  });

  test("«Отменить» говорит, что платежа нет", async ({ home: page }) => {
    const turn = await ask(page, PHRASE);
    const next = await press(page, option(turn, "Отменить"));
    const text = await expectSense(next!, "«Отменить»");
    expect.soft(text, "сказано, что ничего не создано или отменено").toMatch(/не создан|отмен|не списан|ничего не/i);
    await expect.soft(next!.locator(".sign-card")).toHaveCount(0);
  });

  test("погашение кредита: «Выбрать другой счёт» и «Отменить» отвечают по делу", async ({ home: page }) => {
    const turn = await ask(page, "Погаси кредит полностью");
    for (const name of ["Выбрать другой счёт", "Отменить"]) {
      // хватает денег — вместо ошибки карточка подписи: у неё своя «Отменить», здесь речь о кнопках под ошибкой
      const button = option(turn.locator(".error-block"), name);
      if (!(await button.isVisible())) continue;
      const next = await press(page, button);
      await expectSense(next!, `кредит, «${name}»`);
    }
  });
});

test.describe("уже исполненный документ", () => {
  test("«Позвать сотрудника» и «Новый платёж» делают своё дело", async ({ home: page }, info) => {
    const paid = await ask(page, "заплати Ковалёву 120 за аренду");
    const card = paid.locator(".sign-card").last();
    await sign(page, info, card);
    await expect(page.locator(".sign-card--done").last()).toBeVisible({ timeout: 20_000 });
    const number = ((await page.locator(".sign-card--done").last().innerText()).match(/№\s*(\d+)/) ?? [])[1];
    const turn = await ask(page, `отмени платёж № ${number}`);
    const fresh = option(turn, "Новый платёж");
    if (await fresh.isVisible()) {
      const next = await press(page, fresh, false);
      if (next) {
        const text = await expectSense(next, "«Новый платёж»");
        expect.soft(text, "спрашивает, кому и сколько").toMatch(/кому|сколько|получател/i);
      } else await expect.soft(page.locator(".composer__input").last(), "«Новый платёж»: курсор в поле").toBeFocused();
    } else expect.soft(await said(turn), "под отказом есть «Новый платёж»").toContain("Новый платёж");
    const call = option(turn, "Позвать сотрудника");
    await expect.soft(call, "под отказом есть «Позвать сотрудника»").toBeVisible();
    const next = await press(page, call, false);
    if (next) {
      const text = await expectSense(next, "«Позвать сотрудника»");
      expect.soft(text, "речь об операторе").toMatch(/оператор|сотрудник/i);
    } else await expect.soft(page.getByText(/оператор|сотрудник/i).last()).toBeVisible();
  });
});

test.describe("вопрос с вариантами", () => {
  test("получатель: выбор однофамильца готовит платёж именно ему", async ({ home: page }) => {
    const turn = await ask(page, "Заплати Савицкому 200 за доставку");
    const choose = turn.getByRole("region", { name: "Выберите вариант" }).getByRole("button");
    await expect(choose.first()).toBeVisible();
    const label = (await choose.nth(0).innerText()).split("\n")[0].split(",")[0].replace(/^ИП\s+/, "").trim();
    const next = await press(page, choose.nth(0));
    await expectSense(next!, "выбор получателя");
    await expect.soft(next!.locator(".sign-card"), "карточка — выбранному получателю").toContainText(label.split(/\s+/).slice(0, 2).join(" "));
    await expect.soft(next!.locator(".sign-card")).toContainText("200,00");
  });

  test("назначение: «Взносы в ФСЗН за себя» — карточка, «Напишу сам» — курсор и ответ словами", async ({ home: page }) => {
    const turn = await ask(page, "отправь Отдел ФСЗН Ленинского района г. Минск 100 руб");
    await writesHimself(page, option(turn, "Напишу сам"), "«Напишу сам»");
    const second = await ask(page, "взносы за ноябрь");
    await expectSense(second, "ответ словами после «Напишу сам»");
    await expect.soft(second.locator(".sign-card"), "карточка с назначением человека").toContainText("взносы за ноябрь");
    const again = await ask(page, "отправь Отдел ФСЗН Ленинского района г. Минск 110 руб");
    const self = option(again, "Взносы в ФСЗН за себя");
    if (await self.isVisible()) {
      const next = await press(page, self);
      await expectSense(next!, "«Взносы в ФСЗН за себя»");
      await expect.soft(next!.locator(".sign-card")).toContainText("110,00");
    } else await expect.soft(again.locator(".sign-card"), "второй раз — вопрос о назначении или карточка").toContainText("110,00");
  });

  test("период: каждый вариант отвечает за свой период", async ({ home: page }) => {
    const turn = await ask(page, "Покажи выписку");
    const choose = turn.getByRole("region", { name: "Выберите вариант" }).getByRole("button");
    const count = await choose.count();
    if (count === 0) {
      await expectSense(turn, "«Покажи выписку»");
      return;
    }
    const next = await press(page, choose.nth(0));
    const text = await expectSense(next!, "выбор периода");
    expect.soft(text, "в ответе период датами").toMatch(/\d{2}\.\d{2}\.\d{4}/);
  });

  test("срок депозита: вариант готовит заявку", async ({ home: page }) => {
    const turn = await ask(page, "Положи 3000 на депозит");
    const choose = turn.getByRole("region", { name: "Выберите вариант" }).getByRole("button");
    if ((await choose.count()) === 0) {
      await expect.soft(turn.locator(".sign-card"), "сразу карточка").toHaveCount(1);
      return;
    }
    const next = await press(page, choose.nth(0));
    await expectSense(next!, "выбор срока");
    await expect.soft(next!.locator(".sign-card"), "карточка заявки").toContainText(/3\s?000,00/);
  });

  test("«Начать заново» после остановки: прежний вопрос забыт, новое дело идёт", async ({ home: page }) => {
    await ask(page, "Заплати Ковалёву");
    await ask(page, "не знаю");
    const stop = await ask(page, "ну не знаю я");
    const again = option(stop, "Начать заново");
    await expect.soft(again, "после двух «не знаю» есть «Начать заново»").toBeVisible();
    if (await again.isVisible()) await writesHimself(page, again, "«Начать заново»");
    const text = await expectSense(await ask(page, "сколько денег на счёте"), "вопрос после «Начать заново»");
    expect.soft(text).toMatch(/BYN/);
  });
});

test.describe("кнопки ответа с картинкой и подсказки", () => {
  for (const phrase of ["Как мне сэкономить?", "Подбери мне карту с кэшбэком", "Сколько ушло на топливо с лета?"]) {
    test(`кнопки действий: «${phrase}»`, async ({ home: page }) => {
      const turn = await ask(page, phrase);
      const actions = turn.locator(".finding .button, .money-view__actions .button:not([href])");
      const labels = (await actions.allInnerTexts()).filter((x) => x && !/скач|pdf|csv|xlsx/i.test(x)).slice(0, 2);
      for (const label of labels) {
        // кнопки прошлой реплики выключены: каждый раз — новый ответ
        const last = await ask(page, phrase);
        const next = await press(page, option(last, label));
        await expectSense(next!, `«${label}»`);
      }
    });
  }

  test("подсказки «что дальше» под ответом: каждая — осмысленный ответ", async ({ home: page }) => {
    const turn = await ask(page, "сколько денег на счёте");
    const texts = await turn.locator(".reply").allInnerTexts();
    expect.soft(texts.length, "под ответом есть подсказки").toBeGreaterThan(0);
    for (const text of texts) {
      const last = await ask(page, "сколько денег на счёте");
      const button = last.locator(".reply").filter({ hasText: text }).first();
      if (!(await button.isVisible())) continue;
      const next = await press(page, button);
      await expectSense(next!, `подсказка «${text}»`);
    }
  });

  test("подсказки под платежом: каждая — осмысленный ответ", async ({ home: page }) => {
    const turn = await ask(page, "заплати Ковалёву 130 за аренду");
    const texts = await turn.locator(".reply").allInnerTexts();
    for (const [i, text] of texts.entries()) {
      const last = await ask(page, `заплати Ковалёву ${131 + i} за аренду`);
      const button = last.locator(".reply").filter({ hasText: text }).first();
      if (!(await button.isVisible())) continue;
      const next = await press(page, button);
      await expectSense(next!, `подсказка «${text}»`);
    }
  });

  test("подсказки на главной ставят фразу в поле, отправленная фраза — по делу", async ({ home: page }) => {
    const chips = page.locator(".chip:visible");
    const labels = (await chips.allInnerTexts()).slice(0, 6);
    for (const label of labels) {
      await page.locator(".chip:visible").filter({ hasText: label }).first().click();
      const input = page.getByLabel("Сообщение помощнику").last();
      if ((await input.inputValue()).trim() === "") continue; // кнопка раздела, а не фраза
      const before = await turns(page).count();
      await page.locator(".composer__send").last().click();
      await expect(turns(page).nth(before)).toHaveAttribute("data-phase", "done", { timeout: 40_000 });
      await expectSense(turns(page).nth(before), `подсказка главной «${label}»`);
      await page.reload();
      await openChat(page);
      const fresh = page.getByRole("button", { name: "Новый разговор" }).first();
      if (await fresh.isVisible()) await fresh.click();
      if ((await page.locator(".chip:visible").count()) === 0) break;
    }
  });
});

test.describe("кнопки карточки подписи", () => {
  test("«Отменить» в карточке отменяет, «Изменить» ставит текст в поле", async ({ home: page }) => {
    const turn = await ask(page, "заплати Ковалёву 140 за аренду");
    const card = turn.locator(".sign-card").last();
    const edit = card.getByRole("button", { name: /^Изменить/ }).first();
    if (await edit.isVisible()) {
      await edit.click();
      await expect.soft(page.locator(".composer__input").last(), "«Изменить»: курсор в поле").toBeFocused();
      const typed = await page.locator(".composer__input").last().inputValue();
      const next = await ask(page, `${typed || "измени сумму на"} 150`.trim());
      await expectSense(next, "ответ на «Изменить»");
    }
    const last = page.locator(".sign-card:not(.sign-card--done)").last();
    const cancel = last.getByRole("button", { name: /^(Отменить|Удалить)/ }).first();
    await cancel.click();
    const sure = page.getByRole("button", { name: /^(Да|Отменить|Удалить)/ }).last();
    if (await sure.isVisible()) await sure.click();
    await expect.soft(page.getByText(/отмен[её]н/i).last(), "видно, что документ отменён").toBeVisible();
  });

  test("под ответом: «Почему так?», журнал и «Что видела модель» открываются", async ({ home: page }) => {
    const turn = await ask(page, "заплати Ковалёву 145 за аренду");
    for (const name of [/Почему так/, /Журнал/, /Что видел|Модель/]) {
      let button = option(turn, name);
      // на телефоне «Что видел Писарь» — строкой в листе «Почему так?»
      if (String(name).includes("Что видел") && !(await button.isVisible())) {
        await option(turn, /Почему так/).click();
        button = page.getByRole("dialog").getByRole("button", { name });
        await button.waitFor({ timeout: 5000 }).catch(() => undefined);
      }
      if (!(await button.isVisible())) {
        expect.soft(false, `под ответом есть кнопка ${name}`).toBe(true);
        continue;
      }
      const before = (await page.locator("body").innerText()).length;
      await button.click();
      await page.waitForTimeout(700);
      expect.soft((await page.locator("body").innerText()).length, `кнопка ${name} что-то показала`).not.toBe(before);
      await page.keyboard.press("Escape");
      const close = page.getByRole("button", { name: /^(Закрыть|Свернуть)/ }).last();
      if (await close.isVisible()) await close.click();
    }
  });
});
