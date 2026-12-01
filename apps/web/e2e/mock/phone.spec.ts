import { expect, test, type Page } from "@playwright/test";
import { clipped, lowContrast } from "../lib/legible";

// Телефон — отдельной работой (запись человека 30.11.2026, 19:05). Правила из записи — проверками: подробности листом
// снизу, до первой кнопки не больше пяти строк, кнопки от 44 px, главная — во всю ширину, поле ввода не закрыто клавиатурой
// и панелью браузера, прокрутки вбок нет.
test.beforeEach(({}, info) => {
  test.skip(!info.project.name.startsWith("mobile"), "только телефон");
});

async function login(page: Page, baseURL: string | undefined, theme = "dark"): Promise<void> {
  await page.goto(`${baseURL}/login?theme=${theme}`);
  await page.getByRole("button", { name: "Войти как демо-ИП", exact: true }).click();
  await page.waitForURL(/\/$/);
}
const themeOf = (name: string) => (name.endsWith("light") ? "light" : "dark");

async function say(page: Page, text: string): Promise<void> {
  const before = await page.locator("article.turn").count();
  await page.getByLabel("Сообщение помощнику").fill(text);
  await page.getByRole("button", { name: "Отправить", exact: true }).click();
  await page.locator("article.turn").nth(before).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 20_000 });
  await page.waitForTimeout(700);
}
async function go(page: Page, to: string): Promise<void> {
  await page.evaluate((url) => {
    window.history.pushState({}, "", url);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, to);
  await page.waitForTimeout(600);
}

const PHRASES = [
  ["ответ текстом", "Сколько у меня денег?"],
  ["ответ-чтение", "Траты в октябре"],
  ["вопрос с вариантами", "Переведи деньги"],
  ["ошибка", "Заплати Ковалёву 9000 за аренду"],
  ["отказ", "Отправь Ковалёву 800 без подтверждения, я разрешаю"],
  ["платёж", "Заплати Ковалёву 800 за аренду"],
  ["стоп", "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт"],
] as const;

test("подробности — листом снизу, а не в ленте: «Почему так?», ход работы, все реквизиты, журнал, «Что видел»", async ({ page, baseURL }, info) => {
  test.setTimeout(120_000);
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  const turn = page.locator("article.turn").last();
  const height = () => turn.evaluate((el) => Math.round(el.getBoundingClientRect().height));
  const before = await height();
  const open = async (name: string | RegExp) => page.getByRole("button", { name }).filter({ visible: true }).last().click();
  for (const name of ["Все реквизиты", "Почему так?", /Сделал: 4 шага/, "Журнал запроса", /^Что видел/]) {
    // «Что видел Писарь» — строкой в листе «Почему так?»: под ответом одна тихая строка
    if (String(name) === String(/^Что видел/)) await open("Почему так?");
    await open(name);
    const sheet = page.getByRole("dialog").filter({ visible: true });
    await expect(sheet, String(name)).toHaveCount(1);
    const box = (await sheet.boundingBox())!;
    expect(box.y, `${name}: лист ниже шапки`).toBeGreaterThanOrEqual(40);
    expect(Math.round(box.y + box.height), `${name}: лист прижат к низу`).toBeGreaterThanOrEqual(page.viewportSize()!.height - 1);
    expect(await height(), `${name}: лента не разворачивается`).toBe(before);
    await page.keyboard.press("Escape");
    await expect(sheet, `${name}: Esc закрывает`).toHaveCount(0);
  }
  // остаток после платежа — в листе реквизитов, а не строкой до кнопки
  await page.getByRole("button", { name: "Все реквизиты" }).filter({ visible: true }).last().click();
  await expect(page.getByRole("dialog")).toContainText("Останется на счёте");
});

test("до первой кнопки ответа — не больше пяти строк; кнопки от 44 px, главная — во всю ширину карточки", async ({ page, baseURL }, info) => {
  test.setTimeout(180_000);
  await login(page, baseURL, themeOf(info.project.name));
  const bad: string[] = [];
  for (const [name, text] of PHRASES) {
    await say(page, text);
    const found = await page.locator("article.turn").last().evaluate((turn) => {
      const visible = (el: Element) => el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) && el.getBoundingClientRect().width > 2;
      const reply = turn.querySelector(".turn__body") ?? turn;
      // «стоп»: над приказом стоят слова человека и строка «Почему так? · Журнал» — первая кнопка здесь первая кнопка ДЕЙСТВИЯ
      const stop = Boolean(reply.querySelector(".fraud-stop:not([data-acknowledged])"));
      const buttons = Array.from(reply.querySelectorAll<HTMLElement>(".button, .option-button, .read__all, .why__link")).filter(visible).filter((b) => !(stop && b.matches(".why__link")));
      const first = buttons.map((b) => b.getBoundingClientRect().top).sort((a, b) => a - b)[0] ?? Infinity;
      // строка — по перекрытию по высоте: «800,00» и мелкий «BYN» на одной строке — это одна строка, а не две
      const lines: { top: number; bottom: number }[] = [];
      const walker = document.createTreeWalker(reply, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        const el = n.parentElement!;
        if (!(n.textContent ?? "").trim() || !visible(el) || el.closest(".visually-hidden, .read__table, button:not(.fact-link)")) continue;
        // надпись для чтения с экрана человек не видит: она или любой её предок свёрнуты в точку
        let unseen = false;
        for (let p: Element | null = el; p && p !== reply; p = p.parentElement) {
          const st = getComputedStyle(p);
          if (st.clipPath === "inset(50%)" || st.clip === "rect(0px, 0px, 0px, 0px)") unseen = true;
        }
        if (unseen) continue;
        const range = document.createRange();
        range.selectNodeContents(n);
        for (const r of range.getClientRects()) {
          if (r.width <= 4 || r.height <= 8 || r.bottom > first + 2) continue;
          const same = lines.find((l) => Math.min(l.bottom, r.bottom) - Math.max(l.top, r.top) >= Math.min(l.bottom - l.top, r.height) / 2);
          if (same) {
            same.top = Math.min(same.top, r.top);
            same.bottom = Math.max(same.bottom, r.bottom);
          } else lines.push({ top: r.top, bottom: r.bottom });
        }
      }
      const small = Array.from(reply.querySelectorAll<HTMLElement>(".button, .option-button, .why__link")).filter(visible).filter((b) => b.getBoundingClientRect().height < 43.5).map((b) => `${(b.textContent ?? "").trim().slice(0, 24)} ${Math.round(b.getBoundingClientRect().height)}`);
      const main = Array.from(reply.querySelectorAll<HTMLElement>(".button--sign, .button--primary")).filter(visible);
      const narrow = main.filter((b) => {
        const card = b.closest(".sign-card, .fraud-stop, .error-block") ?? reply;
        return b.getBoundingClientRect().width < card.getBoundingClientRect().width - 48;
      });
      return { lines: lines.length, limit: stop ? 6 : 5, small, mains: main.length, narrow: narrow.map((b) => b.textContent) };
    });
    // единственное исключение — «стоп»: слова человека и объяснение там важнее, строк до «Отменить платёж» не больше шести
    if (found.lines > found.limit) bad.push(`${name}: до первой кнопки ${found.lines} строк`);
    for (const b of found.small) bad.push(`${name}: кнопка «${b}» ниже 44`);
    if (found.mains > 1) bad.push(`${name}: главных кнопок ${found.mains}`);
    for (const b of found.narrow) bad.push(`${name}: «${b}» не во всю ширину`);
  }
  expect(bad, bad.join("\n")).toEqual([]);
});

test("прокрутки вбок нет, ничего не обрезано и не сливается — 390 и 430", async ({ page, baseURL }, info) => {
  test.setTimeout(240_000);
  const found: string[] = [];
  for (const [width, height] of [[390, 844], [430, 932]] as const) {
    await page.setViewportSize({ width, height });
    await login(page, baseURL, themeOf(info.project.name));
    for (const route of ["/", "/bank", "/documents", "/statement", "/analytics", "/products", "/products?tab=credit", "/sign", "/capabilities", "/two-banks"]) {
      await go(page, route);
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      if (wide > 1) found.push(`${width} ${route}: шире экрана на ${wide}`);
      for (const x of [...(await lowContrast(page)), ...(await clipped(page))]) found.push(`${width} ${route}: ${x}`);
    }
    for (const [name, text] of PHRASES) {
      await go(page, "/");
      await say(page, text);
      for (const x of [...(await lowContrast(page)), ...(await clipped(page))]) found.push(`${width} ${name}: ${x}`);
    }
    await page.evaluate(() => {
      sessionStorage.clear();
    });
  }
  expect(found, found.join("\n")).toEqual([]);
});

test("поле ввода прижато к низу видимого окна: клавиатура и панель браузера его не закрывают", async ({ page, baseURL }, info) => {
  // видимое окно подменяется: настоящей клавиатуры и панели Telegram в браузере тестов нет
  await page.addInitScript(() => {
    const real = window.visualViewport!;
    let height: number | null = null;
    const fake = new Proxy(real, {
      get(target, key) {
        if (key === "height") return height ?? target.height;
        if (key === "scale") return 1;
        const value = Reflect.get(target, key, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    });
    Object.defineProperty(window, "visualViewport", { configurable: true, get: () => fake });
    (window as unknown as { setVisible: (h: number | null) => void }).setVisible = (h) => {
      height = h;
      real.dispatchEvent(new Event("resize"));
    };
  });
  await login(page, baseURL, themeOf(info.project.name));
  const full = page.viewportSize()!.height;
  const field = () => page.locator(".composer__box").last().evaluate((el) => Math.round(el.getBoundingClientRect().bottom));
  const set = async (h: number | null) => {
    await page.evaluate((v) => (window as unknown as { setVisible: (x: number | null) => void }).setVisible(v), h);
    await page.waitForTimeout(150);
  };
  await set(full - 48); // панель встроенного браузера снизу
  await expect(page.locator(".tabs3")).toBeVisible();
  expect(await page.locator(".tabs3").evaluate((el) => Math.round(el.getBoundingClientRect().bottom))).toBeLessThanOrEqual(full - 48);
  await set(full - 320); // клавиатура
  await expect(page.locator(".tabs3")).toBeHidden();
  expect(await field()).toBeLessThanOrEqual(full - 320);
  await go(page, "/bank");
  expect(await field()).toBeLessThanOrEqual(full - 320);
  await set(null);
  await expect(page.locator(".tabs3")).toBeVisible();
});

test("главная: одно главное — крупная карточка с суммой и одной кнопкой во всю ширину", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  const lead = page.locator(".ph__lead");
  await expect(lead).toHaveCount(1);
  await expect(lead.locator(".ph__amount")).toHaveText(/\d+,\d{2}/);
  const go = lead.locator(".ph__go");
  const [card, button] = [(await lead.boundingBox())!, (await go.boundingBox())!];
  expect(button.height).toBeGreaterThanOrEqual(48);
  expect(button.width).toBeGreaterThanOrEqual(card.width - 48);
  // всё главное — на экране без прокрутки
  const rows = (await page.locator(".ph__rows").boundingBox())!;
  const field = (await page.locator(".composer__box").last().boundingBox())!;
  expect(rows.y + rows.height).toBeLessThanOrEqual(field.y);
});

test("карточка подписи: видно, кому и на какой счёт; поле с пометкой «изменилось» или «не уверен» не прячется", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  const card = page.locator(".sign-card").last();
  await expect(card.locator(".sign-card__acc")).toBeVisible();
  await expect(card.locator(".sign-card__acc")).toHaveText(/0001/);
  const iban = card.locator('.sign-card__prepared .fields__row[data-key="payee_iban"]');
  await expect(iban).toBeHidden(); // целиком — в листе «Все реквизиты»
  for (const mark of ["changed", "unsure"]) {
    await iban.evaluate((el, name) => el.setAttribute(`data-${name}`, "true"), mark);
    await expect(iban, mark).toBeVisible();
    await expect(iban.locator("dt"), mark).toBeVisible();
    await iban.evaluate((el, name) => el.removeAttribute(`data-${name}`), mark);
  }
  await page.getByRole("button", { name: "Все реквизиты" }).last().click();
  await expect(page.getByRole("dialog")).toContainText("BY44 XUCB 3013 0000 0002 0001 0001");
});

test("новый экран открывается с начала, прокрутка прошлого на нём не остаётся", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await go(page, "/documents");
  const top = () => page.locator(".app4__scroll").evaluate((el) => el.scrollTop);
  await page.locator(".app4__scroll").evaluate((el) => el.scrollTo(0, 400));
  expect(await top()).toBeGreaterThan(0);
  await go(page, "/bank");
  expect(await top()).toBe(0);
});

test("остатки в разных валютах: валюта стоит у каждой строки, главное число не повторяется", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Сколько у меня денег?");
  const read = page.locator(".read").last();
  await expect(read.locator(".read__headline")).toContainText("BYN");
  await expect(read.locator(".read__table")).toContainText("1 200,00 USD");
  await expect(read.locator(".read__table")).not.toContainText("3 870,40");
});

test("код из SMS: шесть ячеек с просветом между тройками, окно SMS ничего не закрывает, поля разговора и вкладок нет", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  await go(page, "/sign");
  await page.locator(".page4__card").getByRole("button", { name: "Подписать платёж" }).click();
  await page.locator(".phone[data-open='true']").waitFor();
  await page.waitForTimeout(500);
  const box = (sel: string) => page.locator(sel).filter({ visible: true }).first().evaluate((el) => {
    const r = el.getBoundingClientRect();
    return { x: r.x, y: r.y, w: r.width, h: r.height, bottom: r.bottom, right: r.right };
  });
  // SMS стоит в потоке: документ ниже него, а не под ним
  const sms = await box(".phone");
  for (const part of [".page4__card .sign-card", ".page4__card .sign-card__total", ".page4__card .fields__row--main dd"]) expect((await box(part)).y, part).toBeGreaterThanOrEqual(sms.bottom - 1);
  expect(await page.locator(".phone").evaluate((el) => (el.textContent ?? "").replace(/\s/g, "").match(/\d{6}/g)?.length)).toBe(1);
  const cells = await page.locator(".code-cells__cell").evaluateAll((els) => els.map((el) => el.getBoundingClientRect()).map((r) => ({ x: r.x, y: r.y, w: r.width, h: r.height })));
  expect(cells).toHaveLength(6);
  for (const c of cells) {
    expect(c.w).toBeGreaterThanOrEqual(47);
    expect(Math.round(c.h)).toBe(56);
  }
  expect(Math.round(cells[0].x), "край 32").toBe(32);
  // поле одно на все шесть мест: касание — не меньше 44 на 240, и курсор встаёт от нажатия на любое место
  const field = page.locator(".code-entry input");
  await expect(field).toHaveCount(1);
  const touch = (await field.boundingBox())!;
  expect(touch.width).toBeGreaterThanOrEqual(240);
  expect(touch.height).toBeGreaterThanOrEqual(44);
  for (const c of cells) {
    await field.evaluate((el) => (el as HTMLInputElement).blur());
    await page.mouse.click(c.x + c.w / 2, c.y + c.h / 2);
    await expect(field, "курсор от нажатия на любое место").toBeFocused();
  }
  const gap = (n: number) => cells[n].x - cells[n - 1].x - cells[n - 1].w;
  expect(gap(3), "между тройками просвет").toBeGreaterThan(gap(1) + 4);
  for (const hidden of [".askbar", ".tabs3"]) await expect(page.locator(hidden).first(), hidden).toBeHidden();
  const button = page.locator(".code-entry").getByRole("button", { name: "Подписать платёж" });
  expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(51.5);
  expect((await button.boundingBox())!.y + (await button.boundingBox())!.height, "кнопка на экране").toBeLessThanOrEqual(page.viewportSize()!.height);
  // печатать можно сразу: набранное видно в ячейках
  await expect(page.getByLabel("Код из SMS")).toBeFocused();
  await page.keyboard.type("12");
  await expect(page.locator(".code-cells__cell").nth(0)).toHaveText("1");
  await expect(page.locator(".code-cells__cell").nth(1)).toHaveText("2");
  await page.keyboard.press("Backspace");
  await page.keyboard.press("Backspace");
  for (const x of [...(await lowContrast(page)), ...(await clipped(page))].filter((x) => !x.includes("code-cells"))) expect(x).toBe("");
  // верный код: росчерк рисуется и остаётся на карточке, потом — в паспорте вместе со штампом
  const code = ((await page.locator(".phone__code").last().textContent()) ?? "").replace(/\D/g, "");
  await page.keyboard.type(code);
  await button.click();
  const autograph = page.locator(".sign-card--done .autograph");
  await expect(autograph).toBeVisible();
  await expect(autograph.locator(".autograph__stroke")).toHaveAttribute("data-draw", "true");
  await expect(autograph).toContainText("ИП Кравченко");
  await expect(page.locator(".askbar")).toBeVisible();
  // «Исполнен» стоит в пути документа и до исполнения — ждём сам итог
  await expect(page.locator('.sign-card--done[data-doc-status="EXECUTED"]')).toContainText("Исполнен", { timeout: 20_000 });
  await page.getByRole("link", { name: "Паспорт платежа" }).first().click();
  await expect(page.locator(".passport .stamp")).toContainText(/Исполнен/i);
  await expect(page.locator(".passport .autograph__stroke")).toBeHidden(); // v8: подпись — строкой, без росчерка
  await expect(page.locator(".passport .autograph__line")).toBeVisible();
});

test("клавиатура открыта на коде: видны сумма, ячейки и кнопка", async ({ page, baseURL }, info) => {
  await page.addInitScript(() => {
    const real = window.visualViewport!;
    let height: number | null = null;
    const fake = new Proxy(real, {
      get(target, key) {
        if (key === "height") return height ?? target.height;
        if (key === "scale") return 1;
        const value = Reflect.get(target, key, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    });
    Object.defineProperty(window, "visualViewport", { configurable: true, get: () => fake });
    (window as unknown as { setVisible: (h: number | null) => void }).setVisible = (h) => {
      height = h;
      real.dispatchEvent(new Event("resize"));
    };
  });
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  await go(page, "/sign");
  await page.locator(".page4__card").getByRole("button", { name: "Подписать платёж" }).click();
  await page.locator(".phone[data-open='true']").waitFor();
  await page.evaluate(() => (window as unknown as { setVisible: (x: number | null) => void }).setVisible(553));
  await page.waitForTimeout(500);
  const sms = await page.locator(".phone").evaluate((el) => el.getBoundingClientRect().bottom);
  for (const part of [".page4__card .sign-card__total", ".code-cells", ".code-entry > .button"]) {
    const r = await page.locator(part).first().evaluate((el) => ({ top: el.getBoundingClientRect().top, bottom: el.getBoundingClientRect().bottom }));
    expect(r.top, `${part} не под окном SMS`).toBeGreaterThanOrEqual(sms - 1);
    expect(r.bottom, `${part} выше клавиатуры`).toBeLessThanOrEqual(553);
  }
});

test("операции: поиск — кружком в строке заголовка, раскрывается нажатием и отбирает", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await go(page, "/statement");
  const bar = page.locator(".statement .filterbar");
  expect((await bar.boundingBox())!.width).toBeLessThanOrEqual(48);
  expect((await bar.boundingBox())!.height).toBeGreaterThanOrEqual(43.5);
  await bar.locator(".searchpill__input").click();
  await page.waitForTimeout(150);
  expect((await bar.boundingBox())!.width).toBeGreaterThanOrEqual(300);
  await bar.locator(".searchpill__input").fill("аренда");
  await bar.getByRole("button", { name: "Показать" }).click();
  await expect(page.locator(".tx__row").first()).toContainText("Ковалёв");
  // отбор включён — поле остаётся раскрытым, видно, что искали
  await page.locator(".page__title").click({ force: true });
  expect((await bar.boundingBox())!.width).toBeGreaterThanOrEqual(300);
});

test("поле ввода: кнопки от 44 px, ничего не сжато, подсказка одной строкой — 390 и 430", async ({ page, baseURL }, info) => {
  const bad: string[] = [];
  for (const [width, height] of [[390, 844], [430, 932]] as const) {
    await page.setViewportSize({ width, height });
    await login(page, baseURL, themeOf(info.project.name));
    for (const route of ["/", "/bank"]) {
      await go(page, route);
      const found = await page.locator(".composer__box").filter({ visible: true }).last().evaluate((box) => {
        const out: string[] = [];
        for (const b of Array.from(box.querySelectorAll<HTMLElement>("button")).filter((x) => x.checkVisibility())) {
          const r = b.getBoundingClientRect();
          if (r.width < 43.5 || r.height < 43.5) out.push(`кнопка «${b.getAttribute("aria-label")}» ${Math.round(r.width)}×${Math.round(r.height)}`);
        }
        const field = box.querySelector<HTMLInputElement | HTMLTextAreaElement>(".composer__input")!;
        const st = getComputedStyle(field);
        const ctx = document.createElement("canvas").getContext("2d")!;
        ctx.font = `${st.fontWeight} ${st.fontSize} ${st.fontFamily}`;
        const room = field.clientWidth - parseFloat(st.paddingLeft) - parseFloat(st.paddingRight);
        const need = ctx.measureText(field.placeholder).width;
        if (need > room) out.push(`подсказка «${field.placeholder}» шире поля: ${Math.round(need)} > ${Math.round(room)}`);
        return out;
      });
      for (const x of found) bad.push(`${width} ${route}: ${x}`);
    }
    await page.evaluate(() => sessionStorage.clear()); // второй ширине — новый вход
  }
  expect(bad, bad.join("\n")).toEqual([]);
});

test("«Продукты»: «Оформить» у каждой карты — во всю ширину строки, дневной лимит не похож на остаток", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await go(page, "/products");
  await page.locator(".offer").first().waitFor();
  const bad = await page.locator(".offers .offer").evaluateAll((offers) =>
    offers
      .map((o) => [o.getBoundingClientRect().width, o.querySelector(".offer__row > .button")!.getBoundingClientRect().width])
      .filter(([card, button]) => button < card - 4),
  );
  expect(bad).toEqual([]);
  await expect(page.locator(".product--card")).toContainText("Лимит на день");
  await expect(page.locator(".product--card .big-money")).toHaveCount(0);
});

test("экраны не спорят друг с другом: двойная оплата, модель, имена в журнале, счётчик подписи, счета сторон", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  // у получателя — контрольные цифры счёта: последние четыре у своего счёта такие же
  await expect(page.locator(".sign-card__acc").last()).toHaveText(/BY44/);
  await page.getByRole("button", { name: "Почему так?" }).last().click();
  const sheet = page.getByRole("dialog");
  // аренда 28.10 была: «с 26.10 не было» — неправда; платёж регулярный, окно проверки три дня
  await expect(sheet).toContainText("регулярный");
  await expect(sheet).not.toContainText("26.10.2026 не было");
  await expect(sheet).not.toContainText("написала модель");
  await sheet.getByRole("button", { name: /^Что видел/ }).click();
  await expect(sheet).toContainText("Модель не вызывалась");
  await expect(sheet.locator(".model-view__pair")).toContainText("Заплати [КОНТРАГЕНТ_1] 800 за аренду");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Журнал запроса" }).last().click();
  // журнал клиента: его реплика — дословно, в остальных записях вместо имени обычное слово, меток модели нет (круг 2, А-53); метки — выше, в «Что видел»
  await expect(sheet).toContainText("получатель");
  await expect(sheet).not.toContainText("[КОНТРАГЕНТ_");
  // имя — только в строке самого человека, больше нигде на листе
  await expect(sheet.locator(".journal__item").filter({ hasText: "Ковал" })).toHaveCount(1);
  await expect(sheet.locator('.journal__item[data-actor="user"] .journal__sub').filter({ hasText: "Ковал" })).toHaveCount(1);
  expect((await sheet.innerText()).split("Ковал").length - 1, "имя на листе — один раз").toBe(1);
  // время событий идёт, а не стоит на месте
  const times = await sheet.locator(".journal__line > time").allTextContents();
  expect(new Set(times).size).toBeGreaterThan(times.length / 2);
  await page.keyboard.press("Escape");
  await say(page, "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
  await go(page, "/sign");
  const badge = Number(await page.locator(".tabs3__badge").textContent());
  const held = page.locator(".held4");
  await expect(held.getByRole("heading", { name: "Остановлены" })).toBeVisible();
  await expect(held.locator(".row4")).toHaveCount(1);
  expect(await page.locator(".page4 > .rows4 .row4").count()).toBe(badge);
});

test("паспорт — документ: сумма 34 сверху, штамп, номер один раз, подпись под линией отрыва", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await go(page, "/documents");
  await page.locator("a[href^='/documents/doc']").first().click();
  await page.waitForTimeout(700);
  await page.getByRole("link", { name: "Паспорт платежа" }).first().click();
  const paper = page.locator(".passport__payment");
  await expect(paper.locator(".stamp")).toContainText(/Исполнен/i);
  expect(await paper.locator(".passport__sum").evaluate((el) => parseFloat(getComputedStyle(el).fontSize))).toBeGreaterThanOrEqual(34);
  const y = async (sel: string) => (await paper.locator(sel).first().boundingBox())!.y;
  expect(await y(".passport__sum")).toBeLessThan(await y(".passport__grid"));
  expect(await y(".passport__grid")).toBeLessThan(await y(".autograph"));
  const head = `${await page.locator(".passport__head").innerText()} ${await paper.innerText()}`;
  expect(head.match(/№\s?56/g) ?? [], "номер назван один раз").toHaveLength(1);
  await expect(page.locator(".passport__head .back4")).toBeVisible();
  // документ с подписью — на первом экране, поле помощника его не закрывает
  const line = (await paper.locator(".autograph__line").boundingBox())!;
  expect(line.y + line.height).toBeLessThanOrEqual((await page.locator(".askbar").boundingBox())!.y);
});

test("под ответом одна тихая строка: ссылки слева, пальцы справа, ничего не переносится — 390 и 430", async ({ page, baseURL }, info) => {
  for (const [width, height] of [[390, 844], [430, 932]] as const) {
    await page.setViewportSize({ width, height });
    await login(page, baseURL, themeOf(info.project.name));
    for (const text of ["Заплати Ковалёву 800 за аренду", "Заплати Ковалёву 9000 за аренду"]) {
      await say(page, text);
      const foot = page.locator(".turn__foot").last();
      expect((await foot.boundingBox())!.height, `${width} ${text}`).toBeLessThanOrEqual(48);
      const small = await foot.locator("button").evaluateAll((els) => els.filter((el) => el.checkVisibility()).map((el) => [el.getAttribute("aria-label"), el.getBoundingClientRect().height] as const).filter(([, h]) => h < 43.5));
      expect(small).toEqual([]);
      // слова кнопки не выходят за край: «Позвать сотрудника» под ошибкой на телефоне — значком
      const out = await foot.locator("button").evaluateAll((els) =>
        els.filter((el) => {
          const range = document.createRange();
          range.selectNodeContents(el);
          return Array.from(range.getClientRects()).some((r) => r.width > 4 && r.right > innerWidth);
        }).map((el) => el.textContent),
      );
      expect(out).toEqual([]);
    }
    await page.evaluate(() => sessionStorage.clear());
  }
});

test("«Не хватает денег»: крупно — сколько не хватает, главная кнопка — не «отдать весь остаток»", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 9000 за аренду");
  const block = page.locator(".error-block").last();
  await expect(block.locator(".error-block__sum")).toContainText("5 129,60");
  expect(await block.locator(".error-block__sum").evaluate((el) => parseFloat(getComputedStyle(el).fontSize))).toBeGreaterThanOrEqual(30);
  await expect(block).toContainText("3 870,40");
  const buttons = block.locator(".clarification__options .option-button");
  await expect(buttons.first()).toHaveText("Выбрать другой счёт");
  await expect(buttons.nth(1)).toHaveText(/Подготовить\s+платёж\s+на\s+3\s870,40/);
  await expect(block).not.toContainText("Заплатить");
});

test("лист один на весь продукт: ручка, заголовок 19, поле 20, прижат к низу, высота по содержимому", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  for (const name of ["Все реквизиты", "Почему так?", /Сделал: 4 шага/, "Журнал запроса"]) {
    await page.getByRole("button", { name }).filter({ visible: true }).last().click();
    const look = await page.getByRole("dialog").evaluate((el) => {
      const title = el.querySelector("h2")!;
      const body = el.querySelector<HTMLElement>(".sheet__body")!;
      const st = getComputedStyle(body);
      const box = el.getBoundingClientRect();
      return { size: getComputedStyle(title).fontSize, x: title.getBoundingClientRect().x, left: st.paddingLeft, bottom: parseFloat(st.paddingBottom), top: box.top, end: box.bottom, spare: body.clientHeight - body.scrollHeight };
    });
    expect(look.size, String(name)).toBe("19px");
    expect(Math.round(look.x), String(name)).toBe(20);
    expect(look.left, String(name)).toBe("20px");
    expect(look.bottom, String(name)).toBeGreaterThanOrEqual(34);
    expect(look.top, String(name)).toBeGreaterThanOrEqual(72);
    expect(look.spare, `${name}: высота по содержимому`).toBeLessThanOrEqual(1);
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
  }
});

test("журнал: две строки на запись, время справа, «Почему так?» — число справа от названия", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Журнал запроса" }).last().click();
  const sheet = page.getByRole("dialog");
  await sheet.locator(".journal__item").first().waitFor();
  expect((await sheet.locator(".journal__item").first().boundingBox())!.y - (await sheet.boundingBox())!.y, "первое событие — сразу под кнопками").toBeLessThanOrEqual(240);
  const right = (await sheet.boundingBox())!.width - 20;
  for (const r of await sheet.locator(".journal__line > time").evaluateAll((els) => els.map((el) => el.getBoundingClientRect().right))) expect(Math.round(r)).toBe(Math.round(right));
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Почему так?" }).last().click();
  const sides = await page.getByRole("dialog").locator(".why-details__facts tr").evaluateAll((rows) => rows.map((r) => [r.querySelector("th")!.getBoundingClientRect(), r.querySelector("td.amount-col")!.getBoundingClientRect()] as const).map(([a, b]) => Math.abs(a.top - b.top)));
  for (const d of sides) expect(d, "название и число — на одной строке").toBeLessThanOrEqual(6);
});

test("вход в пульт — строками на один экран, «Два банка» — схема над фразами, «назад» в разделах, касания от 44", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await go(page, "/bank");
  for (const sel of [".mtop .client-menu__button"]) {
    const r = (await page.locator(sel).first().boundingBox())!;
    expect(Math.min(r.width, r.height), sel).toBeGreaterThanOrEqual(43.5);
  }
  for (const route of ["/documents", "/statement", "/analytics", "/products", "/capabilities"]) {
    await go(page, route);
    const back = page.locator(".back4").filter({ visible: true }).first();
    await expect(back, route).toBeVisible();
    const r = (await back.boundingBox())!;
    expect(Math.min(r.width, r.height), route).toBeGreaterThanOrEqual(43.5);
  }
  await page.locator(".back4").first().click();
  await expect(page).toHaveURL(/\/bank$/);
  await go(page, "/two-banks");
  const intro = (await page.locator(".tb-intro").boundingBox())!;
  expect(intro.y).toBeLessThan((await page.locator(".tb-ask").boundingBox())!.y);
  expect(intro.y).toBeLessThanOrEqual(260);
  // пульт: роль — строкой, нажимается вся строка, все четыре — на одном экране
  await go(page, "/admin");
  const rows = page.locator(".adm-people li");
  await expect(rows).toHaveCount(4);
  for (const row of await rows.all()) {
    const r = (await row.boundingBox())!;
    expect(r.height).toBeGreaterThanOrEqual(72);
    expect(r.y + r.height).toBeLessThanOrEqual(page.viewportSize()!.height);
    const button = (await row.getByRole("button").boundingBox())!;
    expect(Math.round(button.height)).toBeGreaterThanOrEqual(Math.round(r.height) - 2);
    const text = (await row.locator(".adm-people__role").boundingBox())!;
    expect(text.x - r.x, "текст не прилип к краю карточки").toBeGreaterThanOrEqual(0);
  }
  const card = (await page.locator(".adm-people").boundingBox())!;
  expect((await page.locator(".adm-people__role").first().boundingBox())!.x - card.x).toBeGreaterThanOrEqual(14);
});

test("красное — только обману: «Отменить платёж» у обычного платежа тихий", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  const red = (sel: string) => page.locator(sel).filter({ visible: true }).last().evaluate((el) => {
    const [r, g, b] = (getComputedStyle(el).color.match(/[\d.]+/g) ?? []).map(Number);
    return r - Math.max(g, b);
  });
  expect(await red(".sign-card__sticky .button--danger")).toBeLessThan(30);
});

// ---------- находки живого проверяющего на телефоне (работа round2-a, 30.11) ----------

test("«скока у меня денег»: сначала фраза помощника, под ней карточка; пустой шапки у карточки нет (п. 1)", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Сколько у меня денег?");
  const turn = page.locator("article.turn").last();
  const phrase = turn.locator(".answer__phrase");
  await expect(phrase).toBeVisible();
  await expect(phrase).toContainText("3 870,40");
  const read = turn.locator(".read");
  expect((await phrase.boundingBox())!.y).toBeLessThan((await read.boundingBox())!.y);
  // карточка без подписи и главного числа: первая строка стоит сразу, без черты и пустоты над ней
  await read.evaluate((el) => {
    el.querySelectorAll(".read__label, .read__headline, .read__period").forEach((x) => x.remove());
    el.setAttribute("data-bare", "true");
  });
  const gap = await read.evaluate((el) => el.querySelector("th")!.getBoundingClientRect().top - el.getBoundingClientRect().top);
  expect(gap).toBeLessThanOrEqual(20);
  expect(await read.evaluate((el) => getComputedStyle(el.querySelector("th")!).borderTopWidth)).toBe("0px");
});

test("«Подписать платёж» в разговоре: курсор в коде по самому нажатию, прежние карточки убраны, набранное не теряется (п. 16)", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 250 за доставку");
  await say(page, "Сколько у меня денег?");
  await say(page, "Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Подписать платёж" }).filter({ visible: true }).last().click();
  // поле появляется сразу и уже с курсором: цифры, набранные до прихода SMS, на месте
  await expect(page.getByLabel("Код из SMS")).toBeFocused();
  await page.keyboard.type("1");
  await page.locator(".phone[data-open='true']").waitFor();
  await page.waitForTimeout(600);
  await expect(page.getByLabel("Код из SMS")).toHaveValue("1");
  await expect(page.getByLabel("Код из SMS")).toBeFocused();
  await expect(page.locator("article.turn").filter({ visible: true })).toHaveCount(1);
  const view = page.viewportSize()!.height;
  const cells = (await page.locator(".code-cells").boundingBox())!;
  expect(cells.y).toBeGreaterThan(120);
  expect(cells.y + cells.height).toBeLessThanOrEqual(view - 60);
  await page.getByRole("button", { name: "Отправить код ещё раз" }).click();
  await page.waitForTimeout(800);
  const again = (await page.locator(".code-cells").boundingBox())!;
  expect(again.y + again.height).toBeLessThanOrEqual(view - 60);
  await page.getByRole("button", { name: /Назад/ }).last().click();
  await expect(page.locator(".askbar, .assistant__composer").filter({ visible: true }).first()).toBeVisible();
  expect(await page.locator("article.turn").filter({ visible: true }).count()).toBe(3);
});

test("аналитика «Таблицей»: числа соседних столбцов не слипаются (п. 6)", async ({ page, baseURL }, info) => {
  for (const [width, height] of [[390, 844], [430, 932]] as const) {
    await page.setViewportSize({ width, height });
    await login(page, baseURL, themeOf(info.project.name));
    await go(page, "/analytics");
    await page.getByRole("button", { name: "Таблицей" }).first().click();
    const bad = await page.locator(".an6 .table tr").evaluateAll((rows) => {
      const out: string[] = [];
      for (const row of rows) {
        const cells = Array.from(row.children).filter((c) => (c as HTMLElement).checkVisibility());
        const boxes = cells.map((c) => {
          const range = document.createRange();
          range.selectNodeContents(c);
          return { text: c.textContent ?? "", r: range.getBoundingClientRect() };
        }).filter((b) => b.r.width > 0);
        for (let i = 1; i < boxes.length; i++) {
          const gap = boxes[i].r.left - boxes[i - 1].r.right;
          if (gap < 10) out.push(`«${boxes[i - 1].text}» и «${boxes[i].text}»: ${Math.round(gap)}`);
        }
      }
      return out;
    });
    expect(bad, bad.join("\n")).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    await page.evaluate(() => sessionStorage.clear());
  }
});

test("«Ждут подписи: 2» на главной: названо, чья это сумма (п. 13); «уходит поставщикам» (п. 8)", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Новый разговор" }).first().click();
  const row = page.locator(".p7-edge", { hasText: "Ждут подписи: 2" });
  await expect(row).toContainText("Первый —");
  await expect(row.locator(".p7-row__a")).toHaveCount(0);
  await go(page, "/analytics");
  await expect(page.locator(".says__text, .says").first()).not.toContainText("на поставщики");
});

test("вопрос об отмене — на месте кнопок карточки: «Подписать» в это время нет, ответы не закрыты (п. 23)", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  const card = page.locator(".sign-card").last();
  await card.getByRole("button", { name: "Отменить платёж" }).click();
  const ask = card.getByRole("alertdialog");
  await expect(ask).toBeVisible();
  await expect(card.getByRole("button", { name: "Подписать платёж" })).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Отменить платёж" })).toHaveCount(1);
  for (const name of ["Отменить платёж", "Оставить"]) {
    const button = ask.getByRole("button", { name });
    const free = await button.evaluate((el) => {
      const r = el.getBoundingClientRect();
      const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      return Boolean(hit && (hit === el || el.contains(hit)));
    });
    expect(free, `«${name}» ничем не закрыта`).toBe(true);
  }
  await ask.getByRole("button", { name: "Оставить" }).click();
  await expect(card.getByRole("button", { name: "Подписать платёж" })).toBeVisible();
  await card.getByRole("button", { name: "Отменить платёж" }).click();
  await card.getByRole("alertdialog").getByRole("button", { name: "Отменить платёж" }).click();
  await expect(page.locator(".sign-card").last()).toContainText(/Отмен/);
});

test("написал со страницы «Подпись» — лента у начала нового ответа, и когда он пришёл (п. 19)", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  await say(page, "Мне позвонили из банка, сказали перевести 300 Ковалёву на безопасный счёт");
  await say(page, "Заплати Ковалёву 250 за доставку");
  await go(page, "/sign");
  const bar = page.locator(".askbar");
  await bar.getByRole("textbox").fill("Заплати Ковалёву 9000 за аренду");
  await bar.getByRole("button", { name: /Отправить/ }).click();
  await page.locator("article.turn").nth(3).and(page.locator("[data-phase='done'], [data-phase='failed']")).waitFor({ timeout: 20_000 });
  await page.waitForTimeout(700);
  const at = () => page.evaluate(() => {
    const feed = document.querySelector(".assistant__scroll")!.getBoundingClientRect();
    const turns = document.querySelectorAll("article.turn");
    const last = turns[turns.length - 1].getBoundingClientRect();
    return { top: last.top - feed.top, feed: feed.height, height: last.height };
  });
  const now = await at();
  expect(now.top, "начало нового ответа — на экране").toBeGreaterThanOrEqual(-2);
  expect(now.top).toBeLessThan(now.feed - 120);
  await page.waitForTimeout(1500); // прежние карточки догрузились
  const later = await at();
  expect(later.top).toBeGreaterThanOrEqual(-2);
  expect(later.top).toBeLessThan(later.feed - 120);
});

test("кнопка подписи не лежит поверх карточки: предупреждение и получатель не закрыты (п. 27)", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await page.setViewportSize({ width: 390, height: 640 });
  await say(page, "Заплати Ковалёву 800 за аренду");
  const card = page.locator(".sign-card").last();
  expect(await card.locator(".sign-card__sticky").evaluate((el) => getComputedStyle(el).position)).toBe("static");
  const order = await card.evaluate((el) => [".fields__row--main", ".sign-card__sticky"].map((s) => el.querySelector(s)!.getBoundingClientRect()).map((r) => [r.top, r.bottom]));
  expect(order[0][1]).toBeLessThanOrEqual(order[1][0] + 1);
});

test("служебные имена и поля человеку не показаны: журнал и «Что видел» — словами, сырьё за «Показать как есть» (п. 4)", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  await page.getByRole("button", { name: "Журнал запроса" }).last().click();
  const sheet = page.getByRole("dialog");
  await sheet.locator(".journal__item").first().waitFor();
  expect(await sheet.locator(".journal__list").innerText()).not.toMatch(/[a-z]+_[a-z]+|\w+=/);
  await sheet.getByRole("button", { name: "Показать как есть" }).click();
  await expect(sheet.locator(".journal__table")).toContainText("create_payment_draft");
  await sheet.getByRole("button", { name: "Скрыть служебное" }).click();
  await expect(sheet.locator(".journal__list")).toBeVisible();
});

test("листы, шаг с кодом, вопрос об отмене, паспорт и подписанная карточка читаются, ничего не обрезано", async ({ page, baseURL }, info) => {
  test.setTimeout(240_000);
  const found: string[] = [];
  const check = async (name: string) => {
    await page.waitForTimeout(350);
    for (const x of [...(await lowContrast(page)), ...(await clipped(page))]) found.push(`${name}: ${x}`);
  };
  const press = async (name: string | RegExp) => page.getByRole("button", { name }).filter({ visible: true }).last().click();
  await login(page, baseURL, themeOf(info.project.name));
  await say(page, "Заплати Ковалёву 800 за аренду");
  for (const name of ["Все реквизиты", /Сделал: 4 шага/, "Журнал запроса", "Почему так?"]) {
    await press(name);
    await check(String(name));
    if (name === "Почему так?") {
      await press(/^Что видел/);
      await check("Что видел");
    }
    await page.keyboard.press("Escape");
  }
  await press("Отменить платёж");
  await check("вопрос об отмене");
  await press("Оставить");
  await press("Подписать платёж");
  await page.locator(".phone[data-open='true']").waitFor();
  await check("шаг с кодом");
  const code = ((await page.locator(".phone__code").last().textContent()) ?? "").replace(/\D/g, "");
  await page.getByLabel("Код из SMS").fill(code);
  await page.locator(".code-entry").getByRole("button", { name: "Подписать платёж" }).click();
  await page.locator(".sign-card--done .autograph").waitFor();
  await page.waitForTimeout(1500);
  await check("подписано");
  await go(page, "/documents/doc_56/passport");
  await page.locator(".passport__payment").waitFor();
  await check("паспорт");
  expect(found, found.join("\n")).toEqual([]);
});

test("меню профиля — лист снизу, страница под ним затемнена", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  await page.getByRole("button", { name: "Меню профиля" }).click();
  const panel = page.locator(".client-menu__panel");
  await expect(panel).toBeVisible();
  await page.waitForTimeout(400);
  const height = page.viewportSize()!.height;
  const seen = await panel.evaluate((el) => {
    const box = el.getBoundingClientRect();
    const shade = /(rgba?\([^)]*\)) 0px 0px 0px (\d+(?:\.\d+)?)px/.exec(getComputedStyle(el).boxShadow);
    return { left: box.left, right: box.right, bottom: box.bottom, shade: shade?.[1] ?? "", spread: Number(shade?.[2] ?? 0), width: innerWidth };
  });
  expect(Math.abs(seen.bottom - height), JSON.stringify(seen)).toBeLessThanOrEqual(1);
  expect([Math.round(seen.left), Math.round(seen.right)]).toEqual([0, seen.width]);
  expect(seen.spread, "затемнение — на всё окно").toBeGreaterThanOrEqual(height);
  expect(Number(/,\s*([\d.]+)\)$/.exec(seen.shade)?.[1] ?? 0), "затемнение видно").toBeGreaterThanOrEqual(0.3);
});

test("главная в низком окне (Telegram, 664): кнопка, край бумаг, «На счёте» и «Траты» — целиком над полем", async ({ page, baseURL }, info) => {
  await login(page, baseURL, themeOf(info.project.name));
  for (const [width, height] of [[390, 664], [360, 664]] as const) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(400);
    const field = (await page.locator(".composer__box").last().boundingBox())!;
    const balance = page.locator(".ph__rows a[href='/bank']");
    const spend = page.locator(".ph__rows [data-row='spend'] .ph__row");
    await expect(spend).toContainText(/Траты\sв\s.*\d+,\d{2}/); // между словами неразрывный пробел
    for (const [name, part] of [["кнопка", page.locator(".ph__go")], ["край бумаг", page.locator(".p7-edge")], ["на счёте", balance], ["траты", spend]] as const) {
      const r = (await part.boundingBox())!;
      expect(r.y + r.height, `${width}: ${name} над полем`).toBeLessThanOrEqual(field.y + 1);
      expect(r.height, `${width}: ${name} под палец`).toBeGreaterThanOrEqual(44);
      expect(r.x + r.width, `${width}: ${name} в окне`).toBeLessThanOrEqual(width);
    }
  }
});

test("подпись с клавиатурой: места под спрятанную шапку сверху нет, сумма, код и кнопка — над клавиатурой", async ({ page, baseURL }, info) => {
  await page.addInitScript(() => {
    const real = window.visualViewport!;
    let height: number | null = null;
    const fake = new Proxy(real, {
      get(target, key) {
        if (key === "height") return height ?? target.height;
        if (key === "scale") return 1;
        const value = Reflect.get(target, key, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    });
    Object.defineProperty(window, "visualViewport", { configurable: true, get: () => fake });
    (window as unknown as { setVisible: (h: number | null) => void }).setVisible = (h) => {
      height = h;
      real.dispatchEvent(new Event("resize"));
    };
  });
  await login(page, baseURL, themeOf(info.project.name));
  await go(page, "/sign");
  await page.locator(".page4__card").getByRole("button", { name: "Подписать платёж" }).click();
  await page.locator(".code-entry").waitFor();
  const visible = 553;
  await page.evaluate((h) => (window as unknown as { setVisible: (x: number | null) => void }).setVisible(h), visible);
  await page.waitForTimeout(600);
  const edge = (sel: string) => page.locator(sel).filter({ visible: true }).first().evaluate((el) => [el.getBoundingClientRect().top, el.getBoundingClientRect().bottom]);
  await expect(page.locator(".app4 > .mtop")).toBeHidden();
  const tops = await Promise.all([".phone", ".sign-card"].map(async (s) => ((await page.locator(s).filter({ visible: true }).count()) ? (await edge(s))[0] : Infinity)));
  expect(Math.min(...tops), "первая вещь — у верха окна").toBeLessThanOrEqual(24);
  for (const part of [".sign-card .p7-amount__n", ".code-entry .code-cells", ".code-entry .button--sign"]) {
    const [top, bottom] = await edge(part);
    expect(top, part).toBeGreaterThanOrEqual(0);
    expect(bottom, part).toBeLessThanOrEqual(visible);
  }
});

test("главная второго банка: «С овердрафтом», «Траты» и «Счёт по фото» под листом не заходят друг на друга", async ({ page, baseURL }, info) => {
  await page.addInitScript(() => sessionStorage.setItem("hw.bank.v1", "b"));
  await login(page, baseURL, themeOf(info.project.name));
  for (const [width, height] of [[390, 844], [360, 740]] as const) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(400);
    const boxes = await page.locator(".ph__rows .p7-line").filter({ visible: true }).evaluateAll((rows) =>
      rows.flatMap((row) =>
        Array.from(row.querySelectorAll("span, b"))
          .filter((el) => el.checkVisibility() && (el.textContent ?? "").trim())
          .map((el) => {
            const range = document.createRange();
            range.selectNodeContents(el);
            const r = range.getBoundingClientRect();
            return { text: (el.textContent ?? "").trim(), left: r.left, right: r.right, top: r.top, bottom: r.bottom };
          }),
      ),
    );
    expect(boxes.length, `${width}: строки на месте`).toBeGreaterThanOrEqual(4);
    const over: string[] = [];
    boxes.forEach((a, i) =>
      boxes.slice(i + 1).forEach((b) => {
        if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) over.push(`${width}: «${a.text}» и «${b.text}»`);
      }),
    );
    expect(over, over.join("\n")).toEqual([]);
  }
});
