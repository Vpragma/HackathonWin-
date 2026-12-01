import type { Locator, Page } from "@playwright/test";
import { ask, expect, expectFits, expectSense, goTo, isMobile, noProblems, press, readCode, said, settled, sign, test, turns } from "./site";

// Круг живых проверяющих, разделы А2–А8: путь гостя от фразы до бумаги. Разговор с уточнением в три хода, подпись → итог →
// «Ждут подписи», ссылка из ответа → те же строки, печать паспорта, поиск на «Операциях», оценка, оператор.

// Заявка, справка и карта — не платёж: так их не зовёт ни карточка, ни итог, ни паспорт, ни отказ.
const CALLED_PAYMENT = /плат[её]ж(а|у|ом|е)?\s*№|подписать плат[её]ж|к платежу|паспорт платежа|плат[её]ж (не )?(подписан|исполнен|отправлен|ушёл)/i;

const digits = (text: string) => text.replace(/[  ]/g, " ");

async function signed(page: Page): Promise<Locator> {
  const done = page.locator(".sign-card--done").last();
  await expect(done, "после подписи — итог").toBeVisible({ timeout: 25_000 });
  await expect(done).toHaveAttribute("data-doc-status", /EXECUTED|ACCEPTED|SIGNED/, { timeout: 25_000 });
  return done;
}

/** Страница «Ждут подписи»: число в шапке и сколько документов человек видит. */
async function queue(page: Page): Promise<{ count: number; rows: number; empty: boolean; list: string }> {
  await goTo(page, "/sign");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible({ timeout: 15_000 });
  await page.waitForTimeout(1800);
  const badge = page.locator(".page4 .count-badge");
  const count = (await badge.count()) ? Number((await badge.first().innerText()).trim()) : 0;
  // документы на паузе антимошенника — отдельным списком: их счётчик не считает; подписанная карточка — уже не строка
  const list = await page.getByRole("list", { name: "Ждут подписи" }).locator("> li").count();
  const held = await page.locator(".page4 .rows4 .hold-mark").count();
  const card = await page.locator(".page4 .sign-card:not(.sign-card--done)").count();
  return { count, rows: list || (card && !held ? 1 : 0), empty: (await page.locator(".page4 .empty4").count()) > 0, list: (await page.getByRole("list", { name: "Ждут подписи" }).allInnerTexts()).join(" ") };
}

test.describe("А2: ответ на уточняющий вопрос", () => {
  test.afterEach(async ({ problems }) => noProblems(problems));

  test("«скинь мне денег» → «100» → перевод себе на 100,00 BYN", async ({ home: page }) => {
    const first = await ask(page, "скинь мне денег");
    const question = await expectSense(first, "«скинь мне денег»");
    expect.soft(question, "спрашивает сумму").toMatch(/сумм|сколько/i);
    const second = await ask(page, "100");
    await expectSense(second, "ответ «100»");
    const card = second.locator(".sign-card");
    await expect.soft(card, "карточка перевода").toHaveCount(1);
    if (await card.count()) {
      await expect.soft(card).toContainText(/100,00/);
      expect.soft(await card.innerText(), "перевод себе, а не платёж кому-то").toMatch(/перевод|себе|карт|личн/i);
    }
  });

  test("три хода с получателем: выбранный получатель не забыт", async ({ home: page }) => {
    const first = await ask(page, "заплати Савицкому");
    let last = first;
    const choose = first.getByRole("region", { name: "Выберите вариант" }).getByRole("button");
    if (await choose.count()) {
      last = (await press(page, choose.first()))!;
      await expectSense(last, "выбран получатель");
    }
    const third = await ask(page, "просто сотку за доставку переведи");
    const text = await expectSense(third, "«просто сотку за доставку переведи»");
    expect.soft(text, "не спрашивает получателя второй раз").not.toMatch(/Кому платим/);
    await expect.soft(third.locator(".sign-card"), "карточка на 100,00").toContainText("100,00");
  });

  test("вопрос, перезагрузка страницы, ответ: дело продолжается", async ({ home: page }) => {
    await ask(page, "Заплати Ковалёву");
    await page.reload();
    await expect(turns(page).first()).toBeVisible({ timeout: 20_000 });
    const before = await turns(page).count();
    await page.getByLabel("Сообщение помощнику").last().fill("100 за аренду");
    await page.locator(".composer__send").last().click();
    const next = await settled(page, before);
    await expectSense(next, "ответ после перезагрузки");
    await expect.soft(next.locator(".sign-card"), "карточка платежа").toContainText("100,00");
  });
});

test.describe("А3: подпись и «Ждут подписи»", () => {
  test("подпись → ясный итог → документа в списке нет, счётчик равен строкам", async ({ home: page, problems }, info) => {
    const start = await queue(page);
    expect.soft(start.rows, `до подписи: в шапке ${start.count}, строк ${start.rows}`).toBe(start.count);
    const turn = await ask(page, "заплати Ковалёву 800 за аренду");
    const card = turn.locator(".sign-card").last();
    await expect(card).not.toContainText("Загружаем документ", { timeout: 15_000 });
    const number = ((await card.innerText()).match(/№\s*(\d+)/) ?? [])[1];
    const middle = await queue(page);
    expect.soft(middle.count, "новый документ прибавился в счётчике").toBe(start.count + 1);
    expect.soft(middle.rows, `в шапке ${middle.count}, строк ${middle.rows}`).toBe(middle.count);
    await goTo(page, "/assistant");
    await sign(page, info, page.locator(".sign-card:not(.sign-card--done)").last());
    const done = await signed(page);
    expect.soft(digits(await done.innerText()), "итог говорит, что сделано, и на какую сумму").toMatch(/(подписан|исполнен|принят)[\s\S]*800,|800,[\s\S]*(подписан|исполнен|принят)/i);
    const end = await queue(page);
    expect.soft(end.count, "подписанный документ ушёл из счётчика").toBe(start.count);
    expect.soft(end.rows, `в шапке ${end.count}, строк ${end.rows}`).toBe(end.count);
    if (number) expect.soft(end.list, `подписанного № ${number} в списке нет`).not.toMatch(new RegExp(`№\\s*${number}\\b`));
    expect.soft(end.count > 0 || end.empty, "пусто — об этом сказано словами").toBe(true);
    noProblems(problems);
  });

  test("подписан прямо из списка: итог виден, пустого экрана нет — и так до последнего", async ({ home: page, problems }, info) => {
    await ask(page, "заплати Ковалёву 210 за аренду");
    for (let left = 6; left > 0; left -= 1) {
      const state = await queue(page);
      if (state.count === 0) break;
      const card = page.locator(".page4 .sign-card:not(.sign-card--done)").last();
      if (!(await card.isVisible())) {
        // на месте подписанного — его итог; дальше — кнопкой «следующий» или строкой списка
        const next = page.locator(".page4__card > button, .page4 .rows4 .row4").first();
        await expect(next, `в шапке ${state.count}, а дальше идти некуда: пустой экран`).toBeVisible();
        await next.click();
      }
      await expect(card, `в шапке ${state.count}, а карточки нет: пустой экран`).toBeVisible();
      await sign(page, info, card);
      await page.waitForTimeout(1500);
      const text = await page.locator(".page4").innerText();
      expect.soft(text, "после подписи из списка виден итог: «подписано» или «исполнен»").toMatch(/подписан|исполнен|принят/i);
    }
    await goTo(page, "/assistant");
    await page.waitForTimeout(800);
    const end = await queue(page);
    expect.soft(end.count, "подписано всё").toBe(0);
    expect.soft(end.empty, "пустой список говорит об этом словами").toBe(true);
    noProblems(problems);
  });

  // Круг 3, Н1: в публичной сборке (строка «учебный банк» в шапке) окно SMS растягивалось на весь экран и закрывало код
  for (const [width, height] of [[390, 844], [390, 664], [430, 932]] as const) {
    test(`шаг с кодом на телефоне ${width}×${height}: SMS, код и «Подписать» видны, ничто их не закрывает`, async ({ home: page }, info) => {
      test.skip(!info.project.name.includes("mobile"), "только телефон");
      await page.setViewportSize({ width, height });
      const turn = await ask(page, "заплати Ковалёву 800 за аренду");
      await turn.getByRole("button", { name: /^Подписать/ }).first().click();
      await expect(page.locator(".phone[data-open='true']")).toBeVisible({ timeout: 20_000 });
      const sms = (await page.locator(".phone").boundingBox())!;
      expect(sms.height, "окно SMS — короткое сообщение, а не плита").toBeLessThanOrEqual(240);
      const open = async (selector: string) =>
        page.locator(selector).filter({ visible: true }).last().evaluate((el) => {
          const r = el.getBoundingClientRect();
          const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
          return r.y >= 0 && r.bottom <= window.innerHeight && (el === top || el.contains(top) || top?.contains(el) === true && !!top.closest(".code-entry"));
        });
      // Форма кода доезжает на место плавной прокруткой ~150 мс после того, как появилось окно SMS. Проверка смотрела
      // ровно в этот миг и раз на несколько прогонов заставала нижнюю кнопку на 2–50 px ниже края (замер 01.12: итог во
      // всех прогонах один — форма 384–656 из 664, поверх ничего). Ждём, пока экран встанет, и убеждаемся, что он
      // так и остался: мигнувшая и уехавшая кнопка — тоже ошибка.
      await expect.poll(() => open(".code-entry .code-entry__label"), { message: "подпись поля кода видна", timeout: 3_000 }).toBe(true);
      await expect.poll(() => open(".code-entry .button"), { message: "нижняя кнопка формы кода видна и нажимается", timeout: 3_000 }).toBe(true);
      await page.waitForTimeout(700);
      expect(await open(".code-entry .code-entry__label"), "подпись поля кода осталась на виду").toBe(true);
      expect(await open(".code-entry .button--sign"), "кнопка «Подписать» видна и нажимается").toBe(true);
      expect(await open(".code-entry .button"), "нижняя кнопка формы кода осталась на виду").toBe(true);
      // неверный код: ошибка видна сразу, без прокрутки
      await page.locator(".code-entry input").filter({ visible: true }).last().fill("000000");
      await page.locator(".code-entry").last().getByRole("button", { name: /^Подписать/ }).click();
      const error = page.locator(".code-entry").getByText(/подош[её]л/).filter({ visible: true }).first();
      await expect(error).toBeVisible({ timeout: 15_000 });
      const seen = await error.evaluate((el) => {
        const r = el.getBoundingClientRect();
        const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
        return r.y >= 0 && r.bottom <= window.innerHeight && (el === top || el.contains(top) || top?.contains(el) === true);
      });
      expect(seen, "ошибка кода видна целиком и ничем не закрыта").toBe(true);
    });
  }

  test("попытки кончились: карточка сама предлагает новый код главной кнопкой, надписи помещаются", async ({ home: page }, info) => {
    const turn = await ask(page, "заплати Ковалёву 220 за аренду");
    const card = turn.locator(".sign-card").last();
    await card.getByRole("button", { name: /^Подписать/ }).first().click();
    const field = card.getByLabel("Код из SMS");
    await expect(field).toBeVisible({ timeout: 20_000 });
    const code = await readCode(page, info);
    const wrong = code.startsWith("0") ? "111111" : "000000";
    for (let i = 0; i < 6; i += 1) {
      if (!(await field.isVisible()) || (await field.isDisabled())) break;
      await field.fill(wrong);
      const go = card.getByRole("button", { name: /^Подписать/ }).first();
      if (!(await go.isVisible()) || (await go.isDisabled())) break;
      await go.click();
      await page.waitForTimeout(700);
      if (/Попытки закончились/.test(await card.innerText())) break;
    }
    await expect.soft(card).toContainText("Попытки закончились");
    const primary = card.locator(".button--sign:visible, .button--primary:visible");
    expect.soft(await primary.count(), "главная кнопка одна").toBe(1);
    if (await primary.count()) expect.soft((await primary.first().innerText()).toLowerCase(), "главная кнопка — новый код").toMatch(/код/);
    for (const button of await card.locator("button:visible").all()) await expectFits(button, `карточка подписи, «${(await button.innerText()).trim()}»`);
  });

  test("в списке «Ждут подписи» имена и номера не обрезаны, строки не наезжают", async ({ home: page }) => {
    await ask(page, "Заплати ИП Савицкий Алексей Петрович 230 за доставку");
    await ask(page, "заплати Ковалёву 240 за аренду");
    await queue(page);
    for (const row of await page.locator(".page4 .rows4 > li").all()) {
      const cut = await row.locator(".row4__title, .row4__sub").evaluateAll((els) => els.filter((el) => el.scrollWidth - el.clientWidth > 1).map((el) => (el as HTMLElement).innerText));
      expect.soft(cut, "надписи строки обрезаны").toEqual([]);
    }
  });
});

test.describe("А4 и А8: документ зовётся своим видом, служебного на экране нет", () => {
  const KINDS: [string, RegExp][] = [
    ["Смени пакет услуг на «Лёгкий»", /заявк|пакет/i],
    ["Закажи справку об остатках", /справк/i],
    ["Оформи карту «Поездки»", /заявк|карт/i],
  ];
  for (const [phrase, kind] of KINDS) {
    test(`вид документа: «${phrase}»`, async ({ home: page, problems }, info) => {
      const turn = await ask(page, phrase);
      const card = turn.locator(".sign-card").last();
      await expect(card, "карточка документа").toBeVisible();
      await expect(card).not.toContainText("Загружаем документ", { timeout: 15_000 });
      const onCard = digits(await card.innerText());
      expect.soft(onCard, "на карточке — свой вид").toMatch(kind);
      expect.soft(onCard, "на карточке документ не назван платежом").not.toMatch(CALLED_PAYMENT);
      await sign(page, info, card);
      const done = await signed(page);
      expect.soft(await done.innerText(), "в итоге документ не назван платежом").not.toMatch(CALLED_PAYMENT);
      const number = ((await done.innerText()).match(/№\s*(\d+)/) ?? [])[1];
      await done.getByRole("link", { name: /Паспорт/ }).first().click();
      await expect(page.locator(".passport__title")).toBeVisible({ timeout: 15_000 });
      expect.soft(await page.locator(".passport__title").innerText(), "паспорт назван видом документа").not.toMatch(/платежа/i);
      await goTo(page, "/assistant");
      if (number) {
        const refuse = await said(await ask(page, `отмени № ${number}`));
        expect.soft(refuse, "в отказе документ не назван платежом").not.toMatch(CALLED_PAYMENT);
      }
      noProblems(problems);
    });
  }

  test("паспорт: без user_, без 64 знаков отпечатка, без пустых строк", async ({ home: page, problems }, info) => {
    const turn = await ask(page, "заплати Ковалёву 250 за аренду");
    await sign(page, info, turn.locator(".sign-card").last());
    const done = await signed(page);
    await done.getByRole("link", { name: /Паспорт/ }).first().click();
    await expect(page.locator(".passport__title")).toBeVisible({ timeout: 15_000 });
    await page.waitForTimeout(800);
    const text = await page.locator("main.passport").innerText();
    expect.soft(text, "кто подписал — «Гость …», а не user_…").not.toMatch(/user_[0-9a-f]+/);
    expect.soft(text, "отпечаток короткий").not.toMatch(/[0-9a-f]{40,}/i);
    const bare = await page.locator("main.passport").evaluate((el) => [...el.querySelectorAll("dd")].filter((d) => /tr_[0-9a-f]{6,}/.test((d as HTMLElement).innerText) && !d.querySelector("a")).length);
    expect.soft(bare, "номер запроса — ссылкой").toBe(0);
    const dashes = await page.locator("main.passport dd").evaluateAll((els) => els.filter((d) => /^[—–-]$/.test((d as HTMLElement).innerText.trim())).length);
    expect.soft(dashes, "пустых строк «—» нет").toBe(0);
    noProblems(problems);
  });
});

test.describe("А5: печать паспорта", () => {
  test("один лист, всё содержимое, без кнопок и значков", async ({ home: page }, info) => {
    const turn = await ask(page, "заплати Ковалёву 260 за аренду");
    await sign(page, info, turn.locator(".sign-card").last());
    const done = await signed(page);
    await done.getByRole("link", { name: /Паспорт/ }).first().click();
    await expect(page.locator(".passport__rows").first()).toBeVisible({ timeout: 15_000 });
    await page.waitForTimeout(800);
    // как печатает человек: размер листа и поля — из стилей страницы, перед печатью страница готовится сама (beforeprint)
    const pdf = (await page.pdf({ preferCSSPageSize: true, printBackground: false })).toString("latin1");
    await page.emulateMedia({ media: "print" });
    await page.evaluate(() => window.dispatchEvent(new Event("beforeprint")));
    const shown = await page.evaluate(() => {
      const seen = (el: Element) => {
        const box = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        return box.width > 0 && box.height > 0 && style.visibility !== "hidden" && style.display !== "none" && style.opacity !== "0";
      };
      const passport = document.querySelector("main.passport");
      return {
        outside: [...document.querySelectorAll("button, nav, textarea, .tabbar, .phone, aside")].filter((el) => seen(el)).map((el) => (el as HTMLElement).innerText.trim().slice(0, 40) || el.className || el.tagName),
        text: (passport as HTMLElement | null)?.innerText ?? "",
        // прокручиваемый ящик на бумаге обрезает содержимое: на листе остаётся один заголовок
        clipped: [...document.querySelectorAll("main.passport, main.passport *, body, html, #root, .app4, .app4__main, .app4__scroll")]
          .filter((el) => /auto|scroll|hidden|clip/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 2 && el.contains(document.querySelector(".passport__rows")))
          .map((el) => el.className || el.tagName),
        // белый текст тёмной темы на белой бумаге не виден
        pale: [...document.querySelectorAll("main.passport h1, main.passport dt, main.passport dd")].filter((el) => {
          const rgb = (getComputedStyle(el).color.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);
          return seen(el) && rgb.length === 3 && (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255 > 0.6;
        }).length,
      };
    });
    expect.soft(shown.outside, "на бумаге нет кнопок, меню, телефона и поля ввода").toEqual([]);
    expect.soft(shown.clipped, "на бумаге содержимое не обрезано прокруткой").toEqual([]);
    expect.soft(shown.pale, "на бумаге бледных надписей нет").toBe(0);
    expect.soft(shown.text, "на бумаге получатель").toMatch(/Ковалёв/);
    expect.soft(digits(shown.text), "на бумаге сумма").toMatch(/260,00/);
    const pages = (pdf.match(/\/Type\s*\/Page(?![a-zA-Z])/g) ?? []).length;
    expect.soft(pages, "паспорт печатается на одном листе").toBe(1);
  });
});

/** Строка ответа: операция («24.11.2026 — списание …») или месяц выписки («Ноябрь 2026 — поступлений: 2, на …»). */
const ROW = /^\s*\d{2}\.\d{2}\.\d{4}\s—|—\s(?:поступлений|списаний):\s\d/;

/** Сколько строк ответа в этом месте экрана: в ленте или в листе. */
async function lines(box: Locator): Promise<number> {
  return (await box.locator(".answer__summary p, .answer__summary li").allInnerTexts()).filter((line) => ROW.test(line)).length;
}

/**
 * Сколько строк ответа человек видит без нажатия. На телефоне это первые три строки ленты, остальные — листом по «Показать все N»:
 * кнопка называет, сколько их всего, и лист показывает столько же. На компьютере строки — списком в самом ответе.
 */
async function rowsOf(page: Page, turn: Locator, phone: boolean): Promise<number> {
  const listed = await turn.locator(".money-view__list li, .tx__row, .finding, table tbody tr").count();
  if (listed || !phone) return listed;
  const seen = await lines(turn);
  const more = turn.locator(".answer__more", { hasText: /^Показать\sвсе/ });
  if (await more.count()) {
    expect.soft(seen, "первые три строки видны без нажатия").toBe(3);
    const promised = Number((await more.first().innerText()).replace(/\D/g, ""));
    await more.first().click();
    const sheet = page.locator(".sheet__box");
    await expect(sheet, "«Показать все N» открывает лист").toBeVisible();
    expect.soft(await lines(sheet), "в листе строк столько, сколько обещала кнопка").toBe(promised);
    await page.keyboard.press("Escape");
    await expect(sheet, "лист закрыт: ссылка под ответом доступна").toHaveCount(0);
  }
  return seen;
}

test.describe("А6: ссылка из ответа ведёт к тем же строкам", () => {
  for (const phrase of ["найди куда 800 рублей пропало", "Покажи поступления от Evolution с лета", "Выписка за три месяца, только где есть Evolution"]) {
    test(`«${phrase}»`, async ({ home: page, problems }, info) => {
      const turn = await ask(page, phrase);
      const text = await said(turn);
      const said_ = text.match(/(?:Подходящих операций|Операций|операций)[^0-9]{0,12}(\d+)/) ?? text.match(/(\d+)\s+операц/);
      const rows = await rowsOf(page, turn, isMobile(info));
      // «Подходящих операций: 3» — и три операции под этими словами, а не кнопка
      const found = text.match(/Подходящих операций:\s(\d+)/);
      if (found && isMobile(info)) expect.soft(rows, `нашёл ${found[1]}, на телефоне без нажатия видно ${rows}. Ответ: ${text.slice(0, 200)}`).toBe(Math.min(3, Number(found[1])));
      if (said_ && Number(said_[1]) > 0) expect.soft(rows, `сказано «нашёл ${said_[1]}», а строк в ответе нет. Ответ: ${text.slice(0, 200)}`).toBeGreaterThan(0);
      const link = turn.getByRole("link", { name: /выписк|операци/i }).first();
      if (!(await link.count())) {
        expect.soft(rows > 0, `ответ без ссылки — строки должны быть в нём самом. Ответ: ${text.slice(0, 200)}`).toBe(true);
        return;
      }
      await link.click();
      const shown = page.getByTestId("statement-count");
      await expect(shown).toBeVisible({ timeout: 20_000 });
      await page.waitForTimeout(800);
      const count = Number((await shown.innerText()).trim());
      if (said_) expect.soft(count, `в ответе ${said_[1]} операций, по ссылке ${count}`).toBe(Number(said_[1]));
      const period = text.match(/(\d{2}\.\d{2}\.\d{4})[^0-9]{1,6}(\d{2}\.\d{2}\.\d{4})/);
      if (period) {
        const head = await page.locator(".flows__meta").innerText();
        expect.soft(head, "по ссылке тот же период, что в ответе").toContain(period[1]);
        expect.soft(head).toContain(period[2]);
      }
      noProblems(problems);
    });
  }
});

test.describe("А7: поиск на «Операциях»", () => {
  async function search(page: Page, word: string): Promise<number> {
    const field = page.locator(".searchpill__input");
    await field.fill(word);
    await page.locator(".searchpill__go").click();
    await page.waitForTimeout(1500);
    return Number((await page.getByTestId("statement-count").innerText()).trim());
  }

  test("по словам и формам: служебные слова не мешают", async ({ home: page, problems }) => {
    await goTo(page, "/statement");
    await expect(page.getByTestId("statement-count")).toBeVisible({ timeout: 20_000 });
    const plain = await search(page, "аренда");
    expect.soft(plain, "«аренда» находит операции").toBeGreaterThan(0);
    for (const same of ["оплата за аренду", "за аренду", "аренды", "АРЕНДА", "платил аренду"]) {
      expect.soft(await search(page, same), `«${same}» находит то же, что «аренда»`).toBe(plain);
    }
    expect.soft(await search(page, "Ковалёву"), "имя получателя в другой форме").toBeGreaterThan(0);
    expect.soft(await search(page, "личные траты"), "«личные траты» — переводы на личную карту").toBeGreaterThan(0);
    noProblems(problems);
  });
});

test.describe("оценка и оператор", () => {
  test("«хорошо» — спасибо; «плохо» — вопрос «что не так», отправка — спасибо", async ({ home: page, problems }) => {
    const first = await ask(page, "сколько денег на счёте");
    await first.getByRole("button", { name: "Хороший ответ" }).or(first.locator(".rate__btn").first()).first().click();
    await expect.soft(first.locator(".rate__thanks"), "за оценку поблагодарили").toBeVisible();
    const second = await ask(page, "какие у меня карты");
    await second.locator(".rate__btn").nth(1).click();
    const field = second.locator(".rate__input");
    await expect.soft(field, "спрашивает, что не так").toBeVisible();
    if (await field.isVisible()) {
      await field.fill("не то");
      await second.locator(".rate__form button[type=submit]").click();
      await expect.soft(second.locator(".rate__thanks")).toBeVisible();
    }
    noProblems(problems);
  });

  test("«Позвать сотрудника» → пульт → сотрудник отвечает → гость пишет ему → снова помощник", async ({ home: page, site, problems }) => {
    await ask(page, "сколько денег на счёте");
    await page.getByRole("button", { name: "Позвать сотрудника" }).last().click();
    const feed = page.getByRole("region", { name: "Разговор с сотрудником банка" }).last();
    await expect(feed, "гость видит, что сотрудника позвали").toContainText(/сотрудник банка/i, { timeout: 15_000 });

    const api = `${site.url}/agent/api/v1/admin`;
    const login = await page.request.post(`${api}/login`, { data: { staff_id: "st_operator", password: site.operator } });
    expect(login.ok(), `вход оператора: ${login.status()}`).toBe(true);
    const headers = { Authorization: `Bearer ${(await login.json()).token}` };
    const list = await page.request.get(`${api}/handoffs`, { headers });
    expect(list.ok(), `очередь пульта: ${list.status()}`).toBe(true);
    const items = (await list.json()).items as { id: string; status: string }[];
    const waiting = items.filter((x) => x.status === "waiting");
    expect(waiting.length, `обращение гостя в очереди: ${JSON.stringify(items).slice(0, 200)}`).toBeGreaterThan(0);
    const id = waiting[waiting.length - 1].id;
    expect.soft((await page.request.post(`${api}/handoffs/${id}/take`, { headers })).ok(), "сотрудник взял разговор").toBe(true);
    const hello = "Здравствуйте, вижу ваш разговор. Чем помочь?";
    expect.soft((await page.request.post(`${api}/handoffs/${id}/messages`, { headers, data: { text: hello } })).ok(), "сотрудник ответил").toBe(true);
    await expect.soft(page.getByText(hello), "слова сотрудника у гостя").toBeVisible({ timeout: 15_000 });

    const input = page.getByLabel("Сообщение помощнику").last();
    await input.fill("хочу поменять пакет услуг");
    await page.locator(".composer__send").last().click();
    await expect.soft(page.locator(".handoff__text").filter({ hasText: "хочу поменять пакет услуг" }), "реплика гостя ушла сотруднику").toBeVisible({ timeout: 15_000 });
    const whole = await page.request.get(`${api}/handoffs/${id}`, { headers });
    expect.soft(JSON.stringify(await whole.json()), "сотрудник видит реплику гостя").toContain("хочу поменять пакет услуг");
    expect.soft((await page.request.post(`${api}/handoffs/${id}/return`, { headers })).ok(), "разговор вернули помощнику").toBe(true);
    await page.waitForTimeout(4000);
    const back = await ask(page, "сколько денег на счёте");
    expect.soft(await expectSense(back, "снова отвечает помощник")).toMatch(/BYN/);
    noProblems(problems);
  });
});

test.describe("страница целиком", () => {
  test("на главной, операциях, аналитике, продуктах и паспорте страница не шире экрана и без ошибок", async ({ home: page, problems }) => {
    for (const path of ["/", "/bank", "/documents", "/statement", "/analytics", "/products", "/sign", "/capabilities"]) {
      await goTo(page, path);
      await page.waitForTimeout(1200);
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect.soft(wide, `${path}: шире экрана на ${wide} px`).toBeLessThanOrEqual(0);
      expect.soft((await page.locator("body").innerText()).trim().length, `${path}: страница пустая`).toBeGreaterThan(40);
    }
    noProblems(problems);
  });

  test("повторное нажатие кнопки варианта не создаёт второй документ", async ({ home: page }) => {
    const turn = await ask(page, "Заплати Савицкому 205 за доставку");
    const choose = turn.getByRole("region", { name: "Выберите вариант" }).getByRole("button");
    await expect(choose.first()).toBeVisible();
    const before = await turns(page).count();
    await choose.first().dblclick();
    await settled(page, before);
    await page.waitForTimeout(1500);
    expect.soft((await turns(page).count()) - before, "двойное нажатие — одна реплика").toBe(1);
    expect.soft(await page.locator(".sign-card").count(), "документ один").toBe(1);
  });
});
